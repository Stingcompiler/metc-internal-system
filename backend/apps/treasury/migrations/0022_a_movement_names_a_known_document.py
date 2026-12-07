from django.db import migrations

# A ledger row says which document moved the money by the document's kind and number.
# Each kind below has its own check that the number is a document that exists and that
# its rows are the rows it should have (payments 0013, expenses 0006, treasury 0009 to
# 0016). A row naming any other kind had no check at all, and was accepted.
#
# 1. The ledger takes a row only for a kind this table lists.
# 2. A kind keeps its code and is never removed. A new kind is a new row, added by the
#    migration that brings its document.
FORWARD = """
INSERT INTO treasury_documentkind (code) VALUES
    ('expenses.expensevoucher'),
    ('payments.emergencyreceipt'),
    ('payments.receipt'),
    ('treasury.bankaccount'),
    ('treasury.bankfee'),
    ('treasury.bankwithdrawal'),
    ('treasury.transfer');

ALTER TABLE treasury_moneymovement
    ADD CONSTRAINT treasury_movement_names_a_known_document
    FOREIGN KEY (document_type) REFERENCES treasury_documentkind (code);

CREATE FUNCTION treasury_document_kind_is_kept() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'the kind of document % is never removed', OLD.code
            USING ERRCODE = 'restrict_violation';
    END IF;
    RAISE EXCEPTION 'the kind of document % keeps its code', OLD.code
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER treasury_document_kind_kept
    BEFORE UPDATE OR DELETE ON treasury_documentkind
    FOR EACH ROW EXECUTE FUNCTION treasury_document_kind_is_kept();
"""

REVERSE = """
DROP TRIGGER treasury_document_kind_kept ON treasury_documentkind;
DROP FUNCTION treasury_document_kind_is_kept();
ALTER TABLE treasury_moneymovement DROP CONSTRAINT treasury_movement_names_a_known_document;
DELETE FROM treasury_documentkind;
"""


class Migration(migrations.Migration):
    dependencies = [("treasury", "0021_document_kind_table")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
