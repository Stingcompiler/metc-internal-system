"""Recompute every money figure from the posted documents and compare it with the system.

Phase 2 of the review ("money integrity"). The rules here are taken from the plan
(METC-Build-Plan.md) and the design (docs/01-system-design.md, the data dictionary in §4
and the money rules in §5), never from the command code: a figure the system stores or
reports is recomputed from the rows of its documents and the two are compared.

    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///<a database> \
        uv run python ../docs/review/tools/recompute.py

It only reads. Every connection it opens is put in read-only mode before anything else,
and it stops if the database does not confirm it. The HTTP API is called in-process
(GET only), without credentials, each report as the office that reads it at work: the
money reports as an existing finance manager, and the registration office's reports
(REGISTRY_REPORTS) and the discount delegations as the chief registrar, since a finance
manager is refused the first and sees none of the second.

One read of the system writes: the list of cash sessions first closes a box that ran its
hours. That step is put aside for the run (`leave_the_box_as_stored`), so the list is read
as the rows stand, and a box it would have closed is named in the notes.

For every check it prints how many rows it looked at, how many differ, and the first 20
differences: the table, the row, the system's value, the value recomputed here and a note.
A check marked [api] compares an HTTP response; one marked [stored] compares stored rows.
A check is [ok] only if it compared something and nothing differed. One that had nothing
to compare in this database is [none], and one whose call was refused is [UNREAD]: its
figures were not compared, whatever else it looked at.
The exit code is 1 if any check found a difference or could not read what it compares,
0 otherwise, 2 if it could not run.

RECOMPUTE_STATEMENTS=<n> limits the per-enrollment statement calls and the per-permit quote
calls (default: all).
"""

import json
import logging
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if not os.environ.get("DATABASE_URL"):
    sys.stderr.write("DATABASE_URL is required: name the database to read, e.g. metc_review.\n")
    raise SystemExit(2)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")
# Every libpq connection starts read-only, whoever opens it.
os.environ["PGOPTIONS"] = (
    os.environ.get("PGOPTIONS", "") + " -c default_transaction_read_only=on"
).strip()

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import connection  # noqa: E402
from django.db.backends.signals import connection_created  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
KHARTOUM = ZoneInfo("Africa/Khartoum")
SHOWN = 20
SHARES = ("registration", "tuition")
NUMBER = re.compile(r"-?\d+(\.\d+)?")
Row = dict[str, Any]


def read_only(sender: Any, connection: Any, **kwargs: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET default_transaction_read_only = on")


connection_created.connect(read_only)


def out(text: str = "") -> None:
    sys.stdout.write(text + "\n")


def rows(sql: str, params: tuple[Any, ...] = ()) -> list[Row]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, record, strict=True)) for record in cursor.fetchall()]


