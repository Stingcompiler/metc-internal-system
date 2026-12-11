"""The dean's account over HTTP (FEATURE_DEAN_APPROVAL): the dean reads what is asked to be
paid and decides on the version in front of them. Off, the dean reaches none of it."""

from typing import Any

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.access import policy
from apps.expenses import services
from apps.expenses.models import ExpenseRequest, ExpenseType
from apps.expenses.tests.test_expense_requests import approve, submit
from apps.expenses.tests.test_expense_vouchers import box, pay  # noqa: F401 - fixture shared
from apps.identity.models import User
from apps.kernel.errors import NotAllowed
from apps.treasury.models import CashSession
from conftest import ClientFor, MakeUser

Status = ExpenseRequest.Status


@pytest.fixture
def on(settings: Any) -> None:
    settings.FEATURE_DEAN_APPROVAL = True


@pytest.fixture
def kind(finance_manager: User) -> ExpenseType:
    return services.add_expense_type(actor=finance_manager, name="صيانة المباني")


def decision_url(request: ExpenseRequest) -> str:
    return reverse("v1:expense-request-decision", kwargs={"pk": request.pk})


def body(request: ExpenseRequest, decision: str = "approved", **more: Any) -> dict[str, Any]:
    return {
        "version": request.version,
        "decision": decision,
        "attempt_key": f"http-decision-{request.pk:04d}-{decision}",
        **more,
    }


# Reading.


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_the_dean_reads_the_requests_and_the_decisions_on_them(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)
    client = client_for(dean)
    client.post(
        decision_url(request), body(request, "returned", reason="أرفقوا عرض سعر"), format="json"
    )

    listed = client.get(reverse("v1:expense-requests"))
    shown = client.get(reverse("v1:expense-request", kwargs={"pk": request.pk}))

    assert listed.status_code == 200, listed.content
    assert [row["number"] for row in listed.json()["results"]] == [request.number]
    assert shown.status_code == 200, shown.content
    decisions = shown.json()["decisions"]
    assert [(d["decision"], d["version"], d["reason"]) for d in decisions] == [
        ("returned", 1, "أرفقوا عرض سعر")
    ]
    assert decisions[0]["decided_by"] == dean.full_name
    assert decisions[0]["amount"] == "150000.00"
    assert decisions[0]["reference"].startswith("DA-")


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_the_dean_reads_the_voucher_of_what_they_approved(
    dean: User,
    keeper: User,
    kind: ExpenseType,
    client_for: ClientFor,
    box: CashSession,  # noqa: F811
) -> None:
    request = submit(keeper, kind)
    client = client_for(dean)
    client.post(decision_url(request), body(request), format="json")
    voucher = pay(keeper, ExpenseRequest.objects.get(pk=request.pk))

    listed = client.get(reverse("v1:expense-vouchers"))
    shown = client.get(reverse("v1:expense-voucher", kwargs={"pk": voucher.pk}))

    assert listed.status_code == 200, listed.content
    assert shown.status_code == 200, shown.content
    assert shown.json()["approval_reference"].startswith("DA-")


@pytest.mark.django_db
def test_the_dean_reads_nothing_while_the_add_on_is_off(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)
    client = client_for(dean)

    answers = [
        client.get(reverse("v1:expense-requests")),
        client.get(reverse("v1:expense-request", kwargs={"pk": request.pk})),
        client.get(reverse("v1:expense-vouchers")),
        client.post(decision_url(request), body(request), format="json"),
    ]

    assert [a.status_code for a in answers] == [403, 403, 403, 403]
    assert {a.json()["code"] for a in answers} == {"ROLE_REQUIRED"}


