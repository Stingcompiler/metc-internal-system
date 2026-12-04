from django.db import migrations

# What the table cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A rate is never changed or removed: documents name the rate they used.
# 2. The base currency has no rate: it is what the others are worth in.
FORWARD = """
CREATE TRIGGER treasury_rate_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_exchangerate
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_rate_not_for_the_base() RETURNS trigger AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM treasury_currency WHERE code = NEW.currency_id AND is_base) THEN
        RAISE EXCEPTION 'the base currency % has no rate', NEW.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_rate_not_for_the_base
    BEFORE INSERT ON treasury_exchangerate
    FOR EACH ROW EXECUTE FUNCTION treasury_rate_not_for_the_base();
"""

REVERSE = """
DROP TRIGGER treasury_rate_not_for_the_base ON treasury_exchangerate;
DROP FUNCTION treasury_rate_not_for_the_base();
DROP TRIGGER treasury_rate_no_update_or_delete ON treasury_exchangerate;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0004_exchange_rate")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