def half_up(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def dec(value: Any) -> Decimal | None:
    """A money value of the API (a string) as a Decimal, None kept."""
    if value is None:
        return None
    return Decimal(str(value))


def as_money(value: Any) -> Any:
    """A value of a report: a money string as a Decimal, anything else as it is."""
    if isinstance(value, str) and NUMBER.fullmatch(value):
        return Decimal(value)
    return value


def local_day(moment: datetime) -> date:
    return moment.astimezone(KHARTOUM).date()


def show(value: Any) -> str:
    if isinstance(value, Decimal):
        return f"{value:.2f}" if value == value.quantize(CENT) else str(value)
    return str(value)


@dataclass
class Check:
    code: str
    title: str
    rule: str
    api: bool = False
    checked: int = 0
    diffs: list[tuple[str, str, str, str, str]] = field(default_factory=list)
    # The calls this check was refused: what they would have answered was never compared.
    unread: list[str] = field(default_factory=list)

    def differ(self, table: str, row: Any, system: Any, mine: Any, note: str = "") -> None:
        self.diffs.append((table, str(row), show(system), show(mine), note))

    def compare(self, table: str, row: Any, system: Any, mine: Any, note: str = "") -> bool:
        self.checked += 1
        if system != mine:
            self.differ(table, row, system, mine, note)
            return False
        return True

    def expect(self, holds: bool, table: str, row: Any, system: Any, mine: Any, note: str) -> None:
        self.checked += 1
        if not holds:
            self.differ(table, row, system, mine, note)


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    reading: Check | None = None

    def check(self, code: str, title: str, rule: str, api: bool = False) -> Check:
        made = Check(code, title, rule, api)
        self.checks.append(made)
        if api:
            self.reading = made
        return made

    def under(self, check: Check) -> None:
        """The calls from here on are read for this check, where it is not the latest made."""
        self.reading = check

    def refused(self, call: str) -> None:
        """A call that was not answered: the check it was read for did not compare it."""
        if self.reading is None:
            self.note(f"API refused {call}, outside any check.")
        else:
            self.reading.unread.append(call)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def print(self) -> int:
        differing = 0
        unread = [check for check in self.checks if check.unread]
        empty = [check for check in self.checks if not check.checked and not check.unread]
        for check in self.checks:
            kind = "api" if check.api else "stored"
            if check.diffs:
                state = "DIFF"
            elif check.unread:
                state = "UNREAD"
            elif not check.checked:
                state = "none"
            else:
                state = "ok"
            out(
                f"[{state}] {check.code} [{kind}] {check.title}: "
                f"checked {check.checked}, differ {len(check.diffs)}"
                + (f", refused {len(check.unread)}" if check.unread else "")
            )
            out(f"       rule: {check.rule}")
            for call in check.unread[:SHOWN]:
                out(f"       ! not compared: {call}")
            if len(check.unread) > SHOWN:
                out(f"       ... and {len(check.unread) - SHOWN} more refused")
            for table, row, system, mine, note in check.diffs[:SHOWN]:
                tail = f" | {note}" if note else ""
                out(f"       - {table} {row}: system={system} recomputed={mine}{tail}")
            if len(check.diffs) > SHOWN:
                out(f"       ... and {len(check.diffs) - SHOWN} more")
            differing += bool(check.diffs)
        out()
        out("Notes (not counted as differences):")
        for note in self.notes or ["none"]:
            out(f"  * {note}")
        out()
        total = sum(len(check.diffs) for check in self.checks)
        looked = sum(check.checked for check in self.checks)
        out(
            f"SUMMARY: {len(self.checks)} checks, {looked} comparisons, "
            f"{differing} checks with differences, {total} differences."
        )
        if empty:
            out(
                f"NOTHING TO COMPARE in {len(empty)} checks (no such rows in this database): "
                + ", ".join(check.code for check in empty)
                + "."
            )
        if unread:
            out(
                f"NOT COMPARED: {len(unread)} checks were refused "
                f"{sum(len(check.unread) for check in unread)} calls and did not compare what "
                "those answer: " + ", ".join(check.code for check in unread) + ". "
                "No difference found is not a result for them."
            )
        return 1 if differing or unread else 0


class World:
    """Every posted row the recomputation needs, read once."""

    def __init__(self) -> None:
        self.database = rows("SELECT current_database() AS name")[0]["name"]
        self.today = local_day(datetime.now(tz=KHARTOUM))
        self.currencies = {c["code"]: c for c in rows("SELECT * FROM treasury_currency")}
        bases = [code for code, c in self.currencies.items() if c["is_base"]]
        self.base = bases[0] if len(bases) == 1 else None
        self.rates = rows("SELECT * FROM treasury_exchangerate ORDER BY effective_at, id")
        self.rate_by_id = {r["id"]: r for r in self.rates}
        self.years = {y["id"]: y for y in rows("SELECT * FROM college_academicyear")}
        self.terms = {t["id"]: t for t in rows("SELECT * FROM college_term")}
        self.fee_rates = rows("SELECT * FROM college_feerate ORDER BY effective_from, id")
        self.tariffs = rows("SELECT * FROM college_programtariff ORDER BY set_at, id")
        self.programs = {p["id"]: p for p in rows("SELECT * FROM college_program")}
        self.enrollments = {
            e["id"]: e
            for e in rows(
                "SELECT e.*, t.currency_id AS certificate_currency "
                "FROM students_enrollment e "
                "JOIN students_student s ON s.id = e.student_id "
                "JOIN students_priorcertificatetype t ON t.id = s.prior_certificate_type_id"
            )
        }
        self.registrations = rows("SELECT * FROM students_termregistration ORDER BY id")
        self.registered = {(r["enrollment_id"], r["term_id"]) for r in self.registrations}
        self.decisions = {d["id"]: d for d in rows("SELECT * FROM students_statusdecision")}
        self.charges = {c["id"]: c for c in rows("SELECT * FROM fees_charge ORDER BY id")}
        self.discounts = {d["charge_id"]: d for d in rows("SELECT * FROM fees_discount")}
        # A charge may be relieved more than once, each time by another decision (F-046).
        self.reliefs: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for relief in rows("SELECT * FROM fees_chargerelief ORDER BY id"):
            self.reliefs[relief["charge_id"]].append(relief)
        self.delegations = {d["id"]: d for d in rows("SELECT * FROM access_discountdelegation")}
        self.openings = {o["id"]: o for o in rows("SELECT * FROM fees_openingbalance")}
        self.credits = rows("SELECT * FROM fees_creditentry ORDER BY id")
        self.credit_by_id = {c["id"]: c for c in self.credits}
        self.permits = {p["id"]: p for p in rows("SELECT * FROM permits_permit ORDER BY id")}
        self.permit_lines = rows("SELECT * FROM permits_permitline ORDER BY id")
        self.batches = {b["id"]: b for b in rows("SELECT * FROM permits_permitbatch")}
        self.batch_rows = rows("SELECT * FROM permits_permitbatchrow ORDER BY id")
        self.receipts = {r["id"]: r for r in rows("SELECT * FROM payments_receipt ORDER BY id")}
        self.parts = rows("SELECT * FROM payments_receiptpart ORDER BY id")
        self.changes = {c["receipt_id"]: c for c in rows("SELECT * FROM payments_receiptchange")}
        self.allocations = rows("SELECT * FROM payments_allocation ORDER BY id")
        self.allocation_by_id = {a["id"]: a for a in self.allocations}
        self.moves = {m["id"]: m for m in rows("SELECT * FROM payments_paidmove ORDER BY id")}
        self.move_lines = rows("SELECT * FROM payments_paidmoveline ORDER BY id")
        self.papers = rows("SELECT * FROM payments_emergencyreceipt ORDER BY id")
        self.accounts = {a["id"]: a for a in rows("SELECT * FROM treasury_bankaccount")}
        self.sessions = {
            s["id"]: s for s in rows("SELECT * FROM treasury_cashsession ORDER BY business_date")
        }
        self.counts = rows("SELECT * FROM treasury_cashcount ORDER BY id")
        self.ledger = rows("SELECT * FROM treasury_moneymovement ORDER BY id")
        self.transfers = rows("SELECT * FROM treasury_transfer ORDER BY id")
        self.bank_fees = rows("SELECT * FROM treasury_bankfee ORDER BY id")
        self.withdrawals = rows("SELECT * FROM treasury_bankwithdrawal ORDER BY id")
        self.reconciliations = rows(
            "SELECT * FROM treasury_bankreconciliation ORDER BY statement_date, id"
        )
        self.vouchers = rows("SELECT * FROM expenses_expensevoucher ORDER BY id")
        self.requests = {r["id"]: r for r in rows("SELECT * FROM expenses_expenserequest")}
        self.certificates = rows("SELECT * FROM certificates_certificaterequest ORDER BY id")
        self.transitions = rows("SELECT * FROM certificates_certificatetransition ORDER BY id")
        self.reviews = rows("SELECT * FROM certificates_duesreview ORDER BY id")
        self.imported = rows("SELECT * FROM imports_importedstudent ORDER BY id")
        self.import_rows = rows("SELECT * FROM imports_importrow ORDER BY id")
        for row in self.import_rows:
            if isinstance(row["values"], str):
                row["values"] = json.loads(row["values"])

        self.parts_of: dict[int, list[Row]] = defaultdict(list)
        for part in self.parts:
            self.parts_of[part["receipt_id"]].append(part)
        self.lines_of: dict[int, list[Row]] = defaultdict(list)
        for line in self.permit_lines:
            self.lines_of[line["permit_id"]].append(line)
        self.allocations_of: dict[int, list[Row]] = defaultdict(list)
        for allocation in self.allocations:
            self.allocations_of[allocation["receipt_id"]].append(allocation)
        self.allocations_on: dict[int, list[Row]] = defaultdict(list)
        for allocation in self.allocations:
            self.allocations_on[allocation["charge_id"]].append(allocation)
        self.applied_on: dict[int, list[Row]] = defaultdict(list)
        for entry in self.credits:
            if entry["charge_id"] is not None:
                self.applied_on[entry["charge_id"]].append(entry)
        self.charges_of: dict[int, list[Row]] = defaultdict(list)
        for charge in self.charges.values():
            self.charges_of[charge["enrollment_id"]].append(charge)

        # What each charge's own documents say, never its stored columns.
        self.net: dict[int, Decimal] = {}
        self.paid: dict[int, Decimal] = {}
        allocated: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for allocation in self.allocations:
            allocated[allocation["charge_id"]] += allocation["amount"]
        moved: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for move in self.moves.values():
            moved[move["charge_id"]] += move["amount"]
        applied: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for entry in self.credits:
            if entry["charge_id"] is not None:
                applied[entry["charge_id"]] -= entry["amount"]
        self.allocated, self.moved, self.applied = allocated, moved, applied
        for charge_id, charge in self.charges.items():
            discount = self.discounts.get(charge_id, {}).get("amount", ZERO)
            self.net[charge_id] = charge["original"] - discount - self.relieved(charge_id)
            self.paid[charge_id] = allocated[charge_id] - moved[charge_id] + applied[charge_id]
        self.balance: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for entry in self.credits:
            self.balance[entry["enrollment_id"]] += entry["amount"]

    def relieved(self, charge_id: int) -> Decimal:
        """What the reliefs of a charge lift off it together."""
        return sum((r["amount"] for r in self.reliefs.get(charge_id, [])), ZERO)

    def remaining(self, charge_id: int) -> Decimal:
        return self.net[charge_id] - self.paid[charge_id]

    def left_at(self, charge_id: int, moment: datetime) -> Decimal:
        """What was left on a charge at a moment, from the documents posted up to it."""
        charge = self.charges[charge_id]
        left = charge["original"]
        for document in (self.discounts.get(charge_id), *self.reliefs.get(charge_id, [])):
            if document and document["decided_at"] <= moment:
                left -= document["amount"]
        for item in self.allocations_on[charge_id]:
            if self.receipts[item["receipt_id"]]["posted_at"] <= moment:
                left -= item["amount"]
        for move in self.moves.values():
            if move["charge_id"] == charge_id and move["created_at"] <= moment:
                left += move["amount"]
        for entry in self.applied_on[charge_id]:
            if entry["created_at"] <= moment:
                left += entry["amount"]
        return left

    def rate_at(self, currency: str, moment: datetime) -> Row | None:
        """The approved rate in force: the latest row of the currency up to the moment."""
        found = None
        for rate in self.rates:
            if rate["currency_id"] == currency and rate["effective_at"] <= moment:
                found = rate
        return found

    def fee_rate(
        self,
        fee_type: str,
        year_id: int,
        currency: str,
        day: date,
        timing: str = "",
        kind: Any = None,
    ) -> Row | None:
        found = None
        for rate in self.fee_rates:
            if (
                rate["fee_type"] == fee_type
                and rate["year_id"] == year_id
                and rate["currency_id"] == currency
                and rate["timing"] == timing
                and rate["certificate_kind_id"] == kind
                and rate["effective_from"] <= day
            ):
                found = rate
        return found

    def department_of(self, enrollment_id: int) -> int:
        return self.programs[self.enrollments[enrollment_id]["program_id"]]["department_id"]

    def is_due(self, charge: Row) -> bool:
        """Design, arrears: a term's share is due once registered in the term; any other fee
        from the day it is raised."""
        if charge["fee_type"] in SHARES:
            return (charge["enrollment_id"], charge["term_id"]) in self.registered
        return True


# --------------------------------------------------------------------------- 1. charges


def check_charges(w: World, rep: Report) -> None:
    net = rep.check(
        "1.1",
        "fees_charge.net against its documents",
        "net = original - Discount.amount - ChargeRelief.amount (plan §10; design §4.4)",
    )
    held = rep.check(
        "1.2",
        "fees_charge.discount and .relief against their documents",
        "Charge.discount = its Discount's amount or zero; Charge.relief = its relief's amount "
        "or zero (design §4.4)",
    )
    paid = rep.check(
        "1.3",
        "fees_charge.paid against its sources",
        "paid = sum of its allocations - what paid moves took off it + credit applied to it "
        "(design §5 rule 8)",
    )
    bounds = rep.check(
        "1.4",
        "recomputed paid within recomputed net",
        "0 <= paid <= net, original > 0 (design §4.4)",
    )
    for charge_id, charge in w.charges.items():
        discount = w.discounts.get(charge_id, {}).get("amount", ZERO)
        relief = w.relieved(charge_id)
        net.compare(
            "fees_charge",
            charge_id,
            charge["net"],
            w.net[charge_id],
            f"original {charge['original']} discount doc {discount} relief doc {relief}",
        )
        held.compare("fees_charge.discount", charge_id, charge["discount"], discount)
        held.compare("fees_charge.relief", charge_id, charge["relief"], relief)
        paid.compare(
            "fees_charge",
            charge_id,
            charge["paid"],
            w.paid[charge_id],
            f"allocations {w.allocated[charge_id]} moved off {w.moved[charge_id]} "
            f"credit applied {w.applied[charge_id]}",
        )
        fine = ZERO <= w.paid[charge_id] <= w.net[charge_id] and charge["original"] > 0
        bounds.expect(
            fine,
            "fees_charge",
            charge_id,
            f"paid {charge['paid']} net {charge['net']}",
            f"paid {w.paid[charge_id]} net {w.net[charge_id]}",
            "paid outside 0..net",
        )


def check_discounts_and_reliefs(w: World, rep: Report) -> None:
    amount = rep.check(
        "1.5",
        "fees_discount.amount from its percent",
        "amount = original x percent / 100, rounded half up to the piastre (design §4.4)",
    )
    policy = rep.check(
        "1.6",
        "discount within policy",
        "only on a tuition share, never registration; percent within the delegation's ceiling, "
        "decided inside its period by its registrar, not after it was withdrawn; not on a term "
        "of a year already closed (plan §3, §10)",
    )
    for charge_id, discount in w.discounts.items():
        charge = w.charges[charge_id]
        mine = half_up(charge["original"] * discount["percent"] / Decimal(100))
        amount.compare(
            "fees_discount",
            discount["id"],
            discount["amount"],
            mine,
            f"original {charge['original']} percent {discount['percent']}",
        )
        delegation = w.delegations[discount["delegation_id"]]
        day = local_day(discount["decided_at"])
        year = w.years[w.terms[charge["term_id"]]["year_id"]]
        problems = []
        if charge["fee_type"] != "tuition":
            problems.append(f"on a {charge['fee_type']} charge")
        if discount["percent"] > delegation["max_percent"]:
            problems.append(f"above the ceiling {delegation['max_percent']}")
        if not delegation["valid_from"] <= day <= delegation["valid_to"]:
            problems.append("outside the delegation's period")
        if delegation["revoked_at"] and delegation["revoked_at"] <= discount["decided_at"]:
            problems.append("after the delegation was withdrawn")
        if delegation["registrar_id"] != discount["decided_by_id"]:
            problems.append("decided by someone else than the delegation's registrar")
        if year["closed_at"] and year["closed_at"] <= discount["decided_at"]:
            problems.append("on a term of a closed year")
        policy.expect(
            not problems,
            "fees_discount",
            discount["id"],
            f"percent {discount['percent']}",
            "within policy",
            "; ".join(problems),
        )

    nothing_left = rep.check(
        "1.7",
        "a relieved charge has nothing left on it",
        "relief lifts what remained of the charge, what was paid stays paid: after it "
        "net = paid (design §4.4 «الرفع»)",
    )
    allowed = rep.check(
        "1.8",
        "relief on the charges and decisions it may reach",
        "relief on tuition and the withdrawal fee, and on a registration share for an internal "
        "transfer only; its decision is of the kind its reason names, on the charge's "
        "enrollment (design §4.4)",
    )
    kinds = {
        "freeze": ("freeze",),
        "request_cancelled": ("withdrawal", "freeze"),
        "transfer": ("transfer",),
        "academic_suspension": ("academic_suspension",),
    }
    for charge_id, reliefs in w.reliefs.items():
        charge = w.charges[charge_id]
        nothing_left.expect(
            w.remaining(charge_id) == 0,
            "fees_charge",
            charge_id,
            f"left {charge['net'] - charge['paid']}",
            f"left {w.remaining(charge_id)}, not zero",
            f"relief {[(r['amount'], r['reason']) for r in reliefs]}, "
            f"recomputed paid {w.paid[charge_id]}",
        )
        decided: set[int] = set()
        for relief in reliefs:
            decision = w.decisions[relief["decision_id"]]
            problems = []
            if charge["fee_type"] == "registration" and relief["reason"] not in (
                "transfer",
                "academic_suspension",
            ):
                problems.append("registration share relieved outside a transfer")
            if charge["fee_type"] not in ("registration", "tuition", "withdrawal"):
                problems.append(f"relief on a {charge['fee_type']} charge")
            if decision["kind"] not in kinds.get(relief["reason"], ()):
                problems.append(f"reason {relief['reason']} on a {decision['kind']} decision")
            if decision["enrollment_id"] != charge["enrollment_id"]:
                problems.append("decision of another enrollment")
            if relief["decision_id"] in decided:
                problems.append("a second relief of the charge by the same decision")
            decided.add(relief["decision_id"])
            allowed.expect(
                not problems,
                "fees_chargerelief",
                relief["id"],
                relief["reason"],
                "allowed",
                "; ".join(problems),
            )


def check_charge_amounts(w: World, rep: Report) -> None:
    imported = {i["enrollment_id"] for i in w.imported}
    tuition = rep.check(
        "1.9",
        "enrollment tuition from the tariff",
        "annual tuition = the program's tariff for the student's cohort in the student's "
        "currency, less the entry discount (plan §3). An imported file carries the tuition the "
        "college took, so only net = base - entry discount is checked for it (design §13)",
    )
    for enrollment_id, enrollment in w.enrollments.items():
        tuition.compare(
            "students_enrollment.tuition_annual_net",
            enrollment_id,
            enrollment["tuition_annual_net"],
            enrollment["tuition_annual_base"] - enrollment["entry_discount"],
        )
        if enrollment_id in imported:
            continue
        tariff = None
        for candidate in w.tariffs:
            if (
                candidate["program_id"] == enrollment["program_id"]
                and candidate["cohort_year_id"] == enrollment["admission_year_id"]
                and candidate["currency_id"] == enrollment["currency_id"]
                and candidate["set_at"] <= enrollment["created_at"]
            ):
                tariff = candidate
        tuition.compare(
            "students_enrollment.tuition_annual_base",
            enrollment_id,
            enrollment["tuition_annual_base"],
            tariff["annual_amount"] if tariff else None,
            "tariff in force when the enrollment was opened",
        )

    share = rep.check(
        "1.10",
        "the two shares of a year",
        "a term's registration share is half the annual registration fee in force the day it "
        "was raised, its tuition share half the enrollment's annual tuition; an odd piastre "
        "goes to the second term, so the two shares are the annual amount exactly "
        "(plan §2, §3; design §4.4 «ما ينشئه القيد»)",
    )
    other = rep.check(
        "1.11",
        "withdrawal, exam and certificate fees from the fee guide",
        "the charge is raised with the guide's amount in force that day, in the student's "
        "currency: the withdrawal fee by the request's timing, the certificate fee by its kind "
        "(plan §3 «دليل الرسوم»)",
    )
    withdrawal_decision = {}
    for permit in w.permits.values():
        if permit["decision_id"]:
            for line in w.lines_of[permit["id"]]:
                withdrawal_decision.setdefault(line["charge_id"], permit["decision_id"])
    certificate_kind = {c["fee_charge_id"]: c["kind_id"] for c in w.certificates}
    skipped: Counter[str] = Counter()
    for charge_id, charge in w.charges.items():
        term = w.terms[charge["term_id"]]
        day = local_day(charge["created_at"])
        currency = charge["currency_id"]
        if charge["origin"] != "regular":
            skipped[charge["origin"]] += 1
            continue
        if charge["fee_type"] in SHARES:
            if charge["fee_type"] == "tuition":
                annual = w.enrollments[charge["enrollment_id"]]["tuition_annual_net"]
                source = "enrollment annual tuition"
            else:
                rate = w.fee_rate("registration", term["year_id"], currency, day)
                annual = rate["amount"] if rate else None
                source = "registration fee in force"
            if annual is None:
                share.compare("fees_charge.original", charge_id, charge["original"], None, source)
                continue
            first = (annual / 2).quantize(CENT, rounding=ROUND_DOWN)
            mine = first if term["half"] == 1 else annual - first
            share.compare(
                "fees_charge.original",
                charge_id,
                charge["original"],
                mine,
                f"{charge['fee_type']} half {term['half']}, {source} {annual}",
            )
        elif charge["fee_type"] == "withdrawal":
            decision = w.decisions.get(withdrawal_decision.get(charge_id))
            if decision is None:
                found = [
                    d
                    for d in w.decisions.values()
                    if d["kind"] == "withdrawal"
                    and d["enrollment_id"] == charge["enrollment_id"]
                    and d["term_id"] == charge["term_id"]
                ]
                decision = found[-1] if found else None
            timing = decision["timing"] if decision else ""
            rate = w.fee_rate("withdrawal", term["year_id"], currency, day, timing)
            other.compare(
                "fees_charge.original",
                charge_id,
                charge["original"],
                rate["amount"] if rate else None,
                f"withdrawal fee, timing «{timing}»",
            )
        elif charge["fee_type"] == "exam":
            rate = w.fee_rate("exam", term["year_id"], currency, day)
            other.compare(
                "fees_charge.original",
                charge_id,
                charge["original"],
                rate["amount"] if rate else None,
                "exam fee",
            )
        elif charge["fee_type"] == "certificate":
            kind = certificate_kind.get(charge_id)
            rate = w.fee_rate("certificate", term["year_id"], currency, day, "", kind)
            other.compare(
                "fees_charge.original",
                charge_id,
                charge["original"],
                rate["amount"] if rate else None,
                f"certificate kind {kind}",
            )
        else:
            skipped[charge["fee_type"]] += 1
    for name, count in sorted(skipped.items()):
        rep.note(
            f"1.10/1.11: {count} charge(s) of origin or fee «{name}» have no amount rule in the "
            "plan to recompute their original from (opening charges are compared with the "
            "import file in 4.5)."
        )

    currency = rep.check(
        "1.12",
        "the student's currency",
        "a charge is in its enrollment's currency, and the enrollment's currency is the one of "
        "the student's prior certificate type (plan §2 «عملة الطالب»)",
    )
    for charge_id, charge in w.charges.items():
        enrollment = w.enrollments[charge["enrollment_id"]]
        currency.compare(
            "fees_charge.currency", charge_id, charge["currency_id"], enrollment["currency_id"]
        )
    for enrollment_id, enrollment in w.enrollments.items():
        currency.compare(
            "students_enrollment.currency",
            enrollment_id,
            enrollment["currency_id"],
            enrollment["certificate_currency"],
            "currency of the prior certificate type",
        )

    order = rep.check(
        "1.13",
        "registration share settled before tuition",
        "within a term the registration share is taken first, then tuition: a tuition share "
        "holds paid money only when the term's registration share has nothing left "
        "(plan §3, §14; design §5 rule 5)",
    )
    by_term: dict[tuple[int, int], dict[str, Row]] = defaultdict(dict)
    for charge in w.charges.values():
        if charge["fee_type"] in SHARES:
            by_term[(charge["enrollment_id"], charge["term_id"])][charge["fee_type"]] = charge
    for (enrollment_id, term_id), pair in by_term.items():
        if "tuition" not in pair or "registration" not in pair:
            continue
        tuition_paid = w.paid[pair["tuition"]["id"]]
        left = w.remaining(pair["registration"]["id"])
        order.expect(
            not (tuition_paid > 0 and left > 0),
            "fees_charge",
            pair["tuition"]["id"],
            f"tuition paid {tuition_paid}",
            f"registration share still owes {left}",
            f"enrollment {enrollment_id} term {term_id}",
        )


# --------------------------------------------------------------------------- 2. permits


def check_permits(w: World, rep: Report) -> None:
    total = rep.check(
        "2.1",
        "permits_permit.total against its lines",
        "the lines of a permit add up to its total; every line names a charge of the permit's "
        "enrollment in the permit's currency, which is the enrollment's (design §4.5)",
    )
    for permit_id, permit in w.permits.items():
        lines = w.lines_of[permit_id]
        total.compare(
            "permits_permit",
            permit_id,
            permit["total"],
            sum((line["amount"] for line in lines), ZERO),
        )
        enrollment = w.enrollments[permit["enrollment_id"]]
        total.compare(
            "permits_permit.currency", permit_id, permit["currency_id"], enrollment["currency_id"]
        )
        for line in lines:
            charge = w.charges[line["charge_id"]]
            total.expect(
                charge["enrollment_id"] == permit["enrollment_id"]
                and charge["currency_id"] == permit["currency_id"],
                "permits_permitline",
                line["id"],
                f"charge {charge['id']} of enrollment {charge['enrollment_id']} "
                f"{charge['currency_id']}",
                f"enrollment {permit['enrollment_id']} {permit['currency_id']}",
                "line on another enrollment's charge or in another currency",
            )

    one = rep.check(
        "2.2",
        "one issued permit per enrollment; collected means one receipt",
        "an enrollment holds one issued permit at most; a permit is collected exactly when one "
        "posted receipt names it, and no permit has two (design §4.5, §5 rule 8)",
    )
    issued = Counter(p["enrollment_id"] for p in w.permits.values() if p["status"] == "issued")
    for enrollment_id, count in issued.items():
        one.compare("permits_permit (issued)", f"enrollment {enrollment_id}", count, 1)
    receipts_of = Counter(r["permit_id"] for r in w.receipts.values())
    for permit_id, permit in w.permits.items():
        expected = 1 if permit["status"] == "collected" else 0
        one.compare(
            "payments_receipt per permit",
            permit_id,
            receipts_of[permit_id],
            expected,
            f"permit status {permit['status']}",
        )

    closed = rep.check(
        "2.3",
        "nothing issued or collected in a closed year",
        "a closed year takes no permit and no collection: no permit of the year is issued, and "
        "no receipt of one is posted, after the year was closed (plan §4.1; design §4.5)",
    )
    for permit_id, permit in w.permits.items():
        shut = w.years[permit["year_id"]]["closed_at"]
        closed.expect(
            shut is None or permit["created_at"] <= shut,
            "permits_permit",
            permit_id,
            permit["created_at"],
            f"before the year closed at {shut}",
            "issued after the close",
        )
    for receipt_id, receipt in w.receipts.items():
        shut = w.years[w.permits[receipt["permit_id"]]["year_id"]]["closed_at"]
        closed.expect(
            shut is None or receipt["posted_at"] <= shut,
            "payments_receipt",
            receipt_id,
            receipt["posted_at"],
            f"before the year closed at {shut}",
            "posted after the close",
        )

    over = [
        (line["permit_id"], line["charge_id"], line["amount"], w.remaining(line["charge_id"]))
        for line in w.permit_lines
        if w.permits[line["permit_id"]]["status"] == "issued"
        and line["amount"] > w.remaining(line["charge_id"])
    ]
    if over:
        sample = ", ".join(f"permit {p} charge {c}: line {a} > left {r}" for p, c, a, r in over[:5])
        rep.note(
            f"2.x: {len(over)} line(s) of issued permits ask for more than is left on their "
            f"charge today ({sample}). The design lets this stand until the permit is replaced "
            "(collection refuses it), so it is listed, not counted."
        )


# --------------------------------------------------------------------------- 3. receipts


def part_worth(w: World, receipt: Row, part: Row) -> tuple[Decimal | None, Row | None, str]:
    """What a part is worth in the receipt's currency by design §5 rules 2 and 4."""
    if part["currency_id"] == receipt["currency_id"]:
        return part["amount"], None, "same currency"
    if w.base not in (part["currency_id"], receipt["currency_id"]):
        return None, None, "neither currency is the base currency"
    foreign = part["currency_id"] if receipt["currency_id"] == w.base else receipt["currency_id"]
    rate = w.rate_at(foreign, receipt["posted_at"])
    if rate is None:
        return None, None, f"no approved {foreign} rate at posting"
    if receipt["currency_id"] == w.base:
        return half_up(part["amount"] * rate["rate"]), rate, f"x {rate['rate']}"
    return half_up(part["amount"] / rate["rate"]), rate, f"/ {rate['rate']}"


def quoted(total: Decimal, rate: Decimal, into_base: bool) -> Decimal:
    """What pays a total in the other currency: its value there, rounded up to the piastre
    (design §4.5 «quote»). into_base: the total is in the base currency and is paid in the
    foreign one."""
    exact = total / rate if into_base else total * rate
    return exact.quantize(CENT, rounding=ROUND_CEILING)


def check_receipts(w: World, rep: Report) -> dict[int, Decimal]:
    conversion = rep.check(
        "3.1",
        "each receipt part converted to the permit's currency",
        "a part in the receipt's currency carries no rate; another currency carries the "
        "approved rate in force at posting and is worth amount x rate (pound receipt) or "
        "amount / rate (dollar receipt), rounded half up to the piastre (design §5 rules 2, 4, "
        "§4.6)",
    )
    change_rule = rep.check(
        "3.2",
        "the change handed back",
        "change in the receipt's currency is worth its amount and carries no rate; in the other "
        "currency it carries the rate in force and is the value of the excess; change only on a "
        "receipt that took no transfer (design §4.6)",
    )
    identity = rep.check(
        "3.3",
        "the receipt identity",
        "sum of the parts' equivalents - the change's equivalent - what was credited = the "
        "permit's amount exactly, which is the receipt's total (design §5 rule 3)",
    )
    allocation = rep.check(
        "3.4",
        "allocations of a receipt",
        "the allocations add up to the receipt's total and are the permit's lines, charge by "
        "charge, on charges of the receipt's enrollment and currency (design §4.6, §7)",
    )
    says = rep.check(
        "3.5",
        "a receipt says what its permit says",
        "student, currency and amount of the receipt are the permit's; a cash part needs the "
        "session of the receipt's business day (design §4.6)",
    )
    credited = rep.check(
        "3.6",
        "what a receipt credited",
        "credited is zero with no credit row, or names one credit row of source «overpaid» of "
        "the same amount, enrollment and currency; never more than the transfers brought; "
        "only a receipt with a transfer credits (design §4.6)",
    )
    worth_of: dict[int, Decimal] = {}
    for receipt_id, receipt in w.receipts.items():
        permit = w.permits[receipt["permit_id"]]
        parts = w.parts_of[receipt_id]
        change = w.changes.get(receipt_id)
        others = {p["currency_id"] for p in parts} | ({change["currency_id"]} if change else set())
        others.discard(receipt["currency_id"])
        conversion.expect(
            len(others) <= 1,
            "payments_receipt",
            receipt_id,
            sorted(others),
            "one at most",
            "more than one other currency on a receipt",
        )
        worth_sum = ZERO
        bank_worth = ZERO
        computable = True
        for part in parts:
            mine, rate, how = part_worth(w, receipt, part)
            same = part["currency_id"] == receipt["currency_id"]
            stored = part["amount"] if same and part["equivalent"] is None else part["equivalent"]
            conversion.compare(
                "payments_receiptpart.equivalent",
                part["id"],
                stored,
                mine,
                f"{part['amount']} {part['currency_id']} {how}",
            )
            conversion.compare(
                "payments_receiptpart.rate",
                part["id"],
                part["rate_id"],
                rate["id"] if rate else None,
                "the rate in force at posted_at",
            )
            conversion.compare(
                "payments_receiptpart.rate_value",
                part["id"],
                part["rate_value"],
                rate["rate"] if rate else None,
            )
            if mine is None:
                computable = False
                mine = stored or ZERO
            worth_sum += mine
            if part["method"] == "bank":
                bank_worth += mine
        worth_of[receipt_id] = worth_sum
        change_worth = ZERO
        if change:
            has_bank = any(p["method"] == "bank" for p in parts)
            change_rule.expect(
                not has_bank,
                "payments_receiptchange",
                change["id"],
                "change beside a transfer",
                "no change",
                "cash over a permit beside a transfer is refused",
            )
            excess = worth_sum - receipt["credited"] - permit["total"]
            change_rule.compare(
                "payments_receiptchange.equivalent",
                change["id"],
                change["equivalent"],
                excess,
                "the excess of the parts over the permit",
            )
            if change["currency_id"] == receipt["currency_id"]:
                change_rule.compare(
                    "payments_receiptchange.amount", change["id"], change["amount"], excess
                )
                change_rule.compare(
                    "payments_receiptchange.rate", change["id"], change["rate_id"], None
                )
            else:
                foreign = (
                    change["currency_id"]
                    if receipt["currency_id"] == w.base
                    else receipt["currency_id"]
                )
                rate = w.rate_at(foreign, receipt["posted_at"])
                change_rule.compare(
                    "payments_receiptchange.rate",
                    change["id"],
                    change["rate_id"],
                    rate["id"] if rate else None,
                )
                if rate:
                    into_base = receipt["currency_id"] == w.base
                    all_in_it = all(p["currency_id"] == change["currency_id"] for p in parts)
                    if all_in_it:
                        asked = quoted(permit["total"], rate["rate"], into_base)
                        mine = sum((p["amount"] for p in parts), ZERO) - asked
                        how = f"paid less the {asked} that pays the permit"
                    else:
                        mine = half_up(
                            excess / rate["rate"] if into_base else excess * rate["rate"]
                        )
                        how = "the excess valued in the change's currency"
                    change_rule.compare(
                        "payments_receiptchange.amount", change["id"], change["amount"], mine, how
                    )
            # In the receipt's currency the change is worth its amount; in the other it is
            # worth what its own row says, which 3.2 holds to the excess.
            same = change["currency_id"] == receipt["currency_id"]
            change_worth = change["amount"] if same else change["equivalent"]
        left = worth_sum - change_worth - receipt["credited"]
        note = "" if computable else "a part had no rate to recompute with; its stored value used"
        identity.compare("payments_receipt (identity)", receipt_id, permit["total"], left, note)
        identity.compare("payments_receipt.total", receipt_id, receipt["total"], permit["total"])

        allocations = w.allocations_of[receipt_id]
        allocation.compare(
            "payments_allocation (sum)",
            f"receipt {receipt_id}",
            receipt["total"],
            sum((a["amount"] for a in allocations), ZERO),
        )
        mine_lines = sorted((a["charge_id"], a["amount"]) for a in allocations)
        permit_lines = sorted((x["charge_id"], x["amount"]) for x in w.lines_of[permit["id"]])
        allocation.compare(
            "payments_allocation (lines)",
            f"receipt {receipt_id}",
            mine_lines,
            permit_lines,
            "allocations against the permit's lines",
        )
        for item in allocations:
            charge = w.charges[item["charge_id"]]
            allocation.expect(
                charge["enrollment_id"] == receipt["enrollment_id"]
                and charge["currency_id"] == receipt["currency_id"],
                "payments_allocation",
                item["id"],
                f"charge {charge['id']}",
                "a charge of the receipt's enrollment and currency",
                "",
            )

        says.compare(
            "payments_receipt.enrollment",
            receipt_id,
            receipt["enrollment_id"],
            permit["enrollment_id"],
        )
        says.compare(
            "payments_receipt.currency", receipt_id, receipt["currency_id"], permit["currency_id"]
        )
        has_cash = any(p["method"] == "cash" for p in parts) or change is not None
        session = w.sessions.get(receipt["session_id"])
        if has_cash:
            says.expect(
                session is not None and session["business_date"] == receipt["business_date"],
                "payments_receipt.session",
                receipt_id,
                receipt["session_id"],
                "the session of its business day",
                "cash without the day's session",
            )

        entry = w.credit_by_id.get(receipt["credit_id"])
        if receipt["credited"] == 0:
            credited.compare("payments_receipt.credit", receipt_id, receipt["credit_id"], None)
        else:
            mine_entry = (
                (entry["source"], entry["amount"], entry["enrollment_id"], entry["currency_id"])
                if entry
                else None
            )
            credited.compare(
                "payments_receipt.credit",
                receipt_id,
                mine_entry,
                ("overpaid", receipt["credited"], receipt["enrollment_id"], receipt["currency_id"]),
            )
            credited.expect(
                receipt["credited"] <= bank_worth,
                "payments_receipt.credited",
                receipt_id,
                receipt["credited"],
                f"at most {bank_worth}",
                "more than the transfers brought",
            )

    sums = rep.check(
        "3.7",
        "all allocations against all receipts",
        "sum of allocations = sum of receipts, in each currency (design §5 rule 8)",
    )
    receipt_sum: dict[str, Decimal] = defaultdict(lambda: ZERO)
    allocation_sum: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for receipt in w.receipts.values():
        receipt_sum[receipt["currency_id"]] += receipt["total"]
    for item in w.allocations:
        allocation_sum[w.charges[item["charge_id"]]["currency_id"]] += item["amount"]
    for code in sorted(set(receipt_sum) | set(allocation_sum)):
        sums.compare("payments_allocation", code, allocation_sum[code], receipt_sum[code])

    reference = rep.check(
        "3.8",
        "a bank transfer is taken once",
        "one bank reference is taken once in its account, read without spaces and in capitals "
        "(plan §10; design §4.6)",
    )
    taken = Counter(
        (p["bank_account_id"], "".join(p["bank_reference"].split()).upper())
        for p in w.parts
        if p["method"] == "bank"
    )
    for key, count in taken.items():
        reference.compare("payments_receiptpart (reference)", key, count, 1)
    return worth_of


def check_emergency(w: World, rep: Report) -> None:
    paper_rule = rep.check(
        "3.9",
        "paper receipts posted later",
        "allocated: a receipt of source «emergency» of its permit, day, session and enrollment, "
        "whose cash is the paper's amount in the paper's currency; credited: a credit row of "
        "source «emergency» of the paper's amount, currency and enrollment; held: neither. The "
        "paper's session is the session of the day it was written (plan §4; design §4.6)",
    )
    named = set()
    for paper in w.papers:
        session = w.sessions.get(paper["session_id"])
        paper_rule.expect(
            session is not None and session["business_date"] == paper["business_date"],
            "payments_emergencyreceipt.session",
            paper["id"],
            paper["session_id"],
            "the session of its day",
            "",
        )
        if paper["outcome"] == "allocated":
            receipt = w.receipts.get(paper["receipt_id"])
            named.add(paper["receipt_id"])
            cash = [
                (p["currency_id"], p["amount"])
                for p in w.parts_of[paper["receipt_id"]]
                if p["method"] == "cash"
            ]
            mine = (
                (
                    receipt["source"],
                    receipt["permit_id"],
                    receipt["enrollment_id"],
                    receipt["business_date"],
                    receipt["session_id"],
                    cash,
                )
                if receipt
                else None
            )
            paper_rule.compare(
                "payments_emergencyreceipt (receipt)",
                paper["id"],
                mine,
                (
                    "emergency",
                    paper["permit_id"],
                    paper["enrollment_id"],
                    paper["business_date"],
                    paper["session_id"],
                    [(paper["currency_id"], paper["amount"])],
                ),
            )
        elif paper["outcome"] == "credited":
            entry = w.credit_by_id.get(paper["credit_id"])
            mine = (
                (entry["source"], entry["amount"], entry["currency_id"], entry["enrollment_id"])
                if entry
                else None
            )
            paper_rule.compare(
                "payments_emergencyreceipt (credit)",
                paper["id"],
                mine,
                ("emergency", paper["amount"], paper["currency_id"], paper["enrollment_id"]),
            )
        else:
            paper_rule.compare(
                "payments_emergencyreceipt (held)",
                paper["id"],
                (paper["receipt_id"], paper["credit_id"]),
                (None, None),
            )
    for receipt_id, receipt in w.receipts.items():
        paper_rule.compare(
            "payments_receipt.source",
            receipt_id,
            receipt["source"],
            "emergency" if receipt_id in named else "direct",
            "a receipt is «emergency» exactly when a paper names it",
        )


# --------------------------------------------------------------------------- 4. credit


def check_credit(w: World, rep: Report) -> None:
    balance = rep.check(
        "4.1",
        "student credit never below zero",
        "an enrollment's credit is the sum of its rows, in the enrollment's currency, and never "
        "goes below zero, at any point of its history (plan §3 «رصيد الطالب»; design §4.4)",
    )
    running: dict[int, Decimal] = defaultdict(lambda: ZERO)
    lowest: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for entry in w.credits:
        running[entry["enrollment_id"]] += entry["amount"]
        lowest[entry["enrollment_id"]] = min(
            lowest[entry["enrollment_id"]], running[entry["enrollment_id"]]
        )
        balance.compare(
            "fees_creditentry.currency",
            entry["id"],
            entry["currency_id"],
            w.enrollments[entry["enrollment_id"]]["currency_id"],
        )
    for enrollment_id, low in lowest.items():
        balance.expect(
            low >= 0,
            "fees_creditentry (running)",
            f"enrollment {enrollment_id}",
            low,
            ">= 0",
            "credit went below zero in row order",
        )

    source = rep.check(
        "4.2",
        "every credit row traced to its document",
        "credit comes in from a paid move, a receipt's excess transfer, a paper receipt or an "
        "opening balance, each naming the row with the same amount; it goes out to one charge "
        "of the same enrollment (design §4.4, §4.6)",
    )
    by_move = {m["credit_id"]: m for m in w.moves.values()}
    by_receipt = {r["credit_id"]: r for r in w.receipts.values() if r["credit_id"]}
    by_paper = {p["credit_id"]: p for p in w.papers if p["credit_id"]}
    for entry in w.credits:
        entry_id = entry["id"]
        if entry["source"] == "applied":
            charge = w.charges.get(entry["charge_id"])
            source.expect(
                entry["amount"] < 0
                and charge is not None
                and charge["enrollment_id"] == entry["enrollment_id"],
                "fees_creditentry",
                entry_id,
                f"charge {entry['charge_id']}",
                "a charge of the same enrollment",
                "credit spent on another enrollment's charge",
            )
            continue
        if entry["source"] == "paid_move":
            document = by_move.get(entry_id)
            amount = document["amount"] if document else None
        elif entry["source"] == "overpaid":
            document = by_receipt.get(entry_id)
            amount = document["credited"] if document else None
        elif entry["source"] == "emergency":
            document = by_paper.get(entry_id)
            amount = document["amount"] if document else None
        else:
            document = w.openings.get(entry["opening_id"])
            amount = entry["amount"] if document else None
            if document and document["enrollment_id"] != entry["enrollment_id"]:
                amount = None
        source.compare(
            "fees_creditentry",
            entry_id,
            entry["amount"],
            amount,
            f"source {entry['source']}: the amount its document names",
        )
        named_by = sum(entry_id in group for group in (by_move, by_receipt, by_paper))
        named_by += entry["opening_id"] is not None
        source.compare("fees_creditentry (documents naming it)", entry_id, named_by, 1)

    moves = rep.check(
        "4.3",
        "paid moves",
        "a move's lines add up to its amount and point at allocations of, or credit spent on, "
        "its own charge; no allocation or spent credit is taken beyond its amount over all "
        "moves; the credit it brings is one row of the same amount, in the charge's currency, "
        "for an enrollment of the same student (design §4.6)",
    )
    lines_of: dict[int, list[Row]] = defaultdict(list)
    taken: dict[tuple[str, int], Decimal] = defaultdict(lambda: ZERO)
    for line in w.move_lines:
        lines_of[line["move_id"]].append(line)
        key = (
            ("allocation", line["allocation_id"])
            if line["allocation_id"]
            else (
                "applied",
                line["applied_id"],
            )
        )
        taken[key] += line["amount"]
    for move_id, move in w.moves.items():
        charge = w.charges[move["charge_id"]]
        moves.compare(
            "payments_paidmove",
            move_id,
            move["amount"],
            sum((line["amount"] for line in lines_of[move_id]), ZERO),
            "sum of its lines",
        )
        for line in lines_of[move_id]:
            if line["allocation_id"]:
                paid_charge = w.allocation_by_id[line["allocation_id"]]["charge_id"]
            else:
                paid_charge = w.credit_by_id[line["applied_id"]]["charge_id"]
            moves.compare(
                "payments_paidmoveline",
                line["id"],
                paid_charge,
                move["charge_id"],
                "the charge its source paid",
            )
        entry = w.credit_by_id[move["credit_id"]]
        student = w.enrollments[charge["enrollment_id"]]["student_id"]
        moves.compare(
            "payments_paidmove.credit",
            move_id,
            (
                entry["amount"],
                entry["currency_id"],
                entry["source"],
                w.enrollments[entry["enrollment_id"]]["student_id"],
            ),
            (move["amount"], charge["currency_id"], "paid_move", student),
        )
    for (kind, source_id), amount in taken.items():
        limit = (
            w.allocation_by_id[source_id]["amount"]
            if kind == "allocation"
            else -w.credit_by_id[source_id]["amount"]
        )
        moves.expect(
            amount <= limit,
            f"payments_paidmoveline ({kind})",
            source_id,
            amount,
            f"at most {limit}",
            "taken beyond what it paid",
        )

    opening = rep.check(
        "4.5",
        "opening balances against the import file",
        "each imported student's opening charges are the file's rows (what was owed after "
        "reduction), what the file says was paid comes in as credit the opening balance names "
        "and goes to its charge, and the file's credit stays (plan §14 «خطة قطع التشغيل»; "
        "design §13)",
    )
    file_rows: dict[tuple[int, str], dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for row in w.import_rows:
        if row["key"]:
            file_rows[(row["batch_id"], row["key"])][row["sheet"]].append(row["values"])
    opening_of = {o["enrollment_id"]: o for o in w.openings.values()}
    for student in w.imported:
        sheets = file_rows[(student["batch_id"], student["key"])]
        enrollment_id = student["enrollment_id"]
        document = opening_of.get(enrollment_id)
        charges = [c for c in w.charges_of[enrollment_id] if c["origin"] == "opening"]
        from_file = sorted(
            (v["fee_type"], int(v["half"]), Decimal(v["owed"])) for v in sheets["charges"]
        )
        in_system = sorted(
            (c["fee_type"], w.terms[c["term_id"]]["half"], c["original"]) for c in charges
        )
        opening.compare(
            "fees_charge (opening)",
            f"enrollment {enrollment_id}",
            in_system,
            from_file,
            f"import key {student['key']}: fee, half, owed",
        )
        paid_file = sum((Decimal(v["paid"]) for v in sheets["charges"]), ZERO)
        credit_file = sum((Decimal(v.get("credit") or "0") for v in sheets["students"]), ZERO)
        came_in = sum(
            (e["amount"] for e in w.credits if document and e["opening_id"] == document["id"]),
            ZERO,
        )
        opening.compare(
            "fees_creditentry (opening)",
            f"enrollment {enrollment_id}",
            came_in,
            paid_file + credit_file,
            f"file paid {paid_file} + file credit {credit_file}",
        )
        paid_system = sorted(
            (c["fee_type"], w.terms[c["term_id"]]["half"], w.applied[c["id"]]) for c in charges
        )
        paid_rows = sorted(
            (v["fee_type"], int(v["half"]), Decimal(v["paid"])) for v in sheets["charges"]
        )
        touched = any(w.allocated[c["id"]] or w.moved[c["id"]] for c in charges)
        if not touched and w.balance[enrollment_id] == credit_file:
            opening.compare(
                "fees_charge (opening paid)",
                f"enrollment {enrollment_id}",
                paid_system,
                paid_rows,
                "credit spent on each opening charge against the file's paid",
            )
    orphans = set(opening_of) - {s["enrollment_id"] for s in w.imported}
    for enrollment_id in sorted(orphans):
        opening.differ(
            "fees_openingbalance",
            f"enrollment {enrollment_id}",
            "an opening balance",
            "no imported student",
            "opening balance without an import row behind it",
        )


# --------------------------------------------------------------------------- 5. owed


def check_payment_status(w: World, rep: Report) -> None:
    status = rep.check(
        "5.1",
        "a term's payment status from what is paid on its shares",
        "«غير مسجل» with nothing paid, «مسجل» from the first payment while something is left, "
        "«تم التسجيل» when the registration and tuition shares are settled (plan §3 «الحالة "
        "المالية لكل فصل»)",
    )
    ambiguous = 0
    for registration in w.registrations:
        key = (registration["enrollment_id"], registration["term_id"])
        shares = [
            c for c in w.charges_of[key[0]] if c["term_id"] == key[1] and c["fee_type"] in SHARES
        ]
        paid = sum((w.paid[c["id"]] for c in shares), ZERO)
        left = sum((w.remaining(c["id"]) for c in shares), ZERO)
        if paid == 0 and left == 0:
            ambiguous += 1
            continue
        if paid == 0:
            mine = "unregistered"
        elif left > 0:
            mine = "registered"
        else:
            mine = "fully_registered"
        status.compare(
            "students_termregistration.payment_status",
            registration["id"],
            registration["payment_status"],
            mine,
            f"shares paid {paid}, left {left}",
        )
    if ambiguous:
        rep.note(
            f"5.1: {ambiguous} registration(s) have nothing paid and nothing left on their "
            "shares (no shares, or all relieved); the plan does not say which status that is, "
            "so they are not compared."
        )


def check_paid_before_approved(w: World, rep: Report) -> None:
    decisions = rep.check(
        "5.2",
        "freeze and withdrawal: request, payment, then approval",
        "a request awaiting payment has one issued permit that names it; an approved one has "
        "none left issued, and any permit of it was collected; a cancelled one has no issued "
        "permit; an approved voluntary withdrawal has its fee paid in full "
        "(plan §3 «تجميد» and «انسحاب», §14)",
    )
    permits_of: dict[int, list[Row]] = defaultdict(list)
    for permit in w.permits.values():
        if permit["decision_id"]:
            permits_of[permit["decision_id"]].append(permit)
    for decision_id, decision in w.decisions.items():
        if decision["kind"] not in ("freeze", "withdrawal"):
            continue
        states = Counter(p["status"] for p in permits_of[decision_id])
        if decision["state"] == "awaiting_payment":
            fine = states["issued"] == 1 and states["collected"] == 0
            wanted = "one issued permit, none collected"
        elif decision["state"] == "approved":
            fine = states["issued"] == 0 and (not states or states["collected"] == 1)
            wanted = "no issued permit, and its permit (if any) collected"
        else:
            fine = states["issued"] == 0 and states["collected"] == 0
            wanted = "no issued or collected permit"
        decisions.expect(
            fine,
            "students_statusdecision",
            decision_id,
            f"{decision['kind']} {decision['state']}, permits {dict(states)}",
            wanted,
            "",
        )
        if (
            decision["kind"] == "withdrawal"
            and decision["cause"] == "voluntary"
            and decision["state"] == "approved"
        ):
            # A student back from a withdrawal may ask again in the same term: the fee of that
            # other request is on its own permit, and is not this request's.
            of_others = {
                line["charge_id"]
                for other, permits in permits_of.items()
                if other != decision_id
                for permit in permits
                for line in w.lines_of[permit["id"]]
            }
            fees = [
                c
                for c in w.charges_of[decision["enrollment_id"]]
                if c["fee_type"] == "withdrawal"
                and c["term_id"] == decision["term_id"]
                and c["id"] not in of_others
            ]
            # A request cancelled earlier left its fee lifted whole: that one is not this request's.
            standing = [c for c in fees if w.net[c["id"]] > 0]
            settled = bool(standing) and all(
                w.remaining(c["id"]) == 0 and w.paid[c["id"]] > 0 for c in standing
            )
            decisions.expect(
                settled,
                "students_statusdecision",
                decision_id,
                "approved",
                "its withdrawal fee paid in full",
                f"fee charges {[(c['id'], w.paid[c['id']], w.net[c['id']]) for c in fees]}",
            )

    certificates = rep.check(
        "5.3",
        "a certificate is printed only after its fee is paid",
        "a request that is ready to print, printed or delivered has its fee charge paid in "
        "full; one cleared by finance was found owing nothing (plan §7, §14)",
    )
    for request in w.certificates:
        if request["status"] in ("ready_to_print", "printed", "delivered"):
            charge_id = request["fee_charge_id"]
            paid_up = (
                charge_id is not None and w.remaining(charge_id) == 0 and w.paid[charge_id] > 0
            )
            certificates.expect(
                paid_up,
                "certificates_certificaterequest",
                request["id"],
                request["status"],
                "fee charge paid in full",
                f"fee charge {charge_id}",
            )

    reviews = rep.check(
        "5.4",
        "what a dues review found owed",
        "owed = what was left, when the review was made, on every charge raised on the "
        "enrollment by then, from the documents posted up to that moment "
        "(plan §7; design §4.8 `DuesReview`)",
    )
    requests = {c["id"]: c for c in w.certificates}
    for review in w.reviews:
        enrollment_id = requests[review["request_id"]]["enrollment_id"]
        moment = review["reviewed_at"]
        mine = sum(
            (
                w.left_at(c["id"], moment)
                for c in w.charges_of[enrollment_id]
                if c["created_at"] <= moment
            ),
            ZERO,
        )
        reviews.compare(
            "certificates_duesreview.owed",
            review["id"],
            review["owed"],
            mine,
            f"enrollment {enrollment_id} at {moment}",
        )


# --------------------------------------------------------------------------- 6. treasury

Movement = tuple[str, int, str, Any, str, str, Decimal, date, Any]


def expected_ledger(w: World) -> list[Movement]:
    """The ledger rebuilt from the documents: one movement for each part of each document."""
    made: list[Movement] = []

    def cash(doc: str, doc_id: int, row: Row, way: str, day: date, session: Any) -> None:
        made.append(
            (doc, doc_id, "cash", None, row["currency_id"], way, row["amount"], day, session)
        )

    def bank(
        doc: str, doc_id: int, account: Any, code: str, way: str, amount: Any, day: date
    ) -> None:
        made.append((doc, doc_id, "bank", account, code, way, amount, day, None))

    for receipt_id, receipt in w.receipts.items():
        day, session = receipt["business_date"], receipt["session_id"]
        for part in w.parts_of[receipt_id]:
            if part["method"] == "cash":
                cash("payments.receipt", receipt_id, part, "in", day, session)
            else:
                account = part["bank_account_id"]
                bank(
                    "payments.receipt",
                    receipt_id,
                    account,
                    part["currency_id"],
                    "in",
                    part["amount"],
                    day,
                )
        change = w.changes.get(receipt_id)
        if change:
            cash("payments.receipt", receipt_id, change, "out", day, session)
    for paper in w.papers:
        if paper["outcome"] != "allocated":
            doc = "payments.emergencyreceipt"
            cash(doc, paper["id"], paper, "in", paper["business_date"], paper["session_id"])
    for item in w.transfers:
        doc, code, sent = "treasury.transfer", item["currency_id"], item["amount"]
        target = item["to_account_id"]
        if item["kind"] == "deposit":
            cash(doc, item["id"], item, "out", item["business_date"], item["session_id"])
            bank(doc, item["id"], target, code, "in", sent, item["bank_date"])
        else:
            arrived = w.accounts[target]["currency_id"]
            bank(doc, item["id"], item["from_account_id"], code, "out", sent, item["business_date"])
            bank(doc, item["id"], target, arrived, "in", item["received_amount"], item["bank_date"])
    for fee in w.bank_fees:
        account, day = fee["bank_account_id"], fee["business_date"]
        bank("treasury.bankfee", fee["id"], account, fee["currency_id"], "out", fee["amount"], day)
    for item in w.withdrawals:
        doc, day = "treasury.bankwithdrawal", item["business_date"]
        bank(
            doc,
            item["id"],
            item["from_account_id"],
            item["currency_id"],
            "out",
            item["amount"],
            day,
        )
        cash(doc, item["id"], item, "in", day, item["session_id"])
    for voucher in w.vouchers:
        doc, day = "expenses.expensevoucher", voucher["business_date"]
        cash(doc, voucher["id"], voucher, "out", day, voucher["session_id"])
    return made


def as_movement(row: Row) -> Movement:
    return (
        row["document_type"],
        row["document_id"],
        row["account_kind"],
        row["bank_account_id"],
        row["currency_id"],
        row["direction"],
        row["amount"],
        row["business_date"],
        row["session_id"],
    )


def check_ledger(w: World, rep: Report) -> list[Movement]:
    ledger = rep.check(
        "6.1",
        "the ledger rebuilt from the documents",
        "every document writes its movements and no other: a receipt one per part and one out "
        "for its change, a held or credited paper receipt one cash in, a deposit cash out and "
        "bank in on the bank's day, a transfer out of one account and into the other, a bank "
        "fee one out, a withdrawal bank out and cash in, a voucher one cash out "
        "(plan §4.4, §5; design §4.6, §4.7, §4.8)",
    )
    expected = expected_ledger(w)
    openings = [row for row in w.ledger if row["document_type"] == "treasury.bankaccount"]
    actual = Counter(
        as_movement(row) for row in w.ledger if row["document_type"] != "treasury.bankaccount"
    )
    wanted = Counter(expected)
    ledger.checked += len(set(actual) | set(wanted))
    for movement in sorted(set(wanted) - set(actual), key=str)[:200]:
        ledger.differ(
            "treasury_moneymovement",
            f"{movement[0]} {movement[1]}",
            "no such row",
            movement,
            "a movement the document calls for is missing",
        )
    for movement in sorted(set(actual) - set(wanted), key=str)[:200]:
        ledger.differ(
            "treasury_moneymovement",
            f"{movement[0]} {movement[1]}",
            movement,
            "no such movement",
            "a row no document calls for",
        )
    for movement in set(actual) & set(wanted):
        if actual[movement] != wanted[movement]:
            ledger.differ(
                "treasury_moneymovement",
                f"{movement[0]} {movement[1]}",
                actual[movement],
                wanted[movement],
                f"times this movement is written: {movement}",
            )

    opening = rep.check(
        "6.2",
        "bank accounts' opening rows and the rows' own rules",
        "an account's opening balance is at most one movement in, on its opening date, in its "
        "currency, with a source reference; a cash row belongs to the session of its day and "
        "names no account, a bank row names its account in the account's currency and no "
        "session; amounts are positive (design §4.7)",
    )
    seen = Counter(row["document_id"] for row in openings)
    for row in openings:
        account = w.accounts.get(row["document_id"])
        mine = (
            ("bank", account["id"], account["currency_id"], "in", account["opening_date"])
            if account
            else None
        )
        opening.compare(
            "treasury_moneymovement (opening)",
            row["id"],
            (
                row["account_kind"],
                row["bank_account_id"],
                row["currency_id"],
                row["direction"],
                row["business_date"],
            ),
            mine,
        )
        opening.compare(
            "treasury_moneymovement (openings of account)", row["id"], seen[row["document_id"]], 1
        )
        opening.expect(
            bool(account and account["opening_reference"].strip()),
            "treasury_bankaccount",
            row["document_id"],
            "no opening reference",
            "a reference",
            "an opening balance above zero needs its source document",
        )
    for row in w.ledger:
        if row["account_kind"] == "cash":
            session = w.sessions.get(row["session_id"])
            fine = (
                session is not None
                and session["business_date"] == row["business_date"]
                and row["bank_account_id"] is None
            )
        else:
            account = w.accounts.get(row["bank_account_id"])
            fine = (
                account is not None
                and account["currency_id"] == row["currency_id"]
                and row["session_id"] is None
            )
        opening.expect(
            fine and row["amount"] > 0,
            "treasury_moneymovement",
            row["id"],
            (row["account_kind"], row["session_id"], row["bank_account_id"], row["currency_id"]),
            "a row of its account",
            "",
        )
    shut = rep.check(
        "6.8",
        "no cash row outside its session's open hours",
        "a cash movement is written while its session is open: after it was opened and, once "
        "closed, not after it was closed (plan §5 «يمنع القيد العادي على جلسة مقفلة»). The one "
        "exception: a session that closed on its own takes in the cash of its paper receipts "
        "(the paper, or the receipt it became) for as long as it is the last session, that is "
        "until the box is opened again, and nothing leaves it (design §4.7 `CashSession`)",
    )
    # When the box was opened next after each session, and the documents a paper wrote.
    opened = sorted((s["opened_at"], s["id"]) for s in w.sessions.values())
    next_opening = {session_id: later for (_at, session_id), (later, _next) in pairwise(opened)}
    of_a_paper = {("payments.emergencyreceipt", paper["id"]) for paper in w.papers} | {
        ("payments.receipt", paper["receipt_id"])
        for paper in w.papers
        if paper["receipt_id"] is not None
    }
    for row in w.ledger:
        session = w.sessions.get(row["session_id"])
        if row["account_kind"] != "cash" or session is None:
            continue
        inside = row["created_at"] >= session["opened_at"] and (
            session["closed_at"] is None or row["created_at"] <= session["closed_at"]
        )
        until = next_opening.get(session["id"])
        a_paper_after = (
            session["closed_automatically"]
            and row["created_at"] > session["opened_at"]
            and row["direction"] == "in"
            and (row["document_type"], row["document_id"]) in of_a_paper
            and (until is None or row["created_at"] < until)
        )
        shut.expect(
            inside or a_paper_after,
            "treasury_moneymovement",
            row["id"],
            row["created_at"],
            f"between {session['opened_at']} and {session['closed_at']}"
            + (
                ", or a paper's cash before the next opening"
                if session["closed_automatically"]
                else ""
            ),
            "",
        )
    return expected + [as_movement(row) for row in openings]


def bank_balances(movements: list[Movement], until: date | None = None) -> dict[int, Decimal]:
    balance: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for _doc, _id, kind, account, _currency, direction, amount, day, _session in movements:
        if kind == "bank" and (until is None or day <= until):
            balance[account] += amount if direction == "in" else -amount
    return balance


def session_figures(w: World) -> dict[tuple[int, str], Row]:
    """Each session's cash in each currency from the documents (design §5 rule 7)."""
    figures: dict[tuple[int, str], Row] = {}

    def figure(session_id: int, currency: str) -> Row:
        return figures.setdefault(
            (session_id, currency),
            {
                "opening": ZERO,
                "closing": None,
                "in": ZERO,
                "out": ZERO,
                "flows": {},
                "opening_row": None,
                "closing_row": None,
            },
        )

    def flow(session_id: Any, currency: str, doc: str, way: str, amount: Decimal) -> None:
        if session_id is None:
            return
        item = figure(session_id, currency)
        item[way] += amount
        documents, total = item["flows"].get((doc, way), (0, ZERO))
        item["flows"][(doc, way)] = (documents + 1, total + amount)

    for count in w.counts:
        item = figure(count["session_id"], count["currency_id"])
        if count["kind"] == "opening":
            item["opening"], item["opening_row"] = count["counted"], count
        else:
            item["closing"], item["closing_row"] = count["counted"], count
    for receipt_id, receipt in w.receipts.items():
        cash: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for part in w.parts_of[receipt_id]:
            if part["method"] == "cash":
                cash[part["currency_id"]] += part["amount"]
        for currency, amount in cash.items():
            flow(receipt["session_id"], currency, "payments.receipt", "in", amount)
        change = w.changes.get(receipt_id)
        if change:
            flow(
                receipt["session_id"],
                change["currency_id"],
                "payments.receipt",
                "out",
                change["amount"],
            )
    for paper in w.papers:
        if paper["outcome"] != "allocated":
            flow(
                paper["session_id"],
                paper["currency_id"],
                "payments.emergencyreceipt",
                "in",
                paper["amount"],
            )
    for voucher in w.vouchers:
        flow(
            voucher["session_id"],
            voucher["currency_id"],
            "expenses.expensevoucher",
            "out",
            voucher["amount"],
        )
    for withdrawal in w.withdrawals:
        flow(
            withdrawal["session_id"],
            withdrawal["currency_id"],
            "treasury.bankwithdrawal",
            "in",
            withdrawal["amount"],
        )
    for transfer in w.transfers:
        if transfer["kind"] == "deposit":
            flow(
                transfer["session_id"],
                transfer["currency_id"],
                "treasury.transfer",
                "out",
                transfer["amount"],
            )
    for item in figures.values():
        item["expected"] = item["opening"] + item["in"] - item["out"]
    return figures


def check_cash(w: World, rep: Report, figures: dict[tuple[int, str], Row]) -> None:
    expected = rep.check(
        "6.3",
        "expected cash of a session, from the documents",
        "expected = opening count + cash receipts - change handed back - cash payments + drawn "
        "from the bank - deposited in the bank; difference = counted - expected, explained when "
        "not zero; the opening count is expected to be what the last session closed on, zero "
        "for the first (plan §5 «الجرد والإقفال»; design §5 rule 7, §4.7). A session closed by "
        "someone has a closing count; one that closed on its own after its 24 hours has none, "
        "nobody closed it, and the next opening is expected to be what its ledger said "
        "(design §4.7 `CashSession`, `open_session`)",
    )
    last_close: dict[str, Decimal] = {}
    in_order = sorted(w.sessions.items(), key=lambda one: (one[1]["opened_at"], one[0]))
    for session_id, session in in_order:
        on_its_own = bool(session["closed_automatically"])
        if on_its_own:
            expected.expect(
                session["status"] == "closed"
                and session["closed_by_id"] is None
                and session["closed_at"] == session["opened_at"] + timedelta(hours=24),
                "treasury_cashsession",
                session_id,
                f"{session['status']} by {session['closed_by_id']} at {session['closed_at']}",
                "closed by no one, 24 hours after it was opened",
                "a session that closed on its own",
            )
        for (figure_session, currency), item in sorted(figures.items()):
            if figure_session != session_id:
                continue
            opening, closing = item["opening_row"], item["closing_row"]
            if opening:
                expected.compare(
                    "treasury_cashcount.expected (opening)",
                    opening["id"],
                    opening["expected"],
                    last_close.get(currency, ZERO),
                    "what the last session closed on",
                )
                expected.compare(
                    "treasury_cashcount.difference",
                    opening["id"],
                    opening["difference"],
                    opening["counted"] - last_close.get(currency, ZERO),
                )
                expected.expect(
                    opening["difference"] == 0 or bool(opening["explanation"].strip()),
                    "treasury_cashcount.explanation",
                    opening["id"],
                    "none",
                    "an explanation",
                    "",
                )
            if closing:
                expected.compare(
                    "treasury_cashcount.expected (closing)",
                    closing["id"],
                    closing["expected"],
                    item["expected"],
                    f"opening {item['opening']} + in {item['in']} - out {item['out']}",
                )
                expected.compare(
                    "treasury_cashcount.difference",
                    closing["id"],
                    closing["difference"],
                    closing["counted"] - item["expected"],
                )
                expected.expect(
                    closing["difference"] == 0 or bool(closing["explanation"].strip()),
                    "treasury_cashcount.explanation",
                    closing["id"],
                    "none",
                    "an explanation",
                    "",
                )
            counted_shut = session["status"] == "closed" and not on_its_own
            expected.expect(
                counted_shut == (closing is not None) or opening is None,
                "treasury_cashsession",
                session_id,
                session["status"] + (" on its own" if on_its_own else ""),
                "a closing count exactly when someone closed it",
                f"currency {currency}",
            )
        for (figure_session, currency), item in figures.items():
            if figure_session != session_id:
                continue
            if item["closing"] is not None:
                last_close[currency] = item["closing"]
            elif on_its_own:
                # Never counted: the box is opened next against what the ledger said.
                last_close[currency] = item["expected"]

    short = rep.check(
        "6.4",
        "cash and bank accounts never overdrawn",
        "no cash leaves the box beyond what it holds in that currency (opening count and the "
        "day's rows before it); no transfer, fee or withdrawal leaves a bank account beyond "
        "what the ledger says it holds that day (plan §10; design §4.7)",
    )
    box: dict[tuple[int, str], Decimal] = {}
    for row in w.ledger:
        if row["account_kind"] != "cash":
            continue
        key = (row["session_id"], row["currency_id"])
        if key not in box:
            box[key] = figures.get(key, {}).get("opening", ZERO)
        box[key] += row["amount"] if row["direction"] == "in" else -row["amount"]
        if row["direction"] == "out":
            short.expect(
                box[key] >= 0,
                "treasury_moneymovement",
                row["id"],
                f"box at {box[key]}",
                ">= 0",
                f"cash out of session {key[0]} in {key[1]}",
            )
    bank_rows = [row for row in w.ledger if row["account_kind"] == "bank"]
    for row in bank_rows:
        if row["direction"] != "out":
            continue
        held = sum(
            (
                other["amount"] if other["direction"] == "in" else -other["amount"]
                for other in bank_rows
                if other["bank_account_id"] == row["bank_account_id"]
                and other["id"] < row["id"]
                and other["business_date"] <= row["business_date"]
            ),
            ZERO,
        )
        short.expect(
            held >= row["amount"],
            "treasury_moneymovement",
            row["id"],
            f"out {row['amount']}",
            f"account held {held}",
            f"bank account {row['bank_account_id']}",
        )


def check_treasury_documents(w: World, rep: Report, movements: list[Movement]) -> None:
    transfer_rule = rep.check(
        "6.5",
        "transfers, withdrawals and bank fees say what the design says",
        "a deposit is in its account's currency, from the session of its day; between two "
        "accounts of one currency what arrives is what left and no rate, across currencies the "
        "rate in force; the bank's day is from the business day to 14 days after; a fee is "
        "borne by one of its transfer's two accounts in its currency; a withdrawal is in its "
        "account's currency into the session of its day (design §4.7)",
    )
    for transfer in w.transfers:
        target = w.accounts[transfer["to_account_id"]]
        problems = []
        if (
            not transfer["business_date"]
            <= transfer["bank_date"]
            <= (transfer["business_date"] + timedelta(days=14))
        ):
            problems.append("bank day outside the business day and 14 days after")
        if transfer["kind"] == "deposit":
            session = w.sessions.get(transfer["session_id"])
            if target["currency_id"] != transfer["currency_id"]:
                problems.append("deposit in another currency than its account")
            if session is None or session["business_date"] != transfer["business_date"]:
                problems.append("not from the session of its day")
        else:
            origin = w.accounts[transfer["from_account_id"]]
            if origin["currency_id"] != transfer["currency_id"]:
                problems.append("currency is not the sending account's")
            if origin["currency_id"] == target["currency_id"]:
                if transfer["received_amount"] != transfer["amount"] or transfer["rate_id"]:
                    problems.append("one currency: what arrived is not what left, or a rate")
            else:
                foreign = (
                    target["currency_id"]
                    if origin["currency_id"] == w.base
                    else origin["currency_id"]
                )
                rate = w.rate_at(foreign, transfer["created_at"])
                if (rate["id"] if rate else None) != transfer["rate_id"]:
                    problems.append("not the rate in force when it was written")
        transfer_rule.expect(
            not problems,
            "treasury_transfer",
            transfer["id"],
            transfer["kind"],
            "as designed",
            "; ".join(problems),
        )
    transfers = {t["id"]: t for t in w.transfers}
    for fee in w.bank_fees:
        transfer = transfers[fee["transfer_id"]]
        account = w.accounts[fee["bank_account_id"]]
        if fee["bank_account_id"] == transfer["from_account_id"]:
            day = transfer["business_date"]
        elif fee["bank_account_id"] == transfer["to_account_id"]:
            day = transfer["bank_date"]
        else:
            day = None
        transfer_rule.compare(
            "treasury_bankfee",
            fee["id"],
            (transfer["kind"], fee["currency_id"], fee["business_date"]),
            ("between", account["currency_id"], day),
        )
    for withdrawal in w.withdrawals:
        account = w.accounts[withdrawal["from_account_id"]]
        session = w.sessions.get(withdrawal["session_id"])
        transfer_rule.compare(
            "treasury_bankwithdrawal",
            withdrawal["id"],
            (
                withdrawal["currency_id"],
                withdrawal["business_date"],
                bool(withdrawal["approval_reference"].strip()),
                bool(withdrawal["reference"].strip()),
            ),
            (account["currency_id"], session["business_date"] if session else None, True, True),
        )

    reconciliation = rep.check(
        "6.6",
        "bank reconciliations",
        "ledger_balance is the account's movements up to the statement date, and difference = "
        "bank_balance - ledger_balance, explained when not zero (design §4.7)",
    )
    for item in w.reconciliations:
        mine = bank_balances(movements, item["statement_date"])[item["bank_account_id"]]
        reconciliation.compare(
            "treasury_bankreconciliation.ledger_balance", item["id"], item["ledger_balance"], mine
        )
        reconciliation.compare(
            "treasury_bankreconciliation.difference",
            item["id"],
            item["difference"],
            item["bank_balance"] - mine,
        )
        reconciliation.expect(
            item["difference"] == 0 or bool(item["explanation"].strip()),
            "treasury_bankreconciliation.explanation",
            item["id"],
            "none",
            "an explanation",
            "",
        )

    voucher_rule = rep.check(
        "6.7",
        "expense vouchers against their requests",
        "a voucher pays an approved request once, with its payee, currency, amount and approval "
        "reference, from the session of its day; no payment without the dean's approval "
        "reference; a request is «paid» exactly when it has a voucher (plan §6; design §4.8)",
    )
    paid_requests = set()
    for voucher in w.vouchers:
        request = w.requests[voucher["request_id"]]
        session = w.sessions.get(voucher["session_id"])
        paid_requests.add(request["id"])
        voucher_rule.compare(
            "expenses_expensevoucher",
            voucher["id"],
            (
                voucher["payee"],
                voucher["currency_id"],
                voucher["amount"],
                voucher["approval_reference"],
                voucher["business_date"],
            ),
            (
                request["payee"],
                request["currency_id"],
                request["amount"],
                request["approval_reference"],
                session["business_date"] if session else None,
            ),
        )
        voucher_rule.expect(
            bool(voucher["approval_reference"].strip()) and request["approval_date"] is not None,
            "expenses_expensevoucher.approval_reference",
            voucher["id"],
            "none",
            "an approval reference and its date",
            "",
        )
    for request_id, request in w.requests.items():
        voucher_rule.compare(
            "expenses_expenserequest.status",
            request_id,
            request["status"] == "paid",
            request_id in paid_requests,
            "paid exactly when a voucher pays it",
        )


# --------------------------------------------------------------------------- 7. the API


# The registration office's reports. A finance manager is refused them (ROLE_REQUIRED), so
# they are read as the chief registrar, who reads them for every department.
REGISTRY_REPORTS = (
    "/api/v1/reports/certificate-decisions/",
    "/api/v1/reports/students/",
    "/api/v1/reports/moves/",
    "/api/v1/reports/status-changes/",
    "/api/v1/reports/awaiting-payment/",
    "/api/v1/reports/permits/",
    "/api/v1/reports/pending-documents/",
    "/api/v1/reports/graduates/",
)


def signed_in(user: Any) -> APIClient:
    client = APIClient(HTTP_HOST="localhost")
    client.force_authenticate(user)
    return client


class Api:
    """GET calls as one office, and the registration office's reports as its own.

    `registry` is the user those reports are read as. Without one they are not read, and
    the checks that compare them say so.
    """

    def __init__(self, user: Any, rep: Report, *, role: str, registry: Any = None) -> None:
        self.role = role
        self.client = signed_in(user)
        self.registry = signed_in(registry) if registry is not None else None
        self.rep = rep
        self.refused: Counter[str] = Counter()

    def get(self, path: str, params: dict[str, Any] | None = None, family: str = "") -> Any:
        client, role = self.client, self.role
        if path.startswith(REGISTRY_REPORTS):
            client, role = self.registry, "chief_registrar"
        asked = f"GET {path} {params or ''}".rstrip() + f" as {role}"
        name = family or path
        if client is None:
            self.refused[name] += 1
            self.rep.refused(f"{asked}: no active {role} to call it as")
            return None
        response = client.get(path, params or {})
        if response.status_code != 200:
            self.refused[name] += 1
            body = response.content[:200].decode("utf-8", "replace")
            self.rep.refused(f"{asked}: {response.status_code} {body}")
            return None
        return response.json()

    def every(self, path: str, params: dict[str, Any] | None = None) -> list[Row] | None:
        found: list[Row] = []
        while True:
            page = self.get(path, {**(params or {}), "limit": 200, "offset": len(found)})
            if page is None:
                return None
            if isinstance(page, list):
                return page
            found.extend(page["results"])
            if not page["results"] or len(found) >= page["count"]:
                return found


def keyed(items: list[Row], keys: tuple[str, ...], values: tuple[str, ...]) -> dict[Any, Any]:
    """Rows of a report as {key: values}, money as Decimal."""
    made = {}
    for item in items:
        key = tuple(item[k] for k in keys)
        made[key] = tuple(as_money(item[v]) for v in values)
    return made


def compare_maps(
    check: Check, table: str, system: dict[Any, Any], mine: dict[Any, Any], note: str = ""
) -> None:
    for key in sorted(set(system) | set(mine), key=str):
        check.compare(table, key, system.get(key), mine.get(key), note)


def api_statements(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.1",
        "student statement (GET /fees/enrollments/<id>/statement/)",
        "every charge with original, discount, relief, net, paid and remaining = net - paid "
        "from its documents; the same summed for each term and the enrollment; credit = the "
        "sum of the enrollment's credit rows (design §4.4 «الكشف»)",
        api=True,
    )
    limit = os.environ.get("RECOMPUTE_STATEMENTS")
    wanted = sorted(w.enrollments)
    if limit:
        wanted = wanted[: int(limit)]
        rep.note(f"7.1: statements limited to the first {limit} enrollments by the environment.")
    for enrollment_id in wanted:
        body = api.get(f"/api/v1/fees/enrollments/{enrollment_id}/statement/", family="statement")
        if body is None:
            continue
        table = f"statement of enrollment {enrollment_id}"
        charges = w.charges_of[enrollment_id]
        seen = set()
        check.compare(
            f"{table} currency", "", body["currency"], w.enrollments[enrollment_id]["currency_id"]
        )
        for term in body["terms"]:
            term_id = term["term"]["id"]
            mine_term = [c for c in charges if c["term_id"] == term_id]
            for item in term["charges"]:
                seen.add(item["id"])
                charge = w.charges.get(item["id"])
                if charge is None or charge["enrollment_id"] != enrollment_id:
                    check.differ(table, f"charge {item['id']}", "listed", "not its charge")
                    continue
                discount = w.discounts.get(item["id"], {}).get("amount", ZERO)
                relief = w.relieved(item["id"])
                system = tuple(
                    dec(item[k])
                    for k in ("original", "discount", "relief", "net", "paid", "remaining")
                )
                mine = (
                    charge["original"],
                    discount,
                    relief,
                    w.net[item["id"]],
                    w.paid[item["id"]],
                    w.remaining(item["id"]),
                )
                check.compare(
                    table,
                    f"charge {item['id']}",
                    system,
                    mine,
                    "original, discount, relief, net, paid, remaining",
                )
            check.compare(
                table,
                f"term {term_id} net/paid/remaining",
                (dec(term["net"]), dec(term["paid"]), dec(term["remaining"])),
                (
                    sum((w.net[c["id"]] for c in mine_term), ZERO),
                    sum((w.paid[c["id"]] for c in mine_term), ZERO),
                    sum((w.remaining(c["id"]) for c in mine_term), ZERO),
                ),
            )
        missing = sorted(c["id"] for c in charges if c["id"] not in seen)
        check.compare(table, "charges not listed", [], missing)
        check.compare(
            table,
            "net/paid/remaining",
            (dec(body["net"]), dec(body["paid"]), dec(body["remaining"])),
            (
                sum((w.net[c["id"]] for c in charges), ZERO),
                sum((w.paid[c["id"]] for c in charges), ZERO),
                sum((w.remaining(c["id"]) for c in charges), ZERO),
            ),
        )
        check.compare(table, "credit", dec(body["credit"]), w.balance[enrollment_id])


def api_receipts(w: World, rep: Report, api: Api, worth_of: dict[int, Decimal]) -> None:
    check = rep.check(
        "7.2",
        "receipts (GET /payments/receipts/)",
        "each receipt as its rows say: total, credited, change, parts with what each is worth "
        "by the rate in force, allocations; remaining_now read as all that is left on the "
        "enrollment's charges today (design §4.6)",
        api=True,
    )
    listed = api.every("/api/v1/payments/receipts/")
    if listed is None:
        return
    check.compare("receipts listed", "count", len(listed), len(w.receipts))
    for item in listed:
        receipt = w.receipts.get(item["id"])
        if receipt is None:
            check.differ("receipt", item["id"], "listed", "no such receipt")
            continue
        table = f"receipt {item['id']}"
        check.compare(
            table,
            "header",
            (
                item["permit_id"],
                item["enrollment_id"],
                item["currency"],
                dec(item["total"]),
                dec(item["credited"]),
                item["business_date"],
                item["session_id"],
                item["source"],
            ),
            (
                receipt["permit_id"],
                receipt["enrollment_id"],
                receipt["currency_id"],
                w.permits[receipt["permit_id"]]["total"],
                receipt["credited"],
                receipt["business_date"].isoformat(),
                receipt["session_id"],
                receipt["source"],
            ),
        )
        change = w.changes.get(item["id"])
        shown = item["change"]
        check.compare(
            table,
            "change",
            (shown["currency"], dec(shown["amount"]), dec(shown["equivalent"])) if shown else None,
            (change["currency_id"], change["amount"], change["equivalent"]) if change else None,
        )
        parts_api = sorted(
            (
                p["method"],
                p["currency"],
                dec(p["amount"]),
                p["bank_account_id"],
                dec(p["equivalent"]) if p["equivalent"] is not None else dec(p["amount"]),
            )
            for p in item["parts"]
        )
        parts_mine = []
        for part in w.parts_of[item["id"]]:
            mine, _rate, _how = part_worth(w, receipt, part)
            parts_mine.append(
                (part["method"], part["currency_id"], part["amount"], part["bank_account_id"], mine)
            )
        check.compare(
            table,
            "parts",
            parts_api,
            sorted(parts_mine, key=str),
            "method, currency, amount, account, worth in the receipt's currency",
        )
        check.compare(
            table,
            "allocations",
            sorted((a["charge_id"], dec(a["amount"])) for a in item["allocations"]),
            sorted((a["charge_id"], a["amount"]) for a in w.allocations_of[item["id"]]),
        )
        left = sum((w.remaining(c["id"]) for c in w.charges_of[receipt["enrollment_id"]]), ZERO)
        check.compare(table, "remaining_now", dec(item["remaining_now"]), left)


def api_treasury(
    w: World, rep: Report, api: Api, figures: dict[tuple[int, str], Row], movements: list[Movement]
) -> None:
    sessions = rep.check(
        "7.3",
        "cash sessions (GET /treasury/sessions/)",
        "for each session and currency: opening count, cash in and out by kind of document, "
        "expected = opening count + in - out, closing count and its difference, all from the "
        "documents (design §5 rule 7, §4.7)",
        api=True,
    )
    listed = api.every("/api/v1/treasury/sessions/")
    for session in listed or []:
        for figure in session["figures"]:
            key = (session["id"], figure["currency"])
            mine = figures.get(key)
            table = f"session {session['id']} {figure['currency']}"
            if mine is None:
                mine = {
                    "opening": ZERO,
                    "in": ZERO,
                    "out": ZERO,
                    "expected": ZERO,
                    "flows": {},
                    "closing": None,
                }
            sessions.compare(
                table,
                "opening_counted, cash_in, cash_out, expected",
                (
                    dec(figure["opening_counted"]),
                    dec(figure["cash_in"]),
                    dec(figure["cash_out"]),
                    dec(figure["expected"]),
                ),
                (mine["opening"], mine["in"], mine["out"], mine["expected"]),
            )
            sessions.compare(
                table, "closing_counted", dec(figure["closing_counted"]), mine["closing"]
            )
            if mine["closing"] is not None:
                sessions.compare(
                    table,
                    "closing_difference",
                    dec(figure["closing_difference"]),
                    mine["closing"] - mine["expected"],
                )
            flows = {
                (f["document_type"], f["direction"]): (f["documents"], dec(f["total"]))
                for f in figure["flows"]
            }
            compare_maps(sessions, f"{table} flows", flows, mine["flows"])
    if listed is not None:
        sessions.compare("sessions listed", "count", len(listed), len(w.sessions))

    banks = rep.check(
        "7.4",
        "bank accounts (GET /treasury/banks/, /treasury/banks/<id>/statement/)",
        "an account's balance is the sum of its movements, rebuilt from the documents; "
        "«available» is read as the movements up to today; a statement opens with the movements "
        "before its first day, lists each one of the period with the balance after it, and "
        "closes on opening + in - out (design §4.7)",
        api=True,
    )
    balance_all = bank_balances(movements)
    balance_today = bank_balances(movements, w.today)
    for account in api.get("/api/v1/treasury/banks/") or []:
        banks.compare(
            "bank account balance",
            account["id"],
            dec(account["balance"]),
            balance_all[account["id"]],
        )
        banks.compare(
            "bank account available",
            account["id"],
            dec(account["available"]),
            balance_today[account["id"]],
        )
    start = w.today - timedelta(days=364)
    for account_id in sorted(w.accounts):
        body = api.get(
            f"/api/v1/treasury/banks/{account_id}/statement/",
            {"start": start.isoformat(), "end": w.today.isoformat()},
            family="bank statement",
        )
        if body is None:
            continue
        mine_rows = sorted(
            (row for row in w.ledger if row["bank_account_id"] == account_id),
            key=lambda row: (row["business_date"], row["id"]),
        )
        opening = sum(
            (
                m[6] if m[5] == "in" else -m[6]
                for m in movements
                if m[2] == "bank" and m[3] == account_id and m[7] < start
            ),
            ZERO,
        )
        running = opening
        mine_lines = []
        total_in = total_out = ZERO
        for row in mine_rows:
            if not start <= row["business_date"] <= w.today:
                continue
            signed = row["amount"] if row["direction"] == "in" else -row["amount"]
            running += signed
            total_in += row["amount"] if row["direction"] == "in" else ZERO
            total_out += row["amount"] if row["direction"] == "out" else ZERO
            mine_lines.append((row["id"], row["direction"], row["amount"], running))
        table = f"statement of bank account {account_id}"
        banks.compare(
            table,
            "opening, total_in, total_out, closing",
            (
                dec(body["opening"]),
                dec(body["total_in"]),
                dec(body["total_out"]),
                dec(body["closing"]),
            ),
            (opening, total_in, total_out, opening + total_in - total_out),
        )
        banks.compare(
            table,
            "lines",
            [(x["id"], x["direction"], dec(x["amount"]), dec(x["balance"])) for x in body["lines"]],
            mine_lines,
            "row, direction, amount, balance after it",
        )

    ledger = rep.check(
        "7.5",
        "the ledger and treasury documents as listed (GET /treasury/movements/, /transfers/, "
        "/withdrawals/, /expenses/vouchers/, /payments/emergency-receipts/)",
        "the lists show the posted rows: the same documents with the same amounts (design §4.7)",
        api=True,
    )
    listed = api.every("/api/v1/treasury/movements/")
    if listed is not None:
        system: Counter[Any] = Counter()
        for item in listed:
            system[
                (
                    item["document_type"],
                    item["document_id"],
                    item["account_kind"],
                    item["bank_account_id"],
                    item["currency"],
                    item["direction"],
                    dec(item["amount"]),
                    item["business_date"],
                    item["session_id"],
                )
            ] += 1
        mine = Counter(
            (m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7].isoformat(), m[8]) for m in movements
        )
        ledger.compare("movements listed", "count", len(listed), len(movements))
        for key in sorted(set(system) | set(mine), key=str):
            ledger.compare("movement", key[:2], system.get(key, 0), mine.get(key, 0), str(key))
    simple = (
        ("/api/v1/treasury/transfers/", w.transfers, "transfer"),
        ("/api/v1/treasury/withdrawals/", w.withdrawals, "withdrawal"),
        ("/api/v1/expenses/vouchers/", w.vouchers, "voucher"),
        ("/api/v1/payments/emergency-receipts/", w.papers, "paper receipt"),
    )
    for path, stored, name in simple:
        listed = api.every(path)
        if listed is None:
            continue
        compare_maps(
            ledger,
            name,
            {x["id"]: (x["currency"], dec(x["amount"])) for x in listed},
            {x["id"]: (x["currency_id"], x["amount"]) for x in stored},
        )


def api_collection(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.6",
        "collection report (GET /reports/collection/)",
        "over all business days: receipts and their totals by receipt currency and by "
        "collector; allocations by fee in the charge's currency; what was credited; parts in "
        "cash by currency and by bank account; change by currency (design §4.8 «التحصيل»)",
        api=True,
    )
    if not w.receipts:
        rep.note("7.6-7.8: no receipts, the collection reports were not compared.")
        return
    days = [r["business_date"] for r in w.receipts.values()]
    body = api.get(
        "/api/v1/reports/collection/",
        {"from": min(days).isoformat(), "to": max(days).isoformat()},
    )
    if body is not None:
        totals: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO])
        collectors: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO])
        credited: dict[Any, Decimal] = defaultdict(lambda: ZERO)
        for receipt in w.receipts.values():
            for bucket, key in (
                (totals, (receipt["currency_id"],)),
                (collectors, (receipt["received_by_id"], receipt["currency_id"])),
            ):
                bucket[key][0] += 1
                bucket[key][1] += receipt["total"]
            if receipt["credited"]:
                credited[(receipt["currency_id"],)] += receipt["credited"]
        fees: dict[Any, Decimal] = defaultdict(lambda: ZERO)
        for item in w.allocations:
            charge = w.charges[item["charge_id"]]
            fees[(charge["fee_type"], charge["currency_id"])] += item["amount"]
        methods: dict[Any, Decimal] = defaultdict(lambda: ZERO)
        for part in w.parts:
            methods[(part["method"], part["bank_account_id"], part["currency_id"])] += part[
                "amount"
            ]
        change: dict[Any, Decimal] = defaultdict(lambda: ZERO)
        for item in w.changes.values():
            change[(item["currency_id"],)] += item["amount"]
        compare_maps(
            check,
            "collection totals",
            keyed(body["totals"], ("currency",), ("receipts", "amount")),
            {k: tuple(v) for k, v in totals.items()},
        )
        compare_maps(
            check,
            "collection collectors",
            keyed(body["collectors"], ("collector", "currency"), ("receipts", "amount")),
            {k: tuple(v) for k, v in collectors.items()},
        )
        compare_maps(
            check,
            "collection fees",
            keyed(body["fees"], ("fee_type", "currency"), ("amount",)),
            {k: (v,) for k, v in fees.items()},
        )
        compare_maps(
            check,
            "collection credited",
            keyed(body["credited"], ("currency",), ("amount",)),
            {k: (v,) for k, v in credited.items()},
        )
        compare_maps(
            check,
            "collection methods",
            keyed(body["methods"], ("method", "bank_account", "currency"), ("amount",)),
            {k: (v,) for k, v in methods.items()},
        )
        compare_maps(
            check,
            "collection change",
            keyed(body["change"], ("currency",), ("amount",)),
            {k: (v,) for k, v in change.items()},
        )

    comparison = rep.check(
        "7.7",
        "collection by year and department (GET /reports/collection/comparison/)",
        "a receipt counts in its permit's year and its enrollment's department with its total; "
        "the year in base currency values each receipt at the approved rate when it was "
        "posted, rounded half up to the piastre, and is empty when a receipt has no rate "
        "(design §4.8 «مقارنة التحصيل»)",
        api=True,
    )
    body = api.get("/api/v1/reports/collection/comparison/")
    if body is None:
        return
    cells: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO])
    totals = defaultdict(lambda: [0, ZERO])
    base_totals: dict[Any, Decimal | None] = {}
    for receipt in w.receipts.values():
        year = w.permits[receipt["permit_id"]]["year_id"]
        department = w.department_of(receipt["enrollment_id"])
        for bucket, key in (
            (cells, (year, department, receipt["currency_id"])),
            (totals, (year, receipt["currency_id"])),
        ):
            bucket[key][0] += 1
            bucket[key][1] += receipt["total"]
        base_totals.setdefault((year,), ZERO)
        if receipt["currency_id"] == w.base:
            worth: Decimal | None = receipt["total"]
        else:
            rate = w.rate_at(receipt["currency_id"], receipt["posted_at"])
            worth = half_up(receipt["total"] * rate["rate"]) if rate else None
        if worth is None or base_totals[(year,)] is None:
            base_totals[(year,)] = None
        else:
            base_totals[(year,)] += worth
    compare_maps(
        comparison,
        "comparison cells",
        keyed(body["cells"], ("year", "department", "currency"), ("receipts", "amount")),
        {k: tuple(v) for k, v in cells.items()},
    )
    compare_maps(
        comparison,
        "comparison totals",
        keyed(body["totals"], ("year", "currency"), ("receipts", "amount")),
        {k: tuple(v) for k, v in totals.items()},
    )
    compare_maps(
        comparison,
        "comparison base totals",
        keyed(body["base_totals"], ("year",), ("amount",)),
        {k: (v,) for k, v in base_totals.items()},
    )


