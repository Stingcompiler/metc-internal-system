"""Race the money commands against each other in separate processes and check what is left.

Phase 3 of the review ("concurrency and resend"). Every experiment starts from a fresh copy
of a loaded database, starts its commands in operating-system processes that wait at one
gate and leave it together, and then checks the documents: none twice, no figure below
zero, no command that broke (a deadlock or a database error is a break, not a refusal).

    createdb metc_review_race   # any name ending in _race; it is dropped and made again
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_race \
        uv run python ../docs/review/tools/race.py --template metc_review_load

`--template` names a database written by `load.py`, whose last day is yesterday. It is only
copied, never written. `--only a,b` runs the named experiments; `--list` names them all;
`--recompute` runs `recompute.py` on what each experiment left and counts its differences.

The commands are called in the command layer, as `load.py` calls them: the locks, the
attempt keys and the state checks are all there, and a process per caller is what a
gunicorn worker is. What this leaves out is said in docs/review/phase-3.md.

The exit code is 1 if any experiment found a problem, 0 otherwise, 2 if it could not run.
"""

import argparse
import multiprocessing
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
BACKEND = TOOLS.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

if not os.environ.get("DATABASE_URL"):
    sys.stderr.write("DATABASE_URL is required: name the throwaway database to race in.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from django.db import connection, connections, transaction  # noqa: E402
from django.db.models import Count, F, Q, Sum  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.access import services as access  # noqa: E402
from apps.access.models import DiscountDelegation, RoleAssignment  # noqa: E402
from apps.audit.models import IdempotencyKey  # noqa: E402
from apps.college.models import AcademicYear  # noqa: E402
from apps.expenses import services as expenses  # noqa: E402
from apps.expenses.models import ExpenseRequest, ExpenseType, ExpenseVoucher  # noqa: E402
from apps.fees import services as fees  # noqa: E402
from apps.fees.models import Charge, Discount  # noqa: E402
from apps.identity.models import User  # noqa: E402
from apps.imports import services as imports  # noqa: E402
from apps.imports.models import ImportBatch, ImportedStudent  # noqa: E402
from apps.kernel.errors import DomainError  # noqa: E402
from apps.payments import services as payments  # noqa: E402
from apps.payments.models import Receipt  # noqa: E402
from apps.permits import services as permits  # noqa: E402
from apps.permits.models import Permit, PermitBatch, PermitBatchRow, PermitLine  # noqa: E402
from apps.students import services as students  # noqa: E402
from apps.students.models import Student, TermRegistration  # noqa: E402
from apps.treasury import services as treasury  # noqa: E402
from apps.treasury.models import (  # noqa: E402
    BankAccount,
    BankReconciliation,
    BankWithdrawal,
    CashCount,
    CashSession,
    ExchangeRate,
    MoneyMovement,
    Transfer,
)

D = Decimal
ZERO = D("0.00")
DATABASE = str(connection.settings_dict["NAME"])
WAIT = 180


def person(name: str) -> User:
    return User.objects.get(email=f"{name}@demo.metc")


def key() -> str:
    return str(uuid.uuid4())


# What a process runs. Arguments are plain values, so they cross to a spawned process.


def job_collect(
    *,
    actor: str,
    permit_id: int,
    key: str,
    over: str = "0",
    account_id: int | None = None,
    reference: str = "",
) -> str:
    permit = Permit.objects.get(pk=permit_id)
    amount = permit.total + D(over)
    if account_id is None:
        parts = [payments.Part("cash", permit.currency_id, amount)]
    else:
        parts = [payments.Part("bank", permit.currency_id, amount, account_id, reference)]
    receipt = payments.collect(
        actor=person(actor), permit_id=permit_id, parts=parts, attempt_key=key
    )
    return f"receipt {receipt.pk}"


def job_cancel_permit(*, actor: str, permit_id: int) -> str:
    permits.cancel_permit(actor=person(actor), permit_id=permit_id, reason="سباق اصطناعي")
    return "cancelled"


def job_replace_permit(*, actor: str, permit_id: int, key: str) -> str:
    new = permits.replace_permit(
        actor=person(actor),
        permit_id=permit_id,
        reason="سباق اصطناعي",
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=key,
    )
    return f"permit {new.pk}"


def job_issue_permit(*, actor: str, enrollment_id: int, term_id: int, key: str) -> str:
    permit = permits.issue_permit(
        actor=person(actor),
        enrollment_id=enrollment_id,
        term_id=term_id,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=key,
    )
    return f"permit {permit.pk}"


def job_open_session(*, actor: str, counts: dict[str, str]) -> str:
    session = treasury.open_session(
        actor=person(actor),
        counts=[treasury.Count(c, D(a), "") for c, a in counts.items()],
    )
    return f"session {session.pk}"


def job_close_session(*, actor: str, session_id: int, counts: dict[str, str]) -> str:
    treasury.close_session(
        actor=person(actor),
        session_id=session_id,
        counts=[treasury.Count(c, D(a), "عدّ أثناء سباق اصطناعي") for c, a in counts.items()],
    )
    return "closed"


def job_deposit(
    *, actor: str, account_id: int, currency: str, amount: str, ref: str, key: str
) -> str:
    made = treasury.deposit(
        actor=person(actor),
        new=treasury.NewDeposit(
            bank_account_id=account_id, currency=currency, amount=D(amount), reference=ref
        ),
        attempt_key=key,
    )
    return f"transfer {made.pk}"


def job_withdraw(*, actor: str, account_id: int, amount: str, ref: str, key: str) -> str:
    made = treasury.withdraw(
        actor=person(actor),
        new=treasury.NewWithdrawal(
            bank_account_id=account_id,
            amount=D(amount),
            reference=ref,
            approval_reference=f"موافقة {ref}",
        ),
        attempt_key=key,
    )
    return f"withdrawal {made.pk}"


def job_move(*, actor: str, from_id: int, to_id: int, amount: str, ref: str, key: str) -> str:
    made = treasury.move_between_accounts(
        actor=person(actor),
        new=treasury.NewAccountTransfer(
            from_account_id=from_id, to_account_id=to_id, amount=D(amount), reference=ref
        ),
        attempt_key=key,
    )
    return f"transfer {made.pk}"


def job_reconcile(
    *, actor: str, account_id: int, day: str, balance: str, ref: str, key: str
) -> str:
    made = treasury.reconcile(
        actor=person(actor),
        new=treasury.NewReconciliation(
            bank_account_id=account_id,
            statement_date=date.fromisoformat(day),
            bank_balance=D(balance),
            reference=ref,
            explanation="مطابقة أثناء سباق اصطناعي",
        ),
        attempt_key=key,
    )
    return f"reconciliation {made.pk}"


def job_discount(*, actor: str, charge_id: int, key: str) -> str:
    made = fees.discount_tuition(
        actor=person(actor),
        charge_id=charge_id,
        percent=D("5"),
        reason="تخفيض اصطناعي أثناء سباق",
        attempt_key=key,
    )
    return f"discount {made.pk}"


def job_revoke_delegation(*, actor: str, delegation_id: int) -> str:
    access.revoke_discount_delegation(
        actor=person(actor), delegation_id=delegation_id, reason="سباق اصطناعي"
    )
    return "withdrawn"


def job_set_rate(*, actor: str, rate: str) -> str:
    made = treasury.set_rate(actor=person(actor), currency="USD", rate=D(rate))
    return f"rate {made.pk}"


def job_promote_within(*, actor: str, year_id: int) -> str:
    fees.promote_within_year(actor=person(actor), year_id=year_id)
    return "promoted"


def job_pay_expense(*, actor: str, request_id: int, key: str) -> str:
    request = ExpenseRequest.objects.get(pk=request_id)
    voucher = expenses.pay_expense_request(
        actor=person(actor), request_id=request_id, version=request.version, attempt_key=key
    )
    return f"voucher {voucher.pk}"


def job_revoke(*, actor: str, assignment_id: int) -> str:
    access.revoke_assignment(
        actor=person(actor), assignment_id=assignment_id, reason="سباق اصطناعي"
    )
    return "revoked"


def job_run_batch(*, actor: str, batch_id: int) -> str:
    permits.run_batch(actor=person(actor), batch_id=batch_id)
    return "ran"


def job_start_batch(*, actor: str, year_id: int, semester_no: int, key: str) -> str:
    batch = permits.start_batch(
        actor=person(actor),
        year_id=year_id,
        semester_no=semester_no,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=key,
    )
    return f"batch {batch.pk}"


def job_post_batch(*, actor: str, batch_id: int) -> str:
    imports.post_batch(actor=person(actor), batch_id=batch_id)
    return "posted"


JOBS: dict[str, Callable[..., str]] = {
    name.removeprefix("job_"): value
    for name, value in list(globals().items())
    if name.startswith("job_")
}


@dataclass(frozen=True)
class Call:
    job: str
    arguments: dict[str, Any]
    vanish: bool = False
    """Leave without a word once the command has returned: the response that was lost."""


@dataclass(frozen=True)
class Outcome:
    kind: str  # ok, refused, broke, gone
    detail: str


def _work(call: Call, pipe: Any) -> None:
    """Connect, say ready, wait for the word, run the command, and say how it ended."""
    try:
        connection.ensure_connection()
        pipe.send(("ready", ""))
        if not pipe.poll(WAIT):
            return
        pipe.recv()
        value = JOBS[call.job](**call.arguments)
        if call.vanish:
            os._exit(9)
        pipe.send(("ok", value))
    except DomainError as refusal:
        pipe.send(("refused", refusal.code))
    except Exception as error:
        pipe.send(("broke", f"{type(error).__name__}: {str(error)[:900]}"))


SPAWN = multiprocessing.get_context("spawn")


def start(calls: list[Call]) -> tuple[list[Any], list[Any]]:
    """Start a process per call, and let them all go once every one is connected.

    Pipes carry the word, not a barrier: named semaphores are not to be had everywhere.
    """
    workers, pipes = [], []
    for call in calls:
        ours, theirs = SPAWN.Pipe()
        worker = SPAWN.Process(target=_work, args=(call, theirs))
        worker.start()
        theirs.close()
        workers.append(worker)
        pipes.append(ours)
    for pipe in pipes:
        if not pipe.poll(WAIT) or pipe.recv()[0] != "ready":
            raise RuntimeError("a process did not get ready")
    for pipe in pipes:
        pipe.send("go")
    return workers, pipes


def finish(workers: list[Any], pipes: list[Any]) -> list[Outcome]:
    outcomes = []
    deadline = time.monotonic() + WAIT
    for worker, pipe in zip(workers, pipes, strict=True):
        try:
            if pipe.poll(max(0.0, deadline - time.monotonic())):
                outcomes.append(Outcome(*pipe.recv()))
            else:
                worker.kill()
                outcomes.append(Outcome("broke", "still running after the wait: stuck"))
        except EOFError:
            worker.join(10)
            outcomes.append(Outcome("gone", f"exit {worker.exitcode}"))
        worker.join(10)
    return outcomes


def race(calls: list[Call]) -> list[Outcome]:
    """Run the calls at once, each in its own process, and say how each ended."""
    return finish(*start(calls))


# One experiment's notes.


@dataclass
class Notes:
    name: str
    what: str = ""
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    skipped: str = ""
    recomputed: str = ""

    def say(self, text: str) -> None:
        self.lines.append(text)

    def expect(self, holds: bool, text: str) -> None:
        if not holds:
            self.problems.append(text)

    def tally(self, outcomes: list[Outcome], label: str = "", *, gone: int = 0) -> Counter[str]:
        counted: Counter[str] = Counter(
            o.kind if o.kind in ("ok", "gone") else f"{o.kind} {o.detail}" for o in outcomes
        )
        shown = ", ".join(f"{count} × {what}" for what, count in sorted(counted.items()))
        self.say(f"{label + ': ' if label else ''}{shown}")
        for outcome in outcomes:
            if outcome.kind == "broke":
                self.problems.append(f"a command broke: {outcome.detail}")
        if counted["gone"] != gone:
            self.problems.append(
                f"{counted['gone']} processes went without a word, {gone} were meant to"
            )
        return counted


class Skip(Exception):
    pass


# Reading the state.


def open_permits(currency: str = "SDG", *, department: str | None = None) -> list[Permit]:
    found = Permit.objects.filter(
        status="issued", currency_id=currency, expires_on__gte=timezone.localdate()
    ).exclude(kind="certificate")
    if department is not None:
        found = found.filter(enrollment__program__department__code=department)
    stale = PermitLine.objects.filter(amount__gt=F("charge__net") - F("charge__paid"))
    # A permit whose charge changed after it was issued is refused at the counter.
    return list(found.exclude(pk__in=stale.values("permit_id")).order_by("pk"))


def need(permits_found: list[Permit], count: int) -> list[Permit]:
    if len(permits_found) < count:
        raise Skip(f"needs {count} open permits, the copy has {len(permits_found)}")
    return permits_found[:count]


def box() -> CashSession:
    return CashSession.objects.get(status="open", business_date=timezone.localdate())


def on_hand(currency: str) -> Decimal:
    return treasury.cash_on_hand(box(), currency)


def account_in(currency: str, index: int = 0) -> BankAccount:
    return list(BankAccount.objects.filter(currency_id=currency, is_active=True).order_by("pk"))[
        index
    ]


def balance(account: BankAccount) -> Decimal:
    return treasury.bank_balance(BankAccount.objects.get(pk=account.pk))


def receipts_of(permit_ids: list[int]) -> int:
    return Receipt.objects.filter(permit_id__in=permit_ids).count()


def twice_numbered(model: Any) -> int:
    return model.objects.values("number").annotate(n=Count("pk")).filter(n__gt=1).count()


def movements_of(document_type: str, document_id: int) -> int:
    return MoneyMovement.objects.filter(
        document_type=document_type, document_id=document_id
    ).count()


# Experiments. Each starts from a fresh copy with today's box open, unless it says otherwise.


def one_permit_many_keys(n: Notes) -> None:
    n.what = "50 collections of one permit at once, each with its own key"
    permit = need(open_permits(), 1)[0]
    before = on_hand("SDG")
    counted = n.tally(
        race(
            [
                Call("collect", {"actor": "finance", "permit_id": permit.pk, "key": key()})
                for _ in range(50)
            ]
        )
    )
    n.expect(counted["ok"] == 1, f"{counted['ok']} collections succeeded, one was expected")
    n.expect(receipts_of([permit.pk]) == 1, f"{receipts_of([permit.pk])} receipts on the permit")
    n.expect(
        on_hand("SDG") - before == permit.total,
        f"the box rose by {on_hand('SDG') - before}, the permit is {permit.total}",
    )


def one_key_many_times(n: Notes) -> None:
    n.what = "one collection sent 50 times at once with one key"
    permit = need(open_permits(), 1)[0]
    one = key()
    outcomes = race(
        [
            Call("collect", {"actor": "finance", "permit_id": permit.pk, "key": one})
            for _ in range(50)
        ]
    )
    counted = n.tally(outcomes)
    answers = {o.detail for o in outcomes if o.kind == "ok"}
    n.expect(counted["ok"] == 50, f"{counted['ok']} of 50 were answered with the receipt")
    n.expect(len(answers) == 1, f"the answers name {len(answers)} receipts: {sorted(answers)}")
    n.expect(receipts_of([permit.pk]) == 1, f"{receipts_of([permit.pk])} receipts on the permit")


def one_key_two_bodies(n: Notes) -> None:
    n.what = "one key carrying two different collections of one permit, 10 of each at once"
    permit = need(open_permits(), 1)[0]
    one = key()
    calls = [
        Call(
            "collect",
            {"actor": "finance", "permit_id": permit.pk, "key": one, "over": "0" if i % 2 else "5"},
        )
        for i in range(20)
    ]
    outcomes = race(calls)
    counted = n.tally(outcomes)
    n.expect(receipts_of([permit.pk]) == 1, f"{receipts_of([permit.pk])} receipts on the permit")
    n.expect(counted["ok"] == 10, f"{counted['ok']} answered ok; the 10 of the first body were due")
    n.expect(
        counted["refused ATTEMPT_KEY_REUSED"] == 10,
        f"{counted['refused ATTEMPT_KEY_REUSED']} refused as a reused key; 10 were due",
    )
    winners = {calls[i].arguments["over"] for i, o in enumerate(outcomes) if o.kind == "ok"}
    n.expect(len(winners) == 1, "both bodies were answered ok under one key")


def one_key_two_permits(n: Notes) -> None:
    n.what = "one key carrying collections of two different permits at once"
    first, second = need(open_permits(), 2)
    one = key()
    counted = n.tally(
        race(
            [
                Call("collect", {"actor": "finance", "permit_id": p.pk, "key": one})
                for p in (first, second) * 5
            ]
        )
    )
    n.expect(
        receipts_of([first.pk, second.pk]) == 1,
        f"{receipts_of([first.pk, second.pk])} receipts under one key",
    )
    n.expect(counted["ok"] == 5, f"{counted['ok']} answered ok, 5 were due")


def two_cashiers(n: Notes) -> None:
    n.what = "two cashiers: 16 different permits at once, and 4 permits both reach for"
    shared = need(open_permits(department="BA"), 4)
    taken = {p.pk for p in shared}
    apart = [p for p in open_permits() if p.pk not in taken]
    apart = need(apart, 16)
    before = on_hand("SDG")
    numbers = Receipt.objects.count()
    calls = [Call("collect", {"actor": "finance", "permit_id": p.pk, "key": key()}) for p in apart]
    for permit in shared:
        calls.append(Call("collect", {"actor": "finance", "permit_id": permit.pk, "key": key()}))
        calls.append(Call("collect", {"actor": "accountant", "permit_id": permit.pk, "key": key()}))
    counted = n.tally(race(calls))
    every = [p.pk for p in apart + shared]
    made = Receipt.objects.filter(permit_id__in=every)
    n.expect(counted["ok"] == 20, f"{counted['ok']} collections succeeded, 20 were due")
    n.expect(made.count() == 20, f"{made.count()} receipts for 20 permits")
    n.expect(Receipt.objects.count() - numbers == 20, "receipts appeared outside the 20 permits")
    n.expect(twice_numbered(Receipt) == 0, "two receipts share a number")
    total = sum((p.total for p in apart + shared), ZERO)
    n.expect(
        on_hand("SDG") - before == total, f"the box rose by {on_hand('SDG') - before}, not {total}"
    )
    serials = sorted(made.values_list("number", flat=True))
    n.say(f"receipt numbers {serials[0]}–{serials[-1]}, {len(set(serials))} different")
    n.expect(
        serials[-1] - serials[0] == 19,
        "the 20 receipt numbers have a gap or a twin",
    )


def collect_or_cancel(n: Notes) -> None:
    n.what = "collecting a permit while the registrar cancels it, 8 permits at once"
    chosen = need(open_permits(), 8)
    calls = []
    for permit in chosen:
        calls.append(Call("collect", {"actor": "finance", "permit_id": permit.pk, "key": key()}))
        calls.append(Call("cancel_permit", {"actor": "chief", "permit_id": permit.pk}))
    outcomes = race(calls)
    n.tally(outcomes)
    for index, permit in enumerate(chosen):
        collected, cancelled = outcomes[2 * index], outcomes[2 * index + 1]
        after = Permit.objects.get(pk=permit.pk)
        receipts = receipts_of([permit.pk])
        n.expect(
            (collected.kind == "ok") != (cancelled.kind == "ok"),
            f"permit {permit.pk}: collect {collected.kind}, cancel {cancelled.kind}",
        )
        n.expect(
            receipts == (1 if after.status == "collected" else 0),
            f"permit {permit.pk} is {after.status} with {receipts} receipts",
        )
    states = Counter(Permit.objects.get(pk=p.pk).status for p in chosen)
    n.say(f"the permits ended: {dict(states)}")


def collect_or_replace(n: Notes) -> None:
    n.what = "collecting a permit while the registrar replaces it, 8 permits at once"
    chosen = need([p for p in open_permits() if p.kind == "individual"], 8)
    calls = []
    for permit in chosen:
        calls.append(Call("collect", {"actor": "finance", "permit_id": permit.pk, "key": key()}))
        calls.append(
            Call("replace_permit", {"actor": "chief", "permit_id": permit.pk, "key": key()})
        )
    outcomes = race(calls)
    n.tally(outcomes)
    for index, permit in enumerate(chosen):
        collected, replaced = outcomes[2 * index], outcomes[2 * index + 1]
        after = Permit.objects.get(pk=permit.pk)
        heirs = Permit.objects.filter(replaces_id=permit.pk).count()
        receipts = receipts_of([permit.pk])
        n.expect(
            not (collected.kind == "ok" and replaced.kind == "ok"),
            f"permit {permit.pk} was collected and replaced",
        )
        n.expect(
            receipts + heirs <= 1,
            f"permit {permit.pk} ({after.status}) has {receipts} receipts and {heirs} replacements",
        )
        live = Permit.objects.filter(enrollment_id=permit.enrollment_id, status="issued").count()
        n.expect(live <= 1, f"enrollment {permit.enrollment_id} holds {live} open permits")


def issue_at_once(n: Notes) -> None:
    n.what = "issuing a permit for one student four times at once, 6 students"
    chosen = need([p for p in open_permits() if p.kind == "individual"], 6)
    chief = person("chief")
    targets = []
    for permit in chosen:
        term_id = PermitLine.objects.filter(permit=permit).values_list(
            "charge__term_id", flat=True
        )[0]
        permits.cancel_permit(actor=chief, permit_id=permit.pk, reason="تجهيز سباق اصطناعي")
        targets.append((permit.enrollment_id, term_id))
    calls = [
        Call(
            "issue_permit",
            {"actor": "chief", "enrollment_id": enrollment, "term_id": term, "key": key()},
        )
        for enrollment, term in targets
        for _ in range(4)
    ]
    outcomes = race(calls)
    n.tally(outcomes)
    for index, (enrollment, _term) in enumerate(targets):
        mine = outcomes[4 * index : 4 * index + 4]
        won = sum(o.kind == "ok" for o in mine)
        live = Permit.objects.filter(enrollment_id=enrollment, status="issued").count()
        n.expect(won == 1, f"enrollment {enrollment}: {won} of 4 issues succeeded")
        n.expect(live == 1, f"enrollment {enrollment} holds {live} open permits")
    n.expect(twice_numbered(Permit) == 0, "two permits share a number")


def open_box_at_once(n: Notes) -> None:
    n.what = "opening today's box 10 times at once"
    counts = {c: str(a) for c, a in last_closing().items()}
    counted = n.tally(
        race(
            [
                Call(
                    "open_session",
                    {"actor": "finance" if i % 2 else "accountant", "counts": counts},
                )
                for i in range(10)
            ]
        )
    )
    sessions = CashSession.objects.filter(business_date=timezone.localdate())
    n.expect(counted["ok"] == 1, f"{counted['ok']} openings succeeded")
    n.expect(sessions.count() == 1, f"{sessions.count()} sessions for today")
    opening = CashCount.objects.filter(session__in=sessions, kind="opening").count()
    n.expect(opening == len(counts), f"{opening} opening counts for {len(counts)} currencies")


open_box_at_once.start = "shut"  # type: ignore[attr-defined]


def close_while_collecting(n: Notes) -> None:
    n.what = "closing the box while 12 permits are collected and 3 deposits leave it"
    chosen = need(open_permits(), 12)
    session = box()
    treasury.attach_figures([session])
    expected = {row.currency: row.expected for row in session.figures}  # type: ignore[attr-defined]
    counts = {c: str(expected.get(c, ZERO)) for c in ("SDG", "USD")}
    account = account_in("SDG")
    calls = [Call("collect", {"actor": "finance", "permit_id": p.pk, "key": key()}) for p in chosen]
    calls += [
        Call(
            "deposit",
            {
                "actor": "finance",
                "account_id": account.pk,
                "currency": "SDG",
                "amount": "100.00",
                "ref": f"RACE-CLOSE-{i}",
                "key": key(),
            },
        )
        for i in range(3)
    ]
    calls.append(
        Call("close_session", {"actor": "accountant", "session_id": session.pk, "counts": counts})
    )
    outcomes = race(calls)
    n.tally(outcomes)
    session.refresh_from_db()
    n.say(f"the session ended {session.status}")
    if outcomes[-1].kind == "ok":
        n.expect(session.status == "closed", "the close succeeded and the session is open")
        late = MoneyMovement.objects.filter(session=session, created_at__gt=session.closed_at)
        n.expect(late.count() == 0, f"{late.count()} movements entered the box after it closed")
        for count in CashCount.objects.filter(session=session, kind="closing"):
            moved = MoneyMovement.objects.filter(
                session=session, account_kind="cash", currency_id=count.currency_id
            ).aggregate(
                into=Sum("amount", filter=Q(direction="in")),
                out=Sum("amount", filter=Q(direction="out")),
            )
            opening = CashCount.objects.get(
                session=session, kind="opening", currency_id=count.currency_id
            ).counted
            due = opening + (moved["into"] or ZERO) - (moved["out"] or ZERO)
            n.expect(
                count.expected == due,
                f"the closing count of {count.currency_id} expected {count.expected}; "
                f"the session's movements make {due}",
            )
            n.say(
                f"closing {count.currency_id}: expected {count.expected}, movements {due}, "
                f"counted {count.counted}"
            )
    collected = sum(o.kind == "ok" for o in outcomes[:12])
    n.expect(
        receipts_of([p.pk for p in chosen]) == collected,
        "the receipts do not match the collections that succeeded",
    )


def drain_the_box(n: Notes) -> None:
    n.what = "10 deposits at once, each of 30% of the cash in the box"
    account = account_in("SDG")
    cash = on_hand("SDG")
    if cash <= 0:
        raise Skip("the box is empty")
    share = (cash * D("0.3")).quantize(D("0.01"))
    counted = n.tally(
        race(
            [
                Call(
                    "deposit",
                    {
                        "actor": "finance" if i % 2 else "accountant",
                        "account_id": account.pk,
                        "currency": "SDG",
                        "amount": str(share),
                        "ref": f"RACE-DRAIN-{i}",
                        "key": key(),
                    },
                )
                for i in range(10)
            ]
        )
    )
    left = on_hand("SDG")
    n.say(f"the box held {cash}, each deposit asked {share}, it holds {left}")
    n.expect(counted["ok"] == 3, f"{counted['ok']} deposits succeeded; the box covers 3")
    n.expect(left >= 0, f"the box is below zero: {left}")
    n.expect(left == cash - share * counted["ok"], "the box does not match the deposits made")


def one_reference_many_deposits(n: Notes) -> None:
    n.what = "10 deposits at once with one bank reference into one account, each its own key"
    account = account_in("SDG")
    before = balance(account)
    counted = n.tally(
        race(
            [
                Call(
                    "deposit",
                    {
                        "actor": "finance",
                        "account_id": account.pk,
                        "currency": "SDG",
                        "amount": "10.00",
                        "ref": "RACE-ONE-REF",
                        "key": key(),
                    },
                )
                for _ in range(10)
            ]
        )
    )
    made = Transfer.objects.filter(reference="RACE-ONE-REF").count()
    n.expect(
        counted["ok"] == 1 and made == 1, f"{counted['ok']} succeeded, {made} deposits written"
    )
    n.expect(balance(account) - before == D("10.00"), "the account rose by more than one deposit")


def one_reference_many_receipts(n: Notes) -> None:
    n.what = "8 permits paid at once by transfers that carry one bank reference"
    chosen = need(open_permits(), 8)
    account = account_in("SDG")
    counted = n.tally(
        race(
            [
                Call(
                    "collect",
                    {
                        "actor": "finance",
                        "permit_id": p.pk,
                        "key": key(),
                        "account_id": account.pk,
                        "reference": "RACE-TRF-1",
                    },
                )
                for p in chosen
            ]
        )
    )
    n.expect(counted["ok"] == 1, f"{counted['ok']} receipts took one bank reference")
    n.expect(receipts_of([p.pk for p in chosen]) == 1, "more than one receipt was written")


def drain_an_account(n: Notes) -> None:
    n.what = "10 withdrawals at once, each of 30% of an account's balance"
    accounts = sorted(
        BankAccount.objects.filter(currency_id="SDG", is_active=True), key=balance, reverse=True
    )
    account = accounts[0]
    held = balance(account)
    if held <= 0:
        raise Skip("no SDG account holds money")
    share = (held * D("0.3")).quantize(D("0.01"))
    cash = on_hand("SDG")
    counted = n.tally(
        race(
            [
                Call(
                    "withdraw",
                    {
                        "actor": "finance",
                        "account_id": account.pk,
                        "amount": str(share),
                        "ref": f"RACE-WD-{i}",
                        "key": key(),
                    },
                )
                for i in range(10)
            ]
        )
    )
    left = balance(account)
    n.say(f"the account held {held}, each withdrawal asked {share}, it holds {left}")
    n.expect(counted["ok"] == 3, f"{counted['ok']} withdrawals succeeded; the balance covers 3")
    n.expect(left >= 0, f"the account is below zero: {left}")
    n.expect(
        on_hand("SDG") - cash == share * counted["ok"], "the box did not take what left the bank"
    )


def moves_both_ways(n: Notes) -> None:
    n.what = "12 transfers A→B and 12 B→A between two accounts at once"
    first, second = account_in("SDG", 0), account_in("SDG", 1)
    cash = on_hand("SDG")
    if cash >= 2000:
        for account in (first, second):
            treasury.deposit(
                actor=person("finance"),
                new=treasury.NewDeposit(
                    bank_account_id=account.pk,
                    currency="SDG",
                    amount=D("1000.00"),
                    reference=f"RACE-FILL-{account.pk}",
                ),
                attempt_key=key(),
            )
    one, other = balance(first), balance(second)
    if one < 120 or other < 120:
        raise Skip("the two accounts do not hold 120 each")
    calls = []
    for i in range(12):
        calls.append(
            Call(
                "move",
                {
                    "actor": "finance",
                    "from_id": first.pk,
                    "to_id": second.pk,
                    "amount": "10.00",
                    "ref": f"RACE-AB-{i}",
                    "key": key(),
                },
            )
        )
        calls.append(
            Call(
                "move",
                {
                    "actor": "finance",
                    "from_id": second.pk,
                    "to_id": first.pk,
                    "amount": "10.00",
                    "ref": f"RACE-BA-{i}",
                    "key": key(),
                },
            )
        )
    counted = n.tally(race(calls))
    n.expect(counted["ok"] == 24, f"{counted['ok']} of 24 transfers succeeded")
    n.expect(
        balance(first) + balance(second) == one + other,
        "the two accounts together changed, and no money left them",
    )
    n.expect(
        balance(first) == one and balance(second) == other, "equal moves left unequal balances"
    )


def reconcile_at_once(n: Notes) -> None:
    n.what = "comparing one account with the bank's statement of yesterday 8 times at once"
    account = account_in("SDG")
    day = timezone.localdate() - timedelta(days=1)
    ledger = treasury.bank_balance(account, on=day)
    counted = n.tally(
        race(
            [
                Call(
                    "reconcile",
                    {
                        "actor": "finance",
                        "account_id": account.pk,
                        "day": day.isoformat(),
                        "balance": str(ledger + i),
                        "ref": f"RACE-STMT-{i}",
                        "key": key(),
                    },
                )
                for i in range(8)
            ]
        )
    )
    made = BankReconciliation.objects.filter(bank_account=account, statement_date=day)
    n.expect(counted["ok"] == 1, f"{counted['ok']} reconciliations of one day succeeded")
    n.expect(made.count() == 1, f"{made.count()} reconciliations of one day were written")
    for one in made:
        n.expect(one.ledger_balance == ledger, "the ledger balance is not the day's balance")
        n.expect(
            one.difference == one.bank_balance - one.ledger_balance,
            "the difference is not bank against ledger",
        )


def revoke_delegation_while_discounting(n: Notes) -> None:
    n.what = "withdrawing a registrar's discount delegation while that registrar grants 8 discounts"
    held = DiscountDelegation.objects.in_force().order_by("pk").first()
    if held is None:
        raise Skip("no delegation is in force")
    registrar = held.registrar
    name = registrar.email.split("@")[0]
    writable = students.enrollments_to_write(registrar)
    charges = list(
        Charge.objects.filter(
            fee_type="tuition",
            term__year__status="open",
            enrollment__admin_status="active",
            enrollment__in=writable,
            discount=0,
            net__gt=F("paid"),
        ).order_by("pk")[:8]
    )
    if len(charges) < 8:
        raise Skip(f"{name} has {len(charges)} charges to discount, 8 are needed")
    calls = [Call("discount", {"actor": name, "charge_id": c.pk, "key": key()}) for c in charges]
    calls.append(Call("revoke_delegation", {"actor": "academic", "delegation_id": held.pk}))
    outcomes = race(calls)
    n.tally(outcomes)
    made = Discount.objects.filter(charge__in=charges).count()
    n.say(f"{made} discounts were written, the withdrawal ended {outcomes[-1].kind}")
    n.expect(
        made == sum(o.kind == "ok" for o in outcomes[:8]),
        "the discounts do not match the commands that succeeded",
    )


def keyless_at_once(n: Notes) -> None:
    n.what = "commands that carry no key, each sent several times at once: rate, promotion, close"
    rates = ExchangeRate.objects.count()
    counted = n.tally(
        race([Call("set_rate", {"actor": "finance", "rate": "2900"}) for _ in range(8)]),
        "one rate 8 times",
    )
    n.expect(counted["ok"] == 1, f"{counted['ok']} approvals of one rate succeeded")
    n.expect(ExchangeRate.objects.count() - rates == 1, "the rate was written more than once")

    years = list(AcademicYear.objects.filter(status="open").order_by("pk"))
    before = TermRegistration.objects.count()
    n.tally(
        race(
            [
                Call("promote_within", {"actor": "chief", "year_id": year.pk})
                for year in years
                for _ in range(4)
            ]
        ),
        f"promotion within {len(years)} years, 4 times each",
    )
    n.say(f"{TermRegistration.objects.count() - before} registrations were opened")
    twins = (
        TermRegistration.objects.values("enrollment_id", "term_id")
        .annotate(c=Count("pk"))
        .filter(c__gt=1)
        .count()
    )
    n.expect(twins == 0, f"{twins} students are registered twice in one term")
    shares = (
        Charge.objects.filter(fee_type__in=("registration", "tuition"), origin="regular")
        .values("enrollment_id", "term_id", "fee_type")
        .annotate(c=Count("pk"))
        .filter(c__gt=1)
        .count()
    )
    n.expect(shares == 0, f"{shares} term shares were raised twice")

    session = box()
    treasury.attach_figures([session])
    counts = {row.currency: str(row.expected) for row in session.figures}  # type: ignore[attr-defined]
    counted = n.tally(
        race(
            [
                Call(
                    "close_session",
                    {"actor": "finance", "session_id": session.pk, "counts": counts},
                )
                for _ in range(6)
            ]
        ),
        "one close 6 times",
    )
    closing = CashCount.objects.filter(session=session, kind="closing").count()
    n.expect(counted["ok"] == 1, f"{counted['ok']} closes succeeded")
    n.expect(closing == len(counts), f"{closing} closing counts for {len(counts)} currencies")


def waiting_on_locks() -> int:
    with connections["default"].cursor() as cursor:
        cursor.execute("select pg_stat_clear_snapshot()")
        cursor.execute(
            "select count(*) from pg_stat_activity where datname = current_database() "
            "and wait_event_type = 'Lock'"
        )
        return int(cursor.fetchone()[0])


def wait_for(waiting: int, *, within: float = 60) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if waiting_on_locks() >= waiting:
            return True
        time.sleep(0.2)
    return False


def revoke_delegation_inside_a_discount(n: Notes) -> None:
    n.what = (
        "a registrar's discount is held at its year; the delegation is withdrawn; "
        "the discount is let go"
    )
    held = DiscountDelegation.objects.in_force().order_by("pk").first()
    if held is None:
        raise Skip("no delegation is in force")
    registrar = held.registrar
    name = registrar.email.split("@")[0]
    charge = (
        Charge.objects.filter(
            fee_type="tuition",
            term__year__status="open",
            enrollment__admin_status="active",
            enrollment__in=students.enrollments_to_write(registrar),
            discount=0,
            net__gt=F("paid"),
        )
        .select_related("term")
        .order_by("pk")
        .first()
    )
    if charge is None:
        raise Skip(f"{name} has no charge to discount")
    with transaction.atomic():
        # Holding the year stops the discount after it has claimed its key.
        list(
            AcademicYear.objects.select_for_update()
            .filter(pk=charge.term.year_id)
            .values_list("pk", flat=True)
        )
        discount = start([Call("discount", {"actor": name, "charge_id": charge.pk, "key": key()})])
        n.expect(wait_for(1), "the discount never reached the year")
        revoke = start([Call("revoke_delegation", {"actor": "academic", "delegation_id": held.pk})])
        met = wait_for(2, within=5)
        n.say(
            "the withdrawal waited for the discount"
            if met
            else "the withdrawal did not wait for the discount"
        )
    outcomes = finish(*discount) + finish(*revoke)
    n.tally(outcomes)
    n.say(f"the discount ended {outcomes[0].kind}, the withdrawal {outcomes[1].kind}")
    made = Discount.objects.filter(charge=charge).count()
    n.expect(made == (1 if outcomes[0].kind == "ok" else 0), f"{made} discounts on the charge")


def batch_while_issuing(n: Notes) -> None:
    n.what = "a batch of one year runs while permits of another year are issued to its students"
    pairs = sorted(
        set(
            TermRegistration.objects.studied()
            .filter(term__year__status="open")
            .values_list("term__year_id", "semester_no")
        )
        - set(PermitBatch.objects.values_list("year_id", "semester_no"))
    )
    chosen = None
    for year_id, semester in pairs:
        mine = TermRegistration.objects.studied().filter(
            term__year_id=year_id, semester_no=semester
        )
        others = (
            TermRegistration.objects.studied()
            .filter(enrollment_id__in=mine.values("enrollment_id"), term__year__status="open")
            .exclude(term__year_id=year_id)
        )
        if others.exists():
            chosen = (year_id, semester, list(others.values_list("enrollment_id", "term_id")))
            break
    if chosen is None:
        raise Skip("no fresh batch whose students also study in another open year")
    year_id, semester, elsewhere = chosen
    batch = permits.start_batch(
        actor=person("chief"),
        year_id=year_id,
        semester_no=semester,
        expires_on=timezone.localdate() + timedelta(days=7),
        attempt_key=key(),
    )
    calls = [Call("run_batch", {"actor": "chief", "batch_id": batch.pk})]
    calls += [
        Call("issue_permit", {"actor": "chief", "enrollment_id": e, "term_id": t, "key": key()})
        for e, t in elsewhere[:24]
    ]
    n.tally(race(calls))
    rows = PermitBatchRow.objects.filter(batch=batch)
    n.say(f"{len(calls) - 1} issues beside the batch; it wrote {rows.count()} rows")
    held = (
        Permit.objects.filter(status="issued")
        .values("enrollment_id")
        .annotate(c=Count("pk"))
        .filter(c__gt=1)
        .count()
    )
    n.expect(held == 0, f"{held} enrollments hold two open permits")
    n.expect(twice_numbered(Permit) == 0, "two permits share a number")
    batch.refresh_from_db()
    n.expect(batch.status == "done", f"the batch ended {batch.status}")


batch_while_issuing.template = "batch"  # type: ignore[attr-defined]


def pay_at_once(n: Notes) -> None:
    n.what = "paying one approved expense 10 times at once, and three expenses the box covers once"
    finance = person("finance")
    kind = ExpenseType.objects.filter(is_active=True).order_by("pk").first()
    if kind is None:
        raise Skip("no expense type")
    cash = on_hand("SDG")
    if cash < 100:
        raise Skip("the box holds less than 100")

    def approved(amount: Decimal, tag: str) -> int:
        request = expenses.submit_expense_request(
            actor=finance,
            new=expenses.NewRequest(
                type_id=kind.pk,
                payee="مورّد اصطناعي",
                purpose=f"سباق {tag}",
                expense_date=timezone.localdate(),
                currency="SDG",
                amount=amount,
            ),
            attempt_key=key(),
        )
        request = expenses.record_paper_approval(
            actor=finance,
            request_id=request.pk,
            version=request.version,
            reference=f"موافقة {tag}",
            approved_on=timezone.localdate(),
            attempt_key=key(),
        )
        return int(request.pk)

    one = approved(D("10.00"), "واحد")
    counted = n.tally(
        race(
            [Call("pay_expense", {"actor": "finance", "request_id": one, "key": key()})] * 1
            + [
                Call("pay_expense", {"actor": "finance", "request_id": one, "key": key()})
                for _ in range(9)
            ]
        ),
        "one request",
    )
    vouchers = ExpenseVoucher.objects.filter(request_id=one).count()
    n.expect(counted["ok"] == 1 and vouchers == 1, f"{counted['ok']} paid, {vouchers} vouchers")

    cash = on_hand("SDG")
    share = (cash * D("0.6")).quantize(D("0.01"))
    three = [approved(share, f"صندوق {i}") for i in range(3)]
    counted = n.tally(
        race(
            [
                Call("pay_expense", {"actor": "finance", "request_id": r, "key": key()})
                for r in three
            ]
        ),
        "three requests of 60% of the box",
    )
    left = on_hand("SDG")
    n.say(f"the box held {cash}, each asked {share}, it holds {left}")
    n.expect(counted["ok"] == 1, f"{counted['ok']} were paid; the box covers one")
    n.expect(left >= 0, f"the box is below zero: {left}")
    n.expect(twice_numbered(ExpenseVoucher) == 0, "two vouchers share a number")


def lost_response(n: Notes) -> None:
    n.what = "the response is lost after the commit, and the same request is sent again"
    permit = need(open_permits(), 1)[0]
    account = account_in("SDG")
    cases = [
        ("collect", {"actor": "finance", "permit_id": permit.pk}, Receipt),
        (
            "deposit",
            {
                "actor": "finance",
                "account_id": account.pk,
                "currency": "SDG",
                "amount": "10.00",
                "ref": "RACE-LOST-D",
            },
            Transfer,
        ),
        (
            "withdraw",
            {"actor": "finance", "account_id": account.pk, "amount": "5.00", "ref": "RACE-LOST-W"},
            BankWithdrawal,
        ),
    ]
    for job, arguments, model in cases:
        sent = {**arguments, "key": key()}
        before = model.objects.count()
        first = race([Call(job, sent, vanish=True)])[0]
        n.expect(first.kind == "gone", f"{job}: the first sender was meant to vanish: {first}")
        after_first = model.objects.count()
        again = race([Call(job, sent) for _ in range(3)])
        n.tally([first, *again], job, gone=1)
        n.expect(after_first - before == 1, f"{job}: the lost request wrote {after_first - before}")
        n.expect(model.objects.count() == after_first, f"{job}: sending again wrote another")
        n.expect(
            all(o.kind == "ok" for o in again) and len({o.detail for o in again}) == 1,
            f"{job}: sending again was not answered with the one document",
        )


def killed_in_the_middle(n: Notes) -> None:
    n.what = (
        "the process is killed inside the command, before its commit, and the request is sent again"
    )
    permit = need(open_permits(), 1)[0]
    sent = {"actor": "finance", "permit_id": permit.pk, "key": key()}
    receipts = Receipt.objects.count()
    with transaction.atomic():
        # Holding the permit's enrollment stops the command after it has claimed its key.
        list(Permit.objects.select_for_update().filter(pk=permit.pk).values_list("pk", flat=True))
        from apps.students.models import Enrollment

        list(
            Enrollment.objects.select_for_update()
            .filter(pk=permit.enrollment_id)
            .values_list("pk", flat=True)
        )
        workers, _pipes = start([Call("collect", sent)])
        n.expect(wait_for(1), "the command never reached the lock it was to be killed at")
        claimed = "?"
        if workers[0].pid:
            os.kill(workers[0].pid, signal.SIGKILL)
        workers[0].join(30)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and pid <> pg_backend_pid()"
            )
            if cursor.fetchone()[0] == 0:
                break
        time.sleep(0.2)
    claimed = IdempotencyKey.objects.filter(key=sent["key"]).count()
    n.say(f"after the kill: {Receipt.objects.count() - receipts} receipts, {claimed} keys kept")
    n.expect(Receipt.objects.count() == receipts, "a killed command left a receipt")
    n.expect(claimed == 0, "a killed command left its key claimed")
    n.expect(Permit.objects.get(pk=permit.pk).status == "issued", "the permit is no longer open")
    again = race([Call("collect", sent)])
    n.tally(again, "sent again")
    n.expect(again[0].kind == "ok", "the request sent again was not carried out")
    n.expect(receipts_of([permit.pk]) == 1, f"{receipts_of([permit.pk])} receipts on the permit")


