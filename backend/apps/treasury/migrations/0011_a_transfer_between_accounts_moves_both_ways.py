from django.db import migrations

# What the tables cannot say with a column constraint. Each is raised with an
# integrity-violation code, so the application sees an IntegrityError.
#
# 1. A transfer has two rows in the ledger and no others, now by its kind:
#    - a deposit, as in 0009: cash out of its own session on its day, and into
#      its account on the bank's day, each in its currency and for its amount;
#    - between two bank accounts: out of the sending account on the transfer's
#      day for its amount, in the sending account's currency; and into the
#      receiving account on the bank's day for what arrived, in that account's
#      currency. In one currency what arrived is what left and no rate is kept;
#      across two, the rate in force between them is.
# 2. A bank fee is never changed or removed. It belongs to a transfer between
#    two accounts and is borne by one of its two accounts, on the day that
#    account moved, in that account's currency. It has one row in the ledger and
#    no other: out of that account on that day for its amount.
# Both checked when the transaction commits, from either table.
TRANSFER = """
CREATE OR REPLACE FUNCTION treasury_transfer_moves_both_ways() RETURNS trigger AS $$
DECLARE
    target bigint;
    moved treasury_transfer%ROWTYPE;
    sending text;
    receiving text;
    priced text;
    rows integer;
    left_ok integer;
    arrived_ok integer;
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
    SELECT currency_id INTO receiving FROM treasury_bankaccount WHERE id = moved.to_account_id;

    IF moved.kind = 'deposit' THEN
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
          INTO rows, left_ok, arrived_ok
          FROM treasury_moneymovement
         WHERE document_type = 'treasury.transfer' AND document_id = moved.id;
        IF (rows, left_ok, arrived_ok) IS DISTINCT FROM (2, 1, 1) THEN
            RAISE EXCEPTION 'deposit % must leave the box and enter its account once each, '
                'for % %', moved.reference, moved.amount, moved.currency_id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NULL;
    END IF;

    SELECT currency_id INTO sending FROM treasury_bankaccount WHERE id = moved.from_account_id;
    IF sending IS DISTINCT FROM moved.currency_id THEN
        RAISE EXCEPTION 'transfer % is in %, the currency of the account it leaves is %',
            moved.reference, moved.currency_id, sending
            USING ERRCODE = 'check_violation';
    END IF;
    IF receiving = sending THEN
        IF moved.received_amount <> moved.amount OR moved.rate_id IS NOT NULL THEN
            RAISE EXCEPTION 'transfer % in one currency arrives as it left, with no rate',
                moved.reference
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        SELECT currency_id INTO priced FROM treasury_exchangerate WHERE id = moved.rate_id;
        IF priced IS NULL OR priced NOT IN (sending, receiving) THEN
            RAISE EXCEPTION 'transfer % from % to % keeps the rate between them',
                moved.reference, sending, receiving
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    SELECT count(*),
           count(*) FILTER (
               WHERE account_kind = 'bank' AND direction = 'out'
                 AND bank_account_id = moved.from_account_id
                 AND business_date = moved.business_date
                 AND currency_id = sending AND amount = moved.amount
           ),
           count(*) FILTER (
               WHERE account_kind = 'bank' AND direction = 'in'
                 AND bank_account_id = moved.to_account_id
                 AND business_date = moved.bank_date
                 AND currency_id = receiving AND amount = moved.received_amount
           )
      INTO rows, left_ok, arrived_ok
      FROM treasury_moneymovement
     WHERE document_type = 'treasury.transfer' AND document_id = moved.id;
    IF (rows, left_ok, arrived_ok) IS DISTINCT FROM (2, 1, 1) THEN
        RAISE EXCEPTION 'transfer % must leave one account and enter the other once each',
            moved.reference
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
"""

FEE = """
CREATE TRIGGER treasury_bankfee_no_update_or_delete
    BEFORE UPDATE OR DELETE ON treasury_bankfee
    FOR EACH ROW EXECUTE FUNCTION treasury_row_is_fixed();

CREATE FUNCTION treasury_fee_is_charged_once() RETURNS trigger AS $$
DECLARE
    target bigint;
    fee treasury_bankfee%ROWTYPE;
    moved treasury_transfer%ROWTYPE;
    rows integer;
    charged integer;
BEGIN
    IF TG_TABLE_NAME = 'treasury_bankfee' THEN
        target := NEW.id;
    ELSIF NEW.document_type = 'treasury.bankfee' THEN
        target := NEW.document_id;
    ELSE
        RETURN NULL;
    END IF;
    SELECT * INTO fee FROM treasury_bankfee WHERE id = target;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'a ledger row names bank fee %, which does not exist', target
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT * INTO moved FROM treasury_transfer WHERE id = fee.transfer_id;
    -- Its currency is its account's: its row, in the fee's currency, must be
    -- (below), and a bank row is in its account's currency (0007).
    IF moved.kind <> 'between'
       OR NOT (
           (fee.bank_account_id = moved.from_account_id
               AND fee.business_date = moved.business_date)
           OR (fee.bank_account_id = moved.to_account_id
               AND fee.business_date = moved.bank_date)
       ) THEN
        RAISE EXCEPTION 'a fee is borne by one account of its transfer between two accounts, '
            'in its currency, on the day that account moved'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT count(*),
           count(*) FILTER (
               WHERE account_kind = 'bank' AND direction = 'out'
                 AND bank_account_id = fee.bank_account_id
                 AND business_date = fee.business_date
                 AND currency_id = fee.currency_id AND amount = fee.amount
           )
      INTO rows, charged
      FROM treasury_moneymovement
     WHERE document_type = 'treasury.bankfee' AND document_id = fee.id;
    IF (rows, charged) IS DISTINCT FROM (1, 1) THEN
        RAISE EXCEPTION 'bank fee % must leave its account once, for % %',
            fee.id, fee.amount, fee.currency_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER treasury_fee_is_charged_once
    AFTER INSERT ON treasury_bankfee
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_fee_is_charged_once();

CREATE CONSTRAINT TRIGGER treasury_fee_rows_add_up
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION treasury_fee_is_charged_once();
"""

FEE_REVERSE = """
DROP TRIGGER treasury_fee_rows_add_up ON treasury_moneymovement;
DROP TRIGGER treasury_fee_is_charged_once ON treasury_bankfee;
DROP FUNCTION treasury_fee_is_charged_once();
DROP TRIGGER treasury_bankfee_no_update_or_delete ON treasury_bankfee;
"""

# Back to the function of 0009, which knows deposits only.
TRANSFER_REVERSE = """
CREATE OR REPLACE FUNCTION treasury_transfer_moves_both_ways() RETURNS trigger AS $$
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
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0010_transfers_between_accounts")]

    operations = [
        migrations.RunSQL(TRANSFER, TRANSFER_REVERSE),
        migrations.RunSQL(FEE, FEE_REVERSE),
    ]
