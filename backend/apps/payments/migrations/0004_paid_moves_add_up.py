from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A paid move says what its lines say: they add up to its amount, each takes
#    off an allocation or a credit spent on the move's own charge, and no
#    allocation or credit spent is taken off for more than it was. The credit
#    it brings is that amount, in the charge's currency, for the same student,
#    and its decision is on the charge's enrollment. Checked when the
#    transaction ends, since the move is written before its lines.
# 2. Credit that came in from a paid move is named by one.
# 3. A move and its lines are never changed or removed.
FORWARD = """
CREATE FUNCTION payments_move_adds_up() RETURNS trigger AS $$
DECLARE
    target bigint;
    moved payments_paidmove%ROWTYPE;
    owed fees_charge%ROWTYPE;
    brought fees_creditentry%ROWTYPE;
    lined numeric;
BEGIN
    IF TG_TABLE_NAME = 'payments_paidmove' THEN
        target := NEW.id;
    ELSE
        target := NEW.move_id;
    END IF;
    SELECT * INTO moved FROM payments_paidmove WHERE id = target;
    SELECT * INTO owed FROM fees_charge WHERE id = moved.charge_id;
    SELECT * INTO brought FROM fees_creditentry WHERE id = moved.credit_id;
    SELECT COALESCE(SUM(amount), 0) INTO lined FROM payments_paidmoveline WHERE move_id = target;
    IF lined <> moved.amount THEN
        RAISE EXCEPTION 'the lines of paid move % add up to %, not to its amount %',
            target, lined, moved.amount USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_paidmoveline AS line
        LEFT JOIN payments_allocation AS allocation ON allocation.id = line.allocation_id
        LEFT JOIN fees_creditentry AS spent ON spent.id = line.applied_id
        WHERE line.move_id = target
          AND COALESCE(allocation.charge_id, spent.charge_id) IS DISTINCT FROM moved.charge_id
    ) THEN
        RAISE EXCEPTION 'paid move % takes off what paid another charge', target
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM payments_allocation AS allocation
        WHERE allocation.id IN (
            SELECT allocation_id FROM payments_paidmoveline WHERE move_id = target
        )
        AND allocation.amount < (
            SELECT SUM(amount) FROM payments_paidmoveline WHERE allocation_id = allocation.id
        )
    ) THEN
        RAISE EXCEPTION 'paid move % takes off an allocation for more than it settled', target
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (
        SELECT 1 FROM fees_creditentry AS spent
        WHERE spent.id IN (SELECT applied_id FROM payments_paidmoveline WHERE move_id = target)
        AND (spent.source <> 'applied' OR -spent.amount < (
            SELECT SUM(amount) FROM payments_paidmoveline WHERE applied_id = spent.id
        ))
    ) THEN
        RAISE EXCEPTION 'paid move % takes off credit spent for more than was spent', target
            USING ERRCODE = 'check_violation';
    END IF;
    IF brought.source <> 'paid_move'
       OR (brought.amount, brought.currency_id) IS DISTINCT FROM (moved.amount, owed.currency_id)
       OR (SELECT student_id FROM students_enrollment WHERE id = brought.enrollment_id)
          IS DISTINCT FROM
          (SELECT student_id FROM students_enrollment WHERE id = owed.enrollment_id) THEN
        RAISE EXCEPTION 'paid move % brings credit other than what it moved, or to another student',
            target USING ERRCODE = 'check_violation';
    END IF;
    IF (SELECT enrollment_id FROM students_statusdecision WHERE id = moved.decision_id)
       IS DISTINCT FROM owed.enrollment_id THEN
        RAISE EXCEPTION 'paid move % by a decision on another enrollment', target
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_move_adds_up
    AFTER INSERT ON payments_paidmove
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_move_adds_up();

CREATE CONSTRAINT TRIGGER payments_move_line_adds_up
    AFTER INSERT ON payments_paidmoveline
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_move_adds_up();

CREATE FUNCTION payments_credit_has_its_move() RETURNS trigger AS $$
BEGIN
    IF NEW.source = 'paid_move'
       AND NOT EXISTS (SELECT 1 FROM payments_paidmove WHERE credit_id = NEW.id) THEN
        RAISE EXCEPTION 'credit % came in from a paid move that does not name it', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_credit_has_its_move
    AFTER INSERT ON fees_creditentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_credit_has_its_move();

CREATE TRIGGER payments_move_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_paidmove
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();

CREATE TRIGGER payments_move_line_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_paidmoveline
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();
"""

REVERSE = """
DROP TRIGGER payments_move_line_no_update_or_delete ON payments_paidmoveline;
DROP TRIGGER payments_move_no_update_or_delete ON payments_paidmove;
DROP TRIGGER payments_credit_has_its_move ON fees_creditentry;
DROP FUNCTION payments_credit_has_its_move();
DROP TRIGGER payments_move_line_adds_up ON payments_paidmoveline;
DROP TRIGGER payments_move_adds_up ON payments_paidmove;
DROP FUNCTION payments_move_adds_up();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0003_paid_move"),
        ("fees", "0008_credit_rules"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
