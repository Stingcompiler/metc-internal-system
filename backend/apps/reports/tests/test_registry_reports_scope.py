"""Who reads the registry's reports (plan §7, F-080): the registry office, each within the
departments its registry role covers. Finance reads student files to collect, not to report
on the registry's work, and academic affairs' decisions go to academic affairs and the registry.
Finance keeps its own reports and certificate tracking."""

import pytest
from django.urls import reverse

from apps.access.models import Role
from apps.certificates.tests.test_academic import decide
from apps.college.models import AcademicYear, CertificateKind, Department, Program
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.reports import services
from apps.reports.tests.test_decisions import referred
from apps.students.models import Enrollment
from apps.students.tests.conftest import admit
from conftest import Assign, ClientFor, MakeUser

REGISTRY_REPORTS = (
    "report-students",
    "report-student-registrations",
    "report-moves",
    "report-status-changes",
    "report-status-change-decisions",
    "report-awaiting-payment",
    "report-permits",
    "report-permits-list",
    "report-permits-excluded",
    "report-pending-documents",
    "report-graduates",
    "report-graduates-list",
    "report-certificate-decisions",
)


@pytest.mark.django_db
@pytest.mark.parametrize("role", [Role.FINANCE_MANAGER, Role.ACCOUNTANT])
def test_finance_is_refused_every_registry_report(
    role: str,
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    client_for: ClientFor,
) -> None:
    user = make_user("من المالية")
    assign(user, role, it_department if role == Role.ACCOUNTANT else None)
    client = client_for(user)

    for name in REGISTRY_REPORTS:
        answer = client.get(reverse(f"v1:{name}"))
        assert answer.status_code == 403, name
        assert answer.json()["code"] == "ROLE_REQUIRED", name

    # What is finance's stays finance's: its reports and certificate tracking.
    assert client.get(reverse("v1:report-arrears")).status_code == 200
    assert client.get(reverse("v1:report-certificates")).status_code == 200


@pytest.fixture
def both_offices(
    make_user: MakeUser,
    assign: Assign,
    it_department: Department,
    business_department: Department,
) -> User:
    """A registrar of information technology who is also the accountant of business."""
    user = make_user("مسجل ومحاسب")
    assign(user, Role.REGISTRAR, it_department)
    assign(user, Role.ACCOUNTANT, business_department)
    return user


@pytest.mark.django_db
def test_a_registrar_who_is_also_an_accountant_reports_on_the_registry_departments_only(
    both_offices: User,
    registrar: User,
    chief: User,
    program: Program,
    ba_program: Program,
    year: AcademicYear,
) -> None:
    admit(registrar, program, year, docs_complete=False, docs_note="أصل الشهادة")
    admit(
        chief,
        ba_program,
        year,
        id_document_no="119-0000-0077",
        docs_complete=False,
        docs_note="صورة الجواز",
    )

    found = services.pending_documents(both_offices)

    # Reading the business files to collect does not put them in the registry's reports.
    assert [one.program.department.code for one in found] == ["IT"]
    assert services.pending_documents(chief).count() == 2


@pytest.mark.django_db
def test_academic_decisions_reach_the_registry_and_academic_affairs_not_finance(
    both_offices: User,
    registrar: User,
    ba_registrar: User,
    accountant: User,
    finance_manager: User,
    academic: User,
    enrollment: Enrollment,
    ba_enrollment: Enrollment,
    transcript: CertificateKind,
) -> None:
    decide(academic, referred(registrar, accountant, enrollment, transcript), "eligible")
    decide(academic, referred(ba_registrar, finance_manager, ba_enrollment, transcript), "eligible")

    def departments(user: User) -> list[str]:
        return [row.department_name for row in services.academic_decisions(user).counts]

    assert departments(both_offices) == [enrollment.program.department.name]
    for finance in (finance_manager, accountant):
        with pytest.raises(NotAllowed):
            services.academic_decisions(finance)
        # Finance still follows each request, which it clears.
        assert sum(row.count for row in services.certificate_tracking(finance)) > 0
