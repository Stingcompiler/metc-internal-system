from django.db import migrations

# The rules of a relief (migration 0005), with one more: the registration share
# is relieved on an internal transfer alone, where the new program owes it
# instead. Each is raised with an integrity-violation code.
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
    IF NEW.reason <> 'transfer'
       AND (SELECT fee_type FROM fees_charge WHERE id = NEW.charge_id) = 'registration' THEN
        RAISE EXCEPTION 'the registration share of charge % is relieved on a transfer alone',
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
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("fees", "0009_relief_on_transfer")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
