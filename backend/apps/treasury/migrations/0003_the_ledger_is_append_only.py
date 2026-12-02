from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A ledger row is never changed or removed, and neither is a count.
# 2. Cash enters or leaves only through an open session, on that session's day.
# 3. A session is never removed, its day and who opened it never change, and
#    once closed it is not touched again.
FORWARD = """
CREATE FUNCTION treasury_row_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are never changed or removed', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_movement_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_moneymovement
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE TRIGGER treasury_count_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_cashcount
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_cash_moves_in_an_open_session() RETURNS trigger AS $$
DECLARE
    held treasury_cashsession%ROWTYPE;
BEGIN
    IF NEW.session_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO held FROM treasury_cashsession WHERE id = NEW.session_id;
    IF held.status <> 'open' THEN
        RAISE EXCEPTION 'the cash session of % is closed', held.business_date
            USING ERRCODE = 'check_violation';
    END IF;
    IF held.business_date <> NEW.business_date THEN
        RAISE EXCEPTION 'a movement of % cannot be entered in the session of %',
            NEW.business_date, held.business_date USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_movement_in_an_open_session
    BEFORE INSERT ON treasury_moneymovement
    FOR EACH ROW EXECUTE FUNCTION treasury_cash_moves_in_an_open_session();

CREATE FUNCTION treasury_session_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a cash session is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'open' THEN
        RAISE EXCEPTION 'the cash session of % is closed and is not changed again',
            OLD.business_date USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.business_date, NEW.opened_by_id, NEW.opened_at)
       IS DISTINCT FROM (OLD.business_date, OLD.opened_by_id, OLD.opened_at) THEN
        RAISE EXCEPTION 'the day and the opening of a cash session never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_session_no_rewrite_or_delete
    BEFORE UPDATE OR DELETE ON treasury_cashsession
    FOR EACH ROW EXECUTE FUNCTION treasury_session_is_fixed();
"""

REVERSE = """
DROP TRIGGER treasury_session_no_rewrite_or_delete ON treasury_cashsession;
DROP FUNCTION treasury_session_is_fixed();
DROP TRIGGER treasury_movement_in_an_open_session ON treasury_moneymovement;
DROP FUNCTION treasury_cash_moves_in_an_open_session();
DROP TRIGGER treasury_count_no_update_or_delete ON treasury_cashcount;
DROP TRIGGER treasury_movement_no_update_or_delete ON treasury_moneymovement;
DROP FUNCTION treasury_row_is_fixed();
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0002_cash_session_and_ledger")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
