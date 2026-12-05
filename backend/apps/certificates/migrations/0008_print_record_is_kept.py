from django.db import migrations

# What the registrar recorded of the printing is kept: once written, its day and
# note never change. Delivery is written as the request is delivered, and a
# delivered request is not touched again (migration 0002).
FORWARD = """
CREATE FUNCTION certificates_print_record_is_kept() RETURNS trigger AS $$
BEGIN
    IF OLD.printed_on IS NOT NULL
       AND (NEW.printed_on, NEW.print_note) IS DISTINCT FROM (OLD.printed_on, OLD.print_note) THEN
        RAISE EXCEPTION 'the printing of certificate request % is kept as recorded', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_print_record_kept
    BEFORE UPDATE OF printed_on, print_note ON certificates_certificaterequest
    FOR EACH ROW EXECUTE FUNCTION certificates_print_record_is_kept();
"""

REVERSE = """
DROP TRIGGER certificates_print_record_kept ON certificates_certificaterequest;
DROP FUNCTION certificates_print_record_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("certificates", "0007_print_and_delivery")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
