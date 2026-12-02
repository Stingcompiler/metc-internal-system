from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A promotion moves an enrollment on within itself, to a later term.
# 2. A promotion decision is never changed or removed.
FORWARD = """
CREATE FUNCTION students_promotion_moves_forward() RETURNS trigger AS $$
DECLARE
    source_enrollment bigint;
    target_enrollment bigint;
    source_place integer;
    target_place integer;
BEGIN
    SELECT r.enrollment_id, y.start_year * 2 + t.half
      INTO source_enrollment, source_place
      FROM students_termregistration r
      JOIN college_term t ON t.id = r.term_id
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE r.id = NEW.source_id;
    SELECT r.enrollment_id, y.start_year * 2 + t.half
      INTO target_enrollment, target_place
      FROM students_termregistration r
      JOIN college_term t ON t.id = r.term_id
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE r.id = NEW.target_id;
    IF source_enrollment IS DISTINCT FROM target_enrollment THEN
        RAISE EXCEPTION 'a promotion stays within one enrollment' USING ERRCODE = 'check_violation';
    END IF;
    IF target_place <= source_place THEN
        RAISE EXCEPTION 'a promotion moves to a later term' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_promotion_forward
    BEFORE INSERT ON students_promotiondecision
    FOR EACH ROW EXECUTE FUNCTION students_promotion_moves_forward();

CREATE FUNCTION students_promotion_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a promotion decision is never changed or removed'
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_promotion_no_update_or_delete
    BEFORE UPDATE OR DELETE ON students_promotiondecision
    FOR EACH ROW EXECUTE FUNCTION students_promotion_is_fixed();
"""

REVERSE = """
DROP TRIGGER students_promotion_no_update_or_delete ON students_promotiondecision;
DROP FUNCTION students_promotion_is_fixed();
DROP TRIGGER students_promotion_forward ON students_promotiondecision;
DROP FUNCTION students_promotion_moves_forward();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0003_promotion_decision")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
