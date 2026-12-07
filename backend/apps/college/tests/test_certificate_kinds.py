"""The kinds of certificate and the fee of each: rows the chief registrar keeps, never code."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.audit.models import AuditEvent
from apps.college import services
from apps.college.models import AcademicYear, CertificateKind, FeeRate, FeeType
from apps.college.tests.closing import close_directly
from apps.college.tests.conftest import FEE
from apps.identity.models import User
from apps.kernel.errors import Conflict, DomainError, InvalidInput, InvalidState, NotAllowed
from conftest import ClientFor

KINDS = "/api/v1/college/certificate-kinds/"
YEARS = "/api/v1/college/years/"
FEE_ROWS = {"SDG": Decimal("15000.00"), "USD": Decimal("15.00")}


def refused(error: type[DomainError], call: Any) -> DomainError:
    with pytest.raises(error) as caught:
        call()
    return caught.value


def db_refuses(action: Any) -> bool:
    try:
        with transaction.atomic():
            action()
            connection.check_constraints()
    except IntegrityError:
        return True
    return False


@pytest.fixture
def transcript(chief: User) -> CertificateKind:
    return services.add_certificate_kind(actor=chief, name="كشف درجات")


def set_fee(actor: User, year: AcademicYear, kind: CertificateKind, **changes: Any) -> AcademicYear:
    values: dict[str, Any] = {"amounts": FEE_ROWS}
    return services.set_certificate_fee(
        actor=actor, year_id=year.pk, certificate_kind_id=kind.pk, **{**values, **changes}
    )


# Adding and changing a kind.


@pytest.mark.django_db
def test_the_chief_registrar_adds_a_kind_of_certificate(chief: User) -> None:
    kind = services.add_certificate_kind(actor=chief, name="  شهادة   تخرج ", needs_passport=True)

    assert (kind.name, kind.needs_passport, kind.is_active, kind.created_by) == (
        "شهادة تخرج",
        True,
        True,
        chief,
    )
    event = AuditEvent.objects.get(action="college.certificate_kind.add")
    assert (event.actor, event.object_id, event.data) == (
        chief,
        str(kind.pk),
        {"name": "شهادة تخرج", "needs_passport": True},
    )


@pytest.mark.django_db
def test_a_department_registrar_cannot_add_or_change_a_kind(
    registrar: User, transcript: CertificateKind
) -> None:
    added = refused(
        NotAllowed, lambda: services.add_certificate_kind(actor=registrar, name="إفادة")
    )
    changed = refused(
        NotAllowed,
        lambda: services.change_certificate_kind(
            actor=registrar, kind_id=transcript.pk, is_active=False
        ),
    )

    assert (added.code, changed.code) == ("ROLE_REQUIRED", "ROLE_REQUIRED")
    assert list(CertificateKind.objects.values_list("name", "is_active")) == [("كشف درجات", True)]


@pytest.mark.django_db
@pytest.mark.parametrize(("name", "code"), [("   ", "NAME_REQUIRED"), ("ش" * 121, "NAME_TOO_LONG")])
def test_a_kind_needs_a_name_of_reasonable_length(chief: User, name: str, code: str) -> None:
    error = refused(InvalidInput, lambda: services.add_certificate_kind(actor=chief, name=name))

    assert error.code == code
    assert not CertificateKind.objects.exists()


@pytest.mark.django_db
def test_a_name_is_taken_whatever_its_case_and_spacing(
    chief: User, transcript: CertificateKind
) -> None:
    services.add_certificate_kind(actor=chief, name="Transcript")

    again = refused(
        Conflict, lambda: services.add_certificate_kind(actor=chief, name=" كشف  درجات")
    )
    cased = refused(Conflict, lambda: services.add_certificate_kind(actor=chief, name="TRANSCRIPT"))

    assert (again.code, again.state) == (
        "CERTIFICATE_KIND_EXISTS",
        {"certificate_kind_id": transcript.pk},
    )
    assert cased.code == "CERTIFICATE_KIND_EXISTS"
    assert CertificateKind.objects.count() == 2


@pytest.mark.django_db
def test_a_kind_is_renamed_put_out_of_use_and_back(
    chief: User, transcript: CertificateKind
) -> None:
    services.change_certificate_kind(
        actor=chief, kind_id=transcript.pk, name="كشف الدرجات", needs_passport=True
    )
    services.change_certificate_kind(actor=chief, kind_id=transcript.pk, is_active=False)
    stopped = CertificateKind.objects.get(pk=transcript.pk)
    services.change_certificate_kind(actor=chief, kind_id=transcript.pk, is_active=True)

    assert (stopped.name, stopped.needs_passport, stopped.is_active) == ("كشف الدرجات", True, False)
    assert CertificateKind.objects.get(pk=transcript.pk).is_active
    events = AuditEvent.objects.filter(action="college.certificate_kind.change").order_by("id")
    assert [event.data for event in events] == [
        {
            "before": {"name": "كشف درجات", "needs_passport": False, "is_active": True},
            "after": {"name": "كشف الدرجات", "needs_passport": True, "is_active": True},
        },
        {
            "before": {"name": "كشف الدرجات", "needs_passport": True, "is_active": True},
            "after": {"name": "كشف الدرجات", "needs_passport": True, "is_active": False},
        },
        {
            "before": {"name": "كشف الدرجات", "needs_passport": True, "is_active": False},
            "after": {"name": "كشف الدرجات", "needs_passport": True, "is_active": True},
        },
    ]


@pytest.mark.django_db
def test_a_change_that_changes_nothing_writes_nothing(
    chief: User, transcript: CertificateKind
) -> None:
    services.change_certificate_kind(actor=chief, kind_id=transcript.pk, name=" كشف درجات ")

    assert not AuditEvent.objects.filter(action="college.certificate_kind.change").exists()


@pytest.mark.django_db
def test_a_change_needs_something_to_change_a_known_kind_and_a_free_name(
    chief: User, transcript: CertificateKind
) -> None:
    other = services.add_certificate_kind(actor=chief, name="إفادة قيد")

    nothing = refused(
        InvalidInput, lambda: services.change_certificate_kind(actor=chief, kind_id=transcript.pk)
    )
    missing = refused(
        InvalidState,
        lambda: services.change_certificate_kind(actor=chief, kind_id=other.pk + 99, name="س"),
    )
    taken = refused(
        Conflict,
        lambda: services.change_certificate_kind(actor=chief, kind_id=other.pk, name="كشف درجات"),
    )

    assert (nothing.code, missing.code, taken.code) == (
        "NOTHING_TO_CHANGE",
        "CERTIFICATE_KIND_NOT_FOUND",
        "CERTIFICATE_KIND_EXISTS",
    )
    assert CertificateKind.objects.get(pk=other.pk).name == "إفادة قيد"


# The table refuses these even when a command is bypassed.


@pytest.mark.django_db
def test_the_table_refuses_a_blank_padded_or_twin_name(chief: User) -> None:
    def make(name: str) -> None:
        CertificateKind.objects.create(name=name, created_by=chief)

    make("كشف درجات")

    assert db_refuses(lambda: make(""))
    assert db_refuses(lambda: make(" إفادة"))
    assert db_refuses(lambda: make("كشف درجات"))
    assert not db_refuses(lambda: make("إفادة"))
    make("Transcript")
    assert db_refuses(lambda: make("TRANSCRIPT"))


@pytest.mark.django_db
def test_a_kind_of_certificate_is_never_removed(transcript: CertificateKind) -> None:
    assert db_refuses(CertificateKind.objects.filter(pk=transcript.pk).delete)
    assert CertificateKind.objects.filter(pk=transcript.pk).exists()


# The fee of a kind.


@pytest.mark.django_db
def test_the_fee_of_a_kind_is_set_in_both_currencies(
    chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    set_fee(chief, year, transcript, effective_from=date(2026, 8, 1))

    assert services.certificate_fee(year, transcript, on=date(2026, 8, 1)) == FEE_ROWS
    rows = FeeRate.objects.filter(year=year)
    assert sorted(row.currency_id for row in rows) == ["SDG", "USD"]
    assert {(row.fee_type, row.certificate_kind, row.set_by) for row in rows} == {
        (FeeType.CERTIFICATE, transcript, chief)
    }
    event = AuditEvent.objects.get(action="college.certificate_fee.set")
    assert (event.actor, event.object_id) == (chief, str(year.pk))
    assert event.summary == "حدّد رسوم «كشف درجات» للعام 2026-2027 اعتباراً من 2026-08-01"
    assert event.data == {
        "certificate_kind": transcript.pk,
        "effective_from": "2026-08-01",
        "before": {},
        "after": {"SDG": "15000.00", "USD": "15.00"},
    }


@pytest.mark.django_db
def test_each_kind_has_its_own_fee_and_dates(
    chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    graduation = services.add_certificate_kind(actor=chief, name="شهادة تخرج")
    other = {"SDG": Decimal("40000.00"), "USD": Decimal("40.00")}
    services.set_exam_fee(
        actor=chief, year_id=year.pk, amounts=FEE, effective_from=date(2026, 12, 1)
    )

    set_fee(chief, year, transcript, effective_from=date(2026, 10, 1))
    set_fee(chief, year, graduation, amounts=other, effective_from=date(2026, 9, 1))

    assert services.certificate_fee(year, transcript, on=date(2026, 10, 1)) == FEE_ROWS
    assert services.certificate_fee(year, graduation, on=date(2026, 10, 1)) == other
    assert services.certificate_fee(year, graduation, on=date(2026, 8, 31)) == {}
    assert services.exam_fee(year, on=date(2026, 12, 1)) == FEE


@pytest.mark.django_db
def test_sending_the_same_fee_twice_writes_it_once(
    chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    for _ in range(2):
        set_fee(chief, year, transcript, effective_from=date(2026, 8, 1))

    assert FeeRate.objects.filter(certificate_kind=transcript).count() == 2
    assert AuditEvent.objects.filter(action="college.certificate_fee.set").count() == 1


@pytest.mark.django_db
def test_a_new_fee_applies_from_its_date_and_not_before_the_latest(
    chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    set_fee(chief, year, transcript, effective_from=date(2026, 8, 1))
    raised = {"SDG": Decimal("20000.00"), "USD": Decimal("15.00")}
    set_fee(chief, year, transcript, amounts=raised, effective_from=date(2026, 10, 1))

    early = refused(
        InvalidInput, lambda: set_fee(chief, year, transcript, effective_from=date(2026, 9, 1))
    )

    assert services.certificate_fee(year, transcript, on=date(2026, 9, 30)) == FEE_ROWS
    assert services.certificate_fee(year, transcript, on=date(2026, 10, 1)) == raised
    assert (early.code, early.state) == ("FEE_DATE_BEFORE_LATEST", {"latest": "2026-10-01"})


@pytest.mark.django_db
def test_only_the_chief_registrar_sets_it_for_an_open_year_and_a_known_kind(
    chief: User, registrar: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    role = refused(NotAllowed, lambda: set_fee(registrar, year, transcript))
    unknown = refused(
        InvalidState,
        lambda: services.set_certificate_fee(
            actor=chief, year_id=year.pk, certificate_kind_id=transcript.pk + 99, amounts=FEE_ROWS
        ),
    )
    close_directly(year.pk)
    closed = refused(InvalidState, lambda: set_fee(chief, year, transcript))

    assert (role.code, unknown.code, closed.code) == (
        "ROLE_REQUIRED",
        "CERTIFICATE_KIND_NOT_FOUND",
        "YEAR_CLOSED",
    )
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_a_fee_that_cannot_stand_is_refused_and_names_the_fee(
    chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    error = refused(
        InvalidInput, lambda: set_fee(chief, year, transcript, amounts={"SDG": Decimal(1)})
    )

    assert error.code == "BOTH_CURRENCIES_REQUIRED"
    assert "رسوم «كشف درجات»" in error.message


@pytest.mark.django_db
def test_the_table_ties_the_certificate_fee_to_a_kind_and_nothing_else(
    year: AcademicYear, transcript: CertificateKind
) -> None:
    def rate(**changes: Any) -> None:
        values: dict[str, Any] = {
            "fee_type": FeeType.CERTIFICATE,
            "certificate_kind": transcript,
            "year": year,
            "currency_id": "SDG",
            "amount": Decimal("100.00"),
            "effective_from": date(2026, 8, 1),
            "set_by": year.opened_by,
        }
        FeeRate.objects.create(**{**values, **changes})

    rate()

    assert db_refuses(lambda: rate(amount=Decimal("5.00")))  # twice on one day
    assert db_refuses(lambda: rate(certificate_kind=None, effective_from=date(2026, 9, 1)))
    assert db_refuses(lambda: rate(fee_type=FeeType.EXAM, effective_from=date(2026, 9, 1)))
    assert not db_refuses(lambda: rate(effective_from=date(2026, 9, 1)))


@pytest.mark.django_db
def test_the_other_fees_stay_one_per_currency_and_date(year: AcademicYear) -> None:
    def rate(**changes: Any) -> None:
        values: dict[str, Any] = {
            "fee_type": FeeType.EXAM,
            "year": year,
            "currency_id": "SDG",
            "amount": Decimal("100.00"),
            "effective_from": date(2026, 8, 1),
            "set_by": year.opened_by,
        }
        FeeRate.objects.create(**{**values, **changes})

    rate()

    assert db_refuses(lambda: rate(amount=Decimal("7.00")))


# Over HTTP.


ROWS = [{"currency": "SDG", "amount": "15000.00"}, {"currency": "USD", "amount": "15.00"}]


@pytest.mark.django_db
def test_the_api_adds_lists_and_changes_a_kind(
    client_for: ClientFor, chief: User, registrar: User
) -> None:
    client = client_for(chief)

    added = client.post(KINDS, {"name": "شهادة تخرج", "needs_passport": True}, format="json")
    plain = client.post(KINDS, {"name": "إفادة قيد"}, format="json")
    stopped = client.patch(f"{KINDS}{added.json()['id']}/", {"is_active": False}, format="json")
    listed = client_for(registrar).get(KINDS)

    assert added.status_code == 201, added.content
    assert (plain.json()["needs_passport"], stopped.json()["is_active"]) == (False, False)
    assert [(row["name"], row["needs_passport"], row["is_active"]) for row in listed.json()] == [
        ("إفادة قيد", False, True),
        ("شهادة تخرج", True, False),
    ]
    assert listed.json()[0]["created_by"] == chief.full_name


@pytest.mark.django_db
def test_the_api_refuses_a_twin_name_with_409_and_an_unknown_kind_with_404(
    client_for: ClientFor, chief: User, transcript: CertificateKind
) -> None:
    client = client_for(chief)

    twin = client.post(KINDS, {"name": "كشف  درجات"}, format="json")
    missing = client.patch(f"{KINDS}{transcript.pk + 99}/", {"is_active": False}, format="json")

    assert (twin.status_code, twin.json()["code"]) == (409, "CERTIFICATE_KIND_EXISTS")
    assert missing.status_code == 404
    assert CertificateKind.objects.count() == 1


@pytest.mark.django_db
def test_the_api_answers_a_department_registrar_with_403(
    client_for: ClientFor, registrar: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    client = client_for(registrar)

    added = client.post(KINDS, {"name": "إفادة"}, format="json")
    changed = client.patch(f"{KINDS}{transcript.pk}/", {"is_active": False}, format="json")
    fee = client.post(
        f"{YEARS}{year.pk}/certificate-fee/",
        {"certificate_kind": transcript.pk, "amounts": ROWS},
        format="json",
    )

    assert [r.status_code for r in (added, changed, fee)] == [403, 403, 403]
    assert CertificateKind.objects.get().is_active
    assert not FeeRate.objects.exists()


@pytest.mark.django_db
def test_the_api_sets_a_kinds_fee_and_shows_it_with_the_year(
    client_for: ClientFor, chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    client = client_for(chief)
    graduation = services.add_certificate_kind(actor=chief, name="شهادة تخرج")
    unset = client.get(YEARS).json()[0]["certificate_fees"]

    for kind in (transcript, graduation):
        response = client.post(
            f"{YEARS}{year.pk}/certificate-fee/",
            {"certificate_kind": kind.pk, "amounts": ROWS},
            format="json",
        )
        assert response.status_code == 200, response.content

    assert unset == []
    assert response.json()["certificate_fees"] == [
        {"certificate_kind": graduation.pk, "name": "شهادة تخرج", "amounts": ROWS},
        {"certificate_kind": transcript.pk, "name": "كشف درجات", "amounts": ROWS},
    ]
    assert response.json()["exam_fee"] == []
    assert client.get(YEARS).json() == [response.json()]


@pytest.mark.django_db
def test_a_fee_dated_later_is_not_shown_yet(
    client_for: ClientFor, chief: User, year: AcademicYear, transcript: CertificateKind
) -> None:
    set_fee(chief, year, transcript, effective_from=date(2100, 1, 1))

    assert client_for(chief).get(YEARS).json()[0]["certificate_fees"] == []