def revoke_while_collecting(n: Notes) -> None:
    n.what = "ending the accountant's assignment while the accountant collects 6 permits"
    chosen = need(open_permits(department="BA"), 6)
    assignment = RoleAssignment.objects.active().get(user=person("accountant"), role="accountant")
    calls = [
        Call("collect", {"actor": "accountant", "permit_id": p.pk, "key": key()}) for p in chosen
    ]
    calls.append(Call("revoke", {"actor": "approver", "assignment_id": assignment.pk}))
    outcomes = race(calls)
    n.tally(outcomes)
    assignment.refresh_from_db()
    n.expect(outcomes[-1].kind == "ok", f"the assignment was not ended: {outcomes[-1]}")
    made = Receipt.objects.filter(permit_id__in=[p.pk for p in chosen])
    n.expect(
        made.count() == sum(o.kind == "ok" for o in outcomes[:-1]),
        "the receipts do not match the collections that succeeded",
    )
    if assignment.revoked_at is not None:
        late = made.filter(posted_at__gt=assignment.revoked_at).count()
        n.say(f"{made.count()} receipts, {late} of them posted after the assignment ended")
    after = race(
        [Call("collect", {"actor": "accountant", "permit_id": p.pk, "key": key()}) for p in chosen]
    )
    n.tally(after, "the same collections afterwards")
    n.expect(
        all(o.kind == "refused" for o in after), "a collection succeeded after the assignment ended"
    )


