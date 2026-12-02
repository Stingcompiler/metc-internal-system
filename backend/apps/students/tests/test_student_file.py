"""Changing an open file: contact details, documented corrections, admission documents."""

from datetime import date
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState, NotAllowed
from apps.students import services
from apps.students.models import Student
from apps.students.tests.conftest import admit

CONTACT: dict[str, str] = {
    "phone": "0999 111 222",
    "email": "ahmed@example.com",
    "guardian_name": "إبراهيم مصطفى",
    "guardian_phone": "+249123456789",
    "guardian_address": "أم درمان، الثورة",
    "guardian_occupation": "معلم",
}


def identity_of(student: Student, **changes: Any) -> dict[str, Any]:
    values = {name: getattr(student, name) for name in services.IDENTITY_FIELDS}
    return {**values, **changes}


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("id"))


# Contact details.


@pytest.mark.django_db
def test_the_registrar_updates_contact_details_and_the_audit_keeps_both_values(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    updated = services.update_contact(actor=registrar, student_id=student.pk, **CONTACT)

    assert (updated.phone, updated.email, updated.guardian_occupation) == (
        "0999111222",
        "ahmed@example.com",
        "معلم",
    )
    (event,) = events("students.student.contact")
    assert event.data["before"] == {
        "phone": "0912345678",
        "email": "",
        "guardian_address": "",
        "guardian_occupation": "",
    }
    assert event.data["after"]["phone"] == "0999111222"
    assert "guardian_name" not in event.data["after"]


@pytest.mark.django_db
def test_sending_the_same_contact_details_twice_changes_nothing(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    services.update_contact(actor=registrar, student_id=student.pk, **CONTACT)
    services.update_contact(actor=registrar, student_id=student.pk, **CONTACT)

    assert len(events("students.student.contact")) == 1


@pytest.mark.django_db
def test_contact_details_are_changed_only_by_the_registry_and_within_its_departments(
    registrar: User,
    chief: User,
    accountant: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    inside = admit(registrar, program, year)
    outside = admit(chief, ba_program, year, id_document_no="B1")

    with pytest.raises(NotAllowed) as reader:
        services.update_contact(actor=accountant, student_id=inside.pk, **CONTACT)
    with pytest.raises(InvalidState) as hidden:
        services.update_contact(actor=registrar, student_id=outside.pk, **CONTACT)
    with pytest.raises(InvalidState) as missing:
        services.update_contact(actor=chief, student_id=999999, **CONTACT)

    assert reader.value.code == "ROLE_REQUIRED"
    assert (hidden.value.code, missing.value.code) == ("STUDENT_NOT_FOUND", "STUDENT_NOT_FOUND")
    assert events("students.student.contact") == []
    assert services.update_contact(actor=chief, student_id=outside.pk, **CONTACT).phone


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"phone": "abc"}, "PHONE_INVALID"),
        ({"guardian_phone": "1"}, "PHONE_INVALID"),
        ({"guardian_name": ""}, "GUARDIAN_REQUIRED"),
        ({"email": "a@"}, "EMAIL_INVALID"),
    ],
)
def test_contact_details_that_cannot_be_used_are_refused(
    registrar: User, program: Program, year: AcademicYear, changes: dict[str, str], code: str
) -> None:
    student = admit(registrar, program, year)

    with pytest.raises(InvalidInput) as refusal:
        services.update_contact(actor=registrar, student_id=student.pk, **{**CONTACT, **changes})

    assert refusal.value.code == code
    assert Student.objects.get(pk=student.pk).phone == "0912345678"


# Documented correction.


