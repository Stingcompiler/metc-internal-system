from django.db import migrations

# A box that closed on its own still takes the cash of its paper receipts until it is
# opened again (treasury 0024), and the ledger lets a receipt's cash into it. Only a
# receipt that a paper became is such cash: one written at the counter is posted while
# its box is open. Until now the ledger alone said so, by refusing any cash in a closed
# session.
FORWARD = """
CREATE FUNCTION payments_counter_receipt_in_an_open_box() RETURNS trigger AS $$
DECLARE
    box treasury_cashsession%ROWTYPE;
BEGIN
    IF NEW.session_id IS NULL OR NEW.source = 'emergency' THEN
        RETURN NEW;
    END IF;
    SELECT * INTO box FROM treasury_cashsession WHERE id = NEW.session_id;
    IF box.status <> 'open' THEN
        RAISE EXCEPTION 'receipt % is written at the counter, and the box opened on % is closed',
            NEW.number, box.business_date USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER payments_counter_receipt_in_an_open_box
    BEFORE INSERT ON payments_receipt
    FOR EACH ROW EXECUTE FUNCTION payments_counter_receipt_in_an_open_box();
"""

REVERSE = """
DROP TRIGGER payments_counter_receipt_in_an_open_box ON payments_receipt;
DROP FUNCTION payments_counter_receipt_in_an_open_box();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0016_a_paper_receipt_enters_the_box_that_held_its_day"),
        ("treasury", "0024_a_box_closed_on_its_own_takes_its_papers"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
