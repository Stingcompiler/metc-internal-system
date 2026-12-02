"""Document numbers: one sequence per kind, no number twice, no number lost."""

import threading
import time

import pytest
from django.db import connection, transaction

from apps.audit.models import DocumentCounter
from apps.audit.numbering import next_number


@pytest.mark.django_db
def test_numbers_start_at_one_and_follow_each_other() -> None:
    assert [next_number("receipt") for _ in range(3)] == [1, 2, 3]


@pytest.mark.django_db
def test_each_kind_and_each_scope_counts_on_its_own() -> None:
    assert next_number("receipt") == 1
    assert next_number("permit") == 1
    assert next_number("student", "IT") == 1
    assert next_number("student", "BA") == 1
    assert next_number("student", "IT") == 2
    assert next_number("receipt") == 2

    assert DocumentCounter.objects.count() == 4


@pytest.mark.django_db(transaction=True)
def test_a_number_cannot_be_taken_outside_a_transaction() -> None:
    with pytest.raises(RuntimeError):
        next_number("receipt")

    assert not DocumentCounter.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_a_transaction_that_fails_gives_its_number_back() -> None:
    with transaction.atomic():
        assert next_number("receipt") == 1

    def fail_after_taking_a_number() -> None:
        with transaction.atomic():
            assert next_number("receipt") == 2
            raise ValueError("the document could not be written")

    with pytest.raises(ValueError, match="could not be written"):
        fail_after_taking_a_number()

    with transaction.atomic():
        assert next_number("receipt") == 2


def _take_together(writers: int, *, failing: frozenset[int] = frozenset()) -> list[int]:
    """Each writer takes a number in its own transaction; those in `failing` then roll back."""
    barrier = threading.Barrier(writers)
    kept: list[int] = []
    errors: list[BaseException] = []

    def write(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            with transaction.atomic():
                number = next_number("receipt")
                time.sleep(0.02)  # the rest of the document is being written
                if index in failing:
                    raise ValueError("this document fails")
                kept.append(number)
        except ValueError:
            pass
        except BaseException as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=write, args=(index,)) for index in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    return sorted(kept)


@pytest.mark.django_db(transaction=True)
def test_writers_at_the_same_moment_get_different_numbers_with_no_gap() -> None:
    assert _take_together(8) == [1, 2, 3, 4, 5, 6, 7, 8]


@pytest.mark.django_db(transaction=True)
def test_a_writer_that_fails_among_others_leaves_no_gap() -> None:
    kept = _take_together(8, failing=frozenset({1, 4, 6}))

    assert kept == [1, 2, 3, 4, 5]
    assert DocumentCounter.objects.get(document_type="receipt").last_number == 5
