from django.db import migrations

# A closed year stays closed: no command reopens it, and its row does not change
# again, even by a direct query. Raised with an integrity-violation code, so
# the application sees an IntegrityError. Reopening waits for the college's
# decision (system design §15); when it comes, a new migration replaces this.
FORWARD = """
CREATE FUNCTION college_closed_year_is_fixed() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'closed' THEN
        RAISE EXCEPTION 'year % is closed and is not changed again', OLD.start_year
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER college_closed_year_is_fixed
    BEFORE UPDATE ON college_academicyear
    FOR EACH ROW EXECUTE FUNCTION college_closed_year_is_fixed();
"""

REVERSE = """
DROP TRIGGER college_closed_year_is_fixed ON college_academicyear;
DROP FUNCTION college_closed_year_is_fixed();
"""


class Migration(migrations.Migration):
    dependencies = [("college", "0003_year_close")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
