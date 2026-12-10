from django.conf import settings
from django.db import migrations, models

# The box is opened and closed at any time, as often as the work needs, and a session
# left open closes on its own 24 hours after it opened (the developer's instruction of
# 2026-12-10). So:
#
# 1. A day may hold more than one session: the day a session opened is no longer unique.
# 2. A session is closed by whoever counted it, or on its own by no one. On its own it
#    closes exactly 24 hours after it opened and needs no closing count: nobody was there
#    to count. Closed by someone, it is closed against its counts as before.
# 3. Cash moves in an open session within its 24 hours, and carries the day it was
#    written: the day the session opened or the one after, since a session may pass
#    midnight. Until now it carried the session's own day.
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

CREATE OR REPLACE FUNCTION treasury_session_closes_counted() RETURNS trigger AS $$
DECLARE
    uncounted text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        RAISE EXCEPTION 'a session is opened, and closed only once it is counted'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.closed_automatically THEN
        IF NEW.closed_by_id IS NOT NULL
           OR NEW.closed_at IS DISTINCT FROM OLD.opened_at + interval '24 hours' THEN
            RAISE EXCEPTION 'a session that closes on its own closes 24 hours after it '
                'opened, by no one' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    SELECT string_agg(held, ', ' ORDER BY held) INTO uncounted
      FROM (
          SELECT currency_id AS held FROM treasury_cashcount
           WHERE session_id = NEW.id AND kind = 'opening'
          UNION
          SELECT currency_id FROM treasury_moneymovement
           WHERE session_id = NEW.id AND account_kind = 'cash'
      ) AS due
     WHERE NOT EXISTS (
         SELECT 1 FROM treasury_cashcount AS closing
          WHERE closing.session_id = NEW.id AND closing.kind = 'closing'
            AND closing.currency_id = due.held
            AND closing.expected = treasury_cash_expected(NEW.id, due.held)
     );
    IF uncounted IS NOT NULL THEN
        RAISE EXCEPTION 'the session of % is not closed before its closing count of what '
            'the ledger says, in: %', NEW.business_date, uncounted
            USING ERRCODE = 'check_violation';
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
        RAISE EXCEPTION 'the cash session of % is closed', held.business_date
            USING ERRCODE = 'check_violation';
    END IF;
    IF held.business_date <> NEW.business_date THEN
        RAISE EXCEPTION 'a movement of % cannot be entered in the session of %',
            NEW.business_date, held.business_date USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION treasury_session_closes_counted() RETURNS trigger AS $$
DECLARE
    uncounted text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        RAISE EXCEPTION 'a session is opened, and closed only once it is counted'
            USING ERRCODE = 'check_violation';
    END IF;
    SELECT string_agg(held, ', ' ORDER BY held) INTO uncounted
      FROM (
          SELECT currency_id AS held FROM treasury_cashcount
           WHERE session_id = NEW.id AND kind = 'opening'
          UNION
          SELECT currency_id FROM treasury_moneymovement
           WHERE session_id = NEW.id AND account_kind = 'cash'
      ) AS due
     WHERE NOT EXISTS (
         SELECT 1 FROM treasury_cashcount AS closing
          WHERE closing.session_id = NEW.id AND closing.kind = 'closing'
            AND closing.currency_id = due.held
            AND closing.expected = treasury_cash_expected(NEW.id, due.held)
     );
    IF uncounted IS NOT NULL THEN
        RAISE EXCEPTION 'the session of % is not closed before its closing count of what '
            'the ledger says, in: %', NEW.business_date, uncounted
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("treasury", "0022_a_movement_names_a_known_document"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="cashsession",
            options={
                "ordering": ["-opened_at", "-id"],
                "verbose_name": "جلسة خزينة",
                "verbose_name_plural": "جلسات الخزينة",
            },
        ),
        migrations.RemoveConstraint(
            model_name="cashsession",
            name="treasury_session_closed_by_someone",
        ),
        migrations.AddField(
            model_name="cashsession",
            name="closed_automatically",
            field=models.BooleanField(default=False, verbose_name="أُقفلت تلقائياً"),
        ),
        migrations.AlterField(
            model_name="cashsession",
            name="business_date",
            field=models.DateField(db_index=True, verbose_name="يوم الفتح"),
        ),
        migrations.AddConstraint(
            model_name="cashsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("closed_at__isnull", False),
                        ("closed_automatically", False),
                        ("closed_by__isnull", False),
                        ("status", "closed"),
                    ),
                    models.Q(
                        ("closed_at__isnull", False),
                        ("closed_automatically", True),
                        ("closed_by__isnull", True),
                        ("status", "closed"),
                    ),
                    models.Q(
                        ("closed_at__isnull", True),
                        ("closed_automatically", False),
                        ("closed_by__isnull", True),
                        ("status", "open"),
                    ),
                    _connector="OR",
                ),
                name="treasury_session_closed_by_someone_or_on_its_own",
            ),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
