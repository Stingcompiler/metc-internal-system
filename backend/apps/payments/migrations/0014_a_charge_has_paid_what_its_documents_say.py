from django.db import migrations

# What a charge says it has paid is what its documents say:
#
#     paid = what receipts allocated to it
#          - what was moved off it to an enrollment's credit
#          + what credit was spent on it
#
# The commands kept the two equal and a test read every charge after every build, but
# nothing in the database held the column to its documents: `paid = net` by a direct
# write settled a debt with no receipt behind it (review finding F-004, part 2). The
# independent recompute of phase 2 found the rule to hold for every charge the commands
# wrote, so it is now a constraint.
#
# Checked at the end of the transaction, since a command writes the charge and its
# document one after the other, and from both sides: when the column is written, and
# when an allocation, a move or a credit row that names the charge is. The three
# document tables are append-only, so their inserts are the only writes there are.
#
# A charge written with nothing paid is not checked: nothing can name it before it
# exists. That keeps issuing the charges of a whole year at the cost it had.
FORWARD = """
CREATE FUNCTION payments_charge_paid_check(target bigint) RETURNS void AS $$
DECLARE
    said numeric;
    due numeric;
BEGIN
    SELECT paid INTO said FROM fees_charge WHERE id = target;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    due := COALESCE((SELECT SUM(amount) FROM payments_allocation WHERE charge_id = target), 0)
         - COALESCE((SELECT SUM(amount) FROM payments_paidmove WHERE charge_id = target), 0)
         - COALESCE((SELECT SUM(amount) FROM fees_creditentry WHERE charge_id = target), 0);
    IF said <> due THEN
        RAISE EXCEPTION 'charge % says it has paid %, and its documents say %', target, said, due
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION payments_charge_paid_is_documented() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'fees_charge' THEN
        PERFORM payments_charge_paid_check(NEW.id);
    ELSE
        PERFORM payments_charge_paid_check(NEW.charge_id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_charge_written_paid
    AFTER INSERT ON fees_charge
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.paid <> 0)
    EXECUTE FUNCTION payments_charge_paid_is_documented();

CREATE CONSTRAINT TRIGGER payments_charge_paid_changed
    AFTER UPDATE OF paid ON fees_charge
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.paid IS DISTINCT FROM OLD.paid)
    EXECUTE FUNCTION payments_charge_paid_is_documented();

CREATE CONSTRAINT TRIGGER payments_allocation_is_in_paid
    AFTER INSERT ON payments_allocation
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_charge_paid_is_documented();

CREATE CONSTRAINT TRIGGER payments_move_is_out_of_paid
    AFTER INSERT ON payments_paidmove
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_charge_paid_is_documented();

CREATE CONSTRAINT TRIGGER payments_credit_spent_is_in_paid
    AFTER INSERT ON fees_creditentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW WHEN (NEW.charge_id IS NOT NULL)
    EXECUTE FUNCTION payments_charge_paid_is_documented();
"""

REVERSE = """
DROP TRIGGER payments_credit_spent_is_in_paid ON fees_creditentry;
DROP TRIGGER payments_move_is_out_of_paid ON payments_paidmove;
DROP TRIGGER payments_allocation_is_in_paid ON payments_allocation;
DROP TRIGGER payments_charge_paid_changed ON fees_charge;
DROP TRIGGER payments_charge_written_paid ON fees_charge;
DROP FUNCTION payments_charge_paid_is_documented();
DROP FUNCTION payments_charge_paid_check(bigint);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0013_receipt_money_is_in_the_ledger_once"),
        ("fees", "0018_discount_within_its_delegation"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
