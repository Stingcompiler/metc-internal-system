from django.db import migrations

# What the columns cannot say on their own, raised with an integrity-violation code
# so the application sees an IntegrityError.
#
# 1. A kind of expense is never removed: it is put out of use, and what was paid
#    under it keeps its name.
# 2. A request is never removed. Its number, who prepared it and when never change,
#    and its version never goes back. Once paid or cancelled it is not touched again.
FORWARD = """
CREATE FUNCTION expenses_type_is_kept() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'a kind of expense is never removed' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_type_no_delete
    BEFORE DELETE ON expenses_expensetype
    FOR EACH ROW EXECUTE FUNCTION expenses_type_is_kept();

CREATE FUNCTION expenses_request_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'expense request % is never removed', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status IN ('paid', 'cancelled') THEN
        RAISE EXCEPTION 'expense request % is %, and is not changed again', OLD.number, OLD.status
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.number, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM (OLD.number, OLD.created_by_id, OLD.created_at) THEN
        RAISE EXCEPTION 'the number and the preparing of expense request % never change',
            OLD.number USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.version < OLD.version THEN
        RAISE EXCEPTION 'the version of expense request % never goes back', OLD.number
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_request_kept
    BEFORE UPDATE OR DELETE ON expenses_expenserequest
    FOR EACH ROW EXECUTE FUNCTION expenses_request_is_kept();
"""

REVERSE = """
DROP TRIGGER expenses_request_kept ON expenses_expenserequest;
DROP FUNCTION expenses_request_is_kept();
DROP TRIGGER expenses_type_no_delete ON expenses_expensetype;
DROP FUNCTION expenses_type_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0002_expense_requests")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
