from django.db import migrations

# What the columns cannot say on their own. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A credit row is in its enrollment's currency, and credit spent goes to a
#    charge of the same enrollment.
# 2. An enrollment's credit never falls below zero. Checked when the
#    transaction ends, so a command may write its rows in any order.
# 3. A credit row is never changed or removed.
FORWARD = """
CREATE FUNCTION fees_credit_rules() RETURNS trigger AS $$
DECLARE
    owner students_enrollment%ROWTYPE;
    spent fees_charge%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a credit row is never changed or removed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    SELECT * INTO owner FROM students_enrollment WHERE id = NEW.enrollment_id;
    IF NEW.currency_id IS DISTINCT FROM owner.currency_id THEN
        RAISE EXCEPTION 'credit of enrollment % in %, not in its currency %',
            NEW.enrollment_id, NEW.currency_id, owner.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.charge_id IS NOT NULL THEN
        SELECT * INTO spent FROM fees_charge WHERE id = NEW.charge_id;
        IF spent.enrollment_id IS DISTINCT FROM NEW.enrollment_id THEN
            RAISE EXCEPTION 'credit of enrollment % spent on charge % of another enrollment',
                NEW.enrollment_id, NEW.charge_id USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fees_credit_rules
    BEFORE INSERT OR UPDATE OR DELETE ON fees_creditentry
    FOR EACH ROW EXECUTE FUNCTION fees_credit_rules();

CREATE FUNCTION fees_credit_not_below_zero() RETURNS trigger AS $$
DECLARE
    balance numeric;
BEGIN
    SELECT COALESCE(SUM(amount), 0) INTO balance
        FROM fees_creditentry WHERE enrollment_id = NEW.enrollment_id;
    IF balance < 0 THEN
        RAISE EXCEPTION 'the credit of enrollment % would be %, below zero',
            NEW.enrollment_id, balance USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER fees_credit_not_below_zero
    AFTER INSERT ON fees_creditentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fees_credit_not_below_zero();
"""

REVERSE = """
DROP TRIGGER fees_credit_not_below_zero ON fees_creditentry;
DROP FUNCTION fees_credit_not_below_zero();
DROP TRIGGER fees_credit_rules ON fees_creditentry;
DROP FUNCTION fees_credit_rules();
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0007_student_credit")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
