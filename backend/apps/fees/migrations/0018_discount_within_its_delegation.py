from django.db import migrations

# The plan (section 10) refuses a discount beyond its delegation's ceiling or days, and on a
# term of a closed year. The command checks each; until now the database held only to the
# registration share never being reduced and to the charge saying what its discount grants.
#
# A discount, when it is written:
# 1. is decided by the registrar its delegation was given to;
# 2. is no more than the delegation's ceiling;
# 3. is decided on a day the delegation covers, the college's day, and before it was
#    withdrawn;
# 4. is on a term of an open year;
# 5. is its percent of the charge's original amount, to the cent half up.
#
# The college's day is the day in Africa/Khartoum, the TIME_ZONE of the settings: the
# delegation's days are dates there, and the session's own zone is UTC.
FORWARD = """
CREATE FUNCTION fees_discount_within_its_delegation() RETURNS trigger AS $$
DECLARE
    given access_discountdelegation%ROWTYPE;
    reduced fees_charge%ROWTYPE;
    year_status text;
    day date;
BEGIN
    SELECT * INTO given FROM access_discountdelegation WHERE id = NEW.delegation_id;
    SELECT * INTO reduced FROM fees_charge WHERE id = NEW.charge_id;
    IF NEW.decided_by_id <> given.registrar_id THEN
        RAISE EXCEPTION 'a discount is decided by the registrar the delegation was given to'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.percent > given.max_percent THEN
        RAISE EXCEPTION 'a discount of % percent is above the % percent of its delegation',
            NEW.percent, given.max_percent USING ERRCODE = 'check_violation';
    END IF;
    day := (NEW.decided_at AT TIME ZONE 'Africa/Khartoum')::date;
    IF day < given.valid_from OR day > given.valid_to THEN
        RAISE EXCEPTION 'a discount decided on % is outside the days of its delegation, % to %',
            day, given.valid_from, given.valid_to USING ERRCODE = 'check_violation';
    END IF;
    IF given.revoked_at IS NOT NULL AND NEW.decided_at >= given.revoked_at THEN
        RAISE EXCEPTION 'the delegation of this discount was withdrawn before it was decided'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT year.status INTO year_status
      FROM college_term AS term JOIN college_academicyear AS year ON year.id = term.year_id
     WHERE term.id = reduced.term_id;
    IF year_status IS DISTINCT FROM 'open' THEN
        RAISE EXCEPTION 'a discount is not granted on a term of a closed year'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount <> ROUND(reduced.original * NEW.percent / 100, 2) THEN
        RAISE EXCEPTION '% percent of % is %, not %', NEW.percent, reduced.original,
            ROUND(reduced.original * NEW.percent / 100, 2), NEW.amount
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fees_discount_within_its_delegation
    BEFORE INSERT ON fees_discount
    FOR EACH ROW EXECUTE FUNCTION fees_discount_within_its_delegation();
"""

REVERSE = """
DROP TRIGGER fees_discount_within_its_delegation ON fees_discount;
DROP FUNCTION fees_discount_within_its_delegation();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("fees", "0017_credit_once_per_opening_balance"),
        ("access", "0003_delegation_rules"),
        ("college", "0007_certificate_kinds_are_kept"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
