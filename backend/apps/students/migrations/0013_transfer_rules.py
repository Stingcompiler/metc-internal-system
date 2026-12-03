from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. An enrollment transferred from another is the same student's, and the
#    one it came from is transferred by then.
# 2. Where an enrollment came from never changes.
FORWARD = """
CREATE FUNCTION students_transfer_rules() RETURNS trigger AS $$
DECLARE
    source students_enrollment%ROWTYPE;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.transferred_from_id IS DISTINCT FROM OLD.transferred_from_id THEN
        RAISE EXCEPTION 'where enrollment % came from never changes', NEW.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' AND NEW.transferred_from_id IS NOT NULL THEN
        SELECT * INTO source FROM students_enrollment WHERE id = NEW.transferred_from_id;
        IF source.student_id IS DISTINCT FROM NEW.student_id THEN
            RAISE EXCEPTION 'enrollment transferred from % of another student',
                NEW.transferred_from_id USING ERRCODE = 'check_violation';
        END IF;
        IF source.admin_status <> 'transferred' THEN
            RAISE EXCEPTION 'enrollment transferred from %, which is %',
                NEW.transferred_from_id, source.admin_status USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_transfer_rules
    BEFORE INSERT OR UPDATE ON students_enrollment
    FOR EACH ROW EXECUTE FUNCTION students_transfer_rules();
"""

REVERSE = """
DROP TRIGGER students_transfer_rules ON students_enrollment;
DROP FUNCTION students_transfer_rules();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0012_internal_transfer")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