def batch_at_once(n: Notes) -> None:
    n.what = "starting one batch 4 times at once, then running it from 4 processes at once"
    pairs = sorted(
        set(
            TermRegistration.objects.studied()
            .filter(term__year__status="open")
            .values_list("term__year_id", "semester_no")
        )
        - set(PermitBatch.objects.values_list("year_id", "semester_no"))
    )
    if not pairs:
        raise Skip("every year and semester of the copy already has its batch")
    year_id, semester = pairs[0]
    started = race(
        [
            Call(
                "start_batch",
                {"actor": "chief", "year_id": year_id, "semester_no": semester, "key": key()},
            )
            for _ in range(4)
        ]
    )
    counted = n.tally(started, "start")
    batches = PermitBatch.objects.filter(year_id=year_id, semester_no=semester)
    n.expect(counted["ok"] == 1 and batches.count() == 1, f"{batches.count()} batches were started")
    batch = batches.get()
    ran = race([Call("run_batch", {"actor": "chief", "batch_id": batch.pk}) for _ in range(4)])
    n.tally(ran, "run")
    rows = PermitBatchRow.objects.filter(batch=batch)
    twins = rows.values("registration_id").annotate(c=Count("pk")).filter(c__gt=1).count()
    issued = rows.filter(outcome="issued")
    n.say(f"{rows.count()} rows, {issued.count()} issued")
    n.expect(rows.count() > 0, "the batch wrote no row")
    n.expect(twins == 0, f"{twins} registrations have two rows")
    n.expect(
        issued.values("permit_id").distinct().count() == issued.count(),
        "two rows name one permit",
    )
    held = (
        Permit.objects.filter(status="issued")
        .values("enrollment_id")
        .annotate(c=Count("pk"))
        .filter(c__gt=1)
        .count()
    )
    n.expect(held == 0, f"{held} enrollments hold two open permits")
    batch.refresh_from_db()
    n.expect(batch.status == "done", f"the batch ended {batch.status}")
    n.expect(twice_numbered(Permit) == 0, "two permits share a number")


