"""The lists of students over HTTP."""

from io import BytesIO
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from apps.college.models import AcademicYear, Program, Term
from apps.identity.models import User
from apps.rosters import reading, services
from apps.rosters.models import Roster
from apps.rosters.tests.conftest import book, upload
from apps.students.models import Student
from apps.students.tests.conftest import admit, certificate
from conftest import ClientFor

ROSTERS = "/api/v1/rosters/"


def form(program: Program, year: AcademicYear, content: bytes | None = None) -> dict[str, Any]:
    return {
        "file": SimpleUploadedFile("قائمة.xlsx", book() if content is None else content),
        "program_id": program.pk,
        "admission_year_id": year.pk,
        "prior_certificate_type_id": certificate("sudanese").pk,
        "tuition_annual": "450000.00",
    }


@pytest.mark.django_db
def test_the_blank_list_downloads_with_its_headers_the_semester_last_and_optional(
    registrar: User, client_for: ClientFor
) -> None:
    response = client_for(registrar).get(f"{ROSTERS}template/")

    assert response.status_code == 200
    assert "metc-students-list.xlsx" in response["Content-Disposition"]
    sheet = load_workbook(BytesIO(response.content)).worksheets[0]
    assert [cell.value for cell in sheet[1]] == [
        reading.NAME_HEADER,
        reading.NUMBER_HEADER,
        reading.SEMESTER_HEADER,
    ]


@pytest.mark.django_db
def test_uploading_answers_with_the_list_its_counts_and_its_lines_in_error(
    registrar: User, program: Program, year: AcademicYear, first_term: Term, client_for: ClientFor
) -> None:
    content = book([("منى الطيب إدريس", "U-2026-0041"), ("", "U-2026-0042")])

    response = client_for(registrar).post(ROSTERS, form(program, year, content), format="multipart")

    assert response.status_code == 201, response.content
    read = response.json()
    assert (read["status"], read["status_label"]) == ("problems", "فيها أخطاء")
    assert (read["program_name"], read["department_code"]) == ("علوم الحاسوب", "IT")
    assert (read["admission_year_name"], read["term_label"]) == ("2026-2027", "الفصل الأول")
    assert (read["currency"], read["tuition_annual"]) == ("SDG", "450000.00")
    assert read["summary"] == {
        "rows": 2,
        "with_problems": 1,
        "with_notes": 0,
        "on_file": 0,
        "opened": 0,
        "refused": 0,
        "left": 1,
    }
    assert read["flagged"] == [
        {
            "row_no": 3,
            "name_ar": "",
            "university_no": "U-2026-0042",
            "current_semester": None,
            "problems": [{"code": "NAME_REQUIRED", "message": "«اسم الطالب» فارغ."}],
            "notes": [],
            "outcome": "",
            "outcome_label": "",
            "student_id": None,
            "system_no": None,
            "refusal": None,
        }
    ]
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_a_list_with_a_part_of_its_form_missing_is_not_read(
    registrar: User, program: Program, year: AcademicYear, first_term: Term, client_for: ClientFor
) -> None:
    sent = form(program, year)
    del sent["tuition_annual"]

    response = client_for(registrar).post(ROSTERS, sent, format="multipart")

    assert response.status_code == 400, response.content
    assert "tuition_annual" in response.json()["field_errors"]
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_a_refused_list_answers_with_the_reason(
    registrar: User, program: Program, year: AcademicYear, client_for: ClientFor
) -> None:
    # No registration fee for the year.
    response = client_for(registrar).post(ROSTERS, form(program, year), format="multipart")

    assert response.status_code == 409, response.content
    assert response.json()["code"] == "REGISTRATION_FEE_NOT_SET"
    assert not Roster.objects.exists()


@pytest.mark.django_db
def test_posting_answers_with_the_posted_list_and_who_was_left_as_they_were(
    registrar: User, program: Program, year: AcademicYear, first_term: Term, client_for: ClientFor
) -> None:
    on_file = admit(registrar, program, year, university_no="U-2026-0042")
    roster = upload(registrar, program, year)
    client = client_for(registrar)

    response = client.post(f"{ROSTERS}{roster.pk}/post/")

    assert response.status_code == 200, response.content
    read = response.json()
    assert (read["status"], read["posted_by"]) == ("posted", registrar.full_name)
    assert read["summary"]["opened"] == 2
    assert [
        (row["row_no"], row["outcome"], row["student_id"], row["system_no"])
        for row in read["flagged"]
    ] == [(3, "on_file", on_file.pk, on_file.system_no)]
    again = client.post(f"{ROSTERS}{roster.pk}/post/")
    assert (again.status_code, again.json()["code"]) == (409, "ROSTER_POSTED")
    listed = client.get(ROSTERS).json()
    assert [(row["id"], row["status"]) for row in listed] == [(roster.pk, "posted")]
    assert client.get(f"{ROSTERS}{roster.pk}/").json()["summary"]["opened"] == 2


@pytest.mark.django_db
def test_a_list_of_another_department_is_not_there_for_a_registrar(
    chief: User,
    registrar: User,
    ba_program: Program,
    year: AcademicYear,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    roster = upload(chief, ba_program, year)
    client = client_for(registrar)

    assert client.get(ROSTERS).json() == []
    assert client.get(f"{ROSTERS}{roster.pk}/").status_code == 404
    posting = client.post(f"{ROSTERS}{roster.pk}/post/")
    assert (posting.status_code, posting.json()["code"]) == (409, "ROSTER_NOT_FOUND")
    assert not Student.objects.exists()


@pytest.mark.django_db
def test_an_accountant_reaches_none_of_it(
    registrar: User,
    accountant: User,
    program: Program,
    year: AcademicYear,
    first_term: Term,
    client_for: ClientFor,
) -> None:
    roster = upload(registrar, program, year)
    client = client_for(accountant)

    assert client.get(f"{ROSTERS}template/").status_code == 403
    assert client.get(ROSTERS).status_code == 403
    assert client.get(f"{ROSTERS}{roster.pk}/").status_code == 403
    assert client.post(ROSTERS, form(program, year), format="multipart").status_code == 403
    assert client.post(f"{ROSTERS}{roster.pk}/post/").status_code == 403
    assert not Student.objects.exists()
    assert services.summary(roster).left == 3
