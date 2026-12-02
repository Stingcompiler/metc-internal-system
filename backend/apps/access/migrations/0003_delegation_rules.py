from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. Two delegations of one registrar never cover the same day while neither is
#    withdrawn: the ceiling in force on a day is never in doubt.
# 2. A delegation is never removed, and its terms never change. It may be
#    withdrawn once, and nothing after that.
FORWARD = """
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE access_discountdelegation
    ADD CONSTRAINT access_delegation_days_do_not_overlap
    EXCLUDE USING gist (
        registrar_id WITH =,
        daterange(valid_from, valid_to, '[]') WITH &&
    ) WHERE (revoked_at IS NULL);

CREATE FUNCTION access_delegation_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a discount delegation is never removed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'discount delegation % was withdrawn and is not changed again', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.registrar_id, NEW.max_percent, NEW.valid_from, NEW.valid_to, NEW.reference,
        NEW.granted_by_id, NEW.granted_at)
       IS DISTINCT FROM
       (OLD.registrar_id, OLD.max_percent, OLD.valid_from, OLD.valid_to, OLD.reference,
        OLD.granted_by_id, OLD.granted_at) THEN
        RAISE EXCEPTION 'the terms of discount delegation % are never changed', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER access_delegation_no_rewrite_or_delete
    BEFORE UPDATE OR DELETE ON access_discountdelegation
    FOR EACH ROW EXECUTE FUNCTION access_delegation_is_fixed();
"""

REVERSE = """
DROP TRIGGER access_delegation_no_rewrite_or_delete ON access_discountdelegation;
DROP FUNCTION access_delegation_is_fixed();
ALTER TABLE access_discountdelegation DROP CONSTRAINT access_delegation_days_do_not_overlap;
"""


class Migration(migrations.Migration):
    dependencies = [("access", "0002_discount_delegation")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