batch_at_once.template = "batch"  # type: ignore[attr-defined]


def post_at_once(n: Notes) -> None:
    n.what = "posting one approved import batch from 4 processes at once"
    import load  # the load tool builds the workbook and takes it to the two approvals

    maker = load.Load(seed=77, steps=1, days=6, last_day=timezone.localdate())
    for name in ("chief", "finance"):
        maker.people[name] = person(name)
    before = ImportedStudent.objects.count()
    batch_id = maker.import_opening(
        4, post=False
    )  # the first four: the fifth owes its registration share
    if batch_id is None:
        raise Skip(f"the batch could not be prepared: {maker.refused}")
    outcomes = race(
        [Call("post_batch", {"actor": "chief", "batch_id": batch_id}) for _ in range(4)]
    )
    n.tally(outcomes)
    batch = ImportBatch.objects.get(pk=batch_id)
    posted = ImportedStudent.objects.count() - before
    twins = (
        ImportedStudent.objects.filter(batch_id=batch_id)
        .values("key")
        .annotate(c=Count("pk"))
        .filter(c__gt=1)
        .count()
    )
    n.say(f"the batch ended {batch.status} with {posted} students")
    n.expect(batch.status == "posted", f"the batch ended {batch.status}")
    n.expect(posted == 4, f"{posted} students were posted, 4 were in the file")
    n.expect(twins == 0, f"{twins} students were posted twice")


