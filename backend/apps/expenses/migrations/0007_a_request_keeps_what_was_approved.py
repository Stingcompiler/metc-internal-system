from django.db import migrations

# An approval names the version it was given to, so the database holds a version to
# one thing said, and an approval to the version it was recorded for.
#
# 1. What a request asks for (its kind, payee, purpose, day, currency, amount and
#    source) changes only in a new version.
# 2. A new version waits for its approval: it is not written approved or paid in the
#    same breath, under an approval of what it used to say.
# 3. An approved request keeps its approval as it was recorded, until it is paid or
#    cancelled with it, or voided by a new version and by nothing else.
#
# Before this, an approved request took ten times its amount by a direct write and
# stayed approved, and the voucher's own guard then paid it "as it was approved".
FORWARD = """
CREATE FUNCTION expenses_request_keeps_what_was_approved() RETURNS trigger AS $$
BEGIN
    IF NEW.version = OLD.version
       AND (NEW.type_id, NEW.payee, NEW.purpose, NEW.expense_date,
            NEW.currency_id, NEW.amount, NEW.source)
           IS DISTINCT FROM
           (OLD.type_id, OLD.payee, OLD.purpose, OLD.expense_date,
            OLD.currency_id, OLD.amount, OLD.source)
    THEN
        RAISE EXCEPTION 'what expense request % asks for changes only in a new version',
            OLD.number USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.version > OLD.version AND NEW.status <> 'awaiting_approval' THEN
        RAISE EXCEPTION 'version % of expense request % waits for its approval',
            NEW.version, OLD.number USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status = 'approved' AND NEW.version = OLD.version THEN
        IF NEW.status = 'awaiting_approval' THEN
            RAISE EXCEPTION 'the approval of expense request % is voided only by a new version',
                OLD.number USING ERRCODE = 'check_violation';
        END IF;
        IF (NEW.approval_reference, NEW.approval_date,
            NEW.approval_recorded_by_id, NEW.approval_recorded_at)
           IS DISTINCT FROM
           (OLD.approval_reference, OLD.approval_date,
            OLD.approval_recorded_by_id, OLD.approval_recorded_at)
        THEN
            RAISE EXCEPTION 'the approval of expense request % is kept as it was recorded',
                OLD.number USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_what_was_approved
    BEFORE UPDATE ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_keeps_what_was_approved();
"""

REVERSE = """
DROP TRIGGER expenses_request_what_was_approved ON expenses_expenserequest;
DROP FUNCTION expenses_request_keeps_what_was_approved();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0006_voucher_cash_leaves_the_box_once")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
