"""Following certificates (plan §7): each office tracks the same request, and every number opens
the requests that make it up, within what that office reads."""

from datetime import datetime

import pytest
from django.utils import timezone

from apps.certificates import services as certificates
from apps.certificates.models import CertificateRequest, CertificateTransition
from apps.certificates.tests.test_academic import cleared_for, decide, refer
from apps.certificates.tests.test_requests import REQUESTS, key, submit
from apps.college.models import CertificateKind
from apps.identity.models import User
from apps.reports import services
from apps.students.models import Enrollment
from conftest import ClientFor, MakeUser

REPORT = "/api/v1/reports/certificates/"


def counts(report: list[services.StatusCount]) -> dict[str, int]:
    return {row.status: row.count for row in report if row.count}


def sent_to_finance(registrar: User, request: CertificateRequest) -> CertificateRequest:
    return certificates.refer_to_finance(
        actor=registrar, request_id=request.pk, version=request.version, attempt_key=key()
    )


@pytest.mark.django_db
def test_every_status_is_counted_in_the_order_of_the_path_with_who_it_waits_on(
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    sent_to_finance(registrar, submit(registrar, enrollment, transcript))
    submit(registrar, enrollment, graduation)

    report = services.certificate_tracking(registrar)

    assert [row.status for row in report] == list(CertificateRequest.Status.values)
    assert counts(report) == {"submitted": 1, "finance_review": 1}
    waiting = {row.status: (row.waits_on, row.waits_on_label) for row in report}
    assert waiting["submitted"] == ("registry", "التسجيل")
    assert waiting["finance_review"] == ("finance", "المالية")
    assert waiting["delivered"] == ("", "")


@pytest.mark.django_db
def test_an_office_counts_only_the_requests_it_reads(
    registrar: User,
    ba_registrar: User,
    chief: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    submit(registrar, enrollment, transcript)
    submit(chief, ba_enrollment, transcript)

    assert counts(services.certificate_tracking(registrar)) == {"submitted": 1}
    assert counts(services.certificate_tracking(ba_registrar)) == {"submitted": 1}
    assert counts(services.certificate_tracking(chief)) == {"submitted": 2}


@pytest.mark.django_db
def test_academic_affairs_counts_only_what_was_referred_to_it(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    refer(registrar, cleared_for(registrar, accountant, enrollment, transcript))
    submit(registrar, enrollment, graduation)

    assert counts(services.certificate_tracking(academic)) == {"academic_review": 1}


@pytest.mark.django_db
def test_filtered_by_kind_and_department(
    chief: User,
    registrar: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    submit(registrar, enrollment, transcript)
    submit(registrar, enrollment, graduation)
    submit(chief, ba_enrollment, transcript)
    it = enrollment.program.department_id

    assert counts(services.certificate_tracking(chief, kind_id=transcript.pk)) == {"submitted": 2}
    assert counts(services.certificate_tracking(chief, department_id=it)) == {"submitted": 2}
    both = services.certificate_tracking(chief, kind_id=transcript.pk, department_id=it)
    assert counts(both) == {"submitted": 1}


@pytest.mark.django_db
def test_the_oldest_in_each_status_is_dated_from_when_it_came_into_it(
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    older = sent_to_finance(registrar, submit(registrar, enrollment, transcript))
    sent_to_finance(registrar, submit(registrar, enrollment, graduation))
    arrived = CertificateTransition.objects.get(request=older, to_status="finance_review").at

    report = {row.status: row for row in services.certificate_tracking(registrar)}

    assert report["finance_review"].oldest_since == arrived
    assert report["submitted"].oldest_since is None


@pytest.mark.django_db
def test_one_who_reads_no_certificates_is_refused(
    client_for: ClientFor, make_user: MakeUser, registrar: User
) -> None:
    nobody = make_user("بلا دور")

    assert client_for(nobody).get(REPORT).status_code == 403
    assert client_for(registrar).get(REPORT).status_code == 200


@pytest.mark.django_db
def test_over_http_with_the_filters_and_the_time_it_was_taken(
    client_for: ClientFor,
    registrar: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    submit(registrar, enrollment, transcript)
    submit(registrar, enrollment, graduation)
    before = timezone.now()

    response = client_for(registrar).get(REPORT, {"kind": str(transcript.pk), "department": "x"})

    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["kind"], body["department"]) == (transcript.pk, None)
    assert datetime.fromisoformat(body["extracted_at"]) >= before
    submitted = next(row for row in body["statuses"] if row["status"] == "submitted")
    assert (submitted["count"], submitted["status_label"], submitted["waits_on_label"]) == (
        1,
        "قيد إعداد المسجل",
        "التسجيل",
    )


# The list each number opens.


@pytest.mark.django_db
def test_the_list_opens_by_kind_and_department(
    chief: User,
    registrar: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
    client_for: ClientFor,
) -> None:
    it_transcript = submit(registrar, enrollment, transcript)
    submit(registrar, enrollment, graduation)
    submit(chief, ba_enrollment, transcript)
    client = client_for(chief)

    both = client.get(
        REQUESTS, {"kind": transcript.pk, "department": enrollment.program.department_id}
    )

    assert [row["id"] for row in both.json()["results"]] == [it_transcript.pk]


@pytest.mark.django_db
def test_the_list_puts_the_longest_waiting_first_and_says_since_when(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
    client_for: ClientFor,
) -> None:
    first = refer(registrar, cleared_for(registrar, accountant, enrollment, transcript))
    second = refer(registrar, cleared_for(registrar, accountant, enrollment, graduation))
    client = client_for(academic)
    wanted = {"status": "academic_review"}

    latest = client.get(REQUESTS, wanted).json()["results"]
    waiting = client.get(REQUESTS, {**wanted, "order": "waiting"}).json()["results"]

    assert [row["id"] for row in latest] == [second.pk, first.pk]
    assert [row["id"] for row in waiting] == [first.pk, second.pk]
    arrived = CertificateTransition.objects.get(request=first, to_status="academic_review").at
    assert (
        waiting[0]["waiting_since"] == client.get(f"{REQUESTS}{first.pk}/").json()["waiting_since"]
    )
    assert datetime.fromisoformat(waiting[0]["waiting_since"]) == arrived

    # Sent back and referred again, a request is dated from its latest arrival, not its first.
    decide(academic, first, "incomplete", reason="ينقص كشف الفصل الثاني")
    refer(registrar, CertificateRequest.objects.get(pk=first.pk), version=first.version)
    again = client.get(REQUESTS, {**wanted, "order": "waiting"}).json()["results"]
    assert [row["id"] for row in again] == [second.pk, first.pk]
