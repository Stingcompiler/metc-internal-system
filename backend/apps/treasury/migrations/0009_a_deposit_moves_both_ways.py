from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A transfer is never changed or removed.
# 2. A deposit has two rows in the ledger and no others: cash out of its own
#    session on its day, and into its account on the bank's day, each in its
#    currency and for its amount. Checked when the transaction commits, from
#    either table, so neither a deposit without its rows nor a row added to a
#    deposit later gets through.
FORWARD = """
CREATE TRIGGER treasury_transfer_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_transfer
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_transfer_moves_both_ways() RETURNS trigger AS $$
DECLARE
    target bigint;
    moved treasury_transfer%ROWTYPE;
    rows integer;
    cash_out integer;
    bank_in integer;
BEGIN
    IF TG_TABLE_NAME = 'treasury_transfer' THEN
        target := NEW.id;
    ELSIF NEW.document_type = 'treasury.transfer' THEN
        target := NEW.document_id;
    ELSE
        RETURN NULL;
    END IF;
    SELECT * INTO moved FROM treasury_transfer WHERE id = target;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'a ledger row names transfer %, which does not exist', target
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT count(*),
           count(*) FILTER (
               WHERE account_kind = 'cash' AND direction = 'out'
                 AND session_id = moved.session_id
                 AND business_date = moved.business_date
                 AND currency_id = moved.currency_id AND amount = moved.amount
           ),
           count(*) FILTER (
               WHERE account_kind = 'bank' AND direction = 'in'
                 AND bank_account_id = moved.to_account_id
                 AND business_date = moved.bank_date
                 AND currency_id = moved.currency_id AND amount = moved.amount
           )
      INTO rows, cash_out, bank_in
      FROM treasury_moneymovement
     WHERE document_type = 'treasury.transfer' AND document_id = moved.id;
    IF (rows, cash_out, bank_in) IS DISTINCT FROM (2, 1, 1) THEN
        RAISE EXCEPTION 'deposit % must leave the box and enter its account once each, '
            'for % %', moved.reference, moved.amount, moved.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER treasury_transfer_moves_both_ways
    AFTER INSERT ON treasury_transfer
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_transfer_moves_both_ways();

CREATE CONSTRAINT TRIGGER treasury_transfer_rows_add_up
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_transfer_moves_both_ways();
"""

REVERSE = """
DROP TRIGGER treasury_transfer_rows_add_up ON treasury_moneymovement;
DROP TRIGGER treasury_transfer_moves_both_ways ON treasury_transfer;
DROP FUNCTION treasury_transfer_moves_both_ways();
DROP TRIGGER treasury_transfer_no_update_or_delete ON treasury_transfer;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0008_deposits")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
