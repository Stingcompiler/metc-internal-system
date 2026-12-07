"""Printing and delivery: the registrar records them, and the request is finished.

The plan (§7): "the registrar records the external printing and the delivery,
its date and the name of whoever received it. The tracking and the office
responsible show." Printing is recorded only once finance confirmed the fee
(the plan's acceptance: "before recording the printing is made available").
"""

from datetime import date, timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.certificates import services
from apps.certificates.models import CertificateRequest
from apps.certificates.tests.test_fee import (  # noqa: F401 - fixtures shared
    confirm,
    eligible,
    fee_due,
    term,
)
from apps.certificates.tests.test_requests import (
    REQUESTS,
    db_refuses,
    key,
    refused,
    steps,
    submit,
)
from apps.college.models import CertificateKind
from apps.fees.models import Charge
from apps.identity.models import User
from apps.kernel.errors import InvalidInput, InvalidState, NotAllowed
from apps.payments.tests.paying import pay
from apps.students.models import Enrollment
from conftest import ClientFor

Status = CertificateRequest.Status


def today() -> date:
    return timezone.localdate()


def record_print(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {
        "request_id": request.pk,
        "printed_on": today(),
        "note": "",
        "attempt_key": key(),
    }
    return services.record_print(actor=actor, **{**values, **changes})


def deliver(actor: User, request: CertificateRequest, **changes: Any) -> CertificateRequest:
    values: dict[str, Any] = {
        "request_id": request.pk,
        "delivered_on": today(),
        "received_by": "أحمد إبراهيم محمد",
        "attempt_key": key(),
    }
    return services.record_delivery(actor=actor, **{**values, **changes})


@pytest.fixture
def ready(accountant: User, fee_due: CertificateRequest) -> CertificateRequest:  # noqa: F811
    pay(accountant, Charge.objects.filter(certificate_request=fee_due))
    return confirm(accountant, fee_due)


@pytest.fixture
def printed(registrar: User, ready: CertificateRequest) -> CertificateRequest:
    return record_print(registrar, ready)


# Printing.


@pytest.mark.django_db
def test_the_registrar_records_the_printing_once_the_fee_is_confirmed(
    registrar: User, ready: CertificateRequest
) -> None:
    done = record_print(registrar, ready, note="  مطبعة   الجامعة ")

    assert (done.status, done.printed_on, done.print_note) == (
        Status.PRINTED,
        today(),
        "مطبعة الجامعة",
    )
    assert services.WAITS_ON[done.status] == "registry"
    assert steps(done)[-1] == (Status.READY_TO_PRINT, Status.PRINTED, "registry", "")
    event = AuditEvent.objects.get(action=services.RECORD_PRINT)
    assert event.summary == f"وثّق طباعة طلب الشهادة {done.number} في {today().isoformat()}"
    assert event.data["note"] == "مطبعة الجامعة"


@pytest.mark.django_db
def test_nothing_is_printed_before_its_fee_is_confirmed(
    registrar: User,
    fee_due: CertificateRequest,  # noqa: F811
) -> None:
    error = refused(InvalidState, lambda: record_print(registrar, fee_due))

    assert (error.code, error.state) == ("CERTIFICATE_REQUEST_STATE", {"status": Status.FEE_DUE})


@pytest.mark.django_db
def test_the_printing_day_falls_from_the_confirmation_to_today(
    registrar: User, ready: CertificateRequest
) -> None:
    before = refused(
        InvalidInput, lambda: record_print(registrar, ready, printed_on=today() - timedelta(1))
    )
    after = refused(
        InvalidInput, lambda: record_print(registrar, ready, printed_on=today() + timedelta(1))
    )
    long_note = refused(InvalidInput, lambda: record_print(registrar, ready, note="ن" * 201))

    assert (before.code, before.state) == (
        "PRINTED_BEFORE_READY",
        {"ready_on": today().isoformat()},
    )
    assert (after.code, long_note.code) == ("DATE_IN_FUTURE", "NOTE_TOO_LONG")
    assert CertificateRequest.objects.get().status == Status.READY_TO_PRINT


@pytest.mark.django_db
def test_a_printed_request_is_not_cancelled(registrar: User, printed: CertificateRequest) -> None:
    error = refused(
        InvalidState,
        lambda: services.cancel_request(
            actor=registrar, request_id=printed.pk, reason="عدل عنه", attempt_key=key()
        ),
    )

    assert error.code == "CERTIFICATE_REQUEST_STATE"


# Delivery.


@pytest.mark.django_db
def test_delivered_it_names_who_received_it_and_the_request_is_finished(
    registrar: User, enrollment: Enrollment, printed: CertificateRequest
) -> None:
    done = deliver(registrar, printed, received_by="  والد   الطالب ")

    assert (done.status, done.delivered_on, done.received_by) == (
        Status.DELIVERED,
        today(),
        "والد الطالب",
    )
    assert services.WAITS_ON[done.status] is None
    assert steps(done)[-1] == (Status.PRINTED, Status.DELIVERED, "registry", "")
    event = AuditEvent.objects.get(action=services.DELIVER)
    assert event.summary == (
        f"سلّم طلب الشهادة {done.number} إلى والد الطالب في {today().isoformat()}"
    )
    # Finished, it no longer holds the place of a running request of its kind.
    again = submit(registrar, enrollment, done.kind)
    assert again.status == Status.SUBMITTED


@pytest.mark.django_db
def test_only_a_printed_certificate_is_delivered(
    registrar: User, ready: CertificateRequest
) -> None:
    error = refused(InvalidState, lambda: deliver(registrar, ready))

    assert (error.code, error.state) == (
        "CERTIFICATE_REQUEST_STATE",
        {"status": Status.READY_TO_PRINT},
    )


@pytest.mark.django_db
def test_a_delivery_names_someone_on_a_day_from_the_printing_to_today(
    registrar: User, printed: CertificateRequest
) -> None:
    nobody = refused(InvalidInput, lambda: deliver(registrar, printed, received_by="   "))
    too_long = refused(InvalidInput, lambda: deliver(registrar, printed, received_by="ا" * 151))
    before = refused(
        InvalidInput, lambda: deliver(registrar, printed, delivered_on=today() - timedelta(1))
    )
    after = refused(
        InvalidInput, lambda: deliver(registrar, printed, delivered_on=today() + timedelta(1))
    )

    assert (nobody.code, too_long.code, after.code) == (
        "RECEIVER_REQUIRED",
        "RECEIVER_TOO_LONG",
        "DATE_IN_FUTURE",
    )
    assert (before.code, before.state) == (
        "DELIVERED_BEFORE_PRINTED",
        {"printed_on": today().isoformat()},
    )
    assert CertificateRequest.objects.get().status == Status.PRINTED


# Who records them.


@pytest.mark.django_db
def test_only_the_registry_of_the_students_department_records_printing_and_delivery(
    registrar: User,
    ba_registrar: User,
    accountant: User,
    academic: User,
    ready: CertificateRequest,
) -> None:
    print_outside = refused(InvalidState, lambda: record_print(ba_registrar, ready))
    print_by_finance = refused(NotAllowed, lambda: record_print(accountant, ready))
    print_by_academic = refused(NotAllowed, lambda: record_print(academic, ready))
    printed = record_print(registrar, ready)
    deliver_outside = refused(InvalidState, lambda: deliver(ba_registrar, printed))
    deliver_by_finance = refused(NotAllowed, lambda: deliver(accountant, printed))

    assert (print_outside.code, deliver_outside.code) == (
        "CERTIFICATE_REQUEST_NOT_FOUND",
        "CERTIFICATE_REQUEST_NOT_FOUND",
    )
    assert {print_by_finance.code, print_by_academic.code, deliver_by_finance.code} == {
        "ROLE_REQUIRED"
    }
    assert CertificateRequest.objects.get().status == Status.PRINTED


@pytest.mark.django_db
def test_sent_again_with_their_keys_printing_and_delivery_are_written_once(
    registrar: User, ready: CertificateRequest
) -> None:
    printed = record_print(registrar, ready, attempt_key="certificate-print-0001")
    printed_again = record_print(registrar, ready, attempt_key="certificate-print-0001")
    delivered = deliver(registrar, printed, attempt_key="certificate-deliver-0001")
    delivered_again = deliver(registrar, printed, attempt_key="certificate-deliver-0001")

    assert (printed_again, delivered_again) == (printed, delivered)
    assert AuditEvent.objects.filter(action=services.RECORD_PRINT).count() == 1
    assert AuditEvent.objects.filter(action=services.DELIVER).count() == 1
    assert len(steps(delivered)) == len(steps(delivered_again))


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
def test_the_printing_is_kept_as_recorded_and_only_on_a_printed_request(
    ready: CertificateRequest, printed: CertificateRequest
) -> None:
    rows = CertificateRequest.objects.filter(pk=printed.pk)

    assert db_refuses(lambda: rows.update(printed_on=today() - timedelta(1)))
    assert db_refuses(lambda: rows.update(print_note="مطبعة أخرى"))
    assert db_refuses(lambda: rows.update(printed_on=None))
    assert db_refuses(lambda: rows.update(received_by="أحد"))
    assert db_refuses(lambda: rows.update(delivered_on=today()))


@pytest.mark.django_db
def test_a_request_not_yet_printed_carries_no_printing(ready: CertificateRequest) -> None:
    rows = CertificateRequest.objects.filter(pk=ready.pk)

    assert db_refuses(lambda: rows.update(printed_on=today()))
    assert db_refuses(lambda: rows.update(print_note="مطبعة"))


@pytest.mark.django_db
def test_a_delivered_request_names_someone_and_is_not_touched_again(
    registrar: User, printed: CertificateRequest
) -> None:
    rows = CertificateRequest.objects.filter(pk=printed.pk)

    assert db_refuses(lambda: rows.update(status=Status.DELIVERED))
    delivered = deliver(registrar, printed)
    assert db_refuses(lambda: rows.update(received_by="غيره"))
    assert db_refuses(lambda: rows.update(delivered_on=delivered.printed_on))


# Over HTTP.


@pytest.mark.django_db
def test_over_http_printing_and_delivery_are_recorded_and_shown(
    client_for: ClientFor, registrar: User, ready: CertificateRequest
) -> None:
    printed = client_for(registrar).post(
        f"{REQUESTS}{ready.pk}/record-print/",
        {"printed_on": str(today()), "note": "مطبعة الجامعة", "attempt_key": key()},
        format="json",
    )
    delivered = client_for(registrar).post(
        f"{REQUESTS}{ready.pk}/deliver/",
        {"delivered_on": str(today()), "received_by": "أحمد إبراهيم مصطفى", "attempt_key": key()},
        format="json",
    )

    assert printed.status_code == 200, printed.content
    assert (printed.json()["status"], printed.json()["printed_on"]) == ("printed", str(today()))
    assert delivered.status_code == 200, delivered.content
    shown = delivered.json()
    assert (shown["status"], shown["waits_on"], shown["received_by"], shown["delivered_on"]) == (
        "delivered",
        "",
        "أحمد إبراهيم مصطفى",
        str(today()),
    )
    assert shown["print_note"] == "مطبعة الجامعة"
    assert [step["to_status"] for step in shown["transitions"]][-3:] == [
        "ready_to_print",
        "printed",
        "delivered",
    ]


@pytest.mark.django_db
def test_over_http_a_request_kind_is_shown_with_its_name(
    client_for: ClientFor, registrar: User, transcript: CertificateKind, ready: CertificateRequest
) -> None:
    shown = client_for(registrar).get(f"{REQUESTS}{ready.pk}/").json()

    assert (shown["kind_name"], shown["printed_on"], shown["received_by"]) == (
        transcript.name,
        None,
        "",
    )