def two_batches_one_student(n: Notes) -> None:
    n.what = "two approved import files that share three students, posted at once (F-016)"
    import load

    ids = []
    for wanted in (3, 4):
        maker = load.Load(seed=78, steps=1, days=6, last_day=timezone.localdate())
        for name in ("chief", "finance"):
            maker.people[name] = person(name)
        # The same seed names the same students; other dice give the approvals other keys.
        maker.rng.seed(wanted)
        batch_id = maker.import_opening(wanted, post=False)
        if batch_id is None:
            raise Skip(f"a batch could not be prepared: {dict(maker.refused)}")
        if ImportBatch.objects.get(pk=batch_id).status != "approved":
            raise Skip(f"batch {batch_id} was not approved: {dict(maker.refused)}")
        ids.append(batch_id)
    before = Student.objects.count()
    outcomes = race([Call("post_batch", {"actor": "chief", "batch_id": b}) for b in ids * 2])
    n.tally(outcomes)
    states = [ImportBatch.objects.get(pk=b).status for b in ids]
    made = Student.objects.count() - before
    twins = ImportedStudent.objects.values("key").annotate(c=Count("pk")).filter(c__gt=1).count()
    n.say(f"the batches ended {states}; {made} students were opened")
    n.expect(made == 4, f"{made} students were opened for 4 different people")
    n.expect(twins == 0, f"{twins} students were posted twice")


