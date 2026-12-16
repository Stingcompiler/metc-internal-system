"""A posted list, and the outcome of each of its lines, are kept as they were (L1-010).

No command changes a posted list or a line whose outcome is written, and none deletes
either; a direct query is refused too, with an integrity-violation code, as a closed
year is (college 0004). A list not yet posted, and a line not yet reached, change as
posting goes.
"""

from django.db import migrations

FORWARD = """
CREATE FUNCTION rosters_posted_list_is_kept() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'posted' THEN
        RAISE EXCEPTION 'list % was posted and is not changed or removed', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER rosters_posted_list_is_kept
    BEFORE UPDATE OR DELETE ON rosters_roster
    FOR EACH ROW EXECUTE FUNCTION rosters_posted_list_is_kept();

CREATE FUNCTION rosters_line_outcome_is_kept() RETURNS trigger AS $$
BEGIN
    IF OLD.outcome <> '' THEN
        RAISE EXCEPTION 'line % of list % has its outcome and is not changed or removed',
            OLD.row_no, OLD.roster_id USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER rosters_line_outcome_is_kept
    BEFORE UPDATE OR DELETE ON rosters_rosterrow
    FOR EACH ROW EXECUTE FUNCTION rosters_line_outcome_is_kept();
"""

REVERSE = """
DROP TRIGGER rosters_line_outcome_is_kept ON rosters_rosterrow;
DROP FUNCTION rosters_line_outcome_is_kept();
DROP TRIGGER rosters_posted_list_is_kept ON rosters_roster;
DROP FUNCTION rosters_posted_list_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("rosters", "0003_a_line_may_say_its_semester")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