def api_budget(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.8",
        "monthly budget (GET /reports/budget/)",
        "revenue of a month is what its receipts settled by fee, in the charge's currency, and "
        "what they credited; spending is its vouchers by kind; totals per currency; the base "
        "amount values each document at the last approved rate up to its posting, rounded to "
        "the piastre, and a line with an unrated document has none (plan §5; design §4.8 "
        "«الموازنة الشهرية»)",
        api=True,
    )
    months = {r["business_date"].strftime("%Y-%m") for r in w.receipts.values()}
    months |= {v["business_date"].strftime("%Y-%m") for v in w.vouchers}
    types = {r["id"]: r["type_id"] for r in w.requests.values()}
    for month in sorted(months):
        body = api.get("/api/v1/reports/budget/", {"month": month}, family="budget")
        if body is None:
            continue
        revenue: dict[Any, list[Any]] = defaultdict(lambda: [ZERO, ZERO, 0])
        spending: dict[Any, list[Any]] = defaultdict(lambda: [ZERO, ZERO, 0])

        def add(bucket: dict[Any, list[Any]], key: Any, amount: Decimal, moment: datetime) -> None:
            line = bucket[key]
            line[0] += amount
            if key[1] == w.base:
                worth: Decimal | None = amount
            else:
                rate = w.rate_at(key[1], moment)
                worth = half_up(amount * rate["rate"]) if rate else None
            if worth is None:
                line[2] += 1
                line[1] = None
            elif line[1] is not None:
                line[1] += worth

        for receipt_id, receipt in w.receipts.items():
            if receipt["business_date"].strftime("%Y-%m") != month:
                continue
            by_fee: dict[Any, Decimal] = defaultdict(lambda: ZERO)
            for item in w.allocations_of[receipt_id]:
                charge = w.charges[item["charge_id"]]
                by_fee[(charge["fee_type"], charge["currency_id"])] += item["amount"]
            for key, amount in by_fee.items():
                add(revenue, key, amount, receipt["posted_at"])
            if receipt["credited"]:
                add(
                    revenue,
                    ("credited", receipt["currency_id"]),
                    receipt["credited"],
                    receipt["posted_at"],
                )
        for voucher in w.vouchers:
            if voucher["business_date"].strftime("%Y-%m") == month:
                add(
                    spending,
                    (str(types[voucher["request_id"]]), voucher["currency_id"]),
                    voucher["amount"],
                    voucher["paid_at"],
                )
        columns = ("amount", "base_amount", "unrated")
        compare_maps(
            check,
            f"budget {month} revenue",
            keyed(body["revenue"], ("key", "currency"), columns),
            {k: tuple(v) for k, v in revenue.items()},
        )
        compare_maps(
            check,
            f"budget {month} spending",
            keyed(body["spending"], ("key", "currency"), columns),
            {k: tuple(v) for k, v in spending.items()},
        )
        totals: dict[Any, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        for (_key, currency), line in revenue.items():
            totals[(currency,)][0] += line[0]
        for (_key, currency), line in spending.items():
            totals[(currency,)][1] += line[0]
        compare_maps(
            check,
            f"budget {month} totals",
            keyed(body["totals"], ("currency",), ("revenue", "spending", "net")),
            {k: (v[0], v[1], v[0] - v[1]) for k, v in totals.items()},
        )

        def base(bucket: dict[Any, list[Any]]) -> Decimal | None:
            if any(line[1] is None for line in bucket.values()):
                return None
            return sum((line[1] for line in bucket.values()), ZERO)

        base_revenue, base_spending = base(revenue), base(spending)
        base_net = (
            None if base_revenue is None or base_spending is None else base_revenue - base_spending
        )
        check.compare(
            f"budget {month}",
            "base_revenue, base_spending, base_net",
            (dec(body["base_revenue"]), dec(body["base_spending"]), dec(body["base_net"])),
            (base_revenue, base_spending, base_net),
        )


def api_student_money(w: World, rep: Report, api: Api) -> None:
    credits = rep.check(
        "7.9",
        "student credit report (GET /reports/credits/, /reports/credits/students/)",
        "an enrollment's credit is the sum of its rows; those above zero are counted by the "
        "student's standing and currency, and by currency (design §4.8 «أرصدة الطلاب الدائنة»)",
        api=True,
    )
    body = api.get("/api/v1/reports/credits/")
    holders = {e: b for e, b in w.balance.items() if b > 0}
    if body is not None:
        by_status: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO])
        by_currency: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO])
        for enrollment_id, amount in holders.items():
            enrollment = w.enrollments[enrollment_id]
            for bucket, key in (
                (by_status, (enrollment["admin_status"], enrollment["currency_id"])),
                (by_currency, (enrollment["currency_id"],)),
            ):
                bucket[key][0] += 1
                bucket[key][1] += amount
        compare_maps(
            credits,
            "credits rows",
            keyed(body["rows"], ("admin_status", "currency"), ("students", "amount")),
            {k: tuple(v) for k, v in by_status.items()},
        )
        compare_maps(
            credits,
            "credits totals",
            keyed(body["totals"], ("currency",), ("students", "amount")),
            {k: tuple(v) for k, v in by_currency.items()},
        )
    listed = api.every("/api/v1/reports/credits/students/")
    if listed is not None:
        compare_maps(
            credits,
            "credit of enrollment",
            {x["enrollment"]: (x["currency"], dec(x["held"])) for x in listed},
            {e: (w.enrollments[e]["currency_id"], b) for e, b in holders.items()},
        )

    arrears = rep.check(
        "7.10",
        "arrears report (GET /reports/arrears/, /reports/arrears/students/)",
        "what is left (net - paid) on every charge due: a term's registration and tuition "
        "shares from the student's registration in that term, any other fee from the day it is "
        "raised; by fee and currency with the number of students owing, each student once; "
        "credit is not deducted (plan §3, §7; design §4.8 «المتأخرات»)",
        api=True,
    )
    body = api.get("/api/v1/reports/arrears/")
    owed_by: dict[int, Decimal] = defaultdict(lambda: ZERO)
    fee_amount: dict[Any, Decimal] = defaultdict(lambda: ZERO)
    fee_students: dict[Any, set[int]] = defaultdict(set)
    currency_students: dict[Any, set[int]] = defaultdict(set)
    currency_amount: dict[Any, Decimal] = defaultdict(lambda: ZERO)
    for charge_id, charge in w.charges.items():
        left = w.remaining(charge_id)
        if left <= 0 or not w.is_due(charge):
            continue
        student = w.enrollments[charge["enrollment_id"]]["student_id"]
        key = (charge["fee_type"], charge["currency_id"])
        fee_amount[key] += left
        fee_students[key].add(student)
        currency_amount[(charge["currency_id"],)] += left
        currency_students[(charge["currency_id"],)].add(student)
        owed_by[charge["enrollment_id"]] += left
    if body is not None:
        compare_maps(
            arrears,
            "arrears fees",
            keyed(body["fees"], ("fee_type", "currency"), ("students", "amount")),
            {k: (len(fee_students[k]), v) for k, v in fee_amount.items()},
        )
        compare_maps(
            arrears,
            "arrears totals",
            keyed(body["totals"], ("currency",), ("students", "amount")),
            {k: (len(currency_students[k]), v) for k, v in currency_amount.items()},
        )
    listed = api.every("/api/v1/reports/arrears/students/")
    if listed is not None:
        compare_maps(
            arrears,
            "arrears of enrollment",
            {x["enrollment"]: (x["currency"], dec(x["owed"])) for x in listed},
            {e: (w.enrollments[e]["currency_id"], v) for e, v in owed_by.items()},
        )

    instalments = rep.check(
        "7.11",
        "instalments and advance payments (GET /reports/instalments/)",
        "issued permits with a line on a registration or tuition share, by the window of their "
        "last day (overdue before today, week up to seven days on, later) and currency: how "
        "many and their totals, how many ask for less than is left on the charges they name, "
        "and what is left on those charges after them; advance is what is paid on a term's "
        "shares before the student is registered in it (design §4.8 «الأقساط والدفعات المقدمة»)",
        api=True,
    )
    body = api.get("/api/v1/reports/instalments/")
    if body is not None:
        due: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO, 0, ZERO])
        for permit_id, permit in w.permits.items():
            lines = w.lines_of[permit_id]
            if permit["status"] != "issued" or not any(
                w.charges[line["charge_id"]]["fee_type"] in SHARES for line in lines
            ):
                continue
            if permit["expires_on"] < w.today:
                window = "overdue"
            elif permit["expires_on"] <= w.today + timedelta(days=7):
                window = "week"
            else:
                window = "later"
            left = sum((w.remaining(line["charge_id"]) for line in lines), ZERO)
            line = due[(window, permit["currency_id"])]
            line[0] += 1
            line[1] += permit["total"]
            if permit["total"] < left:
                line[2] += 1
                line[3] += left - permit["total"]
        compare_maps(
            instalments,
            "instalments due",
            keyed(
                body["due"],
                ("window", "currency"),
                ("permits", "amount", "instalments", "left_after"),
            ),
            {k: tuple(v) for k, v in due.items()},
        )
        advance: dict[Any, Decimal] = defaultdict(lambda: ZERO)
        for charge_id, charge in w.charges.items():
            if (
                charge["fee_type"] in SHARES
                and w.paid[charge_id] > 0
                and (charge["enrollment_id"], charge["term_id"]) not in w.registered
            ):
                advance[(charge["currency_id"],)] += w.paid[charge_id]
        compare_maps(
            instalments,
            "advance totals",
            {(x["currency"],): dec(x["amount"]) for x in body["advance_totals"]},
            dict(advance),
        )


