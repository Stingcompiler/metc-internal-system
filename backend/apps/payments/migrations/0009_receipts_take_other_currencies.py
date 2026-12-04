from django.db import migrations

# What the tables cannot say with a column constraint, now that a receipt takes
# money in another currency and hands back change. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A rate was in force at a moment when it was approved by then and no later
#    rate of its currency was.
# 2. The receipt check of migration 0007 is rewritten: a part in another
#    currency is worth its equivalent at the rate in force when the receipt was
#    posted, between the base currency and one other, rounded to the cent half
#    up; what the parts are worth is the total, the credit and the change; the
#    change is cash out of the box, on a receipt that took no transfer, in its
#    currency or in another at the rate in force.
# 3. Change is never changed or removed.
FORWARD = """
CREATE FUNCTION payments_rate_in_force(chosen bigint, at timestamptz)
RETURNS boolean AS $$
    SELECT COALESCE(bool_and(rate.effective_at <= at AND NOT EXISTS (
        SELECT 1 FROM treasury_exchangerate AS later
        WHERE later.currency_id = rate.currency_id
          AND later.effective_at > rate.effective_at
          AND later.effective_at <= at
    )), false)
    FROM treasury_exchangerate AS rate WHERE rate.id = chosen;
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION payments_receipt_adds_up() RETURNS trigger AS $$
DECLARE
    target bigint;
    posted payments_receipt%ROWTYPE;
    held permits_permit%ROWTYPE;
    brought fees_creditentry%ROWTYPE;
    returned payments_receiptchange%ROWTYPE;
    base varchar(3);
    worth numeric;
    transferred numeric;
    allocated numeric;
BEGIN
    IF TG_TABLE_NAME = 'payments_receipt' THEN
        target := NEW.id;
    ELSE
        target := NEW.receipt_id;
    END IF;
    SELECT * INTO posted FROM payments_receipt WHERE id = target;
    SELECT * INTO held FROM permits_permit WHERE id = posted.permit_id;
    SELECT * INTO returned FROM payments_receiptchange WHERE receipt_id = target;
    SELECT code INTO base FROM treasury_currency WHERE is_base;
    IF (posted.enrollment_id, posted.currency_id, posted.total)
       IS DISTINCT FROM (held.enrollment_id, held.currency_id, held.total) THEN
        RAISE EXCEPTION 'receipt % does not say what permit % says', posted.number, held.number
            USING ERRCODE = 'check_violation';
    END IF;
    IF held.status <> 'collected' THEN
        RAISE EXCEPTION 'receipt % is posted against permit %, which is %',
            posted.number, held.number, held.status USING ERRCODE = 'check_violation';
    END IF;
    -- A part in the receipt's currency is worth its amount. One in another is worth it at
    -- the rate in force when the receipt was posted, between the base and one other
    -- currency, rounded to the cent half up.
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart AS part
        LEFT JOIN treasury_exchangerate AS rate ON rate.id = part.rate_id
        WHERE part.receipt_id = target AND NOT COALESCE(
            (part.currency_id = posted.currency_id AND part.rate_id IS NULL)
            OR (
                part.currency_id <> posted.currency_id
                AND part.rate_value = rate.rate
                AND payments_rate_in_force(part.rate_id, posted.posted_at)
                AND (
                    (rate.currency_id = part.currency_id AND posted.currency_id = base
                     AND part.equivalent = ROUND(part.amount * part.rate_value, 2))
                    OR (rate.currency_id = posted.currency_id AND part.currency_id = base
                        AND part.equivalent = ROUND(part.amount / part.rate_value, 2))
                )
            ),
            false
        )
    ) THEN
        RAISE EXCEPTION 'receipt % has a part not worth what the approved rate says',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(COALESCE(equivalent, amount)), 0) INTO worth
        FROM payments_receiptpart WHERE receipt_id = target;
    IF worth <> posted.total + posted.credited + COALESCE(returned.equivalent, 0) THEN
        RAISE EXCEPTION 'the parts of receipt % are worth %, not its total %, its credit % '
            'and its change %', posted.number, worth, posted.total, posted.credited,
            COALESCE(returned.equivalent, 0) USING ERRCODE = 'check_violation';
    END IF;
    -- Only a transfer is taken whole and the rest kept: cash over the permit goes back.
    SELECT COALESCE(SUM(COALESCE(equivalent, amount)), 0) INTO transferred
        FROM payments_receiptpart WHERE receipt_id = target AND method = 'bank';
    IF posted.credited > transferred THEN
        RAISE EXCEPTION 'receipt % credits % but took in % by transfer',
            posted.number, posted.credited, transferred USING ERRCODE = 'check_violation';
    END IF;
    IF posted.credited > 0 THEN
        SELECT * INTO brought FROM fees_creditentry WHERE id = posted.credit_id;
        IF brought.id IS NULL OR brought.source <> 'overpaid'
           OR (brought.enrollment_id, brought.currency_id, brought.amount)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id, posted.credited) THEN
            RAISE EXCEPTION 'receipt % names credit other than what it credited', posted.number
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    -- Change is cash handed back from the box, on a receipt that took no transfer, in the
    -- receipt's currency or in another at the rate in force.
    IF returned.id IS NOT NULL AND (
        transferred > 0
        OR NOT COALESCE(
            (returned.currency_id = posted.currency_id AND returned.rate_id IS NULL
             AND returned.equivalent = returned.amount)
            OR (
                returned.currency_id <> posted.currency_id
                AND returned.rate_value = (SELECT rate FROM treasury_exchangerate
                                           WHERE id = returned.rate_id)
                AND payments_rate_in_force(returned.rate_id, posted.posted_at)
                AND (SELECT currency_id FROM treasury_exchangerate WHERE id = returned.rate_id)
                    IN (returned.currency_id, posted.currency_id)
                AND base IN (returned.currency_id, posted.currency_id)
            ),
            false
        )
    ) THEN
        RAISE EXCEPTION 'receipt % hands back change it cannot', posted.number
            USING ERRCODE = 'check_violation';
    END IF;
    IF (
        SELECT COUNT(*) FROM treasury_moneymovement
        WHERE document_type = 'payments.receipt' AND document_id = target
          AND account_kind = 'cash' AND direction = 'out'
    ) <> (CASE WHEN returned.id IS NULL THEN 0 ELSE 1 END)
    OR (returned.id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM treasury_moneymovement
        WHERE document_type = 'payments.receipt' AND document_id = target
          AND account_kind = 'cash' AND direction = 'out'
          AND currency_id = returned.currency_id AND amount = returned.amount
    )) THEN
        RAISE EXCEPTION 'the change of receipt % is not out of the box as it was handed back',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    -- Each transfer is in its account's currency, and is in that account in the ledger once.
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart AS part
        JOIN treasury_bankaccount AS account ON account.id = part.bank_account_id
        WHERE part.receipt_id = target AND account.currency_id <> part.currency_id
    ) THEN
        RAISE EXCEPTION 'receipt % has a transfer into an account of another currency',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart AS part
        WHERE part.receipt_id = target AND part.method = 'bank'
          AND (
              SELECT COUNT(*) FROM treasury_moneymovement AS movement
              WHERE movement.document_type = 'payments.receipt'
                AND movement.document_id = target
                AND movement.bank_account_id = part.bank_account_id
                AND movement.direction = 'in'
                AND movement.amount = part.amount
          ) <> 1
    ) OR (
        SELECT COUNT(*) FROM treasury_moneymovement
        WHERE document_type = 'payments.receipt' AND document_id = target
          AND account_kind = 'bank'
    ) <> (
        SELECT COUNT(*) FROM payments_receiptpart WHERE receipt_id = target AND method = 'bank'
    ) THEN
        RAISE EXCEPTION 'the transfers of receipt % are not in the ledger as they were taken',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO allocated
        FROM payments_allocation WHERE receipt_id = target;
    IF allocated <> posted.total THEN
        RAISE EXCEPTION 'the allocations of receipt % add up to %, not to its total %',
            posted.number, allocated, posted.total USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_allocation AS allocation
        JOIN fees_charge AS charge ON charge.id = allocation.charge_id
        WHERE allocation.receipt_id = target
          AND (charge.enrollment_id, charge.currency_id)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id)
    ) THEN
        RAISE EXCEPTION 'receipt % settles a charge of another student or currency',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_change_adds_up
    AFTER INSERT ON payments_receiptchange
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_adds_up();

CREATE TRIGGER payments_change_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_receiptchange
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();
"""

