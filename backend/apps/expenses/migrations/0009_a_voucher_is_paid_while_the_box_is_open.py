from django.db import migrations

# A session of the cash box is no longer one day: it is opened and closed at any time and
# may pass midnight within its 24 hours (treasury 0023). A voucher carries the day it was
# written, which is the day its box opened or the one after; until now it had to be the
# box's own day.
FORWARD = """
CREATE OR REPLACE FUNCTION expenses_voucher_pays_approved() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
    box treasury_cashsession%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'approved' THEN
        RAISE EXCEPTION 'expense request % is %, and only an approved request is paid',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.payee, NEW.currency_id, NEW.amount, NEW.approval_reference)
       IS DISTINCT FROM
       (asked.version, asked.payee, asked.currency_id, asked.amount, asked.approval_reference)
    THEN
        RAISE EXCEPTION 'a voucher pays expense request % as it was approved', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT * INTO box FROM treasury_cashsession WHERE id = NEW.session_id;
    IF box.status <> 'open' OR NEW.business_date < box.business_date
       OR NEW.business_date > box.business_date + 1 THEN
        RAISE EXCEPTION 'a voucher is paid out of an open box, on a day that box is open'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION expenses_voucher_pays_approved() RETURNS trigger AS $$
DECLARE
    asked expenses_expenserequest%ROWTYPE;
    box treasury_cashsession%ROWTYPE;
BEGIN
    SELECT * INTO asked FROM expenses_expenserequest WHERE id = NEW.request_id;
    IF asked.status <> 'approved' THEN
        RAISE EXCEPTION 'expense request % is %, and only an approved request is paid',
            asked.number, asked.status USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.version, NEW.payee, NEW.currency_id, NEW.amount, NEW.approval_reference)
       IS DISTINCT FROM
       (asked.version, asked.payee, asked.currency_id, asked.amount, asked.approval_reference)
    THEN
        RAISE EXCEPTION 'a voucher pays expense request % as it was approved', asked.number
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT * INTO box FROM treasury_cashsession WHERE id = NEW.session_id;
    IF box.status <> 'open' OR box.business_date <> NEW.business_date THEN
        RAISE EXCEPTION 'a voucher is paid out of an open box on its own day'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("expenses", "0008_a_kind_keeps_who_added_it"),
        ("treasury", "0023_sessions_at_any_time"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
