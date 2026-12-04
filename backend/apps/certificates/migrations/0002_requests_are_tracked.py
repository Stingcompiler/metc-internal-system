from django.db import migrations

# What the columns cannot say on their own, raised with an integrity-violation code
# so the application sees an IntegrityError.
#
# 1. A request is never removed. Its number, student, kind, who wrote it and when
#    never change, and its version never goes back. Once delivered, closed or
#    cancelled it is not touched again.
# 2. The tracking is never rewritten: a step is added, never changed or removed.
#    Each step starts where the one before it ended, the first from nothing.
# 3. At commit, a request's status is where its tracking ends, so no status
#    changes without the step that explains it.
FORWARD = """
CREATE FUNCTION certificates_request_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'certificate request % is never removed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status IN ('delivered', 'closed_ineligible', 'cancelled') THEN
        RAISE EXCEPTION 'certificate request % is %, and is not changed again',
            OLD.number, OLD.status USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.enrollment_id, NEW.kind_id, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM
       (OLD.number, OLD.enrollment_id, OLD.kind_id, OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION 'the number, student, kind and writing of certificate request % never change',
            OLD.number USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.version < OLD.version THEN
        RAISE EXCEPTION 'the version of certificate request % never goes back', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_request_kept
    BEFORE UPDATE OR DELETE ON certificates_certificaterequest
    FOR EACH ROW EXECUTE FUNCTION certificates_request_is_kept();

CREATE FUNCTION certificates_transition_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a step in the tracking of a certificate request is never rewritten'
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_transition_kept
    BEFORE UPDATE OR DELETE ON certificates_certificatetransition
    FOR EACH ROW EXECUTE FUNCTION certificates_transition_is_kept();

CREATE FUNCTION certificates_transition_follows() RETURNS trigger AS $$
DECLARE
    previous varchar;
BEGIN
    SELECT to_status INTO previous FROM certificates_certificatetransition
        WHERE request_id = NEW.request_id ORDER BY id DESC LIMIT 1;
    IF NEW.from_status IS DISTINCT FROM COALESCE(previous, '') THEN
        RAISE EXCEPTION 'a step of certificate request % starts from %, not where the last ended (%)',
            NEW.request_id, NEW.from_status, COALESCE(previous, 'nothing')
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER certificates_transition_follows
    BEFORE INSERT ON certificates_certificatetransition
    FOR EACH ROW EXECUTE FUNCTION certificates_transition_follows();

CREATE FUNCTION certificates_status_is_tracked() RETURNS trigger AS $$
DECLARE
    target bigint;
    current varchar;
    tracked varchar;
BEGIN
    IF TG_TABLE_NAME = 'certificates_certificaterequest' THEN
        target := NEW.id;
    ELSE
        target := NEW.request_id;
    END IF;
    SELECT status INTO current FROM certificates_certificaterequest WHERE id = target;
    SELECT to_status INTO tracked FROM certificates_certificatetransition
        WHERE request_id = target ORDER BY id DESC LIMIT 1;
    IF tracked IS DISTINCT FROM current THEN
        RAISE EXCEPTION 'certificate request % is %, but its tracking ends at %',
            target, current, COALESCE(tracked, 'nothing')
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER certificates_request_status_tracked
    AFTER INSERT OR UPDATE ON certificates_certificaterequest
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION certificates_status_is_tracked();

CREATE CONSTRAINT TRIGGER certificates_transition_status_tracked
    AFTER INSERT ON certificates_certificatetransition
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION certificates_status_is_tracked();
"""

REVERSE = """
DROP TRIGGER certificates_transition_status_tracked ON certificates_certificatetransition;
DROP TRIGGER certificates_request_status_tracked ON certificates_certificaterequest;
DROP FUNCTION certificates_status_is_tracked();
DROP TRIGGER certificates_transition_follows ON certificates_certificatetransition;
DROP FUNCTION certificates_transition_follows();
DROP TRIGGER certificates_transition_kept ON certificates_certificatetransition;
DROP FUNCTION certificates_transition_is_kept();
DROP TRIGGER certificates_request_kept ON certificates_certificaterequest;
DROP FUNCTION certificates_request_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("certificates", "0001_certificate_requests")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
