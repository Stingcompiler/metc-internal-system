from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. What a charge says it was reduced by is what its discount says: nothing
#    without a discount, the discount's amount with one. Checked when the
#    transaction ends, since the charge is reduced and the discount written in
#    either order.
# 2. A discount is never changed or removed.
FORWARD = """
CREATE FUNCTION fees_charge_discount_matches() RETURNS trigger AS $$
DECLARE
    target bigint;
    stated numeric;
    granted numeric;
BEGIN
    IF TG_TABLE_NAME = 'fees_charge' THEN
        target := NEW.id;
    ELSE
        target := NEW.charge_id;
    END IF;
    SELECT discount INTO stated FROM fees_charge WHERE id = target;
    IF NOT FOUND THEN
        -- The charge went in the same transaction: nothing is left to disagree.
        RETURN NULL;
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO granted FROM fees_discount WHERE charge_id = target;
    IF stated IS DISTINCT FROM granted THEN
        RAISE EXCEPTION 'charge % is reduced by %, but its discount grants %',
            target, stated, granted USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER fees_charge_discount_matches_record
    AFTER INSERT OR UPDATE OF discount ON fees_charge
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fees_charge_discount_matches();

CREATE CONSTRAINT TRIGGER fees_discount_matches_charge
    AFTER INSERT ON fees_discount
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fees_charge_discount_matches();

CREATE FUNCTION fees_discount_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a discount is never changed or removed' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fees_discount_no_update_or_delete
    BEFORE UPDATE OR DELETE ON fees_discount
    FOR EACH ROW EXECUTE FUNCTION fees_discount_is_fixed();
"""

REVERSE = """
DROP TRIGGER fees_discount_no_update_or_delete ON fees_discount;
DROP FUNCTION fees_discount_is_fixed();
DROP TRIGGER fees_discount_matches_charge ON fees_discount;
DROP TRIGGER fees_charge_discount_matches_record ON fees_charge;
DROP FUNCTION fees_charge_discount_matches();
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0002_discount")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
