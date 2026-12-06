from django.db import migrations

# A receipt's money is in the ledger once, as it was taken: one cash row into the receipt's
# session for each cash part, one row into its account for each transfer, and one cash row
# out of the session for the change. Nothing else names the receipt.
#
# Until now the receipt checked its transfers and its change when it was posted, and nothing
# checked a ledger row written for it later, or its cash at all: a receipt's row could be
# written a second time, and a row could name a receipt that was never posted.
#
# The check runs at the end of the transaction that writes a receipt, a part, a change, or
# a ledger row naming a receipt, since the command writes them one after the other.
FORWARD = """
CREATE FUNCTION payments_receipt_moves_check(target bigint) RETURNS void AS $$
DECLARE
    posted payments_receipt%ROWTYPE;
BEGIN
    SELECT * INTO posted FROM payments_receipt WHERE id = target;
    IF posted.id IS NULL THEN
        RAISE EXCEPTION 'a ledger row names receipt %, which does not exist', target
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM (
            SELECT kind, direction, currency_id, amount, session, account, COUNT(*) AS times
            FROM (
                SELECT 'cash' AS kind, 'in' AS direction, currency_id, amount,
                       COALESCE(posted.session_id, 0) AS session, 0 AS account
                  FROM payments_receiptpart WHERE receipt_id = target AND method = 'cash'
                UNION ALL
                SELECT 'bank', 'in', currency_id, amount, 0, COALESCE(bank_account_id, 0)
                  FROM payments_receiptpart WHERE receipt_id = target AND method = 'bank'
                UNION ALL
                SELECT 'cash', 'out', currency_id, amount, COALESCE(posted.session_id, 0), 0
                  FROM payments_receiptchange WHERE receipt_id = target
            ) AS each_one
            GROUP BY kind, direction, currency_id, amount, session, account
        ) AS taken
        FULL JOIN (
            SELECT account_kind::text AS kind, direction::text AS direction, currency_id, amount,
                   COALESCE(session_id, 0) AS session, COALESCE(bank_account_id, 0) AS account,
                   COUNT(*) FILTER (WHERE business_date = posted.business_date) AS times
              FROM treasury_moneymovement
             WHERE document_type = 'payments.receipt' AND document_id = target
             GROUP BY account_kind, direction, currency_id, amount, session_id, bank_account_id
        ) AS written USING (kind, direction, currency_id, amount, session, account)
        WHERE taken.times IS DISTINCT FROM written.times
    ) THEN
        RAISE EXCEPTION 'the money of receipt % is not in the ledger once as it was taken',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION payments_receipt_moves_once() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'treasury_moneymovement' THEN
        PERFORM payments_receipt_moves_check(NEW.document_id);
    ELSIF TG_TABLE_NAME = 'payments_receipt' THEN
        PERFORM payments_receipt_moves_check(NEW.id);
    ELSE
        PERFORM payments_receipt_moves_check(NEW.receipt_id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_receipt_moves_once
    AFTER INSERT ON payments_receipt
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_moves_once();

CREATE CONSTRAINT TRIGGER payments_part_moves_once
    AFTER INSERT ON payments_receiptpart
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_moves_once();

CREATE CONSTRAINT TRIGGER payments_change_moves_once
    AFTER INSERT ON payments_receiptchange
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_moves_once();

CREATE CONSTRAINT TRIGGER payments_receipt_row_moves_once
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.document_type = 'payments.receipt')
    EXECUTE FUNCTION payments_receipt_moves_once();
"""

REVERSE = """
DROP TRIGGER payments_receipt_row_moves_once ON treasury_moneymovement;
DROP TRIGGER payments_change_moves_once ON payments_receiptchange;
DROP TRIGGER payments_part_moves_once ON payments_receiptpart;
DROP TRIGGER payments_receipt_moves_once ON payments_receipt;
DROP FUNCTION payments_receipt_moves_once();
DROP FUNCTION payments_receipt_moves_check(bigint);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0012_collected_permit_has_its_receipt"),
        ("treasury", "0015_a_withdrawal_moves_both_ways"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
