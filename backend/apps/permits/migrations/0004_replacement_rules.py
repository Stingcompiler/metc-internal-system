from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A replacement follows its original: the same enrollment, year and kind,
#    and the original is marked replaced.
# 2. A permit marked replaced has its replacement. Checked when the
#    transaction ends, since the original is marked before the replacement is
#    written.
# 3. Which permit a permit replaces joins what it says, which never changes.
FORWARD = """
CREATE FUNCTION permits_replacement_follows_original() RETURNS trigger AS $$
DECLARE
    original permits_permit%ROWTYPE;
BEGIN
    IF NEW.replaces_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO original FROM permits_permit WHERE id = NEW.replaces_id;
    IF (original.enrollment_id, original.year_id, original.kind)
       IS DISTINCT FROM (NEW.enrollment_id, NEW.year_id, NEW.kind) THEN
        RAISE EXCEPTION 'permit % replaces % of another enrollment, year or kind',
            NEW.number, original.number USING ERRCODE = 'check_violation';
    END IF;
    IF original.status <> 'replaced' THEN
        RAISE EXCEPTION 'permit % replaces % which is %, not replaced',
            NEW.number, original.number, original.status USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER permits_replacement_follows_original
    BEFORE INSERT ON permits_permit
    FOR EACH ROW EXECUTE FUNCTION permits_replacement_follows_original();

CREATE FUNCTION permits_replaced_has_replacement() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'replaced'
       AND NOT EXISTS (SELECT 1 FROM permits_permit WHERE replaces_id = NEW.id) THEN
        RAISE EXCEPTION 'permit % is marked replaced but nothing replaces it', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER permits_replaced_has_replacement
    AFTER INSERT OR UPDATE OF status ON permits_permit
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION permits_replaced_has_replacement();

CREATE OR REPLACE FUNCTION permits_permit_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a permit is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'issued' THEN
        RAISE EXCEPTION 'permit % is % and is not changed again', OLD.number, OLD.status
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.enrollment_id, NEW.year_id, NEW.currency_id, NEW.total, NEW.kind,
        NEW.expires_on, NEW.created_by_id, NEW.created_at, NEW.replaces_id)
       IS DISTINCT FROM
       (OLD.number, OLD.enrollment_id, OLD.year_id, OLD.currency_id, OLD.total, OLD.kind,
        OLD.expires_on, OLD.created_by_id, OLD.created_at, OLD.replaces_id) THEN
        RAISE EXCEPTION 'what permit % says is never changed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

# Back to the function as permits 0002 wrote it.
REVERSE = """
CREATE OR REPLACE FUNCTION permits_permit_is_fixed() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a permit is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'issued' THEN
        RAISE EXCEPTION 'permit % is % and is not changed again', OLD.number, OLD.status
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.enrollment_id, NEW.year_id, NEW.currency_id, NEW.total, NEW.kind,
        NEW.expires_on, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.number, OLD.enrollment_id, OLD.year_id, OLD.currency_id, OLD.total, OLD.kind,
        OLD.expires_on, OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION 'what permit % says is never changed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER permits_replaced_has_replacement ON permits_permit;
DROP FUNCTION permits_replaced_has_replacement();
DROP TRIGGER permits_replacement_follows_original ON permits_permit;
DROP FUNCTION permits_replacement_follows_original();
"""


class Migration(migrations.Migration):
    dependencies = [("permits", "0003_permit_replacement")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
