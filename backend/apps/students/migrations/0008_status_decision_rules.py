from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A decision is never removed.
# 2. What was requested is never changed: the enrollment, kind, cause, term,
#    timing, reason, reference, and who asked and when.
# 3. Only a request waiting for payment changes, and only once: to approved
#    or to cancelled. An approved or cancelled decision is fixed.
FORWARD = """
CREATE FUNCTION students_decision_rules() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a status decision is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.enrollment_id, NEW.kind, NEW.cause, NEW.term_id, NEW.timing, NEW.reason,
        NEW.reference, NEW.requested_by_id, NEW.requested_at)
       IS DISTINCT FROM
       (OLD.enrollment_id, OLD.kind, OLD.cause, OLD.term_id, OLD.timing, OLD.reason,
        OLD.reference, OLD.requested_by_id, OLD.requested_at) THEN
        RAISE EXCEPTION 'what decision % requested is never changed', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'awaiting_payment' THEN
        RAISE EXCEPTION 'decision % is % and does not change', OLD.id, OLD.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_decision_rules
    BEFORE UPDATE OR DELETE ON students_statusdecision
    FOR EACH ROW EXECUTE FUNCTION students_decision_rules();
"""

REVERSE = """
DROP TRIGGER students_decision_rules ON students_statusdecision;
DROP FUNCTION students_decision_rules();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0007_status_decision")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