def api_cash_reports(
    w: World, rep: Report, api: Api, figures: dict[tuple[int, str], Row], movements: list[Movement]
) -> None:
    counts = rep.check(
        "7.12",
        "cash count report (GET /reports/cash-counts/)",
        "each day and currency as its session's documents say: opening count and its "
        "difference from the last close, cash in and out, expected, closing count and its "
        "difference; totals per currency over the days (design §4.8 «جرد الخزينة»)",
        api=True,
    )
    days = [s["business_date"] for s in w.sessions.values()]
    if days:
        body = api.get(
            "/api/v1/reports/cash-counts/",
            {"from": min(days).isoformat(), "to": max(days).isoformat()},
        )
        if body is not None:
            system = keyed(
                body["days"],
                ("session", "currency"),
                (
                    "opening_counted",
                    "cash_in",
                    "cash_out",
                    "expected",
                    "closing_counted",
                    "closing_difference",
                ),
            )
            mine = {}
            for key, item in figures.items():
                closed = item["closing"] is not None
                mine[key] = (
                    item["opening"],
                    item["in"],
                    item["out"],
                    item["expected"],
                    item["closing"],
                    item["closing"] - item["expected"] if closed else None,
                )
            compare_maps(
                counts,
                "cash counts day",
                system,
                mine,
                "opening, in, out, expected, closing, closing difference",
            )
            totals: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO, ZERO])
            for (_session, currency), item in figures.items():
                totals[(currency,)][0] += 1
                totals[(currency,)][1] += item["in"]
                totals[(currency,)][2] += item["out"]
            compare_maps(
                counts,
                "cash counts totals",
                keyed(body["totals"], ("currency",), ("days", "cash_in", "cash_out")),
                {k: tuple(v) for k, v in totals.items()},
            )

    unsettled = rep.check(
        "7.13",
        "paper receipts not settled (GET /reports/unsettled-receipts/)",
        "paper receipts whose outcome is not «allocated», by outcome and currency: how many, "
        "their amount and the oldest day (design §4.8 «إيصالات الطوارئ غير المخصَّصة»)",
        api=True,
    )
    body = api.get("/api/v1/reports/unsettled-receipts/")
    if body is not None:
        mine_papers: dict[Any, list[Any]] = {}
        for paper in w.papers:
            if paper["outcome"] == "allocated":
                continue
            line = mine_papers.setdefault(
                (paper["outcome"], paper["currency_id"]), [0, ZERO, paper["business_date"]]
            )
            line[0] += 1
            line[1] += paper["amount"]
            line[2] = min(line[2], paper["business_date"])
        compare_maps(
            unsettled,
            "unsettled totals",
            keyed(body["totals"], ("outcome", "currency"), ("papers", "amount", "oldest")),
            {k: (v[0], v[1], v[2].isoformat()) for k, v in mine_papers.items()},
        )
        unsettled.compare(
            "unsettled papers",
            "listed",
            sorted(p["id"] for p in body["papers"]),
            sorted(p["id"] for p in w.papers if p["outcome"] != "allocated"),
        )

    moved = rep.check(
        "7.14",
        "transfers and reconciliation report (GET /reports/transfers/)",
        "deposits, transfers between accounts, withdrawals and bank fees of the days by kind "
        "and currency: how many and their amount in the currency that left, and how many no "
        "reconciliation covers yet; each account's ledger balance (design §4.8 «المطابقة "
        "والتحويلات»)",
        api=True,
    )
    documents = (
        [("deposit" if t["kind"] == "deposit" else "between", t) for t in w.transfers]
        + [("withdrawal", x) for x in w.withdrawals]
        + [("fee", x) for x in w.bank_fees]
    )
    if documents or w.accounts:
        days = [d["business_date"] for _kind, d in documents] or [w.today]
        body = api.get(
            "/api/v1/reports/transfers/",
            {"from": min(days).isoformat(), "to": max(days).isoformat()},
        )
        if body is not None:
            through: dict[int, date] = {}
            for item in w.reconciliations:
                through[item["bank_account_id"]] = max(
                    through.get(item["bank_account_id"], item["statement_date"]),
                    item["statement_date"],
                )

            def covered(account: Any, day: date) -> bool:
                return account in through and through[account] >= day

            mine_moved: dict[Any, list[Any]] = defaultdict(lambda: [0, ZERO, 0])
            for kind, document in documents:
                if kind == "deposit":
                    done = covered(document["to_account_id"], document["bank_date"])
                elif kind == "between":
                    done = covered(document["from_account_id"], document["business_date"]) and (
                        covered(document["to_account_id"], document["bank_date"])
                    )
                elif kind == "withdrawal":
                    done = covered(document["from_account_id"], document["business_date"])
                else:
                    done = covered(document["bank_account_id"], document["business_date"])
                line = mine_moved[(kind, document["currency_id"])]
                line[0] += 1
                line[1] += document["amount"]
                line[2] += not done
            compare_maps(
                moved,
                "transfers moved",
                keyed(body["moved"], ("kind", "currency"), ("count", "amount", "unreconciled")),
                {k: tuple(v) for k, v in mine_moved.items()},
            )
            balance = bank_balances(movements)
            compare_maps(
                moved,
                "transfers account balance",
                {x["account"]["id"]: dec(x["balance"]) for x in body["accounts"]},
                {account_id: balance[account_id] for account_id in w.accounts},
            )


