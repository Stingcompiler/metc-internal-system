from django.db import migrations

# A request's fee charge is set once, with its first fee permit, and never changed
# or taken off after: the charge is what the student was asked to pay for it.
FORWARD = """
CREATE FUNCTION certificates_request_fee_is_kept() RETURNS trigger AS $$
BEGIN
    IF OLD.fee_charge_id IS NOT NULL AND NEW.fee_charge_id IS DISTINCT FROM OLD.fee_charge_id THEN
        RAISE EXCEPTION 'a certificate request keeps its fee charge'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_request_fee_kept
    BEFORE UPDATE OF fee_charge_id ON certificates_certificaterequest
    FOR EACH ROW EXECUTE FUNCTION certificates_request_fee_is_kept();
"""

REVERSE = """
DROP TRIGGER certificates_request_fee_kept ON certificates_certificaterequest;
DROP FUNCTION certificates_request_fee_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("certificates", "0005_request_fee")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