# Deciding.


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_the_dean_approves_over_http_and_a_lost_answer_is_sent_again(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)
    client = client_for(dean)

    first = client.post(decision_url(request), body(request), format="json")
    again = client.post(decision_url(request), body(request), format="json")

    assert first.status_code == 200, first.content
    assert again.status_code == 200, again.content
    assert first.json()["status"] == "approved"
    assert first.json()["approval_reference"] == first.json()["decisions"][0]["reference"]
    assert again.json()["decisions"] == first.json()["decisions"]


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_a_return_without_a_reason_is_refused_with_the_request_as_it_stands(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)

    answer = client_for(dean).post(decision_url(request), body(request, "returned"), format="json")

    assert answer.status_code == 400, answer.content
    assert answer.json()["code"] == "DECISION_REASON_REQUIRED"


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_a_decision_on_a_request_no_longer_waiting_is_refused(
    dean: User, finance_manager: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = approve(finance_manager, submit(keeper, kind))

    answer = client_for(dean).post(decision_url(request), body(request), format="json")

    assert answer.status_code == 409, answer.content
    assert answer.json()["code"] == "EXPENSE_REQUEST_NOT_AWAITING"


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_an_unknown_decision_is_refused_before_the_command(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)

    answer = client_for(dean).post(decision_url(request), body(request, "later"), format="json")

    assert answer.status_code == 400, answer.content
    assert ExpenseRequest.objects.get(pk=request.pk).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_a_missing_request_is_not_found(dean: User, client_for: ClientFor) -> None:
    answer = client_for(dean).post(
        reverse("v1:expense-request-decision", kwargs={"pk": 999_999}),
        {"version": 1, "decision": "approved", "attempt_key": "http-decision-missing"},
        format="json",
    )

    assert answer.status_code == 404


# What the dean does not do, and who else does not decide.


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
def test_the_dean_prepares_changes_cancels_and_pays_nothing(
    dean: User, keeper: User, kind: ExpenseType, client_for: ClientFor
) -> None:
    request = submit(keeper, kind)
    client = client_for(dean)
    one = {"pk": request.pk}
    asked = {
        "type": kind.pk,
        "payee": "شركة النيل",
        "purpose": "صيانة",
        "expense_date": timezone.localdate().isoformat(),
        "currency": "SDG",
        "amount": "100.00",
    }

    answers = [
        client.post(
            reverse("v1:expense-requests"), {**asked, "attempt_key": "dean-0001"}, format="json"
        ),
        client.patch(
            reverse("v1:expense-request", kwargs=one),
            {**asked, "version": 1, "attempt_key": "dean-0002"},
            format="json",
        ),
        client.post(
            reverse("v1:expense-request-approval", kwargs=one),
            {
                "version": 1,
                "reference": "ع/١",
                "approved_on": timezone.localdate().isoformat(),
                "attempt_key": "dean-0003",
            },
            format="json",
        ),
        client.post(
            reverse("v1:expense-request-cancel", kwargs=one),
            {"reason": "لا", "attempt_key": "dean-0004"},
            format="json",
        ),
        client.post(
            reverse("v1:expense-request-pay", kwargs=one),
            {"version": 1, "attempt_key": "dean-0005"},
            format="json",
        ),
        client.get(reverse("v1:expense-types")),
    ]

    assert [a.status_code for a in answers] == [403] * 6, [a.content for a in answers]
    assert {a.json()["code"] for a in answers} == {"ROLE_REQUIRED"}
    assert ExpenseRequest.objects.get(pk=request.pk).status == Status.AWAITING_APPROVAL


@pytest.mark.django_db
@pytest.mark.usefixtures("on")
@pytest.mark.parametrize("who", ["finance_manager", "keeper"])
def test_finance_does_not_decide_in_the_deans_place(
    who: str, keeper: User, kind: ExpenseType, client_for: ClientFor, request: pytest.FixtureRequest
) -> None:
    actor: User = request.getfixturevalue(who)
    asked = submit(keeper, kind)

    answer = client_for(actor).post(decision_url(asked), body(asked), format="json")

    assert answer.status_code == 403, answer.content
    assert answer.json()["code"] == "ROLE_REQUIRED"


# What the interface is told.


@pytest.mark.django_db
def test_the_interface_offers_the_decision_only_while_the_add_on_is_on(
    dean: User, finance_manager: User, settings: Any
) -> None:
    assert "expenses.decide" not in policy.permissions_for(dean)

    settings.FEATURE_DEAN_APPROVAL = True

    assert "expenses.decide" in policy.permissions_for(dean)
    assert "expenses.decide" not in policy.permissions_for(finance_manager)
    assert "expenses.spend" not in policy.permissions_for(dean)


@pytest.mark.django_db
@pytest.mark.parametrize("dean_on", [False, True])
def test_a_refusal_names_the_dean_only_while_the_add_on_is_on(
    settings: Any, dean_on: bool, make_user: MakeUser
) -> None:
    settings.FEATURE_DEAN_APPROVAL = dean_on
    with pytest.raises(NotAllowed) as caught:
        policy.require_reading_spending(make_user("موظف بلا دور"))

    assert ("dean" in caught.value.state["required_roles"]) is dean_on
    assert ("عميد" in str(caught.value)) is dean_on
