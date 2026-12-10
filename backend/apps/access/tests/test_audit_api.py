"""The chief registrar reads what the registry office did, and nothing else."""

from datetime import UTC, datetime, timedelta

import pytest

from apps.access.models import Role
from apps.audit import services as audit
from apps.audit.models import AuditEvent
from apps.identity.models import User
from conftest import Assign, ClientFor, MakeUser

AUDIT = "/api/v1/audit/registry/"


def did(actor: User | None, summary: str, *, action: str, at: datetime | None = None) -> AuditEvent:
    if at is None:
        return audit.record(actor=actor, action=action, summary=summary)
    # The trail refuses UPDATE, so an older event is written with its time.
    return AuditEvent.objects.create(actor=actor, action=action, summary=summary, at=at)


@pytest.fixture
def chief(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("كبير المسجلين", email="chief@example.com")
    assign(user, Role.CHIEF_REGISTRAR)
    return user


@pytest.mark.django_db
def test_the_chief_registrar_reads_what_the_registry_office_did(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    registrar = make_user("مسجل التقانة")
    assign(registrar, Role.REGISTRAR)
    accountant = make_user("محاسب")
    assign(accountant, Role.ACCOUNTANT)
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    did(registrar, "قيّد طالباً", action="students.registration.open")
    did(chief, "فتح عاماً", action="college.year.open")
    did(accountant, "حصّل إذناً", action="payments.collect")
    did(admin, "أنشأ حساباً", action="access.account_created")
    did(None, "أنهى النظام تكليفاً", action="access.assignment_expired")

    answer = client_for(chief).get(AUDIT)

    assert answer.status_code == 200
    rows = answer.json()["results"]
    assert [row["summary"] for row in rows] == ["فتح عاماً", "قيّد طالباً"]
    assert rows[1]["actor"] == {"id": registrar.pk, "full_name": "مسجل التقانة"}
    assert set(rows[0]) == {"id", "at", "action", "summary", "actor"}

    found = client_for(chief).get(AUDIT, {"search": "التقانة"})
    assert [row["summary"] for row in found.json()["results"]] == ["قيّد طالباً"]


@pytest.mark.django_db
def test_only_the_chief_registrar_reads_the_registry_audit(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    did(chief, "فتح عاماً", action="college.year.open")
    for role in (
        Role.REGISTRAR,
        Role.FINANCE_MANAGER,
        Role.ACCOUNTANT,
        Role.SYSTEM_ADMIN,
        Role.ROLE_APPROVER,
        Role.REVIEWER,
    ):
        outsider = make_user(f"موظف {role}")
        assign(outsider, role)
        refused = client_for(outsider).get(AUDIT)
        assert refused.status_code == 403, role
        assert refused.json()["code"] == "ROLE_REQUIRED"
        assert "فتح عاماً" not in refused.content.decode()


@pytest.mark.django_db
def test_what_someone_did_outside_the_registry_role_stays_out(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    now = datetime.now(tz=UTC)
    mover = make_user("موظف انتقل")
    # An accountant last month, a registrar for one week after that, nothing since.
    assign(
        mover, Role.ACCOUNTANT, starts_at=now - timedelta(days=40), ends_at=now - timedelta(days=20)
    )
    assign(
        mover, Role.REGISTRAR, starts_at=now - timedelta(days=20), ends_at=now - timedelta(days=13)
    )
    did(mover, "وهو محاسب", action="students.registration.open", at=now - timedelta(days=30))
    did(mover, "وهو مسجل", action="students.registration.open", at=now - timedelta(days=15))
    did(mover, "بعد انتهاء دوره", action="students.registration.open", at=now - timedelta(days=5))

    answer = client_for(chief).get(AUDIT)

    assert [row["summary"] for row in answer.json()["results"]] == ["وهو مسجل"]


FINANCE = "/api/v1/audit/finance/"
ACCESS = "/api/v1/audit/access/"


def summaries(answer) -> list[str]:  # type: ignore[no-untyped-def]
    assert answer.status_code == 200
    return [row["summary"] for row in answer.json()["results"]]


@pytest.mark.django_db
def test_the_finance_manager_reads_what_the_finance_office_did(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    manager = make_user("المدير المالي")
    assign(manager, Role.FINANCE_MANAGER)
    accountant = make_user("محاسب")
    assign(accountant, Role.ACCOUNTANT)
    keeper = make_user("موظف الخزينة")
    assign(keeper, Role.TREASURY_OPERATOR)
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    did(accountant, "حصّل إذناً", action="payments.collect")
    did(keeper, "فتح الخزينة", action="treasury.session.open")
    did(manager, "طابق حساباً", action="treasury.bank.reconcile")
    did(chief, "فتح عاماً", action="college.year.open")
    did(admin, "أنشأ حساباً", action="access.account_created")
    did(None, "أنهى النظام تكليفاً", action="access.assignment_expired")

    assert summaries(client_for(manager).get(FINANCE)) == [
        "طابق حساباً",
        "فتح الخزينة",
        "حصّل إذناً",
    ]
    assert summaries(client_for(manager).get(FINANCE, {"search": "الخزينة"})) == ["فتح الخزينة"]
    # Each office keeps to its own.
    assert summaries(client_for(chief).get(AUDIT)) == ["فتح عاماً"]


@pytest.mark.django_db
def test_the_finance_manager_reads_the_box_closing_on_its_own_and_no_other_work_of_the_system(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    manager = make_user("المدير المالي")
    assign(manager, Role.FINANCE_MANAGER)
    did(None, "أُقفلت الخزينة تلقائياً", action="treasury.session.close_automatically")
    did(None, "أنهى النظام تكليفاً", action="access.assignment_expired")
    did(None, "عمل آخر للنظام في الخزينة", action="treasury.session.other")

    answer = client_for(manager).get(FINANCE)

    assert summaries(answer) == ["أُقفلت الخزينة تلقائياً"]
    assert answer.json()["results"][0]["actor"] is None
    # It is the finance office's box: the registry's log does not tell it.
    assert summaries(client_for(chief).get(AUDIT)) == []


@pytest.mark.django_db
def test_the_administrator_reads_accounts_and_roles_and_nothing_of_the_offices(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    admin = make_user("مدير النظام")
    assign(admin, Role.SYSTEM_ADMIN)
    accountant = make_user("محاسب")
    assign(accountant, Role.ACCOUNTANT)
    did(admin, "أنشأ حساباً", action="access.account_created")
    did(chief, "اعتمد منح دور", action="access.grant_approved")
    did(accountant, "فعّل المصادقة الثنائية", action="auth.mfa_enabled")
    did(None, "أنهى النظام تكليفاً", action="access.assignment_expired")
    did(chief, "قيّد طالباً", action="students.registration.open")
    did(accountant, "حصّل إذناً", action="payments.collect")
    # A name that only starts like the administrator's namespaces is not in them.
    did(admin, "خارج الباب", action="accessories.done")

    answer = client_for(admin).get(ACCESS)

    assert summaries(answer) == [
        "أنهى النظام تكليفاً",
        "فعّل المصادقة الثنائية",
        "اعتمد منح دور",
        "أنشأ حساباً",
    ]
    assert answer.json()["results"][0]["actor"] is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url", "reader"),
    [(FINANCE, Role.FINANCE_MANAGER), (ACCESS, Role.SYSTEM_ADMIN)],
)
def test_each_audit_trail_answers_its_one_reader(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, url: str, reader: str
) -> None:
    did(None, "حدث سري", action="access.bootstrap")
    for role in Role.values:
        person = make_user(f"موظف {role}")
        assign(person, role)
        answer = client_for(person).get(url)
        if role == reader:
            assert answer.status_code == 200, role
            continue
        assert answer.status_code == 403, role
        assert answer.json()["code"] == "ROLE_REQUIRED"
        assert "حدث سري" not in answer.content.decode()


@pytest.mark.django_db
def test_someone_in_both_offices_shows_in_each_only_with_its_work(
    client_for: ClientFor, make_user: MakeUser, assign: Assign, chief: User
) -> None:
    """F-076: a log went by who acted, so one person's work in both offices showed in both."""
    manager = make_user("المدير المالي")
    assign(manager, Role.FINANCE_MANAGER)
    both = make_user("موظف المكتبين")
    assign(both, Role.REGISTRAR)
    assign(both, Role.ACCOUNTANT)
    did(both, "فتح ملف طالب", action="students.student.admit")
    did(both, "أصدر إذناً", action="permits.issue")
    did(both, "حصّل إذناً", action="payments.collect")
    did(both, "أودع الخزينة في البنك", action="treasury.deposit")
    did(both, "صرف طلب صرف", action="expenses.request.pay")
    did(both, "غيّر كلمة مروره", action="access.password_changed")
    did(both, "فعّل المصادقة الثنائية", action="auth.mfa_enabled")

    assert summaries(client_for(chief).get(AUDIT)) == ["أصدر إذناً", "فتح ملف طالب"]
    assert summaries(client_for(manager).get(FINANCE)) == [
        "صرف طلب صرف",
        "أودع الخزينة في البنك",
        "حصّل إذناً",
    ]
