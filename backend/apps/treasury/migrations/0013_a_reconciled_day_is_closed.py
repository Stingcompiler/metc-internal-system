from django.db import migrations

# What the reconciliation table cannot say with a column constraint. Each is
# raised with an integrity-violation code, so the application sees an
# IntegrityError.
#
# 1. A reconciliation is never changed or removed.
# 2. It is written after the account opened and not before the account's last
#    one (the same day is the unique constraint's), and its ledger balance is what the ledger holds for the account up to its day.
# 3. A day once reconciled is closed: no row of that account is written on or
#    before it, so what was matched stays matched.
FORWARD = """
CREATE TRIGGER treasury_bankreconciliation_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_bankreconciliation
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_reconciliation_follows_the_ledger() RETURNS trigger AS $$
DECLARE
    opened date;
    latest date;
    held numeric;
BEGIN
    SELECT opening_date INTO opened FROM treasury_bankaccount WHERE id = NEW.bank_account_id;
    IF NEW.statement_date < opened THEN
        RAISE EXCEPTION 'account % opened on %, after the statement of %',
            NEW.bank_account_id, opened, NEW.statement_date
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT max(statement_date) INTO latest
      FROM treasury_bankreconciliation WHERE bank_account_id = NEW.bank_account_id;
    -- The same day twice is the unique constraint's to refuse, even for two writers at once.
    IF latest IS NOT NULL AND NEW.statement_date < latest THEN
        RAISE EXCEPTION 'account % is reconciled through %, not before',
            NEW.bank_account_id, latest
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT coalesce(sum(CASE WHEN direction = 'in' THEN amount ELSE -amount END), 0)
      INTO held
      FROM treasury_moneymovement
     WHERE bank_account_id = NEW.bank_account_id AND business_date <= NEW.statement_date;
    IF held <> NEW.ledger_balance THEN
        RAISE EXCEPTION 'account % held % on %, not %',
            NEW.bank_account_id, held, NEW.statement_date, NEW.ledger_balance
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_reconciliation_follows_the_ledger
    BEFORE INSERT ON treasury_bankreconciliation
    FOR EACH ROW EXECUTE FUNCTION treasury_reconciliation_follows_the_ledger();

CREATE FUNCTION treasury_reconciled_day_is_closed() RETURNS trigger AS $$
BEGIN
    IF NEW.bank_account_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM treasury_bankreconciliation
         WHERE bank_account_id = NEW.bank_account_id
           AND statement_date >= NEW.business_date
    ) THEN
        RAISE EXCEPTION 'account % is reconciled on %: nothing is written on or before it',
            NEW.bank_account_id, NEW.business_date
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_reconciled_day_is_closed
    BEFORE INSERT ON treasury_moneymovement
    FOR EACH ROW EXECUTE FUNCTION treasury_reconciled_day_is_closed();
"""

REVERSE = """
DROP TRIGGER treasury_reconciled_day_is_closed ON treasury_moneymovement;
DROP FUNCTION treasury_reconciled_day_is_closed();
DROP TRIGGER treasury_reconciliation_follows_the_ledger ON treasury_bankreconciliation;
DROP FUNCTION treasury_reconciliation_follows_the_ledger();
DROP TRIGGER treasury_bankreconciliation_no_update_or_delete ON treasury_bankreconciliation;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0012_bank_reconciliations")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