EXPERIMENTS: list[Callable[[Notes], None]] = [
    one_permit_many_keys,
    one_key_many_times,
    one_key_two_bodies,
    one_key_two_permits,
    two_cashiers,
    collect_or_cancel,
    collect_or_replace,
    issue_at_once,
    open_box_at_once,
    close_while_collecting,
    drain_the_box,
    one_reference_many_deposits,
    one_reference_many_receipts,
    drain_an_account,
    moves_both_ways,
    reconcile_at_once,
    keyless_at_once,
    revoke_delegation_while_discounting,
    revoke_delegation_inside_a_discount,
    pay_at_once,
    lost_response,
    killed_in_the_middle,
    revoke_while_collecting,
    batch_at_once,
    batch_while_issuing,
    post_at_once,
    two_batches_one_student,
]


# The databases: a template is copied, yesterday's box closed, today's opened or left shut.


def last_closing() -> dict[str, Decimal]:
    """What the box was left with, as the system reads it when the box is opened again.

    The last closing count, or what the ledger expected where the box closed on its own
    and nobody counted it (design §4.7, `treasury.services._last_closing`). A box that ran
    its hours has no closing count at all, and an opening counted against nothing is
    refused as a difference left unexplained.
    """
    last = CashSession.objects.filter(status="closed").order_by("-opened_at", "-id").first()
    if last is None:
        return {"SDG": ZERO, "USD": ZERO}
    treasury.attach_figures([last])
    return {
        row.currency: row.expected if row.closing_counted is None else row.closing_counted
        for row in last.figures  # type: ignore[attr-defined]
    }


