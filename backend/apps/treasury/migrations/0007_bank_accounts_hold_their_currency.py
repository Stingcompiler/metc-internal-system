from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A bank movement is in the currency of its account.
# 2. A bank account is never removed, and what names it in the ledger (its bank,
#    number and currency) never changes: its rows read the same for ever. Its
#    name and whether it is still in use may change.
FORWARD = """
CREATE FUNCTION treasury_bank_movement_in_its_currency() RETURNS trigger AS $$
BEGIN
    IF NEW.bank_account_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM treasury_bankaccount
        WHERE id = NEW.bank_account_id AND currency_id = NEW.currency_id
    ) THEN
        RAISE EXCEPTION 'a movement in % is not entered in a bank account of another currency',
            NEW.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_bank_movement_in_its_currency
    BEFORE INSERT ON treasury_moneymovement
    FOR EACH ROW EXECUTE FUNCTION treasury_bank_movement_in_its_currency();

CREATE FUNCTION treasury_bank_account_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a bank account is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.bank_name, NEW.account_no, NEW.currency_id, NEW.opening_date, NEW.opened_by_id)
        IS DISTINCT FROM
       (OLD.bank_name, OLD.account_no, OLD.currency_id, OLD.opening_date, OLD.opened_by_id) THEN
        RAISE EXCEPTION 'the bank, number, currency and opening of a bank account never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_bank_account_no_rewrite_or_delete
    BEFORE UPDATE OR DELETE ON treasury_bankaccount
    FOR EACH ROW EXECUTE FUNCTION treasury_bank_account_is_kept();
"""

REVERSE = """
DROP TRIGGER treasury_bank_account_no_rewrite_or_delete ON treasury_bankaccount;
DROP FUNCTION treasury_bank_account_is_kept();
DROP TRIGGER treasury_bank_movement_in_its_currency ON treasury_moneymovement;
DROP FUNCTION treasury_bank_movement_in_its_currency();
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0006_bank_accounts")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
