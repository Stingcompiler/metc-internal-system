"""The dean does not decide on a request they prepared: held by the database too (L1-009).

The command refuses it with DEAN_OWN_REQUEST; this puts the same rule in the trigger that
already checks a decision against the request it decides on, as the prior payment's
decider is checked in the database.
"""

from django.db import migrations

WITH_THE_RULE = """
CREATE OR REPLACE FUNCTION expenses_decision_on_awaiting() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'awaiting_approval' THEN
        RAISE EXCEPTION 'expense request % is %, and the dean decides only on one awaiting approval',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.decided_by_id = asked.created_by_id THEN
        RAISE EXCEPTION 'the dean does not decide on expense request %, which they prepared',
            asked.number USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.type_id, NEW.payee, NEW.purpose, NEW.expense_date,
        NEW.currency_id, NEW.amount, NEW.source)
       IS DISTINCT FROM
       (asked.version, asked.type_id, asked.payee, asked.purpose, asked.expense_date,
        asked.currency_id, asked.amount, asked.source)
    THEN
        RAISE EXCEPTION 'a decision keeps expense request % as it was shown', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

AS_BEFORE = """
CREATE OR REPLACE FUNCTION expenses_decision_on_awaiting() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'awaiting_approval' THEN
        RAISE EXCEPTION 'expense request % is %, and the dean decides only on one awaiting approval',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.type_id, NEW.payee, NEW.purpose, NEW.expense_date,
        NEW.currency_id, NEW.amount, NEW.source)
       IS DISTINCT FROM
       (asked.version, asked.type_id, asked.payee, asked.purpose, asked.expense_date,
        asked.currency_id, asked.amount, asked.source)
    THEN
        RAISE EXCEPTION 'a decision keeps expense request % as it was shown', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("expenses", "0011_dean_decisions_are_kept")]

    operations = [migrations.RunSQL(WITH_THE_RULE, AS_BEFORE)]
