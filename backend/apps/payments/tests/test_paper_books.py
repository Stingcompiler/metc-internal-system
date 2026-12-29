"""Paper books: custody of the numbered emergency receipts, and the close that waits on them.

Review of 2026-12-29, finding 04: a box was counted and closed by hand with 350 explained as
"from the paper book", and the paper was then refused because its day was closed. The plan,
section 4: the book is handed to a known collector, each day is counted by the numbers used
and voided, and the day's electronic close waits until its papers are posted and matched.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from apps.payments import services
from apps.payments.models import EmergencyReceipt, PaperBook, PaperCount, PaperVoid
from apps.treasury import services as treasury
from apps.treasury.models import CashSession
from apps.treasury.tests.conftest import counts, open_today, opened_ago
from conftest import Assign, ClientFor, MakeUser

D = Decimal
KEY = "paper-book-attempt-0001"


def key(n: int) -> str:
    return f"paper-book-attempt-{n:04d}"


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refusal(action: Any) -> str:
    """What the database says when it refuses the action; nothing when it lets it through."""
    try:
        with transaction.atomic():
            action()
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    except IntegrityError as error:
        return str(error)
    return ""


def run(statement: str, *values: Any) -> None:
    """A statement sent straight to the database, past the models."""
    with connection.cursor() as cursor:
        cursor.execute(statement, values)


def hand_out(
    by: User, to: User, first: str = "B-0001", last: str = "B-0010", attempt_key: str = KEY
) -> PaperBook:
    return services.hand_out_paper_book(
        actor=by, holder_id=to.pk, first_paper=first, last_paper=last, attempt_key=attempt_key
    )


def post(actor: User, number: str, amount: str = "350.00", **changes: Any) -> EmergencyReceipt:
    values: dict[str, Any] = {
        "paper_number": number,
        "business_date": timezone.localdate(),
        "currency": "USD",
        "amount": D(amount),
        "written_name": "منى خالد",
    }
    return services.post_emergency_receipt(
        actor=actor,
        paper=services.Paper(**{**values, **changes}),
        attempt_key=f"paper-attempt-key-{number}",
    )


def void(actor: User, number: str, n: int = 50) -> PaperVoid:
    return services.void_paper(
        actor=actor, paper_number=number, reason="تمزقت الورقة", attempt_key=key(n)
    )


def match(actor: User, book: PaperBook, last_used: str, n: int = 80) -> PaperCount:
    return services.match_paper_book(
        actor=actor, book_id=book.pk, last_used=last_used, attempt_key=key(n)
    )


def close(actor: User, box: CashSession, usd: str = "0.00", **why: str) -> CashSession:
    return treasury.close_session(actor=actor, session_id=box.pk, counts=counts(usd=usd, **why))


@pytest.fixture
def box(keeper: User) -> CashSession:
    return open_today(keeper)


@pytest.fixture
def book(finance_manager: User, accountant: User) -> PaperBook:
    """Ten leaves, B-0001 to B-0010, in the accountant's hands."""
    return hand_out(finance_manager, accountant)


@pytest.fixture
def second(make_user: MakeUser, assign: Assign, accountant: User) -> User:
    """Another accountant of the same department."""
    from apps.access.models import Role, RoleAssignment

    department = RoleAssignment.objects.get(user=accountant).department
    other = make_user()
    assign(other, Role.ACCOUNTANT, department)
    return other


# The review's case.


@pytest.mark.django_db
def test_a_box_is_not_closed_by_hand_while_a_paper_of_the_day_is_missing(
    keeper: User, accountant: User, book: PaperBook, box: CashSession
) -> None:
    """Three leaves were used; two were posted. The 350 of the third is in the drawer, and
    the count explains it as "from the paper book": the close is refused until it is posted."""
    post(accountant, "B-0001")
    post(accountant, "B-0003")

    unmatched = refused(
        InvalidState, lambda: close(keeper, box, usd="1050.00", why_usd="من دفتر الطوارئ")
    )
    assert unmatched.code == "PAPER_BOOKS_NOT_MATCHED"
    assert unmatched.state["book_ids"] == [book.pk]
    assert str(book) in unmatched.message
    assert accountant.full_name in unmatched.message

    missing = refused(InvalidState, lambda: match(accountant, book, "B-0003"))
    assert missing.code == "PAPERS_MISSING"
    assert (missing.state["missing"], missing.state["count"]) == (["B-0002"], 1)
    box.refresh_from_db()
    assert box.is_open

    # Posted, the book matches, and the box closes on what the ledger expects: no difference.
    post(accountant, "B-0002")
    matched = match(accountant, book, "B-0003", n=81)
    closed = close(keeper, box, usd="1050.00")

    assert (matched.session, matched.last_used, matched.counted_by) == (box, 3, accountant)
    assert closed.status == CashSession.Status.CLOSED
    assert AuditEvent.objects.filter(action=services.MATCH_BOOK).count() == 1


