from django.db import migrations

# A kind of expense is renamed and put out of use by its command. Who added it and when
# are not the command's to change, and were open to a direct write.
FORWARD = """
CREATE FUNCTION expenses_type_keeps_who_added_it() RETURNS trigger AS $$
BEGIN
    IF (NEW.created_by_id, NEW.created_at) IS DISTINCT FROM (OLD.created_by_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'who added the kind of expense % and when never change', OLD.name
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER expenses_type_who_added_it
    BEFORE UPDATE ON expenses_expensetype
    FOR EACH ROW EXECUTE FUNCTION expenses_type_keeps_who_added_it();
"""

REVERSE = """
DROP TRIGGER expenses_type_who_added_it ON expenses_expensetype;
DROP FUNCTION expenses_type_keeps_who_added_it();
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0007_a_request_keeps_what_was_approved")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
