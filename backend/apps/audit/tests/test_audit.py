import pytest
from django.db import IntegrityError, connection, transaction

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.college.models import Department
from conftest import MakeUser


@pytest.mark.django_db
def test_record_keeps_actor_target_summary_and_data(make_user: MakeUser) -> None:
    actor = make_user("آمنة محمد أحمد")
    department = Department.objects.create(code="IT", name="تقانة المعلومات")

    event = record(
        actor=actor,
        action="college.department_created",
        target=department,
        summary="إنشاء قسم",
        data={"code": "IT"},
    )

    event.refresh_from_db()
    assert event.actor == actor
    assert event.object_type == "college.department"
    assert event.object_id == str(department.pk)
    assert event.summary == "إنشاء قسم"
    assert event.data == {"code": "IT"}
    assert event.at is not None


@pytest.mark.django_db
def test_the_system_itself_can_be_the_actor() -> None:
    event = record(actor=None, action="system.task", summary="مهمة ليلية")

    assert event.actor is None
    assert event.object_type == ""


@pytest.mark.django_db
def test_database_refuses_to_change_an_audit_event() -> None:
    event = record(actor=None, action="x", summary="الأصل")

    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(summary="معدَّل")

    event.refresh_from_db()
    assert event.summary == "الأصل"


@pytest.mark.django_db
def test_database_refuses_to_delete_an_audit_event() -> None:
    event = record(actor=None, action="x", summary="الأصل")

    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        event.delete()

    assert AuditEvent.objects.filter(pk=event.pk).exists()


@pytest.mark.django_db
def test_raw_sql_cannot_bypass_the_protection() -> None:
    event = record(actor=None, action="x", summary="الأصل")

    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM audit_auditevent WHERE id = %s", [event.pk])

    assert AuditEvent.objects.filter(pk=event.pk).exists()


@pytest.mark.django_db
def test_a_user_with_audit_history_cannot_be_deleted(make_user: MakeUser) -> None:
    actor = make_user()
    record(actor=actor, action="x", summary="فعل")

    with pytest.raises(IntegrityError), transaction.atomic():
        actor.delete()