def api_clearance(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.15",
        "clearance and certificate fees (GET /reports/clearance/)",
        "by certificate kind and currency: dues reviews of the days by outcome and what they "
        "found owed; requests awaiting their fee today, unpaid with what is left, or paid in "
        "full and not confirmed; requests whose fee finance confirmed in the days, with the "
        "fee (design §4.8 «خلو الطرف ورسوم الشهادات»)",
        api=True,
    )
    if not w.certificates:
        return
    requests = {c["id"]: c for c in w.certificates}
    days = [local_day(r["reviewed_at"]) for r in w.reviews]
    days += [local_day(t["at"]) for t in w.transitions if t["to_status"] == "ready_to_print"]
    if not days:
        days = [w.today]
    body = api.get(
        "/api/v1/reports/clearance/", {"from": min(days).isoformat(), "to": max(days).isoformat()}
    )
    if body is None:
        return
    mine: dict[Any, list[Any]] = defaultdict(lambda: [0, 0, ZERO, 0, ZERO, 0, ZERO, 0, ZERO])
    for review in w.reviews:
        line = mine[(requests[review["request_id"]]["kind_id"], review["currency_id"])]
        line[0 if review["outcome"] == "cleared" else 1] += 1
        line[2] += review["owed"]
    for request in w.certificates:
        if request["status"] != "fee_due" or request["fee_charge_id"] is None:
            continue
        charge = w.charges[request["fee_charge_id"]]
        line = mine[(request["kind_id"], charge["currency_id"])]
        left = w.remaining(charge["id"])
        if left > 0:
            line[3] += 1
            line[4] += left
        else:
            line[5] += 1
            line[6] += w.net[charge["id"]]
    for transition in w.transitions:
        if transition["to_status"] != "ready_to_print":
            continue
        request = requests[transition["request_id"]]
        charge = w.charges[request["fee_charge_id"]]
        line = mine[(request["kind_id"], charge["currency_id"])]
        line[7] += 1
        line[8] += w.net[charge["id"]]
    columns = (
        "cleared",
        "settlement",
        "owed",
        "unpaid",
        "remaining",
        "unconfirmed",
        "unconfirmed_amount",
        "confirmed",
        "confirmed_amount",
    )
    compare_maps(
        check,
        "clearance rows",
        keyed(body["rows"], ("kind", "currency"), columns),
        {k: tuple(v) for k, v in mine.items()},
    )

    reviews = rep.check(
        "7.16",
        "dues reviews against what was owed",
        "a review is «cleared» when it found nothing owed and «settlement» when it found "
        "something, in the enrollment's currency (design §4.8 `DuesReview`)",
    )
    for review in w.reviews:
        request = requests[review["request_id"]]
        reviews.compare(
            "certificates_duesreview.outcome",
            review["id"],
            review["outcome"],
            "cleared" if review["owed"] == 0 else "settlement",
            f"owed {review['owed']}",
        )
        reviews.compare(
            "certificates_duesreview.currency",
            review["id"],
            review["currency_id"],
            w.enrollments[request["enrollment_id"]]["currency_id"],
        )


