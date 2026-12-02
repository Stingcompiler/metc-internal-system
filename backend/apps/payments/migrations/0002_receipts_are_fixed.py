from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A receipt says what its permit says: the same student, currency and
#    total, and the permit is collected by the time the receipt is committed.
#    Its parts are in its currency, its parts and its allocations each add up
#    to its total, and it settles
#    only charges of its own student. Checked when the transaction ends,
#    since the receipt is written before its parts and allocations.
# 2. A receipt, a part and an allocation are never changed or removed.
FORWARD = """
CREATE FUNCTION payments_receipt_adds_up() RETURNS trigger AS $$
DECLARE
    target bigint;
    posted payments_receipt%ROWTYPE;
    held permits_permit%ROWTYPE;
    parts numeric;
    allocated numeric;
BEGIN
    IF TG_TABLE_NAME = 'payments_receipt' THEN
        target := NEW.id;
    ELSE
        target := NEW.receipt_id;
    END IF;
    SELECT * INTO posted FROM payments_receipt WHERE id = target;
    SELECT * INTO held FROM permits_permit WHERE id = posted.permit_id;
    IF (posted.enrollment_id, posted.currency_id, posted.total)
       IS DISTINCT FROM (held.enrollment_id, held.currency_id, held.total) THEN
        RAISE EXCEPTION 'receipt % does not say what permit % says', posted.number, held.number
            USING ERRCODE = 'check_violation';
    END IF;
    IF held.status <> 'collected' THEN
        RAISE EXCEPTION 'receipt % is posted against permit %, which is %',
            posted.number, held.number, held.status USING ERRCODE = 'check_violation';
    END IF;
    -- One currency to a receipt until a confirmed rate gives other currencies their worth.
    IF EXISTS (
        SELECT 1 FROM payments_receiptpart
        WHERE receipt_id = target AND currency_id <> posted.currency_id
    ) THEN
        RAISE EXCEPTION 'receipt % has a part in a currency other than its own', posted.number
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO parts FROM payments_receiptpart WHERE receipt_id = target;
    IF parts <> posted.total THEN
        RAISE EXCEPTION 'the parts of receipt % add up to %, not to its total %',
            posted.number, parts, posted.total USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO allocated
        FROM payments_allocation WHERE receipt_id = target;
    IF allocated <> posted.total THEN
        RAISE EXCEPTION 'the allocations of receipt % add up to %, not to its total %',
            posted.number, allocated, posted.total USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_allocation AS allocation
        JOIN fees_charge AS charge ON charge.id = allocation.charge_id
        WHERE allocation.receipt_id = target
          AND (charge.enrollment_id, charge.currency_id)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id)
    ) THEN
        RAISE EXCEPTION 'receipt % settles a charge of another student or currency',
            posted.number USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_receipt_adds_up
    AFTER INSERT ON payments_receipt
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_adds_up();

CREATE CONSTRAINT TRIGGER payments_part_adds_up
    AFTER INSERT ON payments_receiptpart
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_adds_up();

CREATE CONSTRAINT TRIGGER payments_allocation_adds_up
    AFTER INSERT ON payments_allocation
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_receipt_adds_up();

CREATE FUNCTION payments_row_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% rows are never changed or removed', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER payments_receipt_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_receipt
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();

CREATE TRIGGER payments_part_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_receiptpart
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();

CREATE TRIGGER payments_allocation_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_allocation
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();
"""

REVERSE = """
DROP TRIGGER payments_allocation_no_update_or_delete ON payments_allocation;
DROP TRIGGER payments_part_no_update_or_delete ON payments_receiptpart;
DROP TRIGGER payments_receipt_no_update_or_delete ON payments_receipt;
DROP FUNCTION payments_row_is_fixed();
DROP TRIGGER payments_allocation_adds_up ON payments_allocation;
DROP TRIGGER payments_part_adds_up ON payments_receiptpart;
DROP TRIGGER payments_receipt_adds_up ON payments_receipt;
DROP FUNCTION payments_receipt_adds_up();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0001_initial"),
        ("permits", "0002_documents_are_fixed"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
