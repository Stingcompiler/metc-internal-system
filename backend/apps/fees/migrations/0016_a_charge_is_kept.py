from django.db import migrations

# A charge is a debt on the record. Until now only what referred to a charge kept it: one with
# no permit, allocation, discount or relief yet could be deleted, moved to another enrollment,
# or lowered with its net so that the check on the net still held (review finding F-004).
#
# 1. A charge is never removed.
# 2. Whose it is, what it is for, its original amount, and who raised it and when, are never
#    changed. What the commands write stays free: the discount, the relief and the net, each
#    already tied to its document by a trigger, and the paid amount.
#
# The paid amount is not tied to its allocations here. That waits for the review's independent
# recomputation to show that it matches them in every case.
FORWARD = """
CREATE FUNCTION fees_charge_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a charge is never removed: charge %', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.enrollment_id IS DISTINCT FROM OLD.enrollment_id
       OR NEW.term_id IS DISTINCT FROM OLD.term_id
       OR NEW.fee_type IS DISTINCT FROM OLD.fee_type
       OR NEW.currency_id IS DISTINCT FROM OLD.currency_id
       OR NEW.original IS DISTINCT FROM OLD.original
       OR NEW.origin IS DISTINCT FROM OLD.origin
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION
            'charge %: whose it is, what it is for and its original amount are never changed',
            OLD.id USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fees_charge_is_kept
    BEFORE UPDATE OR DELETE ON fees_charge
    FOR EACH ROW EXECUTE FUNCTION fees_charge_is_kept();
"""
REVERSE = """
DROP TRIGGER fees_charge_is_kept ON fees_charge;
DROP FUNCTION fees_charge_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0015_opening_balance")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
