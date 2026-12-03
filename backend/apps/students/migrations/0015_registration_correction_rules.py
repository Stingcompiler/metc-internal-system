from django.db import migrations

# A registration correction is the record of how a registration changed, so it
# is never changed or removed. Raised with an integrity-violation code, so the
# application sees an IntegrityError.
FORWARD = """
CREATE FUNCTION students_correction_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a registration correction is never changed or removed'
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER students_correction_no_update_or_delete
    BEFORE UPDATE OR DELETE ON students_registrationcorrection
    FOR EACH ROW EXECUTE FUNCTION students_correction_is_fixed();
"""

REVERSE = """
DROP TRIGGER students_correction_no_update_or_delete ON students_registrationcorrection;
DROP FUNCTION students_correction_is_fixed();
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0014_registration_correction")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