def psql(*arguments: str) -> None:
    done = subprocess.run(arguments, capture_output=True, text=True, check=False)
    if done.returncode:
        sys.stderr.write(done.stderr)
        raise SystemExit(2)


def copy(source: str, target: str) -> None:
    connections.close_all()
    psql("dropdb", "--if-exists", target)
    psql("createdb", "-T", source, target)


def prepare(template: str, *, opened: bool) -> None:
    """Copy the template into the race database and bring its box to today."""
    copy(template, DATABASE)
    finance = person("finance")
    today = timezone.localdate()
    held = CashSession.objects.filter(status="open").first()
    if held is not None and held.business_date >= today:
        sys.stderr.write(f"The template's box is open on {held.business_date}, not before today.\n")
        raise SystemExit(2)
    # A box past its hours is closed by the system, uncounted, and closing it by hand is
    # refused (SESSION_RAN_OUT). One still within them is counted and closed.
    if held is not None and treasury.close_run_out() is None:
        treasury.attach_figures([held])
        counts = [
            treasury.Count(row.currency, row.expected, "")
            for row in held.figures  # type: ignore[attr-defined]
        ]
        treasury.close_session(actor=finance, session_id=held.pk, counts=counts)
    if opened:
        treasury.open_session(
            actor=finance,
            counts=[treasury.Count(c, a, "") for c, a in last_closing().items()],
        )


