from django.db import migrations

# A file opened from a list has no certificate date yet: the list gave a name and a
# university number, and the registrar writes the rest when the student comes. So the
# table lets that one date be written once, on a file that has none, and keeps it after
# as it keeps every file's. And a file that was completed never goes back to incomplete.
#
# Everything else the table kept in 0018 it still keeps: the number in the system, the
# kind of certificate (it decides the currency), and who opened the file and when.
FORWARD = """
CREATE OR REPLACE FUNCTION students_student_is_kept() RETURNS trigger AS $$
BEGIN
    IF (NEW.id, NEW.system_no, NEW.prior_certificate_type_id, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.system_no, OLD.prior_certificate_type_id, OLD.created_by_id, OLD.created_at)
       OR (OLD.prior_certificate_date IS NOT NULL
           AND NEW.prior_certificate_date IS DISTINCT FROM OLD.prior_certificate_date) THEN
        RAISE EXCEPTION
            'student % keeps its number, its prior certificate and who opened the file',
            OLD.system_no
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.incomplete AND NOT OLD.incomplete THEN
        RAISE EXCEPTION 'student % has a complete file, and it stays complete', OLD.system_no
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION students_student_is_kept() RETURNS trigger AS $$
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
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0021_a_file_may_be_incomplete")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