@pytest.mark.django_db
def test_a_paper_posted_after_the_match_asks_for_the_match_again(
    keeper: User, accountant: User, book: PaperBook, box: CashSession
) -> None:
    post(accountant, "B-0001")
    match(accountant, book, "B-0001")
    post(accountant, "B-0002")

    assert refused(InvalidState, lambda: close(keeper, box, usd="700.00")).code == (
        "PAPER_BOOKS_NOT_MATCHED"
    )
    match(accountant, book, "B-0002", n=81)
    assert close(keeper, box, usd="700.00").status == CashSession.Status.CLOSED


@pytest.mark.django_db
def test_a_book_with_no_leaf_used_is_matched_as_such_and_a_void_leaf_counts(
    keeper: User, finance_manager: User, accountant: User, book: PaperBook, box: CashSession
) -> None:
    other = hand_out(finance_manager, accountant, "C-01", "C-05", attempt_key=key(2))
    post(accountant, "B-0001")
    spoiled = void(accountant, "b-0002")

    assert refused(InvalidState, lambda: close(keeper, box, usd="350.00")).state["book_ids"] == [
        book.pk,
        other.pk,
    ]
    match(accountant, book, "B-0002")
    none_used = match(finance_manager, other, "", n=81)

    assert (spoiled.book, spoiled.number, spoiled.recorded_by) == (book, 2, accountant)
    assert none_used.last_used is None
    assert close(keeper, box, usd="350.00").status == CashSession.Status.CLOSED


@pytest.mark.django_db
def test_a_book_used_to_its_last_leaf_is_finished_and_asks_no_more(
    keeper: User, finance_manager: User, accountant: User, box: CashSession
) -> None:
    small = hand_out(finance_manager, accountant, "S-1", "S-2")
    post(accountant, "S-1", amount="10.00")
    post(accountant, "S-2", amount="10.00")
    match(accountant, small, "S-2")
    close(keeper, box, usd="20.00")

    later = treasury.open_session(actor=keeper, counts=counts(usd="20.00"))

    assert services.book_states([small], later)[0].finished
    assert close(keeper, later, usd="20.00").status == CashSession.Status.CLOSED


@pytest.mark.django_db
def test_a_box_that_closes_on_its_own_asks_for_no_match_and_still_takes_its_papers(
    keeper: User, accountant: User, book: PaperBook
) -> None:
    """Nobody counted it, so nothing was signed for: it closes at its hours with a paper
    still out, and takes that paper until the box is opened again."""
    box = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=30)

    closed = treasury.close_run_out()
    late = post(accountant, "B-0001", business_date=box.business_date)

    assert closed is not None
    assert closed.closed_automatically
    assert late.session == box


# With no book handed out the rule asks nothing; with one, a paper comes from a book.


@pytest.mark.django_db
def test_with_no_book_handed_out_papers_and_the_close_are_as_they_were(
    keeper: User, accountant: User, box: CashSession
) -> None:
    post(accountant, "ANY-77")

    assert close(keeper, box, usd="350.00").status == CashSession.Status.CLOSED


@pytest.mark.django_db
def test_once_a_book_is_handed_out_a_paper_comes_from_a_book_and_not_from_a_void_leaf(
    accountant: User, book: PaperBook, box: CashSession
) -> None:
    void(accountant, "B-0004")

    outside = refused(InvalidState, lambda: post(accountant, "ANY-77"))
    spoiled = refused(Conflict, lambda: post(accountant, "B-0004"))
    beyond = refused(InvalidState, lambda: post(accountant, "B-0011"))

    assert (outside.code, spoiled.code, beyond.code) == (
        "PAPER_NOT_IN_A_BOOK",
        "PAPER_VOID",
        "PAPER_NOT_IN_A_BOOK",
    )
    assert EmergencyReceipt.objects.count() == 0
    assert post(accountant, "B-0005").paper_number == "B-0005"


