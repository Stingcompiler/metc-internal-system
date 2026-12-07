from django.db import migrations, models

# What an account opened with is one row in the ledger: into that account, on the day its
# opening balance is dated. The row is the only record of the opening balance, so a second
# one would be a second balance with nothing behind it. The two constraints keep it once
# and into its own account; the trigger keeps it on the account's opening day.
FORWARD = """
CREATE FUNCTION treasury_opening_on_its_day() RETURNS trigger AS $$
DECLARE
    day date;
BEGIN
    SELECT opening_date INTO day FROM treasury_bankaccount WHERE id = NEW.document_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'a ledger row names bank account %, which does not exist',
            NEW.document_id USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NEW.business_date <> day THEN
        RAISE EXCEPTION 'what bank account % opened with is dated its opening day',
            NEW.document_id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_opening_on_its_day
    BEFORE INSERT ON treasury_moneymovement
    FOR EACH ROW WHEN (NEW.document_type = 'treasury.bankaccount')
    EXECUTE FUNCTION treasury_opening_on_its_day();
"""

REVERSE = """
DROP TRIGGER treasury_opening_on_its_day ON treasury_moneymovement;
DROP FUNCTION treasury_opening_on_its_day();
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0015_a_withdrawal_moves_both_ways")]

    operations = [
        migrations.AddConstraint(
            model_name="moneymovement",
            constraint=models.UniqueConstraint(
                condition=models.Q(("document_type", "treasury.bankaccount")),
                fields=("document_id",),
                name="treasury_movement_one_opening_per_account",
            ),
        ),
        migrations.AddConstraint(
            model_name="moneymovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("document_type", "treasury.bankaccount"), _negated=True),
                    models.Q(
                        ("account_kind", "bank"),
                        ("bank_account", models.F("document_id")),
                        ("direction", "in"),
                    ),
                    _connector="OR",
                ),
                name="treasury_movement_opening_into_its_account",
            ),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
