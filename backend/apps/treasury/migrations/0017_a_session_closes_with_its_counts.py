from django.db import migrations

# What the box should hold in a currency is what it opened with and what the ledger moved
# since. A session is closed against that figure, counted:
#
# 1. A closing count expects what the ledger says when it is written, not a figure of the
#    clerk's or of anyone's.
# 2. A session is closed only when every currency it opened with or moved has its closing
#    count, and that count still expects what the ledger says: cash that moved after the
#    count leaves the session open until it is counted again. A session is not written
#    closed to begin with.
#
# Until now the application alone kept both: a direct update closed a day with no count,
# and a closing count could expect 1 where the ledger said 360,000,000.
FORWARD = """
CREATE FUNCTION treasury_cash_expected(box bigint, held varchar) RETURNS numeric AS $$
    SELECT COALESCE((
               SELECT counted FROM treasury_cashcount
                WHERE session_id = box AND currency_id = held AND kind = 'opening'
           ), 0)
         + COALESCE((
               SELECT SUM(CASE direction WHEN 'in' THEN amount ELSE -amount END)
                 FROM treasury_moneymovement
                WHERE session_id = box AND currency_id = held AND account_kind = 'cash'
           ), 0);
$$ LANGUAGE sql STABLE;

CREATE FUNCTION treasury_closing_count_expects_the_ledger() RETURNS trigger AS $$
DECLARE
    said numeric;
BEGIN
    said := treasury_cash_expected(NEW.session_id, NEW.currency_id);
    IF NEW.expected <> said THEN
        RAISE EXCEPTION 'a closing count in % expects %, and the ledger says %',
            NEW.currency_id, NEW.expected, said USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_closing_count_expects_the_ledger
    BEFORE INSERT ON treasury_cashcount
    FOR EACH ROW WHEN (NEW.kind = 'closing')
    EXECUTE FUNCTION treasury_closing_count_expects_the_ledger();

CREATE FUNCTION treasury_session_closes_counted() RETURNS trigger AS $$
DECLARE
    uncounted text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        RAISE EXCEPTION 'a session is opened, and closed only once it is counted'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT string_agg(held, ', ' ORDER BY held) INTO uncounted
      FROM (
          SELECT currency_id AS held FROM treasury_cashcount
           WHERE session_id = NEW.id AND kind = 'opening'
          UNION
          SELECT currency_id FROM treasury_moneymovement
           WHERE session_id = NEW.id AND account_kind = 'cash'
      ) AS due
     WHERE NOT EXISTS (
         SELECT 1 FROM treasury_cashcount AS closing
          WHERE closing.session_id = NEW.id AND closing.kind = 'closing'
            AND closing.currency_id = due.held
            AND closing.expected = treasury_cash_expected(NEW.id, due.held)
     );
    IF uncounted IS NOT NULL THEN
        RAISE EXCEPTION 'the session of % is not closed before its closing count of what '
            'the ledger says, in: %', NEW.business_date, uncounted
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_session_closes_counted
    BEFORE INSERT OR UPDATE OF status ON treasury_cashsession
    FOR EACH ROW WHEN (NEW.status = 'closed')
    EXECUTE FUNCTION treasury_session_closes_counted();
"""

REVERSE = """
DROP TRIGGER treasury_session_closes_counted ON treasury_cashsession;
DROP FUNCTION treasury_session_closes_counted();
DROP TRIGGER treasury_closing_count_expects_the_ledger ON treasury_cashcount;
DROP FUNCTION treasury_closing_count_expects_the_ledger();
DROP FUNCTION treasury_cash_expected(bigint, varchar);
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0016_an_opening_is_one_row_into_its_account")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
