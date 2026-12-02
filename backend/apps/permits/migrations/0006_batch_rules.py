from django.db import migrations

# What the batch tables cannot say with a column constraint. Each is raised with
# an integrity-violation code, so the application sees an IntegrityError.
#
# 1. A batch is for a term of its year: the first for odd semesters, the second
#    for even ones.
# 2. A batch is never removed. What it was started with never changes, and it
#    leaves "running" once, to "done", and no further.
# 3. A row is never changed or removed, and is written while its batch runs,
#    for a registration in the batch's term and semester. An issued row holds
#    a batch permit of that registration's enrollment, issued in the batch's year.
FORWARD = """
CREATE FUNCTION permits_batch_rules() RETURNS trigger AS $$
DECLARE
    term_year bigint;
    term_half integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a permit batch is never removed' USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status = 'done' THEN
            RAISE EXCEPTION 'permit batch % is done and is not changed again', OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
        IF (NEW.year_id, NEW.term_id, NEW.semester_no, NEW.expires_on, NEW.started_by_id,
            NEW.started_at)
           IS DISTINCT FROM
           (OLD.year_id, OLD.term_id, OLD.semester_no, OLD.expires_on, OLD.started_by_id,
            OLD.started_at) THEN
            RAISE EXCEPTION 'what permit batch % was started with is not changed', OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    SELECT year_id, half INTO term_year, term_half FROM college_term WHERE id = NEW.term_id;
    IF (term_year, term_half) IS DISTINCT FROM
       (NEW.year_id, CASE WHEN NEW.semester_no % 2 = 1 THEN 1 ELSE 2 END) THEN
        RAISE EXCEPTION 'a batch for semester % is in the term of its year that semester falls in',
            NEW.semester_no USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER permits_batch_rules
    BEFORE INSERT OR UPDATE OR DELETE ON permits_permitbatch
    FOR EACH ROW EXECUTE FUNCTION permits_batch_rules();

CREATE FUNCTION permits_batch_row_rules() RETURNS trigger AS $$
DECLARE
    batch_row permits_permitbatch%ROWTYPE;
    registration_row students_termregistration%ROWTYPE;
    permit_row permits_permit%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'the rows of a permit batch are never changed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    SELECT * INTO batch_row FROM permits_permitbatch WHERE id = NEW.batch_id;
    IF batch_row.status <> 'running' THEN
        RAISE EXCEPTION 'permit batch % is done and takes no more rows', NEW.batch_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    SELECT * INTO registration_row FROM students_termregistration WHERE id = NEW.registration_id;
    IF (registration_row.term_id, registration_row.semester_no)
       IS DISTINCT FROM (batch_row.term_id, batch_row.semester_no) THEN
        RAISE EXCEPTION 'registration % is not in the term and semester of batch %',
            NEW.registration_id, NEW.batch_id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.permit_id IS NOT NULL THEN
        SELECT * INTO permit_row FROM permits_permit WHERE id = NEW.permit_id;
        IF (permit_row.kind, permit_row.enrollment_id, permit_row.year_id)
           IS DISTINCT FROM ('batch', registration_row.enrollment_id, batch_row.year_id) THEN
            RAISE EXCEPTION 'permit % is not a batch permit of this registration in this year',
                permit_row.number USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER permits_batch_row_rules
    BEFORE INSERT OR UPDATE OR DELETE ON permits_permitbatchrow
    FOR EACH ROW EXECUTE FUNCTION permits_batch_row_rules();
"""

REVERSE = """
DROP TRIGGER permits_batch_row_rules ON permits_permitbatchrow;
DROP FUNCTION permits_batch_row_rules();
DROP TRIGGER permits_batch_rules ON permits_permitbatch;
DROP FUNCTION permits_batch_rules();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("permits", "0005_permit_batch"),
        ("students", "0006_promotion_method_rules"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
