from django.db import migrations

# A permit reads "collected" only with the receipt that collected it. The other way is
# already kept: a receipt on a permit that is not collected is refused by
# payments_receipt_adds_up. The check waits for the end of the transaction, since the
# collection command writes the permit and its receipt one after the other.
#
# The trigger is on the permits table and belongs to this module, as the receipt does:
# permits knows nothing of receipts.
FORWARD = """
CREATE FUNCTION payments_collected_permit_has_its_receipt() RETURNS trigger AS $$
BEGIN
    IF (SELECT status FROM permits_permit WHERE id = NEW.id) = 'collected'
       AND NOT EXISTS (SELECT 1 FROM payments_receipt WHERE permit_id = NEW.id) THEN
        RAISE EXCEPTION 'permit % is collected and no receipt names it', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_collected_permit_has_its_receipt
    AFTER INSERT OR UPDATE OF status ON permits_permit
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.status = 'collected')
    EXECUTE FUNCTION payments_collected_permit_has_its_receipt();
"""

REVERSE = """
DROP TRIGGER payments_collected_permit_has_its_receipt ON permits_permit;
DROP FUNCTION payments_collected_permit_has_its_receipt();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0011_emergency_receipts_hold"),
        ("permits", "0013_permit_status_known"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
