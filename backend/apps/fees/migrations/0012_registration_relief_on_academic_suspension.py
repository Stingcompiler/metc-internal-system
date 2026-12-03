from django.db import migrations

# The rules of a relief (migration 0010), with one more reason the registration
# share is relieved for: an academic suspension that takes back a move between
# years, where nothing of the year is owed (decision of 2026-12-04). Each is
# raised with an integrity-violation code.
FORWARD = """
CREATE OR REPLACE FUNCTION fees_relief_rules() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a relief is never changed or removed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (SELECT enrollment_id FROM fees_charge WHERE id = NEW.charge_id)
       IS DISTINCT FROM
       (SELECT enrollment_id FROM students_statusdecision WHERE id = NEW.decision_id) THEN
        RAISE EXCEPTION 'relief of charge % by a decision on another enrollment', NEW.charge_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.reason NOT IN ('transfer', 'academic_suspension')
       AND (SELECT fee_type FROM fees_charge WHERE id = NEW.charge_id) = 'registration' THEN
        RAISE EXCEPTION
            'the registration share of charge % is relieved on a transfer or a suspension alone',
            NEW.charge_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION fees_relief_rules() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a relief is never changed or removed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (SELECT enrollment_id FROM fees_charge WHERE id = NEW.charge_id)
       IS DISTINCT FROM
       (SELECT enrollment_id FROM students_statusdecision WHERE id = NEW.decision_id) THEN
        RAISE EXCEPTION 'relief of charge % by a decision on another enrollment', NEW.charge_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.reason <> 'transfer'
       AND (SELECT fee_type FROM fees_charge WHERE id = NEW.charge_id) = 'registration' THEN
        RAISE EXCEPTION 'the registration share of charge % is relieved on a transfer alone',
            NEW.charge_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0011_relief_on_academic_suspension")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
