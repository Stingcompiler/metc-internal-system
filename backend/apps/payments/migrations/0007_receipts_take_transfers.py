from django.db import migrations

# What the tables cannot say with a column constraint, now that a receipt takes
# transfers into bank accounts. Each is raised with an integrity-violation
# code, so the application sees an IntegrityError.
#
# 1. The receipt check of migration 0002 is rewritten: the parts add up to the
#    total and what the receipt credited; only a transfer is credited; the
#    credit row it names is that amount, for its student, in its currency; and
#    each transfer is in its account's currency and in the ledger once, into
#    that account, for that amount.
# 2. Credit that came in from a transfer larger than its permit is named by a
#    receipt.
FORWARD = """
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

CREATE FUNCTION payments_credit_has_its_receipt() RETURNS trigger AS $$
BEGIN
    IF NEW.source = 'overpaid'
       AND NOT EXISTS (SELECT 1 FROM payments_receipt WHERE credit_id = NEW.id) THEN
        RAISE EXCEPTION 'credit % came in from a transfer that no receipt names', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_credit_has_its_receipt
    AFTER INSERT ON fees_creditentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_credit_has_its_receipt();
"""

REVERSE = """
DROP TRIGGER payments_credit_has_its_receipt ON fees_creditentry;
DROP FUNCTION payments_credit_has_its_receipt();

CREATE OR REPLACE FUNCTION payments_receipt_adds_up() RETURNS trigger AS $$
DECLARE
    target bigint;
    posted payments_receipt%ROWTYPE;
    held permits_permit%ROWTYPE;
    parts numeric;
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
    IF parts <> posted.total THEN
        RAISE EXCEPTION 'the parts of receipt % add up to %, not to its total %',
            posted.number, parts, posted.total USING ERRCODE = 'check_violation';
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
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0006_bank_parts_and_credited"),
        ("treasury", "0007_bank_accounts_hold_their_currency"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
