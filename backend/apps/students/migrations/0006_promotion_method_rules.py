from django.db import migrations

# What each way of moving a student on means, beside what 0004 kept: one
# enrollment, a later term. Raised with an integrity-violation code, so the
# application sees an IntegrityError.
#
# within_year:   the first term to the second of one year, to the next semester.
# between_years: the second term of a year to the first of the next, to the
#                next semester, as a regular registration.
# repeat:        the second term of a year to the first of the next, to a
#                repeat registration at the same level.
FORWARD = """
CREATE OR REPLACE FUNCTION students_promotion_moves_forward() RETURNS trigger AS $$
DECLARE
    source_row students_termregistration%ROWTYPE;
    target_row students_termregistration%ROWTYPE;
    source_year integer;
    target_year integer;
    source_half integer;
    target_half integer;
BEGIN
    SELECT * INTO source_row FROM students_termregistration WHERE id = NEW.source_id;
    SELECT y.start_year, t.half INTO source_year, source_half
      FROM college_term t
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE t.id = source_row.term_id;
    SELECT * INTO target_row FROM students_termregistration WHERE id = NEW.target_id;
    SELECT y.start_year, t.half INTO target_year, target_half
      FROM college_term t
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE t.id = target_row.term_id;
    IF source_row.enrollment_id IS DISTINCT FROM target_row.enrollment_id THEN
        RAISE EXCEPTION 'a promotion stays within one enrollment' USING ERRCODE = 'check_violation';
    END IF;
    IF target_year * 2 + target_half <= source_year * 2 + source_half THEN
        RAISE EXCEPTION 'a promotion moves to a later term' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.method = 'within_year' THEN
        IF (target_year, source_half, target_half, target_row.semester_no)
           IS DISTINCT FROM (source_year, 1, 2, source_row.semester_no + 1) THEN
            RAISE EXCEPTION 'within the year is the first term to the second, a semester on'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.method = 'between_years' THEN
        IF (target_year, source_half, target_half, target_row.semester_no, target_row.kind)
           IS DISTINCT FROM (source_year + 1, 2, 1, source_row.semester_no + 1, 'regular') THEN
            RAISE EXCEPTION 'between years is the second term to the next year''s first, a semester on'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.method = 'repeat' THEN
        IF (target_year, source_half, target_half, target_row.level_no, target_row.kind)
           IS DISTINCT FROM (source_year + 1, 2, 1, source_row.level_no, 'repeat') THEN
            RAISE EXCEPTION 'a repeat is the next year''s first term, at the same level'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

# Back to the function as students 0004 wrote it.
REVERSE = """
CREATE OR REPLACE FUNCTION students_promotion_moves_forward() RETURNS trigger AS $$
DECLARE
    source_enrollment bigint;
    target_enrollment bigint;
    source_place integer;
    target_place integer;
BEGIN
    SELECT r.enrollment_id, y.start_year * 2 + t.half
      INTO source_enrollment, source_place
      FROM students_termregistration r
      JOIN college_term t ON t.id = r.term_id
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE r.id = NEW.source_id;
    SELECT r.enrollment_id, y.start_year * 2 + t.half
      INTO target_enrollment, target_place
      FROM students_termregistration r
      JOIN college_term t ON t.id = r.term_id
      JOIN college_academicyear y ON y.id = t.year_id
     WHERE r.id = NEW.target_id;
    IF source_enrollment IS DISTINCT FROM target_enrollment THEN
        RAISE EXCEPTION 'a promotion stays within one enrollment' USING ERRCODE = 'check_violation';
    END IF;
    IF target_place <= source_place THEN
        RAISE EXCEPTION 'a promotion moves to a later term' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("students", "0005_promotion_between_years")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
