from django.db import migrations

# A tuition correction is the record of how an enrollment's tuition changed for the
# terms not yet charged, so it is never changed or removed. Raised with an
# integrity-violation code, so the application sees an IntegrityError.
FORWARD = """
CREATE FUNCTION students_tuition_correction_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a tuition correction is never changed or removed'
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_tuition_correction_no_update_or_delete
    BEFORE UPDATE OR DELETE ON students_tuitioncorrection
    FOR EACH ROW EXECUTE FUNCTION students_tuition_correction_is_fixed();
"""

REVERSE = """
DROP TRIGGER students_tuition_correction_no_update_or_delete ON students_tuitioncorrection;
DROP FUNCTION students_tuition_correction_is_fixed();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0019_tuition_correction")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