@pytest.mark.django_db
def test_a_paper_of_a_day_before_the_first_book_is_taken_as_it_always_was(
    keeper: User, accountant: User, finance_manager: User
) -> None:
    """The rule does not reach back: yesterday's box, still open, takes yesterday's paper
    from a book nobody registered."""
    now = timezone.localtime()
    # Opened an hour before last midnight, whatever the time is now.
    box = opened_ago(keeper, {"SDG": "0.00", "USD": "0.00"}, hours=now.hour + 1, minutes=now.minute)
    hand_out(finance_manager, accountant)
    yesterday = timezone.localdate() - timedelta(days=1)
    assert box.business_date == yesterday

    assert post(accountant, "OLD-9", business_date=yesterday).session == box
    assert refused(InvalidState, lambda: post(accountant, "OLD-10")).code == "PAPER_NOT_IN_A_BOOK"


# Handing out.


@pytest.mark.django_db
def test_the_finance_manager_hands_a_book_to_a_collector_and_it_is_kept(
    finance_manager: User, accountant: User
) -> None:
    book = hand_out(finance_manager, accountant, " b-0001 ", "B-0050")

    assert (book.prefix, book.digits, book.first_number, book.last_number) == ("B-", 4, 1, 50)
    assert (book.holder, book.handed_by, book.first_day) == (
        accountant,
        finance_manager,
        timezone.localdate(),
    )
    assert (str(book), book.paper(7), book.leaf("B-0007"), book.leaf("B-0051")) == (
        "B-0001 – B-0050",
        "B-0007",
        7,
        None,
    )
    event = AuditEvent.objects.get(action=services.HAND_OUT_BOOK)
    assert event.data["first_paper"] == "B-0001"
    # Sent again with its key it is the same book.
    assert hand_out(finance_manager, accountant, "B-0001", "B-0050").pk == book.pk
    assert PaperBook.objects.count() == 1


@pytest.mark.django_db
def test_only_the_finance_manager_hands_out_and_only_to_someone_who_collects(
    finance_manager: User, accountant: User, keeper: User, registrar: User
) -> None:
    for other in (accountant, keeper, registrar):
        assert (
            refused(NotAllowed, lambda other=other: hand_out(other, accountant)).code
            == "ROLE_REQUIRED"
        )
    assert refused(InvalidState, lambda: hand_out(finance_manager, registrar)).code == (
        "HOLDER_DOES_NOT_COLLECT"
    )
    assert PaperBook.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("first", "last", "code"),
    [
        ("B-0001", "C-0010", "PAPER_BOOK_MIXED"),
        ("B-001", "B-0010", "PAPER_BOOK_MIXED"),
        ("B-0010", "B-0001", "PAPER_BOOK_BACKWARDS"),
        ("B-0001", "B-1001", "PAPER_BOOK_TOO_LARGE"),
        ("B-", "B-0010", "PAPER_NUMBER_INVALID"),
        ("دفتر", "B-0010", "PAPER_NUMBER_INVALID"),
    ],
)
def test_a_book_that_does_not_read_is_refused(
    finance_manager: User, accountant: User, first: str, last: str, code: str
) -> None:
    error = refused(InvalidInput, lambda: hand_out(finance_manager, accountant, first, last))

    assert error.code == code
    assert PaperBook.objects.count() == 0


@pytest.mark.django_db
def test_no_two_books_share_a_leaf(
    finance_manager: User, accountant: User, book: PaperBook
) -> None:
    overlapping = refused(
        Conflict,
        lambda: hand_out(finance_manager, accountant, "B-0010", "B-0020", attempt_key=key(2)),
    )

    assert overlapping.code == "PAPER_BOOK_OVERLAPS"
    assert overlapping.state["book_id"] == book.pk
    # The next book starts after it; another width or prefix is another book's numbers.
    hand_out(finance_manager, accountant, "B-0011", "B-0020", attempt_key=key(3))
    hand_out(finance_manager, accountant, "B-001", "B-010", attempt_key=key(4))
    assert PaperBook.objects.count() == 3


# Voiding and matching: by the holder or the finance manager.


