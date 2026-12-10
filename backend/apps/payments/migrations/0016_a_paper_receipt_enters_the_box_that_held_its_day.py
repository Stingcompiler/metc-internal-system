from django.db import migrations

# A session of the cash box is no longer one day: it is opened and closed at any time and
# may pass midnight within its 24 hours (treasury 0023). A paper receipt enters the session
# that held the box on the day it was taken: the day that session opened or the one after.
# Until now its day had to be the session's own.
FORWARD = """
CREATE OR REPLACE FUNCTION payments_emergency_check(posted_id bigint) RETURNS void AS $$
DECLARE
    posted payments_emergencyreceipt%ROWTYPE;
    became payments_receipt%ROWTYPE;
    brought fees_creditentry%ROWTYPE;
    day date;
    own integer;
BEGIN
    SELECT * INTO posted FROM payments_emergencyreceipt WHERE id = posted_id;
    IF posted.id IS NULL THEN
        RAISE EXCEPTION 'cash taken for paper receipt % that was never posted', posted_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT business_date INTO day FROM treasury_cashsession WHERE id = posted.session_id;
    IF day IS NULL OR posted.business_date < day OR posted.business_date > day + 1 THEN
        RAISE EXCEPTION 'paper receipt % is in the session opened on %, which did not hold its day %',
            posted.paper_number, day, posted.business_date USING ERRCODE = 'check_violation';
    END IF;
    SELECT COUNT(*) INTO own FROM treasury_moneymovement
     WHERE document_type = 'payments.emergencyreceipt' AND document_id = posted.id;
    IF posted.outcome = 'allocated' THEN
        SELECT * INTO became FROM payments_receipt WHERE id = posted.receipt_id;
        IF became.source <> 'emergency' OR own <> 0
           OR (became.permit_id, became.enrollment_id, became.currency_id, became.total,
               became.business_date, became.session_id)
              IS DISTINCT FROM (posted.permit_id, posted.enrollment_id, posted.currency_id,
                                posted.amount, posted.business_date, posted.session_id) THEN
            RAISE EXCEPTION 'paper receipt % does not say what receipt % says',
                posted.paper_number, became.number USING ERRCODE = 'check_violation';
        END IF;
    ELSIF own <> 1 OR NOT EXISTS (
        SELECT 1 FROM treasury_moneymovement
         WHERE document_type = 'payments.emergencyreceipt' AND document_id = posted.id
           AND account_kind = 'cash' AND direction = 'in' AND session_id = posted.session_id
           AND currency_id = posted.currency_id AND amount = posted.amount
    ) THEN
        RAISE EXCEPTION 'the cash of paper receipt % is not in the box once as it was taken',
            posted.paper_number USING ERRCODE = 'check_violation';
    END IF;
    IF posted.outcome = 'credited' THEN
        SELECT * INTO brought FROM fees_creditentry WHERE id = posted.credit_id;
        IF brought.source <> 'emergency'
           OR (brought.enrollment_id, brought.currency_id, brought.amount)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id, posted.amount) THEN
            RAISE EXCEPTION 'paper receipt % names credit other than what it brought',
                posted.paper_number USING ERRCODE = 'check_violation';
        END IF;
    END IF;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION payments_emergency_check(posted_id bigint) RETURNS void AS $$
DECLARE
    posted payments_emergencyreceipt%ROWTYPE;
    became payments_receipt%ROWTYPE;
    brought fees_creditentry%ROWTYPE;
    day date;
    own integer;
BEGIN
    SELECT * INTO posted FROM payments_emergencyreceipt WHERE id = posted_id;
    IF posted.id IS NULL THEN
        RAISE EXCEPTION 'cash taken for paper receipt % that was never posted', posted_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT business_date INTO day FROM treasury_cashsession WHERE id = posted.session_id;
    IF day IS DISTINCT FROM posted.business_date THEN
        RAISE EXCEPTION 'paper receipt % is in the session of %, not of its day %',
            posted.paper_number, day, posted.business_date USING ERRCODE = 'check_violation';
    END IF;
    SELECT COUNT(*) INTO own FROM treasury_moneymovement
     WHERE document_type = 'payments.emergencyreceipt' AND document_id = posted.id;
    IF posted.outcome = 'allocated' THEN
        SELECT * INTO became FROM payments_receipt WHERE id = posted.receipt_id;
        IF became.source <> 'emergency' OR own <> 0
           OR (became.permit_id, became.enrollment_id, became.currency_id, became.total,
               became.business_date, became.session_id)
              IS DISTINCT FROM (posted.permit_id, posted.enrollment_id, posted.currency_id,
                                posted.amount, posted.business_date, posted.session_id) THEN
            RAISE EXCEPTION 'paper receipt % does not say what receipt % says',
                posted.paper_number, became.number USING ERRCODE = 'check_violation';
        END IF;
    ELSIF own <> 1 OR NOT EXISTS (
        SELECT 1 FROM treasury_moneymovement
         WHERE document_type = 'payments.emergencyreceipt' AND document_id = posted.id
           AND account_kind = 'cash' AND direction = 'in' AND session_id = posted.session_id
           AND currency_id = posted.currency_id AND amount = posted.amount
    ) THEN
        RAISE EXCEPTION 'the cash of paper receipt % is not in the box once as it was taken',
            posted.paper_number USING ERRCODE = 'check_violation';
    END IF;
    IF posted.outcome = 'credited' THEN
        SELECT * INTO brought FROM fees_creditentry WHERE id = posted.credit_id;
        IF brought.source <> 'emergency'
           OR (brought.enrollment_id, brought.currency_id, brought.amount)
              IS DISTINCT FROM (posted.enrollment_id, posted.currency_id, posted.amount) THEN
            RAISE EXCEPTION 'paper receipt % names credit other than what it brought',
                posted.paper_number USING ERRCODE = 'check_violation';
        END IF;
    END IF;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0015_prior_payments"),
        ("treasury", "0023_sessions_at_any_time"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
