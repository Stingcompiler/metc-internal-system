from django.db import migrations

# A move between years goes from the second term of one year to the first term of the
# next: now the next year studied, past any the college did not study in (2026-12-13).
# A year missing between them is still no year to move past.
FORWARD = """
CREATE OR REPLACE FUNCTION students_promotion_moves_forward() RETURNS trigger AS $$
DECLARE
    source_row students_termregistration%ROWTYPE;
    target_row students_termregistration%ROWTYPE;
    source_year integer;
    target_year integer;
    source_half integer;
    target_half integer;
    next_year integer;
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
    -- The year after the source's, past the years the college did not study in.
    next_year := source_year + 1;
    WHILE EXISTS (
        SELECT 1 FROM college_academicyear WHERE start_year = next_year AND NOT studied
    ) LOOP
        next_year := next_year + 1;
    END LOOP;
    IF NEW.method = 'within_year' THEN
        IF (target_year, source_half, target_half, target_row.semester_no)
           IS DISTINCT FROM (source_year, 1, 2, source_row.semester_no + 1) THEN
            RAISE EXCEPTION 'within the year is the first term to the second, a semester on'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.method = 'between_years' THEN
        IF (target_year, source_half, target_half, target_row.semester_no, target_row.kind)
           IS DISTINCT FROM (next_year, 2, 1, source_row.semester_no + 1, 'regular') THEN
            RAISE EXCEPTION 'between years is the second term to the next year''s first, a semester on'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF NEW.method = 'repeat' THEN
        IF (target_year, source_half, target_half, target_row.level_no, target_row.kind)
           IS DISTINCT FROM (next_year, 2, 1, source_row.level_no, 'repeat') THEN
            RAISE EXCEPTION 'a repeat is the next year''s first term, at the same level'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

REVERSE = """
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


class Migration(migrations.Migration):
    dependencies = [("students", "0023_no_registration_in_a_year_not_studied")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