@pytest.mark.django_db
def test_a_leaf_is_voided_once_by_its_holder_or_the_finance_manager_and_never_a_posted_one(
    finance_manager: User,
    accountant: User,
    second: User,
    keeper: User,
    book: PaperBook,
    box: CashSession,
) -> None:
    post(accountant, "B-0001")

    assert refused(NotAllowed, lambda: void(second, "B-0002")).code == "NOT_THE_HOLDER"
    assert refused(NotAllowed, lambda: void(keeper, "B-0002")).code == "ROLE_REQUIRED"
    assert refused(Conflict, lambda: void(accountant, "B-0001")).code == "PAPER_RECEIPT_POSTED"
    assert refused(InvalidState, lambda: void(accountant, "X-1")).code == "PAPER_NOT_IN_A_BOOK"
    assert (
        refused(
            InvalidInput,
            lambda: services.void_paper(
                actor=accountant, paper_number="B-0002", reason="  ", attempt_key=key(51)
            ),
        ).code
        == "REASON_REQUIRED"
    )
    first = void(accountant, "B-0002", n=52)
    again = void(accountant, "B-0002", n=52)
    by_finance = void(finance_manager, "B-0003", n=53)

    assert again.pk == first.pk
    assert refused(Conflict, lambda: void(accountant, "B-0002", n=54)).code == "PAPER_VOID"
    assert by_finance.recorded_by == finance_manager
    assert PaperVoid.objects.count() == 2
    assert AuditEvent.objects.filter(action=services.VOID_PAPER).count() == 2
    corrected = refused(
        Conflict,
        lambda: services.void_paper(
            actor=accountant, paper_number="B-0002", reason="سبب آخر", attempt_key=key(52)
        ),
    )
    assert corrected.code == "ATTEMPT_KEY_REUSED"


@pytest.mark.django_db
def test_a_match_names_the_last_leaf_used_and_is_the_holders_or_the_finance_managers(
    finance_manager: User,
    accountant: User,
    second: User,
    keeper: User,
    book: PaperBook,
    box: CashSession,
) -> None:
    post(accountant, "B-0001")
    post(accountant, "B-0002")

    assert refused(NotAllowed, lambda: match(second, book, "B-0002")).code == "NOT_THE_HOLDER"
    assert refused(NotAllowed, lambda: match(keeper, book, "B-0002")).code == "ROLE_REQUIRED"
    assert refused(InvalidInput, lambda: match(accountant, book, "C-0002")).code == (
        "PAPER_NOT_IN_THIS_BOOK"
    )
    low = refused(InvalidState, lambda: match(accountant, book, "B-0001"))
    assert (low.code, low.state["reached"]) == ("LAST_USED_TOO_LOW", "B-0002")
    assert refused(InvalidState, lambda: match(accountant, book, "")).code == "LAST_USED_TOO_LOW"
    assert (
        refused(
            InvalidState,
            lambda: services.match_paper_book(
                actor=accountant, book_id=999999, last_used="", attempt_key=key(82)
            ),
        ).code
        == "PAPER_BOOK_NOT_FOUND"
    )

    first = match(accountant, book, "B-0002", n=83)
    again = match(accountant, book, "B-0002", n=83)
    by_finance = match(finance_manager, book, "B-0002", n=84)

    assert again.pk == first.pk
    assert by_finance.counted_by == finance_manager
    assert PaperCount.objects.count() == 2
    (state,) = services.book_states([book], box)
    assert (sorted(state.posted), state.last_used, state.matched_now, state.remaining) == (
        [1, 2],
        2,
        True,
        8,
    )


@pytest.mark.django_db
def test_a_book_is_matched_only_while_the_box_is_open(
    keeper: User, accountant: User, book: PaperBook
) -> None:
    assert refused(InvalidState, lambda: match(accountant, book, "")).code == "NO_OPEN_SESSION"
    assert PaperCount.objects.count() == 0


# What the database keeps of them.


@pytest.mark.django_db
def test_the_database_keeps_the_books_their_leaves_and_the_close(
    keeper: User, finance_manager: User, accountant: User, book: PaperBook, box: CashSession
) -> None:
    post(accountant, "B-0001")
    spoiled = void(accountant, "B-0003")
    values = {"holder": accountant, "handed_by": finance_manager, "first_day": box.business_date}

    # A book is written once, shares no leaf, and its numbers fit their width.
    fixed = "rows are never changed or removed"
    assert fixed in db_refusal(lambda: PaperBook.objects.filter(pk=book.pk).update(last_number=99))
    assert fixed in db_refusal(lambda: run("DELETE FROM payments_paperbook WHERE id = %s", book.pk))
    assert "already holds some of the numbers" in db_refusal(
        lambda: PaperBook.objects.create(
            prefix="B-", digits=4, first_number=5, last_number=15, **values
        )
    )
    assert "do not fit 2 digits" in db_refusal(
        lambda: PaperBook.objects.create(
            prefix="Z-", digits=2, first_number=90, last_number=120, **values
        )
    )
    assert "payments_paper_book_prefix_ends_before_the_number" in db_refusal(
        lambda: PaperBook.objects.create(
            prefix="Z9", digits=2, first_number=1, last_number=5, **values
        )
    )
    # A posted leaf is not voided, a void leaf not posted, and a void is kept.
    assert "was posted, and is not voided" in db_refusal(
        lambda: PaperVoid.objects.create(book=book, number=1, reason="x", recorded_by=accountant)
    )
    assert "is not in the paper book it is voided in" in db_refusal(
        lambda: PaperVoid.objects.create(book=book, number=11, reason="x", recorded_by=accountant)
    )
    assert fixed in db_refusal(
        lambda: run("DELETE FROM payments_papervoid WHERE id = %s", spoiled.pk)
    )
    assert "is a void leaf of its book" in db_refusal(
        lambda: EmergencyReceipt.objects.create(
            paper_number="B-0003",
            business_date=box.business_date,
            session=box,
            currency_id="USD",
            amount=D("5.00"),
            written_name="منى",
            outcome="held",
            reason="STUDENT_UNKNOWN",
            posted_by=accountant,
        )
    )
    # A match leaves no leaf before it unaccounted, and the box does not close without one.
    assert "leaf 2 of the paper book was neither posted nor voided" in db_refusal(
        lambda: PaperCount.objects.create(
            session=box, book=book, last_used=3, counted_by=accountant
        )
    )
    assert "is not matched for the box opened on" in db_refusal(
        lambda: CashSession.objects.filter(pk=box.pk).update(
            status="closed", closed_by=keeper, closed_at=timezone.now()
        )
    )
    assert PaperBook.objects.count() == 1
    box.refresh_from_db()
    assert box.is_open