def check_over_time(w: World, rep: Report) -> None:
    """What stood at the moment each document was posted, from the documents before it."""
    asked = rep.check(
        "2.4",
        "no permit line beyond what was left when the permit was issued",
        "a permit asks on each charge for no more than was left on it when the permit was "
        "issued: original - discount - relief - paid, from the documents posted up to then "
        "(plan §4.3; design §4.5)",
    )
    for permit_id, permit in w.permits.items():
        for line in w.lines_of[permit_id]:
            left = w.left_at(line["charge_id"], permit["created_at"])
            asked.expect(
                line["amount"] <= left,
                "permits_permitline",
                line["id"],
                line["amount"],
                f"at most {left}",
                f"permit {permit_id} charge {line['charge_id']} at {permit['created_at']}",
            )

    batch = rep.check(
        "2.5",
        "a batch permit asks for all that is left in the term",
        "a batch row that issued a permit: the permit's lines are every charge of the "
        "registration's enrollment in the batch's term with something left at issue, each for "
        "all that was left, in the enrollment's currency; an excluded row has no permit "
        "(design §4.5 «الإصدار الجماعي»)",
    )
    registration = {r["id"]: r for r in w.registrations}
    for row in w.batch_rows:
        if row["outcome"] != "issued":
            batch.compare("permits_permitbatchrow.permit", row["id"], row["permit_id"], None)
            continue
        permit = w.permits[row["permit_id"]]
        term_id = w.batches[row["batch_id"]]["term_id"]
        enrollment_id = registration[row["registration_id"]]["enrollment_id"]
        batch.compare("permits_permit.kind", permit["id"], permit["kind"], "batch")
        batch.compare(
            "permits_permit.enrollment", permit["id"], permit["enrollment_id"], enrollment_id
        )
        batch.compare(
            "students_termregistration.term",
            row["registration_id"],
            registration[row["registration_id"]]["term_id"],
            term_id,
        )
        mine = sorted(
            (charge["id"], left)
            for charge in w.charges_of[enrollment_id]
            if charge["term_id"] == term_id
            # A charge raised after the permit (a withdrawal fee asked for days later) was
            # not there to be asked for. The random load showed 13 such permits misread.
            and charge["created_at"] <= permit["created_at"]
            and (left := w.left_at(charge["id"], permit["created_at"])) > 0
        )
        system = sorted((x["charge_id"], x["amount"]) for x in w.lines_of[permit["id"]])
        batch.compare("permits_permitline (batch)", f"permit {permit['id']}", system, mine)

    spent = rep.check(
        "2.6",
        "credit is taken before a permit is issued",
        "an individual, advance, batch, exam or freeze permit is computed after the "
        "enrollment's credit is deducted from what it asks for, so the enrollment holds no "
        "credit at the moment such a permit is issued (design §4.4 «رصيد الطالب»)",
    )
    credit_of: dict[int, list[Row]] = defaultdict(list)
    for entry in w.credits:
        credit_of[entry["enrollment_id"]].append(entry)
    for permit_id, permit in w.permits.items():
        if permit["kind"] not in ("individual", "advance", "batch", "exam", "freeze"):
            continue
        held = sum(
            (
                entry["amount"]
                for entry in credit_of[permit["enrollment_id"]]
                if entry["created_at"] <= permit["created_at"]
            ),
            ZERO,
        )
        spent.compare(
            "fees_creditentry (balance at issue)",
            f"permit {permit_id}",
            held,
            ZERO,
            f"{permit['kind']} permit of enrollment {permit['enrollment_id']}",
        )

    never = rep.check(
        "3.10",
        "nothing paid beyond what was left at the moment of payment",
        "after each receipt is posted and after each deduction of credit, what is left on the "
        "charge it paid is not below zero, from the documents posted up to that moment "
        "(design §5 rule 8)",
    )
    for item in w.allocations:
        moment = w.receipts[item["receipt_id"]]["posted_at"]
        left = w.left_at(item["charge_id"], moment)
        never.expect(
            left >= 0,
            "payments_allocation",
            item["id"],
            f"left {left} after it",
            "left >= 0",
            f"charge {item['charge_id']} at {moment}",
        )
    for entry in w.credits:
        if entry["charge_id"] is None:
            continue
        left = w.left_at(entry["charge_id"], entry["created_at"])
        never.expect(
            left >= 0,
            "fees_creditentry",
            entry["id"],
            f"left {left} after it",
            "left >= 0",
            f"charge {entry['charge_id']} at {entry['created_at']}",
        )


def api_quotes(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.17",
        "quote of an issued permit (GET /payments/permits/<id>/quote/)",
        "in the permit's currency the amount is the permit's total with no rate; in the other "
        "currency it is the total at the approved rate in force, rounded up to the piastre, "
        "with that rate; with no approved rate the call is refused RATE_NOT_SET "
        "(design §4.5 «العملة الأخرى وباقي التحصيل», §5 rules 2 and 4)",
        api=True,
    )
    wanted = [p for p in w.permits.values() if p["status"] == "issued"]
    limit = os.environ.get("RECOMPUTE_STATEMENTS")
    if limit:
        wanted = wanted[: int(limit)]
    now = datetime.now(tz=KHARTOUM)
    for permit in wanted:
        for currency in sorted(w.currencies):
            path = f"/api/v1/payments/permits/{permit['id']}/quote/"
            response = api.client.get(path, {"currency": currency})
            row = f"permit {permit['id']} in {currency}"
            same = currency == permit["currency_id"]
            rate = None
            if not same:
                if w.base not in (currency, permit["currency_id"]):
                    continue
                foreign = currency if permit["currency_id"] == w.base else permit["currency_id"]
                rate = w.rate_at(foreign, now)
                if rate is None:
                    refusal = response.content.decode("utf-8", "replace")
                    check.expect(
                        response.status_code == 409 and "RATE_NOT_SET" in refusal,
                        "quote",
                        row,
                        f"{response.status_code} {refusal[:80]}",
                        "409 RATE_NOT_SET",
                        f"no approved {foreign} rate",
                    )
                    continue
            if response.status_code != 200:
                api.refused["quote"] += 1
                body = response.content[:200].decode("utf-8", "replace")
                check.unread.append(
                    f"GET {path} {currency} as {api.role}: {response.status_code} {body}"
                )
                continue
            body = response.json()
            check.compare("quote.permit_total", row, dec(body["permit_total"]), permit["total"])
            check.compare(
                "quote.permit_currency", row, body["permit_currency"], permit["currency_id"]
            )
            if rate is None:
                check.compare("quote.amount", row, dec(body["amount"]), permit["total"])
                check.compare("quote.rate_id", row, body["rate_id"], None)
                continue
            mine = quoted(permit["total"], rate["rate"], permit["currency_id"] == w.base)
            check.compare("quote.amount", row, dec(body["amount"]), mine, f"at {rate['rate']}")
            check.compare("quote.rate_id", row, body["rate_id"], rate["id"])
            check.compare("quote.rate", row, dec(body["rate"]), rate["rate"])


# --------------------------------------------------------------------------- 7b. the lists
# The reports F-063 names: registry reports, and the lists behind the numbers of the money
# reports. Each is recomputed from the rows of its documents, as the design defines it.


def moment(text: Any) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def in_order(check: Check, table: str, keys: list[Any], descending: bool = False) -> None:
    """A list is in the order the design gives it; equal keys may stand either way."""
    wanted = sorted(keys, reverse=descending)
    check.expect(keys == wanted, table, "order", "not in order", "in order", "")


def without_empty(system: dict[Any, Any]) -> dict[Any, Any]:
    """A row of counts that are all zero is the same as no row."""
    return {k: v for k, v in system.items() if any(v)}


def years_studied(w: World) -> list[int]:
    """The years with a registration that is a term studied, the earliest first."""
    found = {
        w.terms[r["term_id"]]["year_id"]
        for r in w.registrations
        if r["academic_decision"] != "cancelled"
    }
    return sorted(found, key=lambda year_id: w.years[year_id]["start_year"])


