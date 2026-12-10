"""A file opened from a list: a name and a university number, completed later (2026-12-10).

The college's lists of students hold no more than that, so the file is opened
incomplete and says so. The student is registered and charged as any other.
What needs to know who the student is waits for the registrar to complete the
file, once, with all the admission form asks.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction

from apps.audit.models import AuditEvent
from apps.college.models import AcademicYear, Program
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.students import services
from apps.students.models import Enrollment, Student
from apps.students.tests.conftest import admit, certificate
from conftest import ClientFor

D = Decimal


def listed(actor: User, program: Program, year: AcademicYear, **changes: Any) -> Student:
    values: dict[str, Any] = {
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "name_ar": "منى الطيب إدريس",
        "university_no": "u-2026-0041",
        "prior_certificate_type_id": certificate("sudanese").pk,
    }
    return services.open_listed_file(actor=actor, **{**values, **changes})


def rest(**changes: Any) -> dict[str, Any]:
    """What the registrar writes when the student comes."""
    values: dict[str, Any] = {
        "name_ar": "منى الطيب إدريس",
        "name_en": "Mona Eltayeb Idris",
        "birth_date": date(2007, 2, 11),
        "nationality": "سودانية",
        "id_document_kind": "national_id",
        "id_document_no": "120-7788-9900",
        "university_no": "U-2026-0041",
        "phone": "0912 000 777",
        "guardian_name": "الطيب إدريس",
        "guardian_phone": "0123000777",
        "prior_certificate_date": date(2025, 6, 30),
    }
    return {**values, **changes}


def refused(command: Any, **given: Any) -> DomainError:
    with pytest.raises(DomainError) as caught:
        command(**given)
    return caught.value


@pytest.mark.django_db
def test_a_line_of_a_list_opens_a_file_that_says_it_is_incomplete(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    assert (student.system_no, student.name_ar, student.university_no) == (
        "IT-00001",
        "منى الطيب إدريس",
        "U-2026-0041",
    )
    assert student.incomplete is True
    assert (student.name_en, student.id_document_no, student.id_document_kind) == ("", "", "")
    assert (student.birth_date, student.prior_certificate_date) == (None, None)
    assert (student.phone, student.guardian_name, student.guardian_phone) == ("", "", "")
    assert student.name_search == "مني الطيب ادريس"
    enrollment = Enrollment.objects.get(student=student)
    # The kind of certificate chosen for the list decides the currency, and with no
    # tuition typed the program's tariff for the year prices the student.
    assert (enrollment.currency_id, enrollment.tuition_annual_net) == ("SDG", D("600000.00"))
    assert (enrollment.admission_year, enrollment.study_start_year) == (year, year)
    assert (enrollment.admission_path, enrollment.entry_level_no) == ("regular", 1)
    assert (enrollment.admin_status, enrollment.docs_status) == ("active", "complete")
    event = AuditEvent.objects.get(action="students.student.admit")
    assert event.data["incomplete"] is True
    assert "ببيانات ناقصة" in event.summary


@pytest.mark.django_db
def test_the_tuition_typed_for_the_list_prices_the_student(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year, tuition_annual=D("450000.00"))

    assert Enrollment.objects.get(student=student).tuition_annual_net == D("450000.00")


@pytest.mark.django_db
def test_a_dollar_certificate_chosen_for_the_list_prices_in_dollars(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    foreign = next(
        kind
        for kind in type(certificate("sudanese")).objects.filter(is_active=True)
        if kind.currency_id == "USD"
    )

    student = listed(registrar, program, year, prior_certificate_type_id=foreign.pk)

    enrollment = Enrollment.objects.get(student=student)
    assert (enrollment.currency_id, enrollment.tuition_annual_net) == ("USD", D("600.00"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"university_no": "  "}, "UNIVERSITY_NO_REQUIRED"),
        ({"name_ar": " "}, "NAME_REQUIRED"),
        ({"name_ar": "م" * 151}, "TEXT_TOO_LONG"),
        ({"university_no": "9" * 31}, "TEXT_TOO_LONG"),
        ({"tuition_annual": D("0")}, "TUITION_NOT_POSITIVE"),
    ],
)
def test_a_line_without_a_name_or_a_number_opens_nothing(
    registrar: User, program: Program, year: AcademicYear, changes: dict[str, Any], code: str
) -> None:
    error = refused(listed, actor=registrar, program=program, year=year, **changes)

    assert isinstance(error, InvalidInput)
    assert error.code == code
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_the_same_university_number_opens_one_file_however_often_the_line_is_sent(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    first = listed(registrar, program, year)

    error = refused(listed, actor=registrar, program=program, year=year)

    assert isinstance(error, Conflict)
    assert (error.code, error.state["student_id"]) == ("UNIVERSITY_NO_TAKEN", first.pk)
    assert Student.objects.count() == 1


@pytest.mark.django_db
def test_two_listed_students_with_no_identity_document_are_not_one_student(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    listed(registrar, program, year)
    second = listed(registrar, program, year, name_ar="خالد بشير حمد", university_no="U-2026-0042")

    assert second.system_no == "IT-00002"
    assert Student.objects.filter(incomplete=True, id_document_no="").count() == 2


@pytest.mark.django_db
def test_a_registrar_opens_listed_files_in_own_departments_only(
    registrar: User, ba_program: Program, year: AcademicYear
) -> None:
    error = refused(listed, actor=registrar, program=ba_program, year=year)

    assert (type(error), error.code) == (InvalidState, "PROGRAM_NOT_FOUND")
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_whoever_writes_no_file_opens_none_from_a_list(
    accountant: User, program: Program, year: AcademicYear
) -> None:
    error = refused(listed, actor=accountant, program=program, year=year)

    assert isinstance(error, NotAllowed)
    assert not Student.objects.exists()


# What the table itself keeps.


@pytest.mark.django_db
def test_the_table_refuses_an_incomplete_file_with_no_university_number(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(university_no="")


@pytest.mark.django_db
def test_the_table_refuses_a_file_called_complete_that_does_not_say_who_the_student_is(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(incomplete=False)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "blanked",
    [
        {"name_en": ""},
        {"id_document_no": ""},
        {"id_document_kind": ""},
        {"nationality": ""},
        {"phone": ""},
        {"guardian_name": ""},
        {"guardian_phone": ""},
        {"birth_date": None},
    ],
)
def test_the_table_refuses_a_complete_file_that_loses_part_of_who_the_student_is(
    registrar: User, program: Program, year: AcademicYear, blanked: dict[str, Any]
) -> None:
    student = admit(registrar, program, year)

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(**blanked)


@pytest.mark.django_db
def test_the_table_keeps_two_complete_files_from_sharing_an_identity_document(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    first = admit(registrar, program, year)
    second = admit(registrar, program, year, id_document_no="119-0000-0009")

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=second.pk).update(id_document_no=first.id_document_no)


@pytest.mark.django_db
def test_the_table_takes_a_certificate_date_once_and_keeps_it(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)
    services.complete_file(actor=registrar, student_id=student.pk, **rest())

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(prior_certificate_date=date(2024, 6, 30))
    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(prior_certificate_date=None)


@pytest.mark.django_db
def test_the_table_never_makes_a_complete_file_incomplete_again(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year, university_no="U-2026-0100")

    with pytest.raises(IntegrityError), transaction.atomic():
        Student.objects.filter(pk=student.pk).update(incomplete=True)


# Completing the file.


@pytest.mark.django_db
def test_the_registrar_completes_the_file_and_it_is_then_as_any_other(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    done = services.complete_file(actor=registrar, student_id=student.pk, **rest())

    done.refresh_from_db()
    assert done.incomplete is False
    assert (done.name_en, done.nationality) == ("Mona Eltayeb Idris", "سودانية")
    assert (done.id_document_kind, done.id_document_no) == ("national_id", "120-7788-9900")
    assert (done.birth_date, done.prior_certificate_date) == (date(2007, 2, 11), date(2025, 6, 30))
    assert (done.phone, done.guardian_name, done.guardian_phone) == (
        "0912000777",
        "الطيب إدريس",
        "0123000777",
    )
    assert done.name_search == "مني الطيب ادريس mona eltayeb idris"
    assert (done.system_no, done.university_no) == ("IT-00001", "U-2026-0041")
    event = AuditEvent.objects.get(action="students.student.complete")
    assert event.data["before"] == {
        "name_ar": "منى الطيب إدريس",
        "name_en": "",
        "university_no": "U-2026-0041",
    }
    assert event.data["after"]["birth_date"] == "2007-02-11"
    # Corrected and reached by the usual commands from here on.
    services.update_contact(
        actor=registrar,
        student_id=student.pk,
        phone="0912000888",
        guardian_name="الطيب إدريس",
        guardian_phone="0123000777",
    )
    services.correct_student(
        actor=registrar,
        student_id=student.pk,
        reason="خطأ في الاسم",
        **{
            name: value
            for name, value in rest(name_en="Muna Eltayeb Idris").items()
            if name in services.IDENTITY_FIELDS
        },
    )


@pytest.mark.django_db
def test_a_registrar_completes_no_file_outside_own_departments(
    chief: User, registrar: User, ba_program: Program, year: AcademicYear
) -> None:
    student = listed(chief, ba_program, year)

    error = refused(services.complete_file, actor=registrar, student_id=student.pk, **rest())

    assert (type(error), error.code) == (InvalidState, "STUDENT_NOT_FOUND")
    student.refresh_from_db()
    assert student.incomplete is True


@pytest.mark.django_db
def test_whoever_writes_no_file_completes_none(
    registrar: User, accountant: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    error = refused(services.complete_file, actor=accountant, student_id=student.pk, **rest())

    assert isinstance(error, NotAllowed)
    student.refresh_from_db()
    assert student.incomplete is True


@pytest.mark.django_db
def test_the_same_completion_sent_again_changes_nothing(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)
    services.complete_file(actor=registrar, student_id=student.pk, **rest())

    again = services.complete_file(actor=registrar, student_id=student.pk, **rest())

    assert again.pk == student.pk
    assert AuditEvent.objects.filter(action="students.student.complete").count() == 1


@pytest.mark.django_db
def test_a_complete_file_is_not_completed_a_second_time_with_other_values(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)
    services.complete_file(actor=registrar, student_id=student.pk, **rest())

    error = refused(
        services.complete_file,
        actor=registrar,
        student_id=student.pk,
        **rest(nationality="مصرية"),
    )

    assert (type(error), error.code) == (InvalidState, "FILE_ALREADY_COMPLETE")
    student.refresh_from_db()
    assert student.nationality == "سودانية"


@pytest.mark.django_db
def test_a_file_never_listed_is_not_completed(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = admit(registrar, program, year)

    error = refused(services.complete_file, actor=registrar, student_id=student.pk, **rest())

    assert error.code == "FILE_ALREADY_COMPLETE"


@pytest.mark.django_db
def test_completion_refuses_an_identity_document_another_file_holds(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    other = admit(registrar, program, year)
    student = listed(registrar, program, year)

    error = refused(
        services.complete_file,
        actor=registrar,
        student_id=student.pk,
        **rest(id_document_no=other.id_document_no),
    )

    assert (type(error), error.code) == (Conflict, "STUDENT_EXISTS")
    student.refresh_from_db()
    assert (student.incomplete, student.id_document_no) == (True, "")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"prior_certificate_date": date(2006, 1, 1)}, "CERTIFICATE_DATE_OUT_OF_RANGE"),
        ({"phone": ""}, "PHONE_INVALID"),
        ({"guardian_name": " "}, "GUARDIAN_REQUIRED"),
        ({"name_en": ""}, "NAME_REQUIRED"),
        ({"id_document_no": " "}, "ID_DOCUMENT_REQUIRED"),
        ({"id_document_kind": ""}, "UNKNOWN_ID_DOCUMENT"),
        ({"university_no": ""}, "UNIVERSITY_NO_REQUIRED"),
    ],
)
def test_completion_asks_all_the_admission_form_asks(
    registrar: User, program: Program, year: AcademicYear, changes: dict[str, Any], code: str
) -> None:
    student = listed(registrar, program, year)

    error = refused(
        services.complete_file, actor=registrar, student_id=student.pk, **rest(**changes)
    )

    assert (type(error), error.code) == (InvalidInput, code)
    student.refresh_from_db()
    assert student.incomplete is True


@pytest.mark.django_db
def test_an_incomplete_file_is_completed_not_corrected_piece_by_piece(
    registrar: User, program: Program, year: AcademicYear
) -> None:
    student = listed(registrar, program, year)

    contact = refused(
        services.update_contact,
        actor=registrar,
        student_id=student.pk,
        phone="0912000888",
        guardian_name="الطيب إدريس",
        guardian_phone="0123000777",
    )
    correction = refused(
        services.correct_student,
        actor=registrar,
        student_id=student.pk,
        reason="خطأ في الاسم",
        **{name: value for name, value in rest().items() if name in services.IDENTITY_FIELDS},
    )

    assert (type(contact), contact.code) == (InvalidState, "FILE_INCOMPLETE")
    assert (type(correction), correction.code) == (InvalidState, "FILE_INCOMPLETE")
    student.refresh_from_db()
    assert (student.incomplete, student.phone) == (True, "")


# Over the API.


def body() -> dict[str, Any]:
    return {
        name: value.isoformat() if isinstance(value, date) else value
        for name, value in rest().items()
    }


@pytest.mark.django_db
def test_the_file_and_the_list_say_incomplete_and_read_without_what_is_missing(
    registrar: User, program: Program, year: AcademicYear, client_for: ClientFor
) -> None:
    student = listed(registrar, program, year)
    client = client_for(registrar)

    file = client.get(f"/api/v1/students/{student.pk}/")
    rows = client.get("/api/v1/students/")

    assert file.status_code == 200, file.content
    read = file.json()
    assert read["incomplete"] is True
    assert (read["birth_date"], read["prior_certificate_date"]) == (None, None)
    assert (read["id_document_no"], read["id_document_kind"], read["phone"]) == ("", "", "")
    assert rows.json()["results"][0]["incomplete"] is True


@pytest.mark.django_db
def test_the_completion_route_answers_with_the_completed_file(
    registrar: User, program: Program, year: AcademicYear, client_for: ClientFor
) -> None:
    student = listed(registrar, program, year)

    response = client_for(registrar).post(
        f"/api/v1/students/{student.pk}/completion/", body(), format="json"
    )

    assert response.status_code == 200, response.content
    read = response.json()
    assert (read["incomplete"], read["id_document_no"]) == (False, "120-7788-9900")
    assert read["prior_certificate_date"] == "2025-06-30"


@pytest.mark.django_db
def test_the_completion_route_refuses_a_form_with_a_part_missing(
    registrar: User, program: Program, year: AcademicYear, client_for: ClientFor
) -> None:
    student = listed(registrar, program, year)
    sent = body()
    del sent["birth_date"]

    response = client_for(registrar).post(
        f"/api/v1/students/{student.pk}/completion/", sent, format="json"
    )

    assert response.status_code == 400, response.content
    student.refresh_from_db()
    assert student.incomplete is True


@pytest.mark.django_db
def test_an_accountant_reads_the_mark_and_completes_nothing(
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    client_for: ClientFor,
) -> None:
    student = listed(registrar, program, year)
    client = client_for(accountant)

    file = client.get(f"/api/v1/students/{student.pk}/")
    response = client.post(f"/api/v1/students/{student.pk}/completion/", body(), format="json")

    assert file.json()["incomplete"] is True
    assert response.status_code == 403, response.content