# Over HTTP.

BOOKS = "/api/v1/payments/paper-books/"


@pytest.mark.django_db
def test_over_http_a_book_is_handed_out_voided_matched_and_holds_the_close(
    keeper: User,
    finance_manager: User,
    accountant: User,
    box: CashSession,
    client_for: ClientFor,
) -> None:
    finance, collector, drawer = (client_for(one) for one in (finance_manager, accountant, keeper))
    asked = {
        "holder_id": accountant.pk,
        "first_paper": "H-01",
        "last_paper": "H-05",
        "attempt_key": key(1),
    }

    assert collector.post(BOOKS, asked, format="json").status_code == 403
    handed = finance.post(BOOKS, asked, format="json")
    assert handed.status_code == 201, handed.content
    book = handed.json()
    assert (book["first_paper"], book["last_paper"], book["leaves"], book["remaining"]) == (
        "H-01",
        "H-05",
        5,
        5,
    )
    assert book["holder"] == {"id": accountant.pk, "name": accountant.full_name}
    assert (book["matched_now"], book["finished"], book["missing"]) == (False, False, [])

    post(accountant, "H-01")
    post(accountant, "H-03")
    voided = collector.post(
        f"{BOOKS}voids/",
        {"paper_number": "H-04", "reason": "تمزقت", "attempt_key": key(2)},
        format="json",
    )
    assert voided.status_code == 200, voided.content
    assert (voided.json()["void"], voided.json()["posted"], voided.json()["missing"]) == (
        1,
        2,
        ["H-02"],
    )

    # The close waits, and says which book and whose.
    closing = {
        "counts": [{"currency": "SDG", "counted": "0.00"}, {"currency": "USD", "counted": "700.00"}]
    }
    held = drawer.post(f"/api/v1/treasury/sessions/{box.pk}/close/", closing, format="json")
    assert (held.status_code, held.json()["code"]) == (409, "PAPER_BOOKS_NOT_MATCHED")

    short = collector.post(
        f"{BOOKS}{book['id']}/match/", {"last_used": "H-04", "attempt_key": key(3)}, format="json"
    )
    assert (short.status_code, short.json()["code"]) == (409, "PAPERS_MISSING")
    post(accountant, "H-02", amount="10.00")
    matched = collector.post(
        f"{BOOKS}{book['id']}/match/", {"last_used": "H-04", "attempt_key": key(4)}, format="json"
    )
    assert matched.status_code == 200, matched.content
    assert (
        matched.json()["matched_now"],
        matched.json()["last_used"],
        matched.json()["reached"],
    ) == (
        True,
        "H-04",
        "H-04",
    )

    # Who a book may be handed to: for the finance manager, everyone who collects.
    assert collector.get(f"{BOOKS}holders/").status_code == 403
    assert {"id": accountant.pk, "name": accountant.full_name} in finance.get(
        f"{BOOKS}holders/"
    ).json()
    listed = drawer.get(BOOKS).json()
    assert [row["id"] for row in listed["results"]] == [book["id"]]
    closing["counts"][1]["counted"] = "710.00"
    done = drawer.post(f"/api/v1/treasury/sessions/{box.pk}/close/", closing, format="json")
    assert done.status_code == 200, done.content