def recompute() -> str:
    done = subprocess.run(
        [sys.executable, str(TOOLS / "recompute.py")],
        capture_output=True,
        text=True,
        check=False,
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"postgres:///{DATABASE}"},
    )
    said = done.stdout.splitlines()
    summary = [line for line in said if line.startswith("SUMMARY")]
    if not summary:
        return f"did not run: {done.stderr[-200:]}"
    # A check that was refused its call compared nothing: said beside the differences.
    unread = [line for line in said if line.startswith("NOT COMPARED")]
    return " ".join(summary[-1:] + unread)


def differences(summary: str) -> int:
    """How many differences a recompute summary names; -1 if it did not run."""
    found = re.search(r"(\d+) differences\.", summary)
    return int(found.group(1)) if found else -1


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--template", default="metc_review_load")
    parser.add_argument(
        "--batch-template",
        default="",
        help="A loaded database in which some year and semester has no batch yet.",
    )
    parser.add_argument("--only", default="")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--recompute", action="store_true")
    options = parser.parse_args()
    if options.list:
        for experiment in EXPERIMENTS:
            print(experiment.__name__)
        return
    if not DATABASE.endswith("_race"):
        sys.stderr.write(
            f"Refused: this drops its database, and «{DATABASE}» is not named *_race.\n"
        )
        raise SystemExit(2)
    wanted = {name.strip() for name in options.only.split(",") if name.strip()}
    unknown = wanted - {e.__name__ for e in EXPERIMENTS}
    if unknown:
        sys.stderr.write(f"Unknown experiments: {sorted(unknown)}\n")
        raise SystemExit(2)

    bases: dict[tuple[str, bool], str] = {}
    before: dict[str, str] = {}
    every: list[Notes] = []
    for experiment in EXPERIMENTS:
        if wanted and experiment.__name__ not in wanted:
            continue
        notes = Notes(experiment.__name__)
        every.append(notes)
        opened = getattr(experiment, "start", "open") == "open"
        template = options.template
        if getattr(experiment, "template", "") == "batch":
            template = options.batch_template
            if not template:
                notes.skipped = "needs --batch-template"
                continue
        base = bases.get((template, opened))
        if base is None:
            prepare(template, opened=opened)
            base = f"{DATABASE}_base{len(bases)}"
            copy(DATABASE, base)
            bases[template, opened] = base
            if options.recompute:
                before[base] = recompute()
        copy(base, DATABASE)
        started = time.monotonic()
        try:
            experiment(notes)
        except Skip as skip:
            notes.skipped = str(skip)
        except Exception as error:
            notes.problems.append(f"the experiment itself broke: {type(error).__name__}: {error}")
        notes.say(f"{time.monotonic() - started:.1f} s")
        if options.recompute and not notes.skipped:
            connections.close_all()
            notes.recomputed = recompute()
            was, now = differences(before[base]), differences(notes.recomputed)
            if now < 0 or now != was:
                notes.problems.append(
                    f"recompute: {now} differences after the experiment, {was} before it"
                )
            elif was:
                notes.recomputed += f" (the same {was} as before the experiment)"
            if "NOT COMPARED" in notes.recomputed:
                notes.problems.append("recompute: some checks were refused and did not compare")
        mark = "skipped" if notes.skipped else "PROBLEM" if notes.problems else "ok"
        print(f"[{mark}] {notes.name}: {notes.what}", flush=True)
        for line in notes.lines:
            print(f"    {line}")
        if notes.skipped:
            print(f"    skipped: {notes.skipped}")
        if notes.recomputed:
            print(f"    recompute: {notes.recomputed}")
        for problem in notes.problems:
            print(f"    !! {problem}")
    connections.close_all()
    for base in bases.values():
        psql("dropdb", "--if-exists", base)
    ran = [n for n in every if not n.skipped]
    bad = [n for n in ran if n.problems]
    print(
        f"\n{len(ran)} experiments ran, {len(every) - len(ran)} skipped, "
        f"{len(bad)} with a problem: {', '.join(n.name for n in bad) or 'none'}"
    )
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