def api_certificates(w: World, rep: Report, api: Api) -> None:
    tracking = rep.check(
        "7.18",
        "certificate tracking (GET /reports/certificates/)",
        "every request counts once in the status it is in now; «since» of a status is the "
        "earliest, over its requests, of the last step each made, which is the step that "
        "brought it there; a status of the path with no request shows zero (design §4.8 "
        "«متابعة الشهادات»)",
        api=True,
    )
    requests = {c["id"]: c for c in w.certificates}
    last_step: dict[int, Row] = {}
    for step in w.transitions:
        held = last_step.get(step["request_id"])
        if held is None or (step["at"], step["id"]) > (held["at"], held["id"]):
            last_step[step["request_id"]] = step
    kinds = sorted({c["kind_id"] for c in w.certificates})
    departments = sorted({w.department_of(c["enrollment_id"]) for c in w.certificates})
    filters: list[dict[str, Any]] = [{}]
    filters += [{"kind": kind} for kind in kinds]
    filters += [{"department": department} for department in departments]
    for chosen in filters:
        body = api.get("/api/v1/reports/certificates/", chosen, family="certificates")
        if body is None:
            continue
        mine: dict[Any, list[Any]] = defaultdict(lambda: [0, None])
        for request in w.certificates:
            if "kind" in chosen and request["kind_id"] != chosen["kind"]:
                continue
            if "department" in chosen and (
                w.department_of(request["enrollment_id"]) != chosen["department"]
            ):
                continue
            line = mine[(request["status"],)]
            line[0] += 1
            step = last_step.get(request["id"])
            since = step["at"] if step else request["created_at"]
            line[1] = since if line[1] is None else min(line[1], since)
            if step is not None and step["to_status"] != request["status"]:
                tracking.differ(
                    "certificates_certificaterequest.status",
                    request["id"],
                    request["status"],
                    step["to_status"],
                    "the last step of the trail leads elsewhere",
                )
        system = {(x["status"],): (x["count"], moment(x["oldest_since"])) for x in body["statuses"]}
        compare_maps(
            tracking,
            f"certificates {chosen or 'all'}",
            {k: v for k, v in system.items() if v[0] or k in mine},
            {k: tuple(v) for k, v in mine.items()},
        )

    decisions = rep.check(
        "7.19",
        "academic decisions on certificates (GET /reports/certificate-decisions/)",
        "steps out of academic review to «مؤهل», «أُعيد للاستكمال» or «غير مؤهل» in the days, "
        "counted by kind and department in requests, not steps: a request returned twice is "
        "one returned, one returned and then found eligible counts in both; then every return "
        "with its reason and day and the request's status now, the latest first (design §4.8 "
        "«قرارات الشؤون العلمية»)",
        api=True,
    )
    named = {
        "eligible": "eligible",
        "returned_to_registrar": "incomplete",
        "closed_ineligible": "ineligible",
    }
    steps = [
        s
        for s in w.transitions
        if s["from_status"] == "academic_review" and s["to_status"] in named
    ]
    spans: list[tuple[date | None, date | None]] = [(None, None)]
    days = sorted({local_day(s["at"]) for s in steps})
    if len(days) > 1:
        spans.append((days[len(days) // 2], days[-1]))
        spans.append((days[0], days[len(days) // 2]))
    for since, until in spans:
        params = {} if since is None else {"from": since.isoformat(), "to": until.isoformat()}
        body = api.get("/api/v1/reports/certificate-decisions/", params, family="decisions")
        if body is None:
            continue
        within = [
            s
            for s in steps
            if since is None or since <= local_day(s["at"]) <= until  # type: ignore[operator]
        ]
        counted: dict[Any, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
        for step in within:
            request = requests[step["request_id"]]
            key = (request["kind_id"], w.department_of(request["enrollment_id"]))
            counted[key][named[step["to_status"]]].add(request["id"])
        compare_maps(
            decisions,
            f"decisions {params or 'all days'}",
            without_empty(
                keyed(
                    body["counts"],
                    ("kind", "department"),
                    ("eligible", "incomplete", "ineligible"),
                )
            ),
            {
                k: (len(v["eligible"]), len(v["incomplete"]), len(v["ineligible"]))
                for k, v in counted.items()
            },
        )
        returns = [s for s in within if s["to_status"] == "returned_to_registrar"]
        decisions.compare(
            f"decisions {params or 'all days'}",
            "returns_total",
            body["returns_total"],
            len(returns),
        )
        if len(returns) <= 200:
            compare_maps(
                decisions,
                f"returns {params or 'all days'}",
                {
                    (x["request"], moment(x["at"])): (x["reason"], x["status"])
                    for x in body["returns"]
                },
                {
                    (s["request_id"], s["at"]): (s["reason"], requests[s["request_id"]]["status"])
                    for s in returns
                },
            )
            in_order(
                decisions,
                f"returns {params or 'all days'}",
                [moment(x["at"]) for x in body["returns"]],
                descending=True,
            )


def api_delegations(w: World, rep: Report, api: Api, chief: Api | None) -> None:
    check = rep.check(
        "7.20",
        "discount delegations (GET /reports/discount-delegations/, .../<id>/discounts/)",
        "a delegation is revoked once revoked whatever its days, else not begun before its "
        "first day, ended after its last, in force between; under it: how many discounts name "
        "it, the highest percent, and their amounts by the charge's currency, never added "
        "across currencies; academic affairs and the chief registrar see all, a finance "
        "manager none (design §4.8 «تفويضات التخفيض»)",
        api=True,
    )
    body = api.get("/api/v1/reports/discount-delegations/")
    if body is not None:
        check.compare(
            "delegations seen by a finance manager",
            "ids",
            sorted(x["delegation"] for x in body["delegations"]),
            [],
        )
    if chief is None:
        rep.refused(
            "GET /api/v1/reports/discount-delegations/ as chief_registrar: "
            "no active chief_registrar to call it as"
        )
        return
    under: dict[int, list[Row]] = defaultdict(list)
    for discount in w.discounts.values():
        if discount["delegation_id"] is not None:
            under[discount["delegation_id"]].append(discount)

    def state(delegation: Row) -> str:
        if delegation["revoked_at"] is not None:
            return "revoked"
        if delegation["valid_from"] > w.today:
            return "upcoming"
        if delegation["valid_to"] < w.today:
            return "ended"
        return "in_force"

    mine = {}
    for delegation_id, delegation in w.delegations.items():
        used: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for discount in under[delegation_id]:
            used[w.charges[discount["charge_id"]]["currency_id"]] += discount["amount"]
        mine[delegation_id] = (
            delegation["registrar_id"],
            delegation["max_percent"],
            delegation["valid_from"].isoformat(),
            delegation["valid_to"].isoformat(),
            delegation["reference"],
            state(delegation),
            delegation["revoked_at"],
            len(under[delegation_id]),
            max((d["percent"] for d in under[delegation_id]), default=None),
            tuple(sorted(used.items())),
        )
    names = {u["id"]: u["full_name"] for u in rows("SELECT id, full_name FROM identity_user")}
    body = chief.get("/api/v1/reports/discount-delegations/")
    if body is not None:
        compare_maps(
            check,
            "delegation",
            {
                x["delegation"]: (
                    x["registrar_name"],
                    dec(x["max_percent"]),
                    x["valid_from"],
                    x["valid_to"],
                    x["reference"],
                    x["state"],
                    moment(x["revoked_at"]),
                    x["used_count"],
                    dec(x["highest_percent"]),
                    tuple(sorted((u["currency"], dec(u["amount"])) for u in x["used"])),
                )
                for x in body["delegations"]
            },
            {k: (names[v[0]], *v[1:]) for k, v in mine.items()},
        )
        in_order(
            check,
            "delegations by first day",
            [x["valid_from"] for x in body["delegations"]],
            descending=True,
        )
    body = chief.get("/api/v1/reports/discount-delegations/", {"in_force": "true"})
    if body is not None:
        check.compare(
            "delegations in force",
            "ids",
            sorted(x["delegation"] for x in body["delegations"]),
            sorted(k for k, v in mine.items() if v[5] == "in_force"),
        )
    for delegation_id in w.delegations:
        listed = chief.get(
            f"/api/v1/reports/discount-delegations/{delegation_id}/discounts/",
            family="delegation discounts",
        )
        if listed is None:
            continue
        expected = {}
        for discount in under[delegation_id]:
            charge = w.charges[discount["charge_id"]]
            expected[discount["id"]] = (
                w.enrollments[charge["enrollment_id"]]["student_id"],
                discount["percent"],
                discount["amount"],
                charge["currency_id"],
                discount["reason"],
                discount["decided_at"],
            )
        compare_maps(
            check,
            f"discounts under delegation {delegation_id}",
            {
                x["discount"]: (
                    x["student"],
                    dec(x["percent"]),
                    dec(x["amount"]),
                    x["currency"],
                    x["reason"],
                    moment(x["decided_at"]),
                )
                for x in listed
            },
            expected,
        )
        in_order(
            check,
            f"discounts under delegation {delegation_id}",
            [moment(x["decided_at"]) for x in listed],
            descending=True,
        )


def payment_of(w: World, registration: Row) -> str:
    """Rule 5.1 again: the status from what is paid on the term's shares. Where nothing is
    paid and nothing is left the plan does not name a status, and the stored one is kept."""
    shares = [
        c
        for c in w.charges_of[registration["enrollment_id"]]
        if c["term_id"] == registration["term_id"] and c["fee_type"] in SHARES
    ]
    paid = sum((w.paid[c["id"]] for c in shares), ZERO)
    left = sum((w.remaining(c["id"]) for c in shares), ZERO)
    if paid == 0 and left == 0:
        return str(registration["payment_status"])
    if paid == 0:
        return "unregistered"
    return "registered" if left > 0 else "fully_registered"


def api_students(w: World, rep: Report, api: Api) -> None:
    studied = [r for r in w.registrations if r["academic_decision"] != "cancelled"]
    payment = {r["id"]: payment_of(w, r) for r in studied}
    statuses = ("unregistered", "registered", "fully_registered")
    opened_by = {
        p["target_id"]: p["method"]
        for p in rows("SELECT target_id, method FROM students_promotiondecision")
    }

    counts = rep.check(
        "7.21",
        "student counts and registration standing (GET /reports/students/, .../registrations/)",
        "the term's registrations studied (one cancelled by academic suspension is none), by "
        "program, level and semester, in the payment status recomputed from the shares (rule "
        "5.1); a student counts once in «students» whatever the enrollments; without a term "
        "the latest term studied; the list behind a number holds exactly those registrations "
        "(design §4.8 «أعداد الطلاب وموقف التسجيل»)",
        api=True,
    )
    terms = sorted(
        {r["term_id"] for r in studied},
        key=lambda t: (w.years[w.terms[t]["year_id"]]["start_year"], w.terms[t]["half"]),
    )
    for term_id in [None, *terms]:
        params = {} if term_id is None else {"term": term_id}
        body = api.get("/api/v1/reports/students/", params, family="students")
        if body is None:
            continue
        wanted = terms[-1] if term_id is None and terms else term_id
        counts.compare(
            f"students {params or 'no term'}",
            "term",
            body["term"]["id"] if body["term"] else None,
            wanted,
        )
        cells: dict[Any, list[int]] = defaultdict(lambda: [0, 0, 0])
        totals = [0, 0, 0]
        students = set()
        for registration in studied:
            if registration["term_id"] != wanted:
                continue
            enrollment = w.enrollments[registration["enrollment_id"]]
            key = (
                w.department_of(enrollment["id"]),
                enrollment["program_id"],
                registration["level_no"],
                registration["semester_no"],
            )
            column = statuses.index(payment[registration["id"]])
            cells[key][column] += 1
            totals[column] += 1
            students.add(enrollment["student_id"])
        compare_maps(
            counts,
            f"students {params or 'no term'} rows",
            keyed(body["rows"], ("department", "program", "level_no", "semester_no"), statuses),
            {k: tuple(v) for k, v in cells.items()},
        )
        counts.compare(
            f"students {params or 'no term'}",
            "unregistered, registered, fully_registered, students",
            (*(body[s] for s in statuses), body["students"]),
            (*totals, len(students)),
        )
    for term_id in terms:
        for status in (None, *statuses):
            params = {"term": term_id} if status is None else {"term": term_id, "payment": status}
            listed = api.every("/api/v1/reports/students/registrations/", params)
            if listed is None:
                continue
            compare_maps(
                counts,
                f"registrations {params}",
                {x["id"]: (x["enrollment"], x["payment_status"]) for x in listed},
                {
                    r["id"]: (r["enrollment_id"], payment[r["id"]])
                    for r in studied
                    if r["term_id"] == term_id and status in (None, payment[r["id"]])
                },
            )

    moves = rep.check(
        "7.22",
        "promotion, repetition and suspension (GET /reports/moves/)",
        "of a year's registrations studied, by program: opened by a move within the year; "
        "opened by a move in from the year before, whatever was decided later; decided "
        "«معيد»; awaiting review; suspended academically at a registration of the year; a "
        "program with nothing is left out; without a year the latest year studied; each "
        "number opens exactly its registrations (design §4.8 «الترحيل والإعادة والمعلّقون»)",
        api=True,
    )
    columns = ("moved_within", "moved_in", "repeating", "pending_review", "suspended")
    behind = (
        ("moved", "within_year"),
        ("moved", "between_years"),
        ("decision", "repeat"),
        ("decision", "pending_review"),
        ("decision", "suspended_academic"),
    )
    years = years_studied(w)
    for year_id in [None, *years]:
        params = {} if year_id is None else {"year": year_id}
        body = api.get("/api/v1/reports/moves/", params, family="moves")
        if body is None:
            continue
        wanted = years[-1] if year_id is None and years else year_id
        moves.compare(
            f"moves {params or 'no year'}",
            "year",
            body["year"]["id"] if body["year"] else None,
            wanted,
        )
        members: dict[str, set[int]] = defaultdict(set)
        cells = defaultdict(lambda: [0, 0, 0, 0, 0])
        for registration in studied:
            if w.terms[registration["term_id"]]["year_id"] != wanted:
                continue
            enrollment = w.enrollments[registration["enrollment_id"]]
            key = (w.department_of(enrollment["id"]), enrollment["program_id"])
            held = (
                opened_by.get(registration["id"]) == "within_year",
                opened_by.get(registration["id"]) == "between_years",
                registration["academic_decision"] == "repeat",
                registration["academic_decision"] == "pending_review",
                registration["academic_decision"] == "suspended_academic",
            )
            for index, holds in enumerate(held):
                if holds:
                    cells[key][index] += 1
                    members[columns[index]].add(registration["id"])
        compare_maps(
            moves,
            f"moves {params or 'no year'} rows",
            keyed(body["rows"], ("department", "program"), columns),
            {k: tuple(v) for k, v in cells.items()},
        )
        moves.compare(
            f"moves {params or 'no year'}",
            "totals",
            tuple(body[c] for c in columns),
            tuple(len(members[c]) for c in columns),
        )
        if year_id is None:
            continue
        for column, (name, value) in zip(columns, behind, strict=True):
            listed = api.every(
                "/api/v1/reports/students/registrations/", {"year": year_id, name: value}
            )
            if listed is not None:
                moves.compare(
                    f"registrations behind {column}",
                    f"year {year_id}",
                    sorted(x["id"] for x in listed),
                    sorted(members[column]),
                )


CHANGES = ("frozen", "unfrozen", "voluntary", "death", "dropout", "returned")


def change_of(decision: Row) -> str | None:
    if decision["kind"] == "withdrawal":
        return str(decision["cause"]) if decision["cause"] in CHANGES else None
    return {"freeze": "frozen", "unfreeze": "unfrozen", "return": "returned"}.get(decision["kind"])


def api_status_changes(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.23",
        "freezes, withdrawals and returns (GET /reports/status-changes/, .../decisions/)",
        "approved status decisions by program: freezes, unfreezes, voluntary withdrawals, "
        "withdrawals for death and for dropping out, returns; the days are the days of "
        "approval; one awaiting payment or cancelled is not counted; the list behind a number "
        "holds exactly its decisions, the latest approved first (design §4.8 «التجميد "
        "والانسحاب»)",
        api=True,
    )
    approved = [
        d for d in w.decisions.values() if d["state"] == "approved" and change_of(d) is not None
    ]
    spans: list[tuple[date | None, date | None]] = [(None, None)]
    days = sorted({local_day(d["approved_at"]) for d in approved})
    if len(days) > 1:
        spans.append((days[len(days) // 2], days[-1]))
        spans.append((days[0], days[len(days) // 2]))
    for since, until in spans:
        params = {} if since is None else {"from": since.isoformat(), "to": until.isoformat()}
        within = [
            d
            for d in approved
            if since is None or since <= local_day(d["approved_at"]) <= until  # type: ignore[operator]
        ]
        body = api.get("/api/v1/reports/status-changes/", params, family="status changes")
        if body is not None:
            cells: dict[Any, list[int]] = defaultdict(lambda: [0] * len(CHANGES))
            totals = [0] * len(CHANGES)
            for decision in within:
                enrollment = w.enrollments[decision["enrollment_id"]]
                index = CHANGES.index(change_of(decision))  # type: ignore[arg-type]
                cells[(w.department_of(enrollment["id"]), enrollment["program_id"])][index] += 1
                totals[index] += 1
            compare_maps(
                check,
                f"status changes {params or 'all days'} rows",
                keyed(body["rows"], ("department", "program"), CHANGES),
                {k: tuple(v) for k, v in cells.items()},
            )
            check.compare(
                f"status changes {params or 'all days'}",
                "totals",
                tuple(body[c] for c in CHANGES),
                tuple(totals),
            )
        for change in (None, *CHANGES):
            listed = api.every(
                "/api/v1/reports/status-changes/decisions/",
                params if change is None else {**params, "change": change},
            )
            if listed is None:
                continue
            compare_maps(
                check,
                f"decisions behind {change or 'all'} {params or 'all days'}",
                {
                    x["id"]: (x["enrollment"], x["kind"], x["cause"], moment(x["approved_at"]))
                    for x in listed
                },
                {
                    d["id"]: (d["enrollment_id"], d["kind"], d["cause"], d["approved_at"])
                    for d in within
                    if change in (None, change_of(d))
                },
            )
            in_order(
                check,
                f"decisions behind {change or 'all'} {params or 'all days'}",
                [moment(x["approved_at"]) for x in listed],
                descending=True,
            )

    waiting = rep.check(
        "7.24",
        "requests awaiting payment (GET /reports/awaiting-payment/)",
        "freeze and voluntary withdrawal requests in «awaiting payment», the longest waiting "
        "first, each with the issued permit it waits on: its total, currency and last day, "
        "and expired once that day has passed; a replaced permit is not shown but the one "
        "that replaced it (design §4.8 «طلبات بانتظار السداد»)",
        api=True,
    )
    live: dict[int, list[Row]] = defaultdict(list)
    for permit in w.permits.values():
        if permit["decision_id"] is not None and permit["status"] == "issued":
            live[permit["decision_id"]].append(permit)
    pending = [
        d
        for d in w.decisions.values()
        if d["state"] == "awaiting_payment" and d["kind"] in ("freeze", "withdrawal")
    ]
    for kind in (None, "freeze", "withdrawal"):
        listed = api.every(
            "/api/v1/reports/awaiting-payment/", {} if kind is None else {"kind": kind}
        )
        if listed is None:
            continue
        expected = {}
        for decision in pending:
            if kind not in (None, decision["kind"]):
                continue
            permits = live[decision["id"]]
            permit = permits[0] if len(permits) == 1 else None
            if len(permits) > 1:
                waiting.differ(
                    "permits_permit", decision["id"], len(permits), 1, "issued permits of a request"
                )
            expected[decision["id"]] = (
                decision["enrollment_id"],
                decision["kind"],
                decision["term_id"],
                decision["timing"],
                decision["requested_at"],
                None
                if permit is None
                else (
                    permit["id"],
                    permit["number"],
                    permit["total"],
                    permit["currency_id"],
                    permit["expires_on"].isoformat(),
                    permit["expires_on"] < w.today,
                ),
            )
        compare_maps(
            waiting,
            f"awaiting payment {kind or 'all'}",
            {
                x["id"]: (
                    x["enrollment"],
                    x["kind"],
                    x["term"]["id"] if x["term"] else None,
                    x["timing"],
                    moment(x["requested_at"]),
                    None
                    if x["permit"] is None
                    else (
                        x["permit"]["id"],
                        x["permit"]["number"],
                        dec(x["permit"]["total"]),
                        x["permit"]["currency"],
                        x["permit"]["expires_on"],
                        x["permit"]["expired"],
                    ),
                )
                for x in listed
            },
            expected,
        )
        in_order(
            waiting,
            f"awaiting payment {kind or 'all'}",
            [moment(x["requested_at"]) for x in listed],
        )


PERMIT_STATES = ("issued", "expired", "collected", "cancelled", "replaced")


def api_permits(w: World, rep: Report, api: Api) -> None:
    check = rep.check(
        "7.25",
        "permits issued and left out (GET /reports/permits/, .../list/, .../excluded/)",
        "the permits of a year by program in their state today: an issued permit whose last "
        "day has passed is expired, else the stored status; a kind narrows the permits; those "
        "the year's batches left out by the reason the batch wrote, the most first, whatever "
        "the kind; without a year the latest year studied; each number opens exactly its "
        "permits or its excluded rows (design §4.8 «الأذونات الصادرة والمستبعدة»)",
        api=True,
    )

    def state(permit: Row) -> str:
        if permit["status"] == "issued" and permit["expires_on"] < w.today:
            return "expired"
        return str(permit["status"])

    years = years_studied(w)
    kinds = sorted({p["kind"] for p in w.permits.values()})
    for year_id in [None, *years]:
        wanted = years[-1] if year_id is None and years else year_id
        left_out: dict[str, list[int]] = defaultdict(list)
        for row in w.batch_rows:
            if row["outcome"] == "excluded" and w.batches[row["batch_id"]]["year_id"] == wanted:
                left_out[row["reason"]].append(row["id"])
        for kind in [None] if year_id is None else [None, *kinds]:
            params: dict[str, Any] = {}
            if year_id is not None:
                params["year"] = year_id
            if kind is not None:
                params["kind"] = kind
            body = api.get("/api/v1/reports/permits/", params, family="permits")
            if body is None:
                continue
            name = f"permits {params or 'no year'}"
            check.compare(name, "year", body["year"]["id"] if body["year"] else None, wanted)
            cells: dict[Any, list[int]] = defaultdict(lambda: [0] * len(PERMIT_STATES))
            totals = [0] * len(PERMIT_STATES)
            for permit in w.permits.values():
                if permit["year_id"] != wanted or kind not in (None, permit["kind"]):
                    continue
                enrollment = w.enrollments[permit["enrollment_id"]]
                index = PERMIT_STATES.index(state(permit))
                cells[(w.department_of(enrollment["id"]), enrollment["program_id"])][index] += 1
                totals[index] += 1
            compare_maps(
                check,
                f"{name} rows",
                without_empty(keyed(body["rows"], ("department", "program"), PERMIT_STATES)),
                {k: tuple(v) for k, v in cells.items()},
            )
            check.compare(name, "totals", tuple(body[s] for s in PERMIT_STATES), tuple(totals))
            compare_maps(
                check,
                f"{name} exclusions",
                {x["reason"]: x["count"] for x in body["exclusions"]},
                {reason: len(ids) for reason, ids in left_out.items()},
            )
            check.compare(
                name, "excluded", body["excluded"], sum(len(ids) for ids in left_out.values())
            )
            in_order(
                check,
                f"{name} exclusions",
                [x["count"] for x in body["exclusions"]],
                descending=True,
            )
        if year_id is None:
            continue
        for chosen in (None, *PERMIT_STATES):
            params = {"year": year_id} if chosen is None else {"year": year_id, "state": chosen}
            listed = api.every("/api/v1/reports/permits/list/", params)
            if listed is None:
                continue
            compare_maps(
                check,
                f"permits list {params}",
                {
                    x["id"]: (
                        x["number"],
                        x["student"],
                        x["kind"],
                        dec(x["total"]),
                        x["currency"],
                        x["state"],
                        x["expires_on"],
                    )
                    for x in listed
                },
                {
                    p["id"]: (
                        p["number"],
                        w.enrollments[p["enrollment_id"]]["student_id"],
                        p["kind"],
                        p["total"],
                        p["currency_id"],
                        state(p),
                        p["expires_on"].isoformat(),
                    )
                    for p in w.permits.values()
                    if p["year_id"] == year_id and chosen in (None, state(p))
                },
            )
            in_order(
                check,
                f"permits list {params}",
                [moment(x["created_at"]) for x in listed],
                descending=True,
            )
        for reason in (None, *sorted(left_out)):
            params = {"year": year_id} if reason is None else {"year": year_id, "reason": reason}
            listed = api.every("/api/v1/reports/permits/excluded/", params)
            if listed is None:
                continue
            check.compare(
                "permits excluded",
                params,
                sorted((x["id"], x["reason"]) for x in listed),
                sorted(
                    (row_id, key)
                    for key, ids in left_out.items()
                    if reason in (None, key)
                    for row_id in ids
                ),
            )

    documents = rep.check(
        "7.26",
        "files awaiting an admission document (GET /reports/pending-documents/)",
        "the enrollments whose document is pending, whatever their standing today, the "
        "earliest admitted first, each with the document as written; a list, so membership, "
        "the note, the standing and the order are what is compared (design §4.8 «الملفات "
        "بانتظار مستند القبول»)",
        api=True,
    )
    listed = api.every("/api/v1/reports/pending-documents/")
    if listed is not None:
        compare_maps(
            documents,
            "pending documents",
            {x["enrollment"]: (x["student"], x["docs_note"], x["admin_status"]) for x in listed},
            {
                e["id"]: (e["student_id"], e["docs_note"], e["admin_status"])
                for e in w.enrollments.values()
                if e["docs_status"] == "pending"
            },
        )
        in_order(documents, "pending documents", [moment(x["created_at"]) for x in listed])

    graduates = rep.check(
        "7.27",
        "graduates (GET /reports/graduates/, .../list/)",
        "approved graduation decisions whose term is in the year, by program, and how many "
        "still owe today: the sum of net - paid over the enrollment's charges is above zero; "
        "a program with no graduate is left out; the list gives each one's debt in the "
        "enrollment's currency, and «owing» keeps the debtors alone (design §4.8 «الخريجون»)",
        api=True,
    )
    decided = [
        d for d in w.decisions.values() if d["kind"] == "graduation" and d["state"] == "approved"
    ]

    def owed(enrollment_id: int) -> Decimal:
        return sum((w.remaining(c["id"]) for c in w.charges_of[enrollment_id]), ZERO)

    for year_id in [None, *sorted(w.years, key=lambda y: w.years[y]["start_year"])]:
        wanted = years[-1] if year_id is None and years else year_id
        within = [
            d
            for d in decided
            if d["term_id"] is not None and w.terms[d["term_id"]]["year_id"] == wanted
        ]
        params = {} if year_id is None else {"year": year_id}
        body = api.get("/api/v1/reports/graduates/", params, family="graduates")
        if body is not None:
            cells = defaultdict(lambda: [0, 0])
            for decision in within:
                enrollment = w.enrollments[decision["enrollment_id"]]
                line = cells[(w.department_of(enrollment["id"]), enrollment["program_id"])]
                line[0] += 1
                line[1] += owed(enrollment["id"]) > 0
            compare_maps(
                graduates,
                f"graduates {params or 'no year'} rows",
                keyed(body["rows"], ("department", "program"), ("graduates", "owing")),
                {k: tuple(v) for k, v in cells.items()},
            )
            graduates.compare(
                f"graduates {params or 'no year'}",
                "graduates, owing",
                (body["graduates"], body["owing"]),
                (len(within), sum(owed(d["enrollment_id"]) > 0 for d in within)),
            )
        if year_id is None:
            continue
        for owing in (False, True):
            listed = api.every(
                "/api/v1/reports/graduates/list/", {**params, "owing": "1"} if owing else params
            )
            if listed is None:
                continue
            compare_maps(
                graduates,
                f"graduates list {params}{' owing' if owing else ''}",
                {
                    x["id"]: (
                        x["enrollment"],
                        x["term"]["id"] if x["term"] else None,
                        dec(x["owed"]),
                        x["currency"],
                    )
                    for x in listed
                },
                {
                    d["id"]: (
                        d["enrollment_id"],
                        d["term_id"],
                        owed(d["enrollment_id"]),
                        w.enrollments[d["enrollment_id"]]["currency_id"],
                    )
                    for d in within
                    if not owing or owed(d["enrollment_id"]) > 0
                },
            )


def api_money_lists(w: World, rep: Report, api: Api) -> None:
    receipts = rep.check(
        "7.28",
        "receipts behind the collection (GET /reports/collection/receipts/)",
        "the receipts of the business days, the latest day and number first, each with its "
        "total, what it credited and its currency; a collector, a department, a fee it "
        "settled, a method or bank account of one of its parts, change given or credit left "
        "narrow them; the currency is the receipt's, the part's with a method or account, the "
        "change's with change; a permit year alone stands for all its days (design §4.8 "
        "«التحصيل»)",
        api=True,
    )
    if w.receipts:
        days = [r["business_date"] for r in w.receipts.values()]
        span = {"from": min(days).isoformat(), "to": max(days).isoformat()}
        fees_of: dict[int, set[str]] = defaultdict(set)
        for item in w.allocations:
            fees_of[item["receipt_id"]].add(w.charges[item["charge_id"]]["fee_type"])

        def has_part(receipt_id: int, **wanted: Any) -> bool:
            return any(
                all(part[name] == value for name, value in wanted.items())
                for part in w.parts_of[receipt_id]
            )

        chosen: list[tuple[dict[str, Any], Any]] = [({}, lambda r: True)]
        for collector in sorted({r["received_by_id"] for r in w.receipts.values()}):
            chosen.append(
                ({"collector": collector}, lambda r, c=collector: r["received_by_id"] == c)
            )
        for department in sorted(
            {w.department_of(r["enrollment_id"]) for r in w.receipts.values()}
        ):
            chosen.append(
                (
                    {"department": department},
                    lambda r, d=department: w.department_of(r["enrollment_id"]) == d,
                )
            )
        for currency in sorted({r["currency_id"] for r in w.receipts.values()}):
            chosen.append(({"currency": currency}, lambda r, c=currency: r["currency_id"] == c))
        for fee in sorted({f for fees in fees_of.values() for f in fees}):
            chosen.append(({"fee": fee}, lambda r, f=fee: f in fees_of[r["id"]]))
        for method, currency in sorted({(p["method"], p["currency_id"]) for p in w.parts}):
            chosen.append(
                (
                    {"method": method},
                    lambda r, m=method: has_part(r["id"], method=m),
                )
            )
            chosen.append(
                (
                    {"method": method, "currency": currency},
                    lambda r, m=method, c=currency: has_part(r["id"], method=m, currency_id=c),
                )
            )
        for account in sorted({p["bank_account_id"] for p in w.parts if p["bank_account_id"]}):
            chosen.append(
                ({"account": account}, lambda r, a=account: has_part(r["id"], bank_account_id=a))
            )
        chosen.append(({"change": "1"}, lambda r: r["id"] in w.changes))
        for currency in sorted({c["currency_id"] for c in w.changes.values()}):
            chosen.append(
                (
                    {"change": "1", "currency": currency},
                    lambda r, c=currency: (
                        r["id"] in w.changes and w.changes[r["id"]]["currency_id"] == c
                    ),
                )
            )
        chosen.append(({"credited": "1"}, lambda r: r["credited"] > 0))
        asked = [({**span, **params}, holds) for params, holds in chosen]
        for year_id in sorted({w.permits[r["permit_id"]]["year_id"] for r in w.receipts.values()}):
            asked.append(
                ({"year": year_id}, lambda r, y=year_id: w.permits[r["permit_id"]]["year_id"] == y)
            )
        for params, holds in asked:
            listed = api.every("/api/v1/reports/collection/receipts/", params)
            if listed is None:
                continue
            shown = {k: v for k, v in params.items() if k not in ("from", "to")}
            compare_maps(
                receipts,
                f"receipts {shown or 'all'}",
                {
                    x["id"]: (
                        x["number"],
                        x["business_date"],
                        x["source"],
                        x["student"],
                        dec(x["total"]),
                        dec(x["credited"]),
                        x["currency"],
                    )
                    for x in listed
                },
                {
                    r["id"]: (
                        r["number"],
                        r["business_date"].isoformat(),
                        r["source"],
                        w.enrollments[r["enrollment_id"]]["student_id"],
                        r["total"],
                        r["credited"],
                        r["currency_id"],
                    )
                    for r in w.receipts.values()
                    if holds(r)
                },
            )
            in_order(
                receipts,
                f"receipts {shown or 'all'}",
                [(x["business_date"], x["number"]) for x in listed],
                descending=True,
            )

    vouchers = rep.check(
        "7.29",
        "vouchers behind the month's spending (GET /reports/budget/vouchers/)",
        "the expense vouchers whose business day is in the month, in the order they were "
        "paid, each with its number, day, payee, amount, currency and approval reference; a "
        "kind and a currency narrow them to one number of the spending (design §4.8 "
        "«الموازنة الشهرية»)",
        api=True,
    )
    types = {r["id"]: r["type_id"] for r in w.requests.values()}
    months = {v["business_date"].strftime("%Y-%m") for v in w.vouchers}
    months |= {r["business_date"].strftime("%Y-%m") for r in w.receipts.values()}
    for month in sorted(months):
        of_month = [v for v in w.vouchers if v["business_date"].strftime("%Y-%m") == month]
        narrowed: list[dict[str, Any]] = [{}]
        narrowed += [
            {"type": kind, "currency": currency}
            for kind, currency in sorted(
                {(types[v["request_id"]], v["currency_id"]) for v in of_month}
            )
        ]
        for extra in narrowed:
            listed = api.every("/api/v1/reports/budget/vouchers/", {"month": month, **extra})
            if listed is None:
                continue
            compare_maps(
                vouchers,
                f"vouchers {month} {extra or 'all'}",
                {
                    x["id"]: (
                        x["number"],
                        x["business_date"],
                        x["payee"],
                        x["currency"],
                        dec(x["amount"]),
                        x["approval_reference"],
                    )
                    for x in listed
                },
                {
                    v["id"]: (
                        v["number"],
                        v["business_date"].isoformat(),
                        v["payee"],
                        v["currency_id"],
                        v["amount"],
                        v["approval_reference"],
                    )
                    for v in of_month
                    if not extra
                    or (types[v["request_id"]], v["currency_id"])
                    == (extra["type"], extra["currency"])
                },
            )
            paid_at = {v["id"]: v["paid_at"] for v in of_month}
            in_order(
                vouchers,
                f"vouchers {month} {extra or 'all'}",
                [paid_at.get(x["id"]) for x in listed if x["id"] in paid_at],
            )

    moved = rep.check(
        "7.30",
        "documents behind the transfers report (GET /reports/transfers/list/)",
        "every deposit, transfer between accounts, withdrawal and bank fee of the business "
        "days, by day and then time of entry: its accounts, session, bank day, the amount in "
        "the currency that left and, between two accounts, what arrived in the receiving "
        "account's currency; reconciled when every bank account it touched is reconciled up "
        "to the day it touched it; kind, currency and «unreconciled» narrow them (design §4.8 "
        "«المطابقة والتحويلات»)",
        api=True,
    )
    through: dict[int, date] = {}
    for item in w.reconciliations:
        through[item["bank_account_id"]] = max(
            through.get(item["bank_account_id"], item["statement_date"]), item["statement_date"]
        )

    def covered(account: Any, day: date) -> bool:
        return account in through and through[account] >= day

    mine: dict[Any, tuple[Any, ...]] = {}
    entered: dict[Any, tuple[date, datetime]] = {}
    for transfer in w.transfers:
        between = transfer["kind"] != "deposit"
        done = covered(transfer["to_account_id"], transfer["bank_date"]) and (
            not between or covered(transfer["from_account_id"], transfer["business_date"])
        )
        key = ("between" if between else "deposit", transfer["id"])
        mine[key] = (
            transfer["business_date"].isoformat(),
            transfer["bank_date"].isoformat() if transfer["bank_date"] else None,
            transfer["session_id"],
            transfer["from_account_id"],
            transfer["to_account_id"],
            transfer["currency_id"],
            transfer["amount"],
            transfer["received_amount"] if between else None,
            w.accounts[transfer["to_account_id"]]["currency_id"] if between else None,
            transfer["reference"],
            "",
            done,
        )
        entered[key] = (transfer["business_date"], transfer["created_at"])
    for drawn in w.withdrawals:
        key = ("withdrawal", drawn["id"])
        mine[key] = (
            drawn["business_date"].isoformat(),
            None,
            drawn["session_id"],
            drawn["from_account_id"],
            None,
            drawn["currency_id"],
            drawn["amount"],
            None,
            None,
            drawn["reference"],
            drawn["approval_reference"],
            covered(drawn["from_account_id"], drawn["business_date"]),
        )
        entered[key] = (drawn["business_date"], drawn["created_at"])
    references = {t["id"]: t["reference"] for t in w.transfers}
    for fee in w.bank_fees:
        key = ("fee", fee["id"])
        mine[key] = (
            fee["business_date"].isoformat(),
            None,
            None,
            fee["bank_account_id"],
            None,
            fee["currency_id"],
            fee["amount"],
            None,
            None,
            references.get(fee["transfer_id"], ""),
            "",
            covered(fee["bank_account_id"], fee["business_date"]),
        )
        entered[key] = (fee["business_date"], fee["created_at"])
    if mine:
        days = [day for day, _at in entered.values()]
        span = {"from": min(days).isoformat(), "to": max(days).isoformat()}
        narrowed = [{}]
        narrowed += [{"kind": kind} for kind in sorted({k for k, _id in mine})]
        narrowed += [{"currency": currency} for currency in sorted({v[5] for v in mine.values()})]
        narrowed += [{"unreconciled": "1"}]
        if len(set(days)) > 1:
            middle = sorted(set(days))[len(set(days)) // 2]
            narrowed += [{"from": middle.isoformat()}]
        for extra in narrowed:
            listed = api.every("/api/v1/reports/transfers/list/", {**span, **extra})
            if listed is None:
                continue

            def holds(key: Any, extra: dict[str, Any] = extra) -> bool:
                line = mine[key]
                return (
                    extra.get("kind", key[0]) == key[0]
                    and extra.get("currency", line[5]) == line[5]
                    and not ("unreconciled" in extra and line[11])
                    and ("from" not in extra or line[0] >= extra["from"])
                )

            compare_maps(
                moved,
                f"transfers list {extra or 'all'}",
                {
                    (x["kind"], x["id"]): (
                        x["business_date"],
                        x["bank_date"],
                        x["session"],
                        x["from_account"]["id"] if x["from_account"] else None,
                        x["to_account"]["id"] if x["to_account"] else None,
                        x["currency"],
                        dec(x["amount"]),
                        dec(x["received_amount"]),
                        x["received_currency"],
                        x["reference"],
                        x["approval_reference"],
                        x["reconciled"],
                    )
                    for x in listed
                },
                {key: line for key, line in mine.items() if holds(key)},
            )
            in_order(
                moved,
                f"transfers list {extra or 'all'}",
                [entered[(x["kind"], x["id"])] for x in listed if (x["kind"], x["id"]) in entered],
            )


# What a charge's own documents say, in SQL: the lists behind the last four report numbers
# are derived from this reading, not from the World's dictionaries nor the report's helpers.
CHARGE_MONEY = """
    WITH money AS (
        SELECT c.id, c.enrollment_id, c.term_id, c.fee_type, c.currency_id,
               c.original
               - COALESCE((SELECT SUM(d.amount) FROM fees_discount d WHERE d.charge_id = c.id), 0)
               - COALESCE(
                   (SELECT SUM(r.amount) FROM fees_chargerelief r WHERE r.charge_id = c.id), 0
               ) AS net,
               COALESCE(
                   (SELECT SUM(a.amount) FROM payments_allocation a WHERE a.charge_id = c.id), 0
               )
               - COALESCE(
                   (SELECT SUM(m.amount) FROM payments_paidmove m WHERE m.charge_id = c.id), 0
               )
               - COALESCE(
                   (SELECT SUM(e.amount) FROM fees_creditentry e WHERE e.charge_id = c.id), 0
               ) AS paid
        FROM fees_charge c
    )
"""
WHOSE = """
    JOIN students_enrollment e ON e.id = {enrollment}
    JOIN students_student s ON s.id = e.student_id
    JOIN college_program g ON g.id = e.program_id
    JOIN college_department d ON d.id = g.department_id
"""
WINDOWS = ("overdue", "week", "later")


def money_rows(*pieces: str) -> list[Row]:
    """A reading of the charges' own money, the pieces of its SELECT joined."""
    return rows(" ".join((CHARGE_MONEY, *pieces)))


def total_of(items: list[Row], name: str) -> Decimal:
    return sum((Decimal(str(item[name])) for item in items), ZERO)


def departments_of() -> list[int | None]:
    return [None, *(d["id"] for d in rows("SELECT id FROM college_department ORDER BY id"))]


def api_instalment_lists(w: World, rep: Report, api: Api) -> None:
    permits = rep.check(
        "7.31",
        "permits behind an instalments number (GET /reports/instalments/permits/)",
        "issued permits with a line on a registration or tuition share: each with its "
        "student, department, total, what is left today on the charges it names (net - paid, "
        "a charge once), its last day and the window of that day; a department, a window and "
        "a currency narrow them, partial=1 keeps those asking for less than is left, an "
        "unknown window is ignored; the nearest last day first, then the number; each cell "
        "of the report opens exactly its permits and they sum to it (design §4.8 «الأقساط "
        "والدفعات المقدمة»)",
        api=True,
    )
    mine: dict[int, Row] = {}
    for row in money_rows(
        "SELECT p.id, p.number, p.enrollment_id, e.student_id, s.system_no, s.name_ar, "
        "d.id AS department, d.name AS department_name, p.currency_id, p.total, p.expires_on, "
        "SUM(n.net - n.paid) AS remaining "
        "FROM permits_permit p "
        "JOIN (SELECT DISTINCT permit_id, charge_id FROM permits_permitline) l "
        "ON l.permit_id = p.id "
        "JOIN money n ON n.id = l.charge_id ",
        WHOSE.format(enrollment="p.enrollment_id"),
        "WHERE p.status = 'issued' "
        "GROUP BY p.id, e.student_id, s.system_no, s.name_ar, d.id, d.name "
        "HAVING bool_or(n.fee_type IN ('registration', 'tuition'))",
    ):
        if row["expires_on"] < w.today:
            row["window"] = "overdue"
        elif row["expires_on"] <= w.today + timedelta(days=7):
            row["window"] = "week"
        else:
            row["window"] = "later"
        mine[row["id"]] = row

    def permit_line(row: Row) -> tuple[Any, ...]:
        return (
            row["number"],
            row["enrollment_id"],
            row["student_id"],
            row["system_no"],
            row["name_ar"],
            row["department_name"],
            row["currency_id"],
            row["total"],
            row["remaining"],
            row["expires_on"].isoformat(),
            row["window"],
        )

    def permits_list(params: dict[str, Any]) -> list[Row] | None:
        listed = api.every("/api/v1/reports/instalments/permits/", params)
        if listed is None:
            return None
        wanted = {
            key: permit_line(row)
            for key, row in mine.items()
            if params.get("department") in (None, row["department"])
            and params.get("window") in (None, "someday", row["window"])
            and params.get("currency") in (None, row["currency_id"])
            and (not params.get("partial") or row["total"] < row["remaining"])
        }
        compare_maps(
            permits,
            f"instalments permits {params or 'all'}",
            {
                x["id"]: (
                    x["number"],
                    x["enrollment"],
                    x["student"],
                    x["system_no"],
                    x["name_ar"],
                    x["department_name"],
                    x["currency"],
                    dec(x["total"]),
                    dec(x["remaining"]),
                    x["expires_on"],
                    x["window"],
                )
                for x in listed
            },
            wanted,
        )
        permits.compare(f"instalments permits {params or 'all'}", "rows", len(listed), len(wanted))
        in_order(
            permits,
            f"instalments permits {params or 'all'}",
            [(x["expires_on"], x["number"]) for x in listed],
        )
        return listed

    permits_list({})
    permits_list({"partial": 1})
    permits_list({"window": "someday"})
    for window in WINDOWS:
        permits_list({"window": window})
    for currency in sorted(w.currencies):
        permits_list({"currency": currency})
    for department in departments_of():
        chosen = {} if department is None else {"department": department}
        body = api.get("/api/v1/reports/instalments/", chosen, family="instalments")
        if body is None:
            continue
        cells = {(x["window"], x["currency"]): x for x in body["due"]}
        held = {
            (row["window"], row["currency_id"])
            for row in mine.values()
            if department in (None, row["department"])
        }
        for window, currency in sorted(held | set(cells)):
            params = {**chosen, "window": window, "currency": currency}
            cell = cells.get((window, currency))
            listed = permits_list(params)
            if listed is not None:
                permits.compare(
                    "instalments due cell against its permits",
                    params,
                    (cell["permits"], dec(cell["amount"])) if cell else None,
                    (len(listed), total_of(listed, "total")) if listed else None,
                    "system = the report's number, recomputed = its list summed",
                )
            listed = permits_list({**params, "partial": 1})
            if listed is not None:
                permits.compare(
                    "instalments due cell against its instalments",
                    params,
                    (cell["instalments"], dec(cell["left_after"])) if cell else (0, ZERO),
                    (len(listed), total_of(listed, "remaining") - total_of(listed, "total")),
                    "system = the report's number, recomputed = its list summed",
                )

    advance = rep.check(
        "7.32",
        "students behind an advance-payments number (GET /reports/instalments/advance/)",
        "an enrollment and a term it is not registered in, with something paid on the "
        "term's registration or tuition share: what is paid on each share (allocations - "
        "moves out + credit applied) and both together, in the charge's currency; a "
        "department, a term and a currency narrow them; by term; each cell of the report "
        "counts its students once and its amount is its list summed, and so is each "
        "currency's total (design §4.8 «الأقساط والدفعات المقدمة»)",
        api=True,
    )
    ahead: dict[Any, Row] = {}
    for row in money_rows(
        "SELECT n.enrollment_id, n.term_id, n.currency_id, e.student_id, s.system_no, "
        "s.name_ar, d.id AS department, d.name AS department_name, "
        "COALESCE(SUM(n.paid) FILTER (WHERE n.fee_type = 'registration'), 0) AS registration, "
        "COALESCE(SUM(n.paid) FILTER (WHERE n.fee_type = 'tuition'), 0) AS tuition "
        "FROM money n ",
        WHOSE.format(enrollment="n.enrollment_id"),
        "WHERE n.fee_type IN ('registration', 'tuition') AND n.paid > 0 "
        "AND NOT EXISTS (SELECT 1 FROM students_termregistration t "
        "WHERE t.enrollment_id = n.enrollment_id AND t.term_id = n.term_id) "
        "GROUP BY n.enrollment_id, n.term_id, n.currency_id, e.student_id, s.system_no, "
        "s.name_ar, d.id, d.name",
    ):
        ahead[(row["enrollment_id"], row["term_id"], row["currency_id"])] = row
    term_place = {
        t["id"]: place
        for place, t in enumerate(
            rows(
                "SELECT t.id FROM college_term t JOIN college_academicyear y "
                "ON y.id = t.year_id ORDER BY y.start_year, t.half"
            )
        )
    }

    def advance_list(params: dict[str, Any]) -> list[Row] | None:
        listed = api.every("/api/v1/reports/instalments/advance/", params)
        if listed is None:
            return None
        wanted = {
            key: (
                row["student_id"],
                row["system_no"],
                row["name_ar"],
                row["department_name"],
                row["registration"],
                row["tuition"],
                row["registration"] + row["tuition"],
            )
            for key, row in ahead.items()
            if params.get("department") in (None, row["department"])
            and params.get("term") in (None, row["term_id"])
            and params.get("currency") in (None, row["currency_id"])
        }
        name = f"instalments advance {params or 'all'}"
        compare_maps(
            advance,
            name,
            {
                (x["enrollment"], x["term"]["id"], x["currency"]): (
                    x["student"],
                    x["system_no"],
                    x["name_ar"],
                    x["department_name"],
                    dec(x["registration"]),
                    dec(x["tuition"]),
                    dec(x["paid"]),
                )
                for x in listed
            },
            wanted,
        )
        advance.compare(name, "rows", len(listed), len(wanted))
        in_order(advance, name, [term_place[x["term"]["id"]] for x in listed])
        return listed

    def students_and_paid(listed: list[Row]) -> tuple[int, Decimal]:
        return len({x["student"] for x in listed}), total_of(listed, "paid")

    advance_list({})
    for department in departments_of():
        chosen = {} if department is None else {"department": department}
        body = api.get("/api/v1/reports/instalments/", chosen, family="instalments")
        if body is None:
            continue
        cells = {(x["term"]["id"], x["currency"]): x for x in body["advance"]}
        totals = {x["currency"]: x for x in body["advance_totals"]}
        inside = [row for row in ahead.values() if department in (None, row["department"])]
        for term, currency in sorted(
            {(r["term_id"], r["currency_id"]) for r in inside} | set(cells)
        ):
            params = {**chosen, "term": term, "currency": currency}
            cell = cells.get((term, currency))
            listed = advance_list(params)
            if listed is not None:
                advance.compare(
                    "advance cell against its students",
                    params,
                    (cell["students"], dec(cell["amount"])) if cell else (0, ZERO),
                    students_and_paid(listed),
                    "system = the report's number, recomputed = its list summed",
                )
        for currency in sorted({r["currency_id"] for r in inside} | set(totals)):
            params = {**chosen, "currency": currency}
            cell = totals.get(currency)
            listed = advance_list(params)
            if listed is not None:
                advance.compare(
                    "advance total against its students",
                    params,
                    (cell["students"], dec(cell["amount"])) if cell else (0, ZERO),
                    students_and_paid(listed),
                    "system = the report's number, recomputed = its list summed",
                )
        for term in sorted({r["term_id"] for r in inside}):
            advance_list({**chosen, "term": term})


def api_clearance_lists(w: World, rep: Report, api: Api) -> None:
    reviews = rep.check(
        "7.33",
        "dues reviews behind a clearance number (GET /reports/clearance/reviews/)",
        "the dues reviews made in the days (Khartoum), each one a row however often its "
        "request was reviewed: the request with its number, kind, student and department, "
        "the outcome, what was found owed in the review's currency, who reviewed it and "
        "when; a department, a kind, an outcome and a currency narrow them; in the order "
        "they were made; without days it is today; each number of the report opens exactly "
        "its reviews and its owed is theirs summed (design §4.8 «خلو الطرف ورسوم الشهادات»)",
        api=True,
    )
    fees = rep.check(
        "7.34",
        "requests behind a certificate-fee number (GET /reports/clearance/fees/)",
        "unpaid: requests awaiting their fee today with something left on it; unconfirmed: "
        "awaiting it with nothing left; both whatever the days, since their latest step to "
        "«fee due»; confirmed: a step to «ready to print» in the days, since that step; each "
        "with its fee (net) and what is left of it (net - paid) in the fee's currency; a "
        "department and a kind and a currency narrow them; the oldest first; a stage is "
        "required; each number of the report opens exactly its requests and its amount is "
        "theirs summed (design §4.8 «خلو الطرف ورسوم الشهادات»)",
        api=True,
    )
    asked = (
        "c.id AS request, c.number, c.kind_id, k.name AS kind_name, s.id AS student, "
        "s.system_no, d.id AS department, d.name AS department_name "
    )
    asked_from = "JOIN college_certificatekind k ON k.id = c.kind_id " + WHOSE.format(
        enrollment="c.enrollment_id"
    )
    found = rows(
        "SELECT r.id, r.outcome, r.owed, r.currency_id, r.reviewed_at, u.full_name, "
        "(r.reviewed_at AT TIME ZONE 'Africa/Khartoum')::date AS day, "
        + asked
        + "FROM certificates_duesreview r "
        "JOIN certificates_certificaterequest c ON c.id = r.request_id "
        "JOIN identity_user u ON u.id = r.reviewed_by_id " + asked_from
    )
    waiting = money_rows(
        "SELECT n.net, n.net - n.paid AS remaining, n.currency_id, "
        "CASE WHEN n.net - n.paid > 0 THEN 'unpaid' ELSE 'unconfirmed' END AS stage, "
        "(SELECT MAX(t.at) FROM certificates_certificatetransition t "
        "WHERE t.request_id = c.id AND t.to_status = 'fee_due') AS since, "
        "NULL::date AS day,",
        asked,
        "FROM certificates_certificaterequest c JOIN money n ON n.id = c.fee_charge_id",
        asked_from,
        "WHERE c.status = 'fee_due'",
    )
    confirmed = money_rows(
        "SELECT n.net, n.net - n.paid AS remaining, n.currency_id, 'confirmed' AS stage, "
        "t.at AS since, (t.at AT TIME ZONE 'Africa/Khartoum')::date AS day,",
        asked,
        "FROM certificates_certificatetransition t "
        "JOIN certificates_certificaterequest c ON c.id = t.request_id "
        "JOIN money n ON n.id = c.fee_charge_id",
        asked_from,
        "WHERE t.to_status = 'ready_to_print'",
    )
    if not found and not waiting and not confirmed:
        rep.note("7.33-7.34: no dues review and no certificate fee; the lists were not compared.")
        return

    def narrowed(row: Row, params: dict[str, Any], currency: str) -> bool:
        since = date.fromisoformat(params["from"]) if "from" in params else w.today
        until = date.fromisoformat(params["to"]) if "to" in params else w.today
        return (
            (row["day"] is None or since <= row["day"] <= until)
            and params.get("department") in (None, row["department"])
            and params.get("kind") in (None, row["kind_id"])
            and params.get("outcome") in (None, row.get("outcome"))
            and params.get("currency") in (None, currency)
        )

    def request_of(row: Row) -> tuple[Any, ...]:
        return (
            row["request"],
            row["number"],
            row["student"],
            row["system_no"],
            row["department_name"],
            row["kind_name"],
        )

    def request_shown(x: Row) -> tuple[Any, ...]:
        return (
            x["id"],
            x["number"],
            x["student"]["id"],
            x["student"]["system_no"],
            x["department_name"],
            x["kind_name"],
        )

    def reviews_list(params: dict[str, Any]) -> list[Row] | None:
        rep.under(reviews)
        listed = api.every("/api/v1/reports/clearance/reviews/", params)
        if listed is None:
            return None
        wanted = {
            r["id"]: (
                *request_of(r),
                r["outcome"],
                r["owed"],
                r["currency_id"],
                r["full_name"],
                r["reviewed_at"],
            )
            for r in found
            if narrowed(r, params, r["currency_id"])
        }
        name = f"clearance reviews {params or 'today'}"
        compare_maps(
            reviews,
            name,
            {
                x["id"]: (
                    *request_shown(x["request"]),
                    x["outcome"],
                    dec(x["owed"]),
                    x["currency"],
                    x["reviewed_by"],
                    moment(x["reviewed_at"]),
                )
                for x in listed
            },
            wanted,
        )
        reviews.compare(name, "rows", len(listed), len(wanted))
        in_order(reviews, name, [moment(x["reviewed_at"]) for x in listed])
        return listed

    def fees_list(stage: str, params: dict[str, Any]) -> list[Row] | None:
        params = {"stage": stage, **params}
        rep.under(fees)
        listed = api.every("/api/v1/reports/clearance/fees/", params)
        if listed is None:
            return None
        wanted = {
            (r["request"], r["since"]): (
                *request_of(r)[1:],
                r["currency_id"],
                r["net"],
                r["remaining"],
            )
            for r in (confirmed if stage == "confirmed" else waiting)
            if r["stage"] == stage and narrowed(r, params, r["currency_id"])
        }
        name = f"clearance fees {params}"
        compare_maps(
            fees,
            name,
            {
                (x["id"], moment(x["since"])): (
                    *request_shown(x)[1:],
                    x["currency"],
                    dec(x["amount"]),
                    dec(x["remaining"]),
                )
                for x in listed
            },
            wanted,
        )
        fees.compare(name, "rows", len(listed), len(wanted))
        in_order(fees, name, [moment(x["since"]) for x in listed])
        return listed

    days = sorted(r["day"] for r in [*found, *confirmed])
    spans: list[dict[str, Any]] = [{}]
    if days:
        spans.append({"from": days[0].isoformat(), "to": days[-1].isoformat()})
        middle = days[len(days) // 2].isoformat()
        spans.append({"from": middle, "to": middle})
    stages = (
        ("unpaid", "unpaid", "remaining", "remaining"),
        ("unconfirmed", "unconfirmed", "unconfirmed_amount", "amount"),
        ("confirmed", "confirmed", "confirmed_amount", "amount"),
    )
    for span in spans:
        for department in departments_of():
            chosen = {**span} if department is None else {**span, "department": department}
            body = api.get("/api/v1/reports/clearance/", chosen, family="clearance")
            if body is None:
                continue
            reviews_list(chosen)
            for stage, _count, _amount, _summed in stages:
                fees_list(stage, chosen)
            cells = {(x["kind"], x["currency"]): x for x in [*body["rows"], *body["totals"]]}
            held = set(cells)
            for row in [*found, *waiting, *confirmed]:
                if narrowed(row, chosen, row["currency_id"]):
                    held |= {(row["kind_id"], row["currency_id"]), (0, row["currency_id"])}
            for kind, currency in sorted(held):
                params = {**chosen, "currency": currency}
                if kind:
                    params["kind"] = kind
                cell = cells.get((kind, currency))
                owed = ZERO
                complete = True
                for outcome in ("cleared", "settlement"):
                    listed = reviews_list({**params, "outcome": outcome})
                    if listed is None:
                        complete = False
                        continue
                    owed += total_of(listed, "owed")
                    reviews.compare(
                        f"clearance {outcome} against its reviews",
                        params,
                        cell[outcome] if cell else 0,
                        len(listed),
                        "system = the report's number, recomputed = its list counted",
                    )
                if complete:
                    reviews.compare(
                        "clearance owed against its reviews",
                        params,
                        dec(cell["owed"]) if cell else ZERO,
                        owed,
                        "system = the report's number, recomputed = its list summed",
                    )
                for stage, count, amount, summed in stages:
                    listed = fees_list(stage, params)
                    if listed is not None:
                        fees.compare(
                            f"clearance {stage} against its requests",
                            params,
                            (cell[count], dec(cell[amount])) if cell else (0, ZERO),
                            (len(listed), total_of(listed, summed)),
                            "system = the report's number, recomputed = its list summed",
                        )
    refused = api.client.get("/api/v1/reports/clearance/fees/", {"stage": "someday"})
    fees.compare("clearance fees", "an unknown stage", refused.status_code, 400)


def pick_user(role: str) -> Any:
    found = rows(
        "SELECT a.user_id FROM access_roleassignment a "
        "JOIN identity_user u ON u.id = a.user_id "
        "WHERE a.role = %s AND a.revoked_at IS NULL AND u.is_active "
        "AND a.starts_at <= now() AND (a.ends_at IS NULL OR a.ends_at > now()) "
        "ORDER BY a.id LIMIT 1",
        (role,),
    )
    if not found:
        return None
    return get_user_model().objects.get(pk=found[0]["user_id"])


def leave_the_box_as_stored(rep: Report) -> None:
    """Read the cash sessions as their rows stand, without the closing the list does first.

    `GET /treasury/sessions/` closes a box that ran its hours before it answers
    (`treasury.services.close_run_out`): a lock and a write, and this connection refuses
    both, so the list could not be read at all. The step is put aside for this process,
    and a box it would have closed is named, since the list then shows it open.
    """
    from apps.treasury import services
    from apps.treasury.models import CashSession

    held = CashSession.objects.filter(status=CashSession.Status.OPEN).first()
    if held is not None and services._ran_out(held):
        rep.note(
            f"Cash session {held.pk} (opened {held.opened_at.isoformat()}) has run its hours "
            "and is still stored open. The system closes it on the next read of the sessions; "
            "this run does not write, so it is compared as stored, open."
        )
    services.close_run_out = lambda: None  # type: ignore[assignment]


def main() -> int:
    mode = rows("SHOW default_transaction_read_only")[0]["default_transaction_read_only"]
    if mode != "on":
        sys.stderr.write("The connection is not read-only; refusing to run.\n")
        return 2
    w = World()
    rep = Report()
    out(f"Recomputation of money figures: database {w.database}, day {w.today} (Khartoum).")
    out(
        f"Rows read: {len(w.charges)} charges, {len(w.permits)} permits, {len(w.receipts)} "
        f"receipts, {len(w.allocations)} allocations, {len(w.credits)} credit rows, "
        f"{len(w.ledger)} ledger rows, {len(w.sessions)} cash sessions, {len(w.accounts)} bank "
        f"accounts, {len(w.enrollments)} enrollments."
    )
    out()
    if w.base is None:
        rep.note("No single base currency is marked; conversions cannot be recomputed.")

    check_charges(w, rep)
    check_discounts_and_reliefs(w, rep)
    check_charge_amounts(w, rep)
    check_permits(w, rep)
    check_over_time(w, rep)
    worth_of = check_receipts(w, rep)
    check_emergency(w, rep)
    check_credit(w, rep)
    check_payment_status(w, rep)
    check_paid_before_approved(w, rep)
    movements = check_ledger(w, rep)
    figures = session_figures(w)
    check_cash(w, rep, figures)
    check_treasury_documents(w, rep, movements)

    user = pick_user("finance_manager")
    if user is None:
        rep.note("No active finance manager to call the API as; the API was not compared.")
        unread = rep.check(
            "7",
            "the HTTP API",
            "every figure the API answers with is compared with its documents",
            api=True,
        )
        unread.unread.append("every call: no active finance_manager to call the API as")
    else:
        # A refused call is recorded in the report; Django's own warning line is not needed.
        logging.getLogger("django.request").setLevel(logging.ERROR)
        leave_the_box_as_stored(rep)
        chief = pick_user("chief_registrar")
        api = Api(user, rep, role="finance_manager", registry=chief)
        api_statements(w, rep, api)
        api_receipts(w, rep, api, worth_of)
        api_treasury(w, rep, api, figures, movements)
        api_collection(w, rep, api)
        api_budget(w, rep, api)
        api_student_money(w, rep, api)
        api_cash_reports(w, rep, api, figures, movements)
        api_clearance(w, rep, api)
        api_quotes(w, rep, api)
        api_certificates(w, rep, api)
        api_delegations(w, rep, api, Api(chief, rep, role="chief_registrar") if chief else None)
        api_students(w, rep, api)
        api_status_changes(w, rep, api)
        api_permits(w, rep, api)
        api_money_lists(w, rep, api)
        api_instalment_lists(w, rep, api)
        api_clearance_lists(w, rep, api)
        for name, count in sorted(api.refused.items()):
            rep.note(f"API: {count} refused call(s) of «{name}»; those figures were not compared.")
    return rep.print()


if __name__ == "__main__":
    raise SystemExit(main())
