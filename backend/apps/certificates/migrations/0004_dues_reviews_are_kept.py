from django.db import migrations

# What finance found is never rewritten: a review is added, never changed or removed.
# A new review after the student pays is a new row beside the old one.
FORWARD = """
CREATE FUNCTION certificates_dues_review_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a review of dues is never rewritten' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_dues_review_kept
    BEFORE UPDATE OR DELETE ON certificates_duesreview
    FOR EACH ROW EXECUTE FUNCTION certificates_dues_review_is_kept();
"""

REVERSE = """
DROP TRIGGER certificates_dues_review_kept ON certificates_duesreview;
DROP FUNCTION certificates_dues_review_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("certificates", "0003_dues_reviews")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
