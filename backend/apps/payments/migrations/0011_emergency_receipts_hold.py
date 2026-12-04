from django.db import migrations

# What the emergency receipt table cannot say with a column constraint. Each is
# raised with an integrity-violation code, so the application sees an IntegrityError.
#
# 1. A paper receipt, once posted, is never changed or removed.
# 2. At the end of the transaction that posts it, its cash is in the box once, on
#    the day it was received:
#    - allocated: by the receipt it became, which says what the paper says and
#      came from it, and by nothing of its own;
#    - otherwise: by one cash row of its own, in its session, of its amount.
#    Its session is the day it names. A cash row added later for it is held to
#    the same, so no second row slips in after it was posted.
# 3. A credit from a paper receipt is named by the paper receipt that brought it,
#    for its student, currency and amount; and a receipt from a paper receipt is
#    named by one.
FORWARD = """
CREATE TRIGGER payments_emergencyreceipt_no_update_or_delete
    BEFORE UPDATE OR DELETE ON payments_emergencyreceipt
    FOR EACH ROW EXECUTE FUNCTION payments_row_is_fixed();

CREATE FUNCTION payments_emergency_check(posted_id bigint) RETURNS void AS $$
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

CREATE FUNCTION payments_emergency_holds() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'payments_emergencyreceipt' THEN
        PERFORM payments_emergency_check(NEW.id);
    ELSIF NEW.document_type = 'payments.emergencyreceipt' THEN
        PERFORM payments_emergency_check(NEW.document_id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_emergency_holds
    AFTER INSERT ON payments_emergencyreceipt
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_emergency_holds();

CREATE CONSTRAINT TRIGGER payments_emergency_cash_holds
    AFTER INSERT ON treasury_moneymovement
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_emergency_holds();

CREATE FUNCTION payments_emergency_is_named() RETURNS trigger AS $$
BEGIN
    IF TG_TABLE_NAME = 'fees_creditentry' THEN
        IF NEW.source = 'emergency' AND NOT EXISTS (
            SELECT 1 FROM payments_emergencyreceipt WHERE credit_id = NEW.id
        ) THEN
            RAISE EXCEPTION 'credit % came from a paper receipt that no posting names', NEW.id
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.source = 'emergency' AND NOT EXISTS (
        SELECT 1 FROM payments_emergencyreceipt WHERE receipt_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'receipt % came from a paper receipt that no posting names', NEW.number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER payments_emergency_credit_is_named
    AFTER INSERT ON fees_creditentry
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_emergency_is_named();

CREATE CONSTRAINT TRIGGER payments_emergency_receipt_is_named
    AFTER INSERT ON payments_receipt
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION payments_emergency_is_named();
"""

REVERSE = """
DROP TRIGGER payments_emergency_receipt_is_named ON payments_receipt;
DROP TRIGGER payments_emergency_credit_is_named ON fees_creditentry;
DROP FUNCTION payments_emergency_is_named();
DROP TRIGGER payments_emergency_cash_holds ON treasury_moneymovement;
DROP TRIGGER payments_emergency_holds ON payments_emergencyreceipt;
DROP FUNCTION payments_emergency_holds();
DROP FUNCTION payments_emergency_check(bigint);
DROP TRIGGER payments_emergencyreceipt_no_update_or_delete ON payments_emergencyreceipt;
"""


class Migration(migrations.Migration):
    dependencies = [("payments", "0010_emergency_receipts")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
