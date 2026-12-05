"""Academic affairs' report (plan §7): its decisions by kind of certificate and department,
and every request it sent back, with what it asked for and when. Each count opens its requests."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.certificates.models import CertificateRequest
from apps.certificates.tests.test_academic import cleared_for, decide, refer
from apps.certificates.tests.test_requests import REQUESTS
from apps.college.models import CertificateKind
from apps.identity.models import User
from apps.reports import services
from apps.students.models import Enrollment
from conftest import ClientFor, MakeUser

REPORT = "/api/v1/reports/certificate-decisions/"


def referred(
    registrar: User, finance: User, enrollment: Enrollment, kind: CertificateKind
) -> CertificateRequest:
    return refer(registrar, cleared_for(registrar, finance, enrollment, kind))


def again(registrar: User, request: CertificateRequest) -> CertificateRequest:
    """Completed by the registrar and referred back to academic affairs."""
    now = CertificateRequest.objects.get(pk=request.pk)
    return refer(registrar, now, version=now.version)


def table(found: services.Decisions) -> list[tuple[str, str, int, int, int]]:
    return [
        (row.kind_name, row.department_name, row.eligible, row.incomplete, row.ineligible)
        for row in found.counts
    ]


@pytest.mark.django_db
def test_decisions_are_counted_by_kind_and_department_once_per_request(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    twice = referred(registrar, accountant, enrollment, transcript)
    decide(academic, twice, "incomplete", reason="ينقص كشف الفصل الثاني")
    twice = again(registrar, twice)
    decide(academic, twice, "incomplete", reason="الاسم بالإنجليزية لا يطابق الجواز")
    decide(academic, again(registrar, twice), "eligible")
    closed = referred(registrar, accountant, enrollment, graduation)
    decide(academic, closed, "ineligible", reason="لم يستوف متطلبات التخرج")

    found = services.academic_decisions(academic)

    it = enrollment.program.department.name
    # Returned twice and then found eligible: one returned request, and one eligible.
    assert table(found) == [
        (graduation.name, it, 0, 0, 1),
        (transcript.name, it, 1, 1, 0),
    ]


@pytest.mark.django_db
def test_every_return_is_listed_with_its_reason_and_day_the_latest_first(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    request = referred(registrar, accountant, enrollment, transcript)
    decide(academic, request, "incomplete", reason="ينقص كشف الفصل الثاني")
    request = again(registrar, request)
    decide(academic, request, "incomplete", reason="الاسم بالإنجليزية لا يطابق الجواز")

    found = services.academic_decisions(academic)

    assert [(one.number, one.reason, one.status) for one in found.returns] == [
        (request.number, "الاسم بالإنجليزية لا يطابق الجواز", "returned_to_registrar"),
        (request.number, "ينقص كشف الفصل الثاني", "returned_to_registrar"),
    ]
    assert found.returns[0].at > found.returns[1].at
    assert found.returns[0].status_label == "أُعيد للاستكمال"
    assert (found.returns[0].name_ar, found.returns[0].kind_name) == (
        request.name_ar,
        transcript.name,
    )
    assert found.returns_total == 2


@pytest.mark.django_db
def test_the_returns_listed_stop_at_a_limit_and_say_how_many_there_were(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(services, "RETURNS_SHOWN", 1)
    request = referred(registrar, accountant, enrollment, transcript)
    decide(academic, request, "incomplete", reason="الأول")
    decide(academic, again(registrar, request), "incomplete", reason="الثاني")

    found = services.academic_decisions(academic)

    assert [one.reason for one in found.returns] == ["الثاني"]
    assert found.returns_total == 2


@pytest.mark.django_db
def test_an_office_sees_the_decisions_on_what_it_reads(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    academic: User,
    chief: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    decide(academic, referred(registrar, accountant, enrollment, transcript), "eligible")
    decide(academic, referred(ba_registrar, finance_manager, ba_enrollment, transcript), "eligible")

    def departments(user: User) -> list[str]:
        return [row.department_name for row in services.academic_decisions(user).counts]

    it, ba = enrollment.program.department.name, ba_enrollment.program.department.name
    assert departments(registrar) == [it]
    assert departments(ba_registrar) == [ba]
    assert sorted(departments(chief)) == sorted([it, ba])
    assert sorted(departments(academic)) == sorted([it, ba])


@pytest.mark.django_db
def test_filtered_by_kind_department_and_the_days_of_the_decisions(
    chief: User,
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    academic: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
) -> None:
    decide(academic, referred(registrar, accountant, enrollment, transcript), "eligible")
    decide(academic, referred(registrar, accountant, enrollment, graduation), "eligible")
    decide(academic, referred(ba_registrar, finance_manager, ba_enrollment, transcript), "eligible")
    it = enrollment.program.department_id
    today = timezone.localdate()

    def total(**filters: object) -> int:
        found = services.academic_decisions(chief, **filters)  # type: ignore[arg-type]
        return sum(row.eligible for row in found.counts)

    assert total() == 3
    assert total(kind_id=transcript.pk) == 2
    assert total(department_id=it) == 2
    assert total(kind_id=transcript.pk, department_id=it) == 1
    assert total(since=today, until=today) == 3
    assert total(until=today - timedelta(days=1)) == 0
    assert total(since=today + timedelta(days=1)) == 0


@pytest.mark.django_db
def test_over_http_with_its_filters_and_refused_to_one_who_reads_no_certificates(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    client_for: ClientFor,
    make_user: MakeUser,
) -> None:
    request = referred(registrar, accountant, enrollment, transcript)
    decide(academic, request, "incomplete", reason="ينقص كشف الفصل الثاني")
    today = timezone.localdate().isoformat()

    response = client_for(academic).get(
        REPORT, {"kind": str(transcript.pk), "from": today, "to": "not-a-day"}
    )

    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["kind"], body["department"], body["since"], body["until"]) == (
        transcript.pk,
        None,
        today,
        None,
    )
    assert body["counts"][0]["incomplete"] == 1
    assert body["returns"][0]["reason"] == "ينقص كشف الفصل الثاني"
    assert body["returns"][0]["request"] == request.pk
    assert body["returns_total"] == 1
    assert client_for(make_user("بلا دور")).get(REPORT).status_code == 403


@pytest.mark.django_db
def test_each_count_opens_the_requests_decided_that_way_whatever_they_are_now(
    registrar: User,
    accountant: User,
    academic: User,
    enrollment: Enrollment,
    transcript: CertificateKind,
    graduation: CertificateKind,
    client_for: ClientFor,
) -> None:
    returned = referred(registrar, accountant, enrollment, transcript)
    decide(academic, returned, "incomplete", reason="ينقص كشف الفصل الثاني")
    again(registrar, returned)  # Now back with academic affairs, and still counted as returned.
    eligible = referred(registrar, accountant, enrollment, graduation)
    decide(academic, eligible, "eligible")
    client = client_for(academic)
    today = timezone.localdate()

    def opened(**filters: str) -> list[int]:
        return [row["id"] for row in client.get(REQUESTS, filters).json()["results"]]

    assert opened(decision="incomplete") == [returned.pk]
    assert opened(decision="eligible") == [eligible.pk]
    assert opened(decision="ineligible") == []
    assert opened(decision="incomplete", decided_from=today.isoformat()) == [returned.pk]
    yesterday = (today - timedelta(days=1)).isoformat()
    assert opened(decision="incomplete", decided_to=yesterday) == []
    tomorrow = (today + timedelta(days=1)).isoformat()
    assert opened(decision="incomplete", decided_from=tomorrow) == []
    # An outcome that is not one of the three is no filter.
    assert sorted(opened(decision="maybe")) == sorted([returned.pk, eligible.pk])
