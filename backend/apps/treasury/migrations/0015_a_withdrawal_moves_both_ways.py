from django.db import migrations

# What the withdrawal table cannot say with a column constraint. Each is raised
# with an integrity-violation code, so the application sees an IntegrityError.
#
# 1. A withdrawal is never changed or removed.
# 2. It has two rows in the ledger and no others: out of its account and into
#    its own session, both on its day, each in its currency and for its amount.
#    Checked when the transaction commits, from either table, so neither a
#    withdrawal without its rows nor a row added to one later gets through.
#    The ledger's own triggers already keep a bank row in its account's currency
#    and a cash row in an open session on that session's day.
FORWARD = """
CREATE TRIGGER treasury_bankwithdrawal_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_bankwithdrawal
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_withdrawal_moves_both_ways() RETURNS trigger AS $$
DECLARE
    target bigint;
    drawn treasury_bankwithdrawal%ROWTYPE;
    rows integer;
    bank_out integer;
    cash_in integer;
BEGIN
    IF TG_TABLE_NAME = 'treasury_bankwithdrawal' THEN
        target := NEW.id;
    ELSIF NEW.document_type = 'treasury.bankwithdrawal' THEN
        target := NEW.document_id;
    ELSE
        RETURN NULL;
    END IF;
    SELECT * INTO drawn FROM treasury_bankwithdrawal WHERE id = target;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'a ledger row names withdrawal %, which does not exist', target
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT count(*),
           count(*) FILTER (
               WHERE account_kind = 'bank' AND direction = 'out'
                 AND bank_account_id = drawn.from_account_id
                 AND business_date = drawn.business_date
                 AND currency_id = drawn.currency_id AND amount = drawn.amount
           ),
           count(*) FILTER (
               WHERE account_kind = 'cash' AND direction = 'in'
                 AND session_id = drawn.session_id
                 AND business_date = drawn.business_date
                 AND currency_id = drawn.currency_id AND amount = drawn.amount
           )
      INTO rows, bank_out, cash_in
      FROM treasury_moneymovement
     WHERE document_type = 'treasury.bankwithdrawal' AND document_id = drawn.id;
    IF (rows, bank_out, cash_in) IS DISTINCT FROM (2, 1, 1) THEN
        RAISE EXCEPTION 'withdrawal % must leave its account and enter the box once each, '
            'for % %', drawn.reference, drawn.amount, drawn.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER treasury_withdrawal_moves_both_ways
    AFTER INSERT ON treasury_bankwithdrawal
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_withdrawal_moves_both_ways();

CREATE CONSTRAINT TRIGGER treasury_withdrawal_rows_add_up
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_withdrawal_moves_both_ways();
"""

REVERSE = """
DROP TRIGGER treasury_withdrawal_rows_add_up ON treasury_moneymovement;
DROP TRIGGER treasury_withdrawal_moves_both_ways ON treasury_bankwithdrawal;
DROP FUNCTION treasury_withdrawal_moves_both_ways();
DROP TRIGGER treasury_bankwithdrawal_no_update_or_delete ON treasury_bankwithdrawal;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0014_bank_withdrawals")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