REVERSE = """
DROP TRIGGER payments_change_no_update_or_delete ON payments_receiptchange;
DROP TRIGGER payments_change_adds_up ON payments_receiptchange;

CREATE OR REPLACE FUNCTION payments_receipt_adds_up() RETURNS trigger AS $$
DECLARE
    target bigint;
    posted payments_receipt%ROWTYPE;
    held permits_permit%ROWTYPE;
    brought fees_creditentry%ROWTYPE;
    parts numeric;
    transferred numeric;
    allocated numeric;
BEGIN
    IF TG_TABLE_NAME = 'payments_receipt' THEN
        target := NEW.id;
    ELSE
        target := NEW.receipt_id;
    END IF;
    SELECT * INTO posted FROM payments_receipt WHERE id = target;
    SELECT * INTO held FROM permits_permit WHERE id = posted.permit_id;
    IF (posted.enrollment_id, posted.currency_id, posted.total)
       IS DISTINCT FROM (held.enrollment_id, held.currency_id, held.total) THEN
        RAISE EXCEPTION 'receipt % does not say what permit % says', posted.number, held.number
            USING ERRCODE = 'check_violation';
    END IF;
    IF held.status <> 'collected' THEN
        RAISE EXCEPTION 'receipt % is posted against permit %, which is %',
            posted.number, held.number, held.status USING ERRCODE = 'check_violation';
    END IF;
    -- One currency to a receipt until a confirmed rate gives other currencies their worth.
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart
        WHERE receipt_id = target AND currency_id <> posted.currency_id
    ) THEN
        RAISE EXCEPTION 'receipt % has a part in a currency other than its own', posted.number
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO parts FROM payments_receiptpart WHERE receipt_id = target;
    IF parts <> posted.total + posted.credited THEN
        RAISE EXCEPTION 'the parts of receipt % add up to %, not to its total % and its credit %',
            posted.number, parts, posted.total, posted.credited USING ERRCODE = 'check_violation';
    END IF;
    -- Only a transfer is taken whole and the rest kept: cash over the permit goes back.
    SELECT COALESCE(SUM(amount), 0) INTO transferred
        FROM payments_receiptpart WHERE receipt_id = target AND method = 'bank';
    IF posted.credited > transferred THEN
        RAISE EXCEPTION 'receipt % credits % but took in % by transfer',
            posted.number, posted.credited, transferred USING ERRCODE = 'check_violation';
    END IF;
    IF posted.credited > 0 THEN
        SELECT * INTO brought FROM fees_creditentry WHERE id = posted.credit_id;
        IF brought.id IS NULL OR brought.source <> 'overpaid'
           OR (brought.enrollment_id, brought.currency_id, brought.amount)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id, posted.credited) THEN
            RAISE EXCEPTION 'receipt % names credit other than what it credited', posted.number
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    -- Each transfer is in its account's currency, and is in that account in the ledger once.
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart AS part
        JOIN treasury_bankaccount AS account ON account.id = part.bank_account_id
        WHERE part.receipt_id = target AND account.currency_id <> part.currency_id
    ) THEN
        RAISE EXCEPTION 'receipt % has a transfer into an account of another currency',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart AS part
        WHERE part.receipt_id = target AND part.method = 'bank'
          AND (
              SELECT COUNT(*) FROM treasury_moneymovement AS movement
              WHERE movement.document_type = 'payments.receipt'
                AND movement.document_id = target
                AND movement.bank_account_id = part.bank_account_id
                AND movement.direction = 'in'
                AND movement.amount = part.amount
          ) <> 1
    ) OR (
        SELECT COUNT(*) FROM treasury_moneymovement
        WHERE document_type = 'payments.receipt' AND document_id = target
          AND account_kind = 'bank'
    ) <> (
        SELECT COUNT(*) FROM payments_receiptpart WHERE receipt_id = target AND method = 'bank'
    ) THEN
        RAISE EXCEPTION 'the transfers of receipt % are not in the ledger as they were taken',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO allocated
        FROM payments_allocation WHERE receipt_id = target;
    IF allocated <> posted.total THEN
        RAISE EXCEPTION 'the allocations of receipt % add up to %, not to its total %',
            posted.number, allocated, posted.total USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_allocation AS allocation
        JOIN fees_charge AS charge ON charge.id = allocation.charge_id
        WHERE allocation.receipt_id = target
          AND (charge.enrollment_id, charge.currency_id)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id)
    ) THEN
        RAISE EXCEPTION 'receipt % settles a charge of another student or currency',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP FUNCTION payments_rate_in_force(bigint, timestamptz);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0008_parts_in_another_currency_and_change"),
        ("treasury", "0007_bank_accounts_hold_their_currency"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
