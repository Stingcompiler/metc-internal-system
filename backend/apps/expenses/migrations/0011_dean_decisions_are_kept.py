from django.db import migrations

# What the columns cannot say on their own, raised with an integrity-violation code
# so the application sees an IntegrityError.
#
# 1. The dean decides on a request waiting for approval, as it stands: the decision
#    keeps the request's version, kind, payee, purpose, day, currency, amount and source.
# 2. A decision is never edited or removed.
# 3. A request is returned or rejected only by the dean's decision on its version, and an
#    approval whose reference is a dean's decision (DA-00001) was given by that decision,
#    on that version. A paper reference is never written in that shape.
# 4. A rejected request is final: it is never changed again.
# 5. A decision is carried by its request by the end of its transaction: the version it
#    was given on is returned, rejected or approved under its number, or has moved on.
# 6. A returned request leaves that state only by a new version or by being cancelled.
# 7. A request is not written already returned, rejected, or approved under a DA- number.
FORWARD = """
CREATE FUNCTION expenses_decision_on_awaiting() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'awaiting_approval' THEN
        RAISE EXCEPTION 'expense request % is %, and the dean decides only on one awaiting approval',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.type_id, NEW.payee, NEW.purpose, NEW.expense_date,
        NEW.currency_id, NEW.amount, NEW.source)
       IS DISTINCT FROM
       (asked.version, asked.type_id, asked.payee, asked.purpose, asked.expense_date,
        asked.currency_id, asked.amount, asked.source)
    THEN
        RAISE EXCEPTION 'a decision keeps expense request % as it was shown', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_decision_awaiting_request
    BEFORE INSERT ON expenses_deandecision
    FOR EACH ROW EXECUTE FUNCTION expenses_decision_on_awaiting();

CREATE FUNCTION expenses_decision_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'dean decision % is never changed or removed', OLD.number
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_decision_kept
    BEFORE UPDATE OR DELETE ON expenses_deandecision
    FOR EACH ROW EXECUTE FUNCTION expenses_decision_is_kept();

CREATE FUNCTION expenses_request_decided_by_dean() RETURNS trigger AS $$
BEGIN
    IF NEW.status IN ('returned', 'rejected') AND OLD.status <> NEW.status AND NOT EXISTS (
        SELECT 1 FROM expenses_deandecision
        WHERE request_id = NEW.id AND version = NEW.version AND decision = NEW.status
    ) THEN
        RAISE EXCEPTION 'expense request % is % only by the dean''s decision on its version',
            OLD.number, NEW.status USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status = 'returned' AND NEW.status NOT IN ('returned', 'cancelled')
       AND NEW.version <= OLD.version THEN
        RAISE EXCEPTION 'expense request % was returned, and leaves that only by a new version',
            OLD.number USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'approved' AND OLD.status <> 'approved'
       AND upper(NEW.approval_reference) LIKE 'DA-%' AND NOT EXISTS (
        SELECT 1 FROM expenses_deandecision
        WHERE request_id = NEW.id AND version = NEW.version AND decision = 'approved'
          AND NEW.approval_reference
              = 'DA-' || lpad(number::text, greatest(5, length(number::text)), '0')
    ) THEN
        RAISE EXCEPTION 'expense request % names a dean''s decision it was not given',
            OLD.number USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_decided
    BEFORE UPDATE ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_decided_by_dean();

CREATE FUNCTION expenses_request_rejection_is_final() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'rejected' THEN
        RAISE EXCEPTION 'expense request % was rejected, and is not changed again', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_rejected_final
    BEFORE UPDATE ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_rejection_is_final();

CREATE FUNCTION expenses_decision_is_carried() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.version > NEW.version
       OR asked.version = NEW.version AND (
           NEW.decision = 'approved' AND asked.status IN ('approved', 'paid', 'cancelled')
               AND asked.approval_reference
                   = 'DA-' || lpad(NEW.number::text, greatest(5, length(NEW.number::text)), '0')
           OR NEW.decision = 'returned' AND asked.status IN ('returned', 'cancelled')
           OR NEW.decision = 'rejected' AND asked.status = 'rejected')
    THEN
        RETURN NULL;
    END IF;
    RAISE EXCEPTION 'dean decision % is not carried by expense request %', NEW.number, asked.number
        USING ERRCODE = 'check_violation';
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER expenses_decision_carried
    AFTER INSERT ON expenses_deandecision
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION expenses_decision_is_carried();

CREATE FUNCTION expenses_request_written_awaiting_the_dean() RETURNS trigger AS $$
BEGIN
    IF NEW.status IN ('returned', 'rejected') OR upper(NEW.approval_reference) LIKE 'DA-%' THEN
        RAISE EXCEPTION 'expense request % is not written as decided by the dean', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_written_undecided
    BEFORE INSERT ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_written_awaiting_the_dean();
"""

REVERSE = """
DROP TRIGGER expenses_request_written_undecided ON expenses_expenserequest;
DROP FUNCTION expenses_request_written_awaiting_the_dean();
DROP TRIGGER expenses_decision_carried ON expenses_deandecision;
DROP FUNCTION expenses_decision_is_carried();
DROP TRIGGER expenses_request_rejected_final ON expenses_expenserequest;
DROP FUNCTION expenses_request_rejection_is_final();
DROP TRIGGER expenses_request_decided ON expenses_expenserequest;
DROP FUNCTION expenses_request_decided_by_dean();
DROP TRIGGER expenses_decision_kept ON expenses_deandecision;
DROP FUNCTION expenses_decision_is_kept();
DROP TRIGGER expenses_decision_awaiting_request ON expenses_deandecision;
DROP FUNCTION expenses_decision_on_awaiting();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0010_dean_decisions")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