@pytest.mark.django_db
def test_a_correction_keeps_its_reason_and_the_name_is_found_by_its_new_spelling(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    corrected = services.correct_student(
        actor=registrar,
        student_id=student.pk,
        reason="  خطأ في إدخال الاسم ",
        **identity_of(student, name_ar="أحمد إبراهيم المصطفى", university_no="2026-it-7"),
    )

    assert (corrected.system_no, corrected.name_ar, corrected.university_no) == (
        "IT-00001",
        "أحمد إبراهيم المصطفى",
        "2026-IT-7",
    )
    assert corrected.name_search == "احمد ابراهيم المصطفي ahmed ibrahim mustafa"
    (event,) = events("students.student.correct")
    assert event.data == {
        "reason": "خطأ في إدخال الاسم",
        "before": {"name_ar": "أحمد إبراهيم مصطفى", "university_no": ""},
        "after": {"name_ar": "أحمد إبراهيم المصطفى", "university_no": "2026-IT-7"},
    }


@pytest.mark.django_db
def test_a_correction_needs_a_reason_and_one_that_changes_nothing_is_not_recorded(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    with pytest.raises(InvalidInput) as refusal:
        services.correct_student(
            actor=registrar,
            student_id=student.pk,
            reason="   ",
            **identity_of(student, birth_date=date(2005, 3, 14)),
        )
    services.correct_student(
        actor=registrar, student_id=student.pk, reason="", **identity_of(student)
    )

    assert refusal.value.code == "REASON_REQUIRED"
    assert Student.objects.get(pk=student.pk).birth_date == date(2006, 3, 14)
    assert events("students.student.correct") == []


@pytest.mark.django_db
def test_a_correction_cannot_take_the_numbers_of_another_student(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    first = admit(registrar, program, year, university_no="U-1")
    second = admit(registrar, program, year, id_document_no="A2")

    with pytest.raises(Conflict) as same_document:
        services.correct_student(
            actor=registrar,
            student_id=second.pk,
            reason="تصحيح",
            **identity_of(second, id_document_no="119-8765-4321"),
        )
    with pytest.raises(Conflict) as same_number:
        services.correct_student(
            actor=registrar,
            student_id=second.pk,
            reason="تصحيح",
            **identity_of(second, university_no="u-1"),
        )

    assert (same_document.value.code, same_number.value.code) == (
        "STUDENT_EXISTS",
        "UNIVERSITY_NO_TAKEN",
    )
    assert same_document.value.state["student_id"] == first.pk
    assert Student.objects.get(pk=second.pk).id_document_no == "A2"


@pytest.mark.django_db
def test_a_correction_is_refused_outside_the_registry_or_with_impossible_values(
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    student = admit(registrar, program, year)
    outside = admit(chief, ba_program, year, id_document_no="B1")

    with pytest.raises(NotAllowed):
        services.correct_student(
            actor=accountant, student_id=student.pk, reason="تصحيح", **identity_of(student)
        )
    with pytest.raises(InvalidState) as hidden:
        services.correct_student(
            actor=registrar, student_id=outside.pk, reason="تصحيح", **identity_of(outside)
        )
    with pytest.raises(InvalidInput) as too_late:
        services.correct_student(
            actor=registrar,
            student_id=student.pk,
            reason="تصحيح",
            **identity_of(student, birth_date=date(2025, 6, 30)),
        )
    with pytest.raises(InvalidInput) as nameless:
        services.correct_student(
            actor=registrar,
            student_id=student.pk,
            reason="تصحيح",
            **identity_of(student, name_en=" "),
        )

    assert hidden.value.code == "STUDENT_NOT_FOUND"
    assert (too_late.value.code, nameless.value.code) == (
        "BIRTH_DATE_AFTER_CERTIFICATE",
        "NAME_REQUIRED",
    )
    assert events("students.student.correct") == []


# Admission documents.


@pytest.mark.django_db
def test_the_registrar_marks_a_document_awaited_and_later_complete(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    enrollment = admit(registrar, program, year).enrollments.get()

    awaited = services.set_docs_status(
        actor=registrar, enrollment_id=enrollment.pk, complete=False, note="أصل الشهادة"
    )
    services.set_docs_status(
        actor=registrar, enrollment_id=enrollment.pk, complete=False, note="أصل الشهادة"
    )
    complete = services.set_docs_status(
        actor=registrar, enrollment_id=enrollment.pk, complete=True, note="لم يعد ناقصاً"
    )

    assert (awaited.docs_status, awaited.docs_note) == ("pending", "أصل الشهادة")
    assert (complete.docs_status, complete.docs_note) == ("complete", "")
    recorded = events("students.enrollment.docs")
    assert [event.data["after"]["docs_status"] for event in recorded] == ["pending", "complete"]
    assert recorded[1].data["before"] == {"docs_status": "pending", "docs_note": "أصل الشهادة"}


@pytest.mark.django_db
def test_admission_documents_are_marked_only_by_the_registry_within_its_departments(
    registrar: User,
    accountant: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    inside = admit(registrar, program, year).enrollments.get()
    outside = admit(chief, ba_program, year, id_document_no="B1").enrollments.get()

    with pytest.raises(NotAllowed):
        services.set_docs_status(
            actor=accountant, enrollment_id=inside.pk, complete=False, note="x"
        )
    with pytest.raises(InvalidState) as hidden:
        services.set_docs_status(
            actor=registrar, enrollment_id=outside.pk, complete=False, note="x"
        )
    with pytest.raises(InvalidInput) as unnamed:
        services.set_docs_status(actor=registrar, enrollment_id=inside.pk, complete=False)

    assert (hidden.value.code, unnamed.value.code) == ("ENROLLMENT_NOT_FOUND", "DOCS_NOTE_REQUIRED")
    assert events("students.enrollment.docs") == []
