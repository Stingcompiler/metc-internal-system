"""An attempt key runs its command once and afterwards returns the first result."""

import threading
import time
from uuid import uuid4

import pytest
from django.db import connection, transaction

from apps.audit import attempts
from apps.audit.models import AuditEvent, IdempotencyKey
from apps.audit.services import record
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState
from conftest import MakeUser

COMMAND = "payments.collect"
PAYLOAD = {"permit_id": 7, "amount": "100.00"}


def new_key() -> str:
    return str(uuid4())


def run(actor: User, key: str, payload: dict[str, object] | None = None) -> tuple[AuditEvent, bool]:
    """A stand-in command: it writes one document, once per key."""
    with transaction.atomic():
        attempt = attempts.claim(actor=actor, command=COMMAND, key=key, payload=payload or PAYLOAD)
        if attempt.replayed:
            return attempt.result(), True
        document = record(actor=actor, action="test.document", summary="مستند")
        attempt.complete(document)
        return document, False


@pytest.mark.django_db
def test_the_first_arrival_runs_and_the_second_gets_its_document(make_user: MakeUser) -> None:
    actor = make_user()
    key = new_key()

    first, first_replayed = run(actor, key)
    second, second_replayed = run(actor, key)

    assert (first_replayed, second_replayed) == (False, True)
    assert second == first
    assert AuditEvent.objects.filter(action="test.document").count() == 1


@pytest.mark.django_db
def test_the_same_key_with_a_different_request_is_refused(make_user: MakeUser) -> None:
    actor = make_user()
    key = new_key()
    run(actor, key)

    with pytest.raises(Conflict) as refused:
        run(actor, key, {"permit_id": 8, "amount": "100.00"})

    assert refused.value.code == "ATTEMPT_KEY_REUSED"
    assert AuditEvent.objects.filter(action="test.document").count() == 1


@pytest.mark.django_db
def test_the_order_of_fields_in_the_request_does_not_matter(make_user: MakeUser) -> None:
    actor = make_user()
    key = new_key()
    run(actor, key, {"permit_id": 7, "amount": "100.00"})

    _, replayed = run(actor, key, {"amount": "100.00", "permit_id": 7})

    assert replayed


@pytest.mark.django_db
def test_a_key_belongs_to_one_person_and_one_command(make_user: MakeUser) -> None:
    first, second = make_user(), make_user()
    key = new_key()
    run(first, key)

    _, replayed = run(second, key)
    with transaction.atomic():
        other_command = attempts.claim(
            actor=first, command="permits.issue", key=key, payload=PAYLOAD
        )

    assert not replayed, "Another person's key never returns someone else's document."
    assert not other_command.replayed


@pytest.mark.django_db(transaction=True)
def test_an_attempt_that_failed_leaves_nothing_and_can_be_repeated(make_user: MakeUser) -> None:
    actor = make_user()
    key = new_key()

    def refused_after_claiming() -> None:
        with transaction.atomic():
            attempts.claim(actor=actor, command=COMMAND, key=key, payload=PAYLOAD)
            raise ValueError("refused")

    with pytest.raises(ValueError, match="refused"):
        refused_after_claiming()
    assert not IdempotencyKey.objects.exists()

    _, replayed = run(actor, key)
    assert not replayed


@pytest.mark.django_db
@pytest.mark.parametrize(
    "key", ["", "short", "x" * 81, "has spaces in the key 123", "ключ-ключ-ключ-ключ"]
)
def test_a_malformed_key_is_refused(make_user: MakeUser, key: str) -> None:
    with pytest.raises(InvalidInput) as refused:
        run(make_user(), key)

    assert refused.value.code == "ATTEMPT_KEY_INVALID"
    assert not IdempotencyKey.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_a_key_cannot_be_claimed_outside_a_transaction(make_user: MakeUser) -> None:
    with pytest.raises(RuntimeError):
        attempts.claim(actor=make_user(), command=COMMAND, key=new_key(), payload=PAYLOAD)

    assert not IdempotencyKey.objects.exists()


@pytest.mark.django_db
def test_a_claimed_key_that_was_never_completed_has_no_result(make_user: MakeUser) -> None:
    actor = make_user()
    key = new_key()
    attempts.claim(actor=actor, command=COMMAND, key=key, payload=PAYLOAD)

    again = attempts.claim(actor=actor, command=COMMAND, key=key, payload=PAYLOAD)

    assert again.replayed
    with pytest.raises(InvalidState):
        again.result()


@pytest.mark.django_db(transaction=True)
def test_two_arrivals_of_one_key_at_the_same_moment_write_one_document(
    make_user: MakeUser,
) -> None:
    actor = make_user()
    key = new_key()
    barrier = threading.Barrier(4)
    outcomes: list[tuple[int, bool]] = []
    errors: list[BaseException] = []

    def arrive() -> None:
        try:
            barrier.wait(timeout=10)
            with transaction.atomic():
                attempt = attempts.claim(actor=actor, command=COMMAND, key=key, payload=PAYLOAD)
                if attempt.replayed:
                    outcomes.append((attempt.result().pk, True))
                    return
                time.sleep(0.05)  # the command is still writing
                document = record(actor=actor, action="test.document", summary="مستند")
                attempt.complete(document)
                outcomes.append((document.pk, False))
        except (DomainError, RuntimeError) as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=arrive) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not errors, errors
    assert AuditEvent.objects.filter(action="test.document").count() == 1
    assert len({document_id for document_id, _ in outcomes}) == 1
    assert sorted(replayed for _, replayed in outcomes) == [False, True, True, True]


# Free text in what was asked (review 2026-12-29, finding 09).


def test_typed_text_is_one_request_however_it_is_spaced() -> None:
    assert attempts.typed(note="  الكعب   ممزق ") == {"note": "الكعب ممزق"}
    assert attempts.typed(note="الكعب\nممزق") == {"note": "الكعب ممزق"}


def test_text_left_empty_is_left_out_so_an_earlier_request_keeps_its_fingerprint() -> None:
    assert attempts.typed(note="", explanation="   ") == {}
    before = attempts._fingerprint({"permit_id": 7})
    assert attempts._fingerprint({"permit_id": 7, **attempts.typed(note="")}) == before


@pytest.mark.django_db
def test_a_key_kept_before_the_text_was_named_never_runs_its_command_again(
    make_user: MakeUser,
) -> None:
    """A request with a note, sent before notes were part of the fingerprint and sent again
    after: it is refused as another request, and no second document is written."""
    actor = make_user()
    key = new_key()
    first, _ = run(actor, key, {"permit_id": 7})

    with pytest.raises(Conflict) as refusal:
        run(actor, key, {"permit_id": 7, **attempts.typed(note="ملاحظة")})

    assert refusal.value.code == "ATTEMPT_KEY_REUSED"
    assert AuditEvent.objects.filter(action="test.document").count() == 1
    again, replayed = run(actor, key, {"permit_id": 7})
    assert (again.pk, replayed) == (first.pk, True)
