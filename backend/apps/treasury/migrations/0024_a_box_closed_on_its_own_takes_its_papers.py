from django.db import migrations

# A session that closed on its own after 24 hours was never counted, and the cash taken on
# paper while it was open is still to be posted. It takes that cash, and no other, until
# the box is opened again: that opening is counted against what the ledger says, papers
# included, so nothing is counted twice. Until now a closed session took nothing at all.
#
# The paper is known by its document: the paper receipt itself, or the receipt it became
# when it collected its permit. That such a receipt comes from a paper is the payments
# module's own rule (payments 0017).
FORWARD = """
CREATE OR REPLACE FUNCTION treasury_cash_moves_in_an_open_session() RETURNS trigger AS $$
DECLARE
    held treasury_cashsession%ROWTYPE;
BEGIN
    IF NEW.session_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO held FROM treasury_cashsession WHERE id = NEW.session_id;
    IF held.status <> 'open' THEN
        IF NOT held.closed_automatically
           OR NEW.direction <> 'in'
           OR NEW.document_type NOT IN ('payments.emergencyreceipt', 'payments.receipt') THEN
            RAISE EXCEPTION 'the cash session opened on % is closed', held.business_date
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (
            SELECT 1 FROM treasury_cashsession
             WHERE id <> held.id AND opened_at >= held.opened_at
        ) THEN
            RAISE EXCEPTION 'the box was opened again after the session opened on %, '
                'which takes no more paper receipts', held.business_date
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.created_at >= held.opened_at + interval '24 hours' THEN
        RAISE EXCEPTION 'the cash session opened at % has run its 24 hours and takes no cash',
            held.opened_at USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.business_date < held.business_date OR NEW.business_date > held.business_date + 1 THEN
        RAISE EXCEPTION 'a movement of % cannot be entered in the session opened on %',
            NEW.business_date, held.business_date USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION treasury_cash_moves_in_an_open_session() RETURNS trigger AS $$
DECLARE
    held treasury_cashsession%ROWTYPE;
BEGIN
    IF NEW.session_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT * INTO held FROM treasury_cashsession WHERE id = NEW.session_id;
    IF held.status <> 'open' THEN
        RAISE EXCEPTION 'the cash session opened on % is closed', held.business_date
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.created_at >= held.opened_at + interval '24 hours' THEN
        RAISE EXCEPTION 'the cash session opened at % has run its 24 hours and takes no cash',
            held.opened_at USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.business_date < held.business_date OR NEW.business_date > held.business_date + 1 THEN
        RAISE EXCEPTION 'a movement of % cannot be entered in the session opened on %',
            NEW.business_date, held.business_date USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0023_sessions_at_any_time")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
