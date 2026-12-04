from django.db import migrations

# What the columns cannot say on their own, raised with an integrity-violation code
# so the application sees an IntegrityError.
#
# 1. A voucher pays an approved request as it stands: its version, payee, currency,
#    amount and approval reference, out of an open box on that box's day.
# 2. A voucher is never edited or removed.
# 3. A request is paid only by a voucher written for it.
FORWARD = """
CREATE FUNCTION expenses_voucher_pays_approved() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
    box treasury_cashsession%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'approved' THEN
        RAISE EXCEPTION 'expense request % is %, and only an approved request is paid',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.payee, NEW.currency_id, NEW.amount, NEW.approval_reference)
       IS DISTINCT FROM
       (asked.version, asked.payee, asked.currency_id, asked.amount, asked.approval_reference)
    THEN
        RAISE EXCEPTION 'a voucher pays expense request % as it was approved', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT * INTO box FROM treasury_cashsession WHERE id = NEW.session_id;
    IF box.status <> 'open' OR box.business_date <> NEW.business_date THEN
        RAISE EXCEPTION 'a voucher is paid out of an open box on its own day'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_voucher_approved_request
    BEFORE INSERT ON expenses_expensevoucher
    FOR EACH ROW EXECUTE FUNCTION expenses_voucher_pays_approved();

CREATE FUNCTION expenses_voucher_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'expense voucher % is never changed or removed', OLD.number
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_voucher_kept
    BEFORE UPDATE OR DELETE ON expenses_expensevoucher
    FOR EACH ROW EXECUTE FUNCTION expenses_voucher_is_kept();

CREATE FUNCTION expenses_request_paid_by_voucher() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'paid' AND OLD.status <> 'paid' AND NOT EXISTS (
        SELECT 1 FROM expenses_expensevoucher WHERE request_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'expense request % is paid only by its voucher', OLD.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_paid
    BEFORE UPDATE ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_paid_by_voucher();
"""

REVERSE = """
DROP TRIGGER expenses_request_paid ON expenses_expenserequest;
DROP FUNCTION expenses_request_paid_by_voucher();
DROP TRIGGER expenses_voucher_kept ON expenses_expensevoucher;
DROP FUNCTION expenses_voucher_is_kept();
DROP TRIGGER expenses_voucher_approved_request ON expenses_expensevoucher;
DROP FUNCTION expenses_voucher_pays_approved();
"""


class Migration(migrations.Migration):
    # 0004 already waits for the treasury tables these functions read.
    dependencies = [("expenses", "0004_expense_vouchers")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
