"""The start-up import over HTTP: the template, an upload, and what each caller reaches."""

from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from apps.college.models import Program
from apps.identity.models import User
from apps.imports import template
from apps.imports.models import ImportBatch
from apps.imports.tests.conftest import good, workbook
from conftest import ClientFor

IMPORTS = "/api/v1/imports/"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sent(content: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile("سجلات.xlsx", content, content_type=XLSX)


def test_the_template_downloads_as_a_workbook(
    client_for: ClientFor, chief: User, finance_manager: User
) -> None:
    for someone in (chief, finance_manager):
        response = client_for(someone).get(f"{IMPORTS}template/")
        assert response.status_code == 200
        assert response["Content-Type"] == XLSX
        assert "attachment" in response["Content-Disposition"]
        assert template.GUIDE in load_workbook(BytesIO(response.content)).sheetnames


def test_a_registrar_reaches_none_of_the_import(
    client_for: ClientFor, chief: User, registrar: User, system: Program
) -> None:
    batch = client_for(chief).post(
        IMPORTS, {"file": sent(workbook(good())), "reference": "سجلات"}, format="multipart"
    )
    client = client_for(registrar)
    assert client.get(f"{IMPORTS}template/").status_code == 403
    assert client.get(IMPORTS).status_code == 403
    assert client.get(f"{IMPORTS}{batch.json()['id']}/").status_code == 403
    refused = client.post(
        IMPORTS, {"file": sent(workbook(good())), "reference": "سجلات"}, format="multipart"
    )
    assert refused.status_code == 403
    assert ImportBatch.objects.count() == 1


def test_uploading_returns_the_batch_with_its_summary_and_flagged_lines(
    client_for: ClientFor, chief: User, system: Program
) -> None:
    book = good()
    book["الطلاب"][1]["البرنامج"] = "الطب"
    response = client_for(chief).post(
        IMPORTS,
        {"file": sent(workbook(book)), "reference": "سجلات ٣٠ نوفمبر"},
        format="multipart",
    )

    assert response.status_code == 201, response.content
    body = response.json()
    assert (body["status"], body["status_label"]) == ("problems", "فيه أخطاء")
    assert (body["file_name"], body["reference"]) == ("سجلات.xlsx", "سجلات ٣٠ نوفمبر")
    assert body["summary"]["rows"] == {"students": 2, "charges": 2, "banks": 1, "cash": 1}
    assert body["summary"]["with_problems"] == 1
    [line] = body["flagged"]
    assert (line["sheet"], line["sheet_label"], line["row_no"], line["key"]) == (
        "students",
        "الطلاب",
        3,
        "OLD-002",
    )
    assert line["problems"][0]["code"] == "PROGRAM_NOT_FOUND"
    assert line["problems"][0]["column"] == "البرنامج"


def test_the_finance_manager_lists_and_opens_a_batch_but_does_not_upload(
    client_for: ClientFor, chief: User, finance_manager: User, system: Program
) -> None:
    made = client_for(chief).post(
        IMPORTS, {"file": sent(workbook(good())), "reference": "سجلات"}, format="multipart"
    )
    client = client_for(finance_manager)

    listed = client.get(IMPORTS)
    assert [batch["id"] for batch in listed.json()] == [made.json()["id"]]
    opened = client.get(f"{IMPORTS}{made.json()['id']}/")
    assert opened.status_code == 200
    assert opened.json()["status"] == "ready"
    refused = client.post(
        IMPORTS, {"file": sent(workbook(good())), "reference": "سجلات"}, format="multipart"
    )
    assert refused.status_code == 403


def test_an_unreadable_file_or_a_missing_reference_is_a_clear_400(
    client_for: ClientFor, chief: User
) -> None:
    client = client_for(chief)
    unreadable = client.post(
        IMPORTS, {"file": sent(b"not a workbook"), "reference": "سجلات"}, format="multipart"
    )
    assert unreadable.status_code == 400
    assert unreadable.json()["code"] == "FILE_UNREADABLE"
    no_reference = client.post(IMPORTS, {"file": sent(template.build())}, format="multipart")
    assert no_reference.status_code == 400
    assert not ImportBatch.objects.exists()


def test_a_batch_that_does_not_exist_is_404(client_for: ClientFor, chief: User) -> None:
    assert client_for(chief).get(f"{IMPORTS}999/").status_code == 404
