from django.db import migrations

# Every stored rate is read against the base currency, and every amount names its
# currency by code. So:
#
# 1. A currency is never removed: it is put out of use, and what was written in it
#    keeps its name.
# 2. Its code never changes, nor the number of its row.
# 3. Which currency is the base never changes. The index allows one base at most and
#    asks for none; with the mark lifted nothing was the base, and set on another
#    currency every stored rate read upside down.
#
# Its name and whether it is in use stay the college's to change.
FORWARD = """
CREATE FUNCTION treasury_currency_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'currency % is never removed: it is put out of use', OLD.code
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.id, NEW.code) IS DISTINCT FROM (OLD.id, OLD.code) THEN
        RAISE EXCEPTION 'currency % keeps its code', OLD.code
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.is_base IS DISTINCT FROM OLD.is_base THEN
        RAISE EXCEPTION 'which currency is the base never changes, and % is asked to', OLD.code
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_currency_kept
    BEFORE UPDATE OR DELETE ON treasury_currency
    FOR EACH ROW EXECUTE FUNCTION treasury_currency_is_kept();
"""

REVERSE = """
DROP TRIGGER treasury_currency_kept ON treasury_currency;
DROP FUNCTION treasury_currency_is_kept();
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0018_the_box_pays_no_more_than_it_holds")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
