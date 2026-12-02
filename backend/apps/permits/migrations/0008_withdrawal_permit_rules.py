from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A permit pays for a decision on its own enrollment, and a replacement pays
#    for the decision its original paid for.
# 2. The decision a permit pays for is part of what it says: never changed.
FORWARD = """
CREATE FUNCTION permits_permit_decision_rules() RETURNS trigger AS $$
BEGIN
    IF NEW.decision_id IS NOT NULL AND
       (SELECT enrollment_id FROM students_statusdecision WHERE id = NEW.decision_id)
       IS DISTINCT FROM NEW.enrollment_id THEN
        RAISE EXCEPTION 'permit % pays for a decision on another enrollment', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.replaces_id IS NOT NULL AND
       (SELECT decision_id FROM permits_permit WHERE id = NEW.replaces_id)
       IS DISTINCT FROM NEW.decision_id THEN
        RAISE EXCEPTION 'permit % replaces one that paid for another decision', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER permits_permit_decision_rules
    BEFORE INSERT ON permits_permit
    FOR EACH ROW EXECUTE FUNCTION permits_permit_decision_rules();

CREATE OR REPLACE FUNCTION permits_permit_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a permit is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'issued' THEN
        RAISE EXCEPTION 'permit % is % and is not changed again', OLD.number, OLD.status
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.enrollment_id, NEW.year_id, NEW.currency_id, NEW.total, NEW.kind,
        NEW.expires_on, NEW.created_by_id, NEW.created_at, NEW.replaces_id, NEW.decision_id)
       IS DISTINCT FROM
       (OLD.number, OLD.enrollment_id, OLD.year_id, OLD.currency_id, OLD.total, OLD.kind,
        OLD.expires_on, OLD.created_by_id, OLD.created_at, OLD.replaces_id, OLD.decision_id) THEN
        RAISE EXCEPTION 'what permit % says is never changed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

# Back to the function as permits 0004 wrote it.
REVERSE = """
CREATE OR REPLACE FUNCTION permits_permit_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a permit is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'issued' THEN
        RAISE EXCEPTION 'permit % is % and is not changed again', OLD.number, OLD.status
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.enrollment_id, NEW.year_id, NEW.currency_id, NEW.total, NEW.kind,
        NEW.expires_on, NEW.created_by_id, NEW.created_at, NEW.replaces_id)
       IS DISTINCT FROM
       (OLD.number, OLD.enrollment_id, OLD.year_id, OLD.currency_id, OLD.total, OLD.kind,
        OLD.expires_on, OLD.created_by_id, OLD.created_at, OLD.replaces_id) THEN
        RAISE EXCEPTION 'what permit % says is never changed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER permits_permit_decision_rules ON permits_permit;
DROP FUNCTION permits_permit_decision_rules();
"""


class Migration(migrations.Migration):
    dependencies = [("permits", "0007_withdrawal_permit")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
