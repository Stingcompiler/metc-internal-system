from django.db import migrations

# Cash leaves the box only if the box holds it: what the session opened with in that
# currency and what the ledger moved since. The plan has the server refuse more, and until
# now only the command did.
#
# The session is locked while the row is written, as every command that moves cash locks
# it first, so two rows out of one box are weighed one after the other.
FORWARD = """
CREATE FUNCTION treasury_box_holds_what_leaves() RETURNS trigger AS $$
DECLARE
    held numeric;
BEGIN
    PERFORM 1 FROM treasury_cashsession WHERE id = NEW.session_id FOR UPDATE;
    held := treasury_cash_expected(NEW.session_id, NEW.currency_id);
    IF NEW.amount > held THEN
        RAISE EXCEPTION 'the box holds % % and does not pay out %',
            held, NEW.currency_id, NEW.amount USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_box_holds_what_leaves
    BEFORE INSERT ON treasury_moneymovement
    FOR EACH ROW WHEN (NEW.account_kind = 'cash' AND NEW.direction = 'out')
    EXECUTE FUNCTION treasury_box_holds_what_leaves();
"""

REVERSE = """
DROP TRIGGER treasury_box_holds_what_leaves ON treasury_moneymovement;
DROP FUNCTION treasury_box_holds_what_leaves();
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0017_a_session_closes_with_its_counts")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
