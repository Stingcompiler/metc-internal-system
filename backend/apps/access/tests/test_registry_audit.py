"""The chief registrar reads what the registry office did, and nothing else."""

from datetime import UTC, datetime, timedelta

import pytest

from apps.access.models import Role
from apps.audit import services as audit
from apps.audit.models import AuditEvent
from apps.identity.models import User
from conftest import Assign, ClientFor, MakeUser

AUDIT = "/api/v1/audit/registry/"


def did(actor: User | None, summary: str, *, at: datetime | None = None) -> AuditEvent:
    if at is None:
        return audit.record(actor=actor, action="test.done", summary=summary)
    # The trail refuses UPDATE, so an older event is written with its time.
    return AuditEvent.objects.create(actor=actor, action="test.done", summary=summary, at=at)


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
    did(registrar, "قيّد طالباً")
    did(chief, "فتح عاماً")
    did(accountant, "حصّل إذناً")
    did(admin, "أنشأ حساباً")
    did(None, "أنهى النظام تكليفاً")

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
    did(chief, "فتح عاماً")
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
    did(mover, "وهو محاسب", at=now - timedelta(days=30))
    did(mover, "وهو مسجل", at=now - timedelta(days=15))
    did(mover, "بعد انتهاء دوره", at=now - timedelta(days=5))

    answer = client_for(chief).get(AUDIT)

    assert [row["summary"] for row in answer.json()["results"]] == ["وهو مسجل"]
