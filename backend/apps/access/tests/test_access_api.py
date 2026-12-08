import pytest
from rest_framework.test import APIClient

from apps.access import policy
from apps.access.models import Role, RoleAssignment, RoleGrantRequest
from apps.audit.models import AuditEvent
from apps.college.models import Department
from apps.identity.models import User
from conftest import Assign, ClientFor, MakeUser

GRANTS = "/api/v1/access/grant-requests/"
ASSIGNMENTS = "/api/v1/access/assignments/"


@pytest.fixture
def admin(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("مدير النظام")
    assign(user, Role.SYSTEM_ADMIN)
    return user


@pytest.fixture
def approver(make_user: MakeUser, assign: Assign) -> User:
    user = make_user("معتمِد الأدوار")
    assign(user, Role.ROLE_APPROVER)
    return user


def request_registrar(client: APIClient, target: User, department: Department | None = None):  # type: ignore[no-untyped-def]
    payload = {"target_user_id": target.pk, "role": "registrar", "reason": "توزيع"}
    if department is not None:
        payload["department_id"] = department.pk
    return client.post(GRANTS, payload, format="json")


@pytest.mark.django_db
def test_a_role_is_granted_over_http_by_two_different_people(
    client_for: ClientFor,
    admin: User,
    approver: User,
    make_user: MakeUser,
    it_department: Department,
) -> None:
    clerk = make_user("مسجل القسم")

    created = request_registrar(client_for(admin), clerk, it_department)
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "pending"
    assert body["status_label"] == "بانتظار الاعتماد"
    assert body["role_label"] == "مسجل القسم"
    assert body["target_user"] == {"id": clerk.pk, "full_name": "مسجل القسم"}
    assert body["department"] == {"id": it_department.pk, "code": "IT", "name": "تقانة المعلومات"}

    approved = client_for(approver).post(f"{GRANTS}{body['id']}/approve/")

    assert approved.status_code == 200
    assert approved.json()["is_open"] is True
    assert policy.has_role(clerk, Role.REGISTRAR, department=it_department)
    me = client_for(clerk).get("/api/v1/auth/me/").json()
    assert [(role["role"], role["department"]["code"]) for role in me["roles"]] == [
        ("registrar", "IT")
    ]
    assert list(AuditEvent.objects.order_by("id").values_list("action", flat=True)) == [
        "access.grant_requested",
        "access.grant_approved",
    ]


@pytest.mark.django_db
def test_self_approval_is_refused_over_http(
    client_for: ClientFor, admin: User, approver: User
) -> None:
    created = client_for(admin).post(
        GRANTS,
        {"target_user_id": approver.pk, "role": "reviewer", "reason": "مراجعة"},
        format="json",
    )

    response = client_for(approver).post(f"{GRANTS}{created.json()['id']}/approve/")

    assert response.status_code == 403
    assert response.json()["code"] == "SELF_APPROVAL"
    assert not policy.has_role(approver, Role.REVIEWER)


@pytest.mark.django_db
def test_an_attempt_to_approve_a_role_for_oneself_is_refused_and_recorded(
    client_for: ClientFor, admin: User, approver: User
) -> None:
    """Plan §14: "the server refuses it and records the attempt"."""
    created = client_for(admin).post(
        GRANTS,
        {"target_user_id": approver.pk, "role": "reviewer", "reason": "مراجعة"},
        format="json",
    )

    response = client_for(approver).post(f"{GRANTS}{created.json()['id']}/approve/")

    assert response.status_code == 403
    attempt = AuditEvent.objects.get(action="access.grant_self_approval_refused")
    assert attempt.actor == approver
    assert attempt.object_id == str(created.json()["id"])
    assert attempt.data == {"role": "reviewer"}
    # The request is as it was: still waiting for someone else.
    assert RoleGrantRequest.objects.get(pk=created.json()["id"]).status == "pending"
    assert not policy.has_role(approver, Role.REVIEWER)


@pytest.mark.django_db
def test_losing_the_role_stops_the_next_command_with_the_same_token(
    client_for: ClientFor, admin: User, make_user: MakeUser, assign: Assign
) -> None:
    chief, one, two = make_user("كبير المسجلين"), make_user("مسجل أول"), make_user("مسجل ثانٍ")
    held = assign(chief, Role.CHIEF_REGISTRAR)
    admin_client, chief_client = client_for(admin), client_for(chief)
    first = request_registrar(admin_client, one).json()["id"]
    second = request_registrar(admin_client, two).json()["id"]
    assert chief_client.post(f"{GRANTS}{first}/approve/").status_code == 200

    revoked = admin_client.post(
        f"{ASSIGNMENTS}{held.pk}/revoke/", {"reason": "انتهاء التكليف"}, format="json"
    )
    assert revoked.status_code == 200
    assert revoked.json()["is_open"] is False

    refused = chief_client.post(f"{GRANTS}{second}/approve/")
    assert refused.status_code == 403
    assert refused.json()["code"] == "CANNOT_DECIDE_GRANT"
    assert not RoleAssignment.objects.filter(user=two).exists()


@pytest.mark.django_db
def test_each_person_sees_only_the_requests_that_concern_them(
    client_for: ClientFor, admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    chief, clerk, cashier, stranger = (
        make_user("كبير المسجلين"),
        make_user("مسجل"),
        make_user("محاسب"),
        make_user("غريب"),
    )
    assign(chief, Role.CHIEF_REGISTRAR)
    admin_client = client_for(admin)
    registrar_request = request_registrar(admin_client, clerk).json()["id"]
    accountant_request = admin_client.post(
        GRANTS,
        {"target_user_id": cashier.pk, "role": "accountant", "reason": "توزيع"},
        format="json",
    ).json()["id"]

    def seen(user: User) -> set[int]:
        return {row["id"] for row in client_for(user).get(GRANTS).json()["results"]}

    assert seen(admin) == seen(approver) == {registrar_request, accountant_request}
    assert seen(chief) == {registrar_request}, "An office manager sees own staff roles only."
    assert seen(clerk) == {registrar_request}, "A person sees requests about themselves."
    assert seen(cashier) == {accountant_request}
    assert seen(stranger) == set()

    pending = client_for(approver).get(GRANTS, {"status": "pending"}).json()
    assert pending["count"] == 2


@pytest.mark.django_db
def test_rejecting_cancelling_and_listing_assignments(
    client_for: ClientFor, admin: User, approver: User, make_user: MakeUser, assign: Assign
) -> None:
    clerk, other = make_user("مسجل"), make_user("آخر")
    assign(other, Role.REGISTRAR)
    admin_client = client_for(admin)
    to_reject = request_registrar(admin_client, clerk).json()["id"]

    no_note = client_for(approver).post(f"{GRANTS}{to_reject}/reject/", {}, format="json")
    rejected = client_for(approver).post(
        f"{GRANTS}{to_reject}/reject/", {"note": "لم يكتمل ملفه"}, format="json"
    )
    assert no_note.status_code == 400
    assert no_note.json()["field_errors"] == {"note": ["هذا الحقل مطلوب."]}
    assert rejected.json()["status"] == "rejected"

    to_cancel = request_registrar(admin_client, clerk).json()["id"]
    assert admin_client.post(f"{GRANTS}{to_cancel}/cancel/").json()["status"] == "cancelled"
    twice = admin_client.post(f"{GRANTS}{to_cancel}/cancel/")
    assert (twice.status_code, twice.json()["code"]) == (409, "GRANT_REQUEST_NOT_PENDING")
    assert twice.json()["current_state"] == {"status": "cancelled"}

    everyone = admin_client.get(ASSIGNMENTS, {"open": "true"}).json()
    assert everyone["count"] == 3
    mine = client_for(other).get(ASSIGNMENTS).json()
    assert [row["user"]["id"] for row in mine["results"]] == [other.pk]


@pytest.mark.django_db
def test_requests_for_people_or_departments_that_do_not_exist(
    client_for: ClientFor, admin: User
) -> None:
    client = client_for(admin)

    no_person = client.post(
        GRANTS, {"target_user_id": 999999, "role": "registrar", "reason": "س"}, format="json"
    )
    unknown_role = client.post(
        GRANTS, {"target_user_id": admin.pk, "role": "wizard", "reason": "س"}, format="json"
    )

    assert no_person.status_code == 404
    assert unknown_role.status_code == 400
    assert "role" in unknown_role.json()["field_errors"]


@pytest.mark.django_db
def test_every_access_endpoint_needs_a_signed_in_user(api: APIClient) -> None:
    assert api.get(GRANTS).status_code == 401
    assert api.post(GRANTS, {}, format="json").status_code == 401
    assert api.get(ASSIGNMENTS).status_code == 401
    assert api.post(f"{GRANTS}1/approve/").status_code == 401
    assert api.post(f"{ASSIGNMENTS}1/revoke/", {"reason": "س"}, format="json").status_code == 401
