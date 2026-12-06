from django.db import migrations

# A voucher's cash leaves the box once: one cash row out of the voucher's session, on its
# day, in its currency and of its amount, and nothing else names the voucher.
#
# Until now nothing tied the two: a voucher could be written with no cash leaving the box,
# its row could be written a second time, and a row could name a voucher that was never
# written. The check runs at the end of the transaction that writes a voucher or a ledger
# row naming one, since the command writes the voucher and then its row.
FORWARD = """
CREATE FUNCTION expenses_voucher_cash_check(target bigint) RETURNS void AS $$
DECLARE
    paid expenses_expensevoucher%ROWTYPE;
    written integer;
    as_paid integer;
BEGIN
    SELECT * INTO paid FROM expenses_expensevoucher WHERE id = target;
    IF paid.id IS NULL THEN
        RAISE EXCEPTION 'a ledger row names expense voucher %, which does not exist', target
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT COUNT(*),
           COUNT(*) FILTER (
               WHERE account_kind = 'cash' AND direction = 'out'
                 AND session_id = paid.session_id AND business_date = paid.business_date
                 AND currency_id = paid.currency_id AND amount = paid.amount
           )
      INTO written, as_paid
      FROM treasury_moneymovement
     WHERE document_type = 'expenses.expensevoucher' AND document_id = paid.id;
    IF (written, as_paid) IS DISTINCT FROM (1, 1) THEN
        RAISE EXCEPTION 'the cash of expense voucher % is not out of the box once as it was paid',
            paid.number USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION expenses_voucher_cash_leaves_once() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'treasury_moneymovement' THEN
        PERFORM expenses_voucher_cash_check(NEW.document_id);
    ELSE
        PERFORM expenses_voucher_cash_check(NEW.id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER expenses_voucher_cash_leaves_once
    AFTER INSERT ON expenses_expensevoucher
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION expenses_voucher_cash_leaves_once();

CREATE CONSTRAINT TRIGGER expenses_voucher_row_leaves_once
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.document_type = 'expenses.expensevoucher')
    EXECUTE FUNCTION expenses_voucher_cash_leaves_once();
"""

REVERSE = """
DROP TRIGGER expenses_voucher_row_leaves_once ON treasury_moneymovement;
DROP TRIGGER expenses_voucher_cash_leaves_once ON expenses_expensevoucher;
DROP FUNCTION expenses_voucher_cash_leaves_once();
DROP FUNCTION expenses_voucher_cash_check(bigint);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("expenses", "0005_vouchers_are_kept"),
        ("treasury", "0015_a_withdrawal_moves_both_ways"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
