from django.db import migrations

# No command writes these columns after the row is made, and money hangs on them:
# the enrollment's currency and tuition price every charge, and a registration's
# enrollment and term say what its charges are for. So the tables keep them.
#
# 1. A student's file keeps its number in the system, the certificate it was opened
#    with, and who opened it and when. The name, the identity document and how to
#    reach the student stay the registry's to correct, each by its command.
# 2. An enrollment keeps its student, program, years, path, entry level and decision,
#    its currency and its tuition, what it was transferred from, and who admitted and
#    when. Its documents' status and its administrative status are written by commands.
# 3. A term registration keeps its enrollment and term, and who registered and when.
#    Its level, semester, kind and the two statuses are written by commands.
#
# A wrong admission is corrected by a decision that opens another enrollment (a
# transfer), never by rewriting this one.
FORWARD = """
CREATE FUNCTION students_student_is_kept() RETURNS trigger AS $$
BEGIN
    IF (NEW.id, NEW.system_no, NEW.prior_certificate_type_id, NEW.prior_certificate_date,
        NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.system_no, OLD.prior_certificate_type_id, OLD.prior_certificate_date,
        OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION
            'student % keeps its number, its prior certificate and who opened the file',
            OLD.system_no
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_student_kept
    BEFORE UPDATE ON students_student
    FOR EACH ROW EXECUTE FUNCTION students_student_is_kept();

CREATE FUNCTION students_enrollment_is_kept() RETURNS trigger AS $$
BEGIN
    IF (NEW.id, NEW.student_id, NEW.program_id, NEW.admission_year_id,
        NEW.study_start_year_id, NEW.admission_path, NEW.prior_qualification,
        NEW.entry_level_no, NEW.entry_decision_reference, NEW.currency_id,
        NEW.tuition_annual_base, NEW.entry_discount, NEW.tuition_annual_net,
        NEW.transferred_from_id, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.student_id, OLD.program_id, OLD.admission_year_id,
        OLD.study_start_year_id, OLD.admission_path, OLD.prior_qualification,
        OLD.entry_level_no, OLD.entry_decision_reference, OLD.currency_id,
        OLD.tuition_annual_base, OLD.entry_discount, OLD.tuition_annual_net,
        OLD.transferred_from_id, OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION 'enrollment % keeps what its admission fixed', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_enrollment_kept
    BEFORE UPDATE ON students_enrollment
    FOR EACH ROW EXECUTE FUNCTION students_enrollment_is_kept();

CREATE FUNCTION students_registration_is_kept() RETURNS trigger AS $$
BEGIN
    IF (NEW.id, NEW.enrollment_id, NEW.term_id, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.enrollment_id, OLD.term_id, OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION 'registration % keeps its enrollment and its term', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_registration_kept
    BEFORE UPDATE ON students_termregistration
    FOR EACH ROW EXECUTE FUNCTION students_registration_is_kept();
"""

REVERSE = """
DROP TRIGGER students_registration_kept ON students_termregistration;
DROP FUNCTION students_registration_is_kept();
DROP TRIGGER students_enrollment_kept ON students_enrollment;
DROP FUNCTION students_enrollment_is_kept();
DROP TRIGGER students_student_kept ON students_student;
DROP FUNCTION students_student_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0017_the_statuses_a_student_table_takes")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
