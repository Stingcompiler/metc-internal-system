from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

# A paper found after the box of its day was counted (review of 2026-12-29, finding 04;
# the developer's decision of 2026-12-29). Its cash was in the drawer and not in the
# ledger, so that count found it over and kept the difference with its explanation. The
# paper is posted against that count: no cash comes in a second time, it is never a
# receipt in a box already counted, and the papers set against one count never add up to
# more than the count found over.
#
# The count is the one that counted the box without the paper: the closing count of the
# session that held its day, or, when that session closed on its own, the opening count of
# the box opened after it.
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
    ELSIF posted.counted_in_id IS NOT NULL THEN
        -- Its cash was in the drawer when the box was counted, and that count found it
        -- over: it is in the box by that count, and comes in by no movement.
        IF own <> 0 THEN
            RAISE EXCEPTION 'paper receipt % was counted before it was posted, and brings no cash in again',
                posted.paper_number USING ERRCODE = 'check_violation';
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

CREATE FUNCTION payments_paper_after_count_rules() RETURNS trigger AS $$
DECLARE
    found treasury_cashcount%ROWTYPE;
    held treasury_cashsession%ROWTYPE;
    after_id bigint;
    taken numeric;
BEGIN
    SELECT * INTO found FROM treasury_cashcount WHERE id = NEW.counted_in_id FOR UPDATE;
    SELECT * INTO held FROM treasury_cashsession WHERE id = NEW.session_id;
    IF held.status <> 'closed' THEN
        RAISE EXCEPTION 'the box of paper receipt % is open and takes its cash; it was not counted without it',
            NEW.paper_number USING ERRCODE = 'check_violation';
    END IF;
    IF held.closed_automatically THEN
        SELECT id INTO after_id FROM treasury_cashsession
         WHERE id <> held.id AND opened_at >= held.opened_at
         ORDER BY opened_at, id LIMIT 1;
        IF after_id IS NULL OR found.session_id <> after_id OR found.kind <> 'opening' THEN
            RAISE EXCEPTION 'paper receipt % is not set against the count that opened the box after its own',
                NEW.paper_number USING ERRCODE = 'check_violation';
        END IF;
    ELSIF found.session_id <> held.id OR found.kind <> 'closing' THEN
        RAISE EXCEPTION 'paper receipt % is not set against the count that closed its box',
            NEW.paper_number USING ERRCODE = 'check_violation';
    END IF;
    IF found.currency_id <> NEW.currency_id THEN
        RAISE EXCEPTION 'paper receipt % in % is set against a count of %',
            NEW.paper_number, NEW.currency_id, found.currency_id USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(SUM(amount), 0) INTO taken FROM payments_emergencyreceipt
     WHERE counted_in_id = found.id;
    IF taken + NEW.amount > found.difference THEN
        RAISE EXCEPTION 'the count found % over and papers of % are set against it: % more does not fit',
            found.difference, taken, NEW.amount USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER payments_paper_after_count_rules
    BEFORE INSERT ON payments_emergencyreceipt
    FOR EACH ROW WHEN (NEW.counted_in_id IS NOT NULL)
    EXECUTE FUNCTION payments_paper_after_count_rules();
"""

REVERSE = """
DROP TRIGGER payments_paper_after_count_rules ON payments_emergencyreceipt;
DROP FUNCTION payments_paper_after_count_rules();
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


class Migration(migrations.Migration):
    dependencies = [
        ('fees', '0021_credit_held_for_review'),
        ('payments', '0019_paper_books'),
        ('permits', '0014_fee_labels_plural'),
        ('students', '0025_past_terms_are_corrected'),
        ('treasury', '0024_a_box_closed_on_its_own_takes_its_papers'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='emergencyreceipt',
            name='counted_in',
            field=models.ForeignKey(blank=True, help_text='لورقة رُحّلت بعد أن جُرد صندوق يومها: نقدها في زيادة هذا الجرد، فلا تدخل به الخزينة حركة نقد ثانية.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='treasury.cashcount', verbose_name='الجرد الذي عُدّ نقده فيه'),
        ),
        migrations.AddConstraint(
            model_name='emergencyreceipt',
            constraint=models.CheckConstraint(condition=models.Q(('counted_in__isnull', True), models.Q(('outcome', 'allocated'), _negated=True), _connector='OR'), name='payments_emergency_counted_is_not_allocated'),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
