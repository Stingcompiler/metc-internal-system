from django.db import migrations

# A kind of certificate is never removed: it is put out of use, and what was asked
# for under it keeps its name. Raised with an integrity-violation code so the
# application sees an IntegrityError.
FORWARD = """
CREATE FUNCTION college_certificate_kind_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a kind of certificate is never removed' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER college_certificate_kind_no_delete
    BEFORE DELETE ON college_certificatekind
    FOR EACH ROW EXECUTE FUNCTION college_certificate_kind_is_kept();
"""

REVERSE = """
DROP TRIGGER college_certificate_kind_no_delete ON college_certificatekind;
DROP FUNCTION college_certificate_kind_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("college", "0006_certificate_kinds")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
