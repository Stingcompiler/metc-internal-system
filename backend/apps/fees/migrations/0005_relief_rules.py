from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. What a charge says was lifted off it is what its relief says: nothing
#    without a relief, the relief's amount with one. Checked when the
#    transaction ends, since the charge and the relief are written in either order.
# 2. A relief belongs to a decision on the charge's own enrollment.
# 3. A relief is never changed or removed.
FORWARD = """
CREATE FUNCTION fees_charge_relief_matches() RETURNS trigger AS $$
DECLARE
    target bigint;
    stated numeric;
    lifted numeric;
BEGIN
    IF TG_TABLE_NAME = 'fees_charge' THEN
        target := NEW.id;
    ELSE
        target := NEW.charge_id;
    END IF;
    SELECT relief INTO stated FROM fees_charge WHERE id = target;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO lifted FROM fees_chargerelief WHERE charge_id = target;
    IF stated IS DISTINCT FROM lifted THEN
        RAISE EXCEPTION 'charge % says % was lifted off it, but its relief lifts %',
            target, stated, lifted USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER fees_charge_relief_matches_record
    AFTER INSERT OR UPDATE OF relief ON fees_charge
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fees_charge_relief_matches();

CREATE CONSTRAINT TRIGGER fees_relief_matches_charge
    AFTER INSERT ON fees_chargerelief
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fees_charge_relief_matches();

CREATE FUNCTION fees_relief_rules() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a relief is never changed or removed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (SELECT enrollment_id FROM fees_charge WHERE id = NEW.charge_id)
       IS DISTINCT FROM
       (SELECT enrollment_id FROM students_statusdecision WHERE id = NEW.decision_id) THEN
        RAISE EXCEPTION 'relief of charge % by a decision on another enrollment', NEW.charge_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fees_relief_rules
    BEFORE INSERT OR UPDATE OR DELETE ON fees_chargerelief
    FOR EACH ROW EXECUTE FUNCTION fees_relief_rules();
"""

REVERSE = """
DROP TRIGGER fees_relief_rules ON fees_chargerelief;
DROP FUNCTION fees_relief_rules();
DROP TRIGGER fees_relief_matches_charge ON fees_chargerelief;
DROP TRIGGER fees_charge_relief_matches_record ON fees_charge;
DROP FUNCTION fees_charge_relief_matches();
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0004_charge_relief")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
