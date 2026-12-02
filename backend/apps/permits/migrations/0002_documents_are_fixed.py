from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A permit's lines add up to its total. Checked when the transaction ends,
#    since the permit is written before its lines.
# 2. A line is never changed or removed.
# 3. A permit is never removed, what it says is never changed, and it leaves
#    "issued" once: to collected or to cancelled, and no further.
FORWARD = """
CREATE FUNCTION permits_total_matches_lines() RETURNS trigger AS $$
DECLARE
    target bigint;
    stated numeric;
    summed numeric;
BEGIN
    IF TG_TABLE_NAME = 'permits_permit' THEN
        target := NEW.id;
    ELSE
        target := NEW.permit_id;
    END IF;
    SELECT total INTO stated FROM permits_permit WHERE id = target;
    SELECT COALESCE(SUM(amount), 0) INTO summed FROM permits_permitline WHERE permit_id = target;
    IF stated IS DISTINCT FROM summed THEN
        RAISE EXCEPTION 'the lines of permit % add up to %, not to its total %',
            target, summed, stated USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER permits_permit_total_matches_lines
    AFTER INSERT ON permits_permit
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION permits_total_matches_lines();

CREATE CONSTRAINT TRIGGER permits_line_total_matches_lines
    AFTER INSERT ON permits_permitline
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION permits_total_matches_lines();

CREATE FUNCTION permits_line_is_fixed() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'the lines of a permit are never changed' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER permits_line_no_update_or_delete
    BEFORE UPDATE OR DELETE ON permits_permitline
    FOR EACH ROW EXECUTE FUNCTION permits_line_is_fixed();

CREATE FUNCTION permits_permit_is_fixed() RETURNS trigger AS $$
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

CREATE TRIGGER permits_permit_no_rewrite_or_delete
    BEFORE UPDATE OR DELETE ON permits_permit
    FOR EACH ROW EXECUTE FUNCTION permits_permit_is_fixed();
"""

REVERSE = """
DROP TRIGGER permits_permit_no_rewrite_or_delete ON permits_permit;
DROP FUNCTION permits_permit_is_fixed();
DROP TRIGGER permits_line_no_update_or_delete ON permits_permitline;
DROP FUNCTION permits_line_is_fixed();
DROP TRIGGER permits_line_total_matches_lines ON permits_permitline;
DROP TRIGGER permits_permit_total_matches_lines ON permits_permit;
DROP FUNCTION permits_total_matches_lines();
"""


class Migration(migrations.Migration):
    dependencies = [("permits", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
