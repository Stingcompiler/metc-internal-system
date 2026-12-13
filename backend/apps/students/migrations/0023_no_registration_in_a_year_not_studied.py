from django.db import migrations

# A year the college did not study in is recorded closed, and no student studied in it:
# no registration is written in either of its terms, as history or otherwise, and none
# is moved into one. The application refuses first with a clear message; this keeps it
# so for any query.
FORWARD = """
CREATE FUNCTION students_registration_in_a_studied_year() RETURNS trigger AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM college_term t JOIN college_academicyear y ON y.id = t.year_id
        WHERE t.id = NEW.term_id AND NOT y.studied
    ) THEN
        RAISE EXCEPTION 'term % is in a year without study and takes no registration',
            NEW.term_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_registration_in_a_studied_year
    BEFORE INSERT OR UPDATE OF term_id ON students_termregistration
    FOR EACH ROW EXECUTE FUNCTION students_registration_in_a_studied_year();
"""

REVERSE = """
DROP TRIGGER students_registration_in_a_studied_year ON students_termregistration;
DROP FUNCTION students_registration_in_a_studied_year();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("students", "0022_an_incomplete_file_is_completed_once"),
        ("college", "0010_year_not_studied"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
