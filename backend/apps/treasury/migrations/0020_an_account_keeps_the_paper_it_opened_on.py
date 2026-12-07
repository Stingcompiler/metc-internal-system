from django.db import migrations

# The account's keeper held its bank, number, currency, opening day and who opened it.
# The reference of the paper its opening stands on, and when it was written, were left
# out and could be rewritten. They are part of the same opening.
KEPT = """
CREATE OR REPLACE FUNCTION treasury_bank_account_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a bank account is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ({columns})
        IS DISTINCT FROM
       ({old_columns}) THEN
        RAISE EXCEPTION 'the bank, number, currency and opening of a bank account never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

BEFORE = ("bank_name", "account_no", "currency_id", "opening_date", "opened_by_id")
NOW = (*BEFORE, "opening_reference", "opened_at")


def keeper(columns: tuple[str, ...]) -> str:
    return KEPT.format(
        columns=", ".join(f"NEW.{column}" for column in columns),
        old_columns=", ".join(f"OLD.{column}" for column in columns),
    )


class Migration(migrations.Migration):
    dependencies = [("treasury", "0019_a_currency_keeps_its_code_and_base")]

    operations = [migrations.RunSQL(keeper(NOW), keeper(BEFORE))]
