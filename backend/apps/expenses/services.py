"""Commands and readings on spending.

The kinds of expense are reference data, not financial documents: adding or
changing one takes no attempt key. Sent twice, the second arrival is told the
name is taken, and nothing changes.
"""

from django.db import IntegrityError, models, transaction

from apps.access import policy
from apps.audit.services import record
from apps.expenses.models import ExpenseType
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState

NAME_LENGTH = 120


def expense_types_for(user: User) -> models.QuerySet[ExpenseType]:
    """Every kind of expense, those in use first. Read by whoever prepares spending."""
    policy.require_spending(user)
    return ExpenseType.objects.order_by("-is_active", "name", "id")


def _checked_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise InvalidInput("NAME_REQUIRED", "اكتب اسم نوع المصروف.")
    if len(name) > NAME_LENGTH:
        raise InvalidInput(
            "NAME_TOO_LONG", f"اسم نوع المصروف {NAME_LENGTH} حرفاً على الأكثر.", limit=NAME_LENGTH
        )
    return name


def _refuse_twin(name: str, *, other_than: int | None = None) -> None:
    twins = ExpenseType.objects.filter(name__iexact=name)
    if other_than is not None:
        twins = twins.exclude(pk=other_than)
    twin = twins.first()
    if twin is not None:
        raise Conflict(
            "EXPENSE_TYPE_EXISTS",
            f"نوع المصروف «{twin.name}» موجود من قبل.",
            expense_type_id=twin.pk,
        )


def _saved(kind: ExpenseType, name: str) -> None:
    """Writes the row; a twin written beside it between the check and here is refused too."""
    try:
        with transaction.atomic():
            kind.save()
    except IntegrityError:
        _refuse_twin(name, other_than=kind.pk)
        raise


@transaction.atomic
def add_expense_type(*, actor: User, name: str) -> ExpenseType:
    policy.require_spending(actor, manage=True)
    name = _checked_name(name)
    _refuse_twin(name)
    kind = ExpenseType(name=name, created_by=actor)
    _saved(kind, name)
    record(
        actor=actor,
        action="expenses.type.add",
        summary=f"أضاف نوع المصروف «{name}»",
        target=kind,
        data={"name": name},
    )
    return kind


@transaction.atomic
def change_expense_type(
    *, actor: User, type_id: int, name: str | None = None, is_active: bool | None = None
) -> ExpenseType:
    """Renames a kind or puts it out of use, or back. What was paid under it keeps it."""
    policy.require_spending(actor, manage=True)
    kind = ExpenseType.objects.select_for_update().filter(pk=type_id).first()
    if kind is None:
        raise InvalidState("EXPENSE_TYPE_NOT_FOUND", "نوع المصروف غير موجود.")
    if name is None and is_active is None:
        raise InvalidInput("NOTHING_TO_CHANGE", "اكتب الاسم الجديد أو اختر إيقاف النوع أو إعادته.")
    before = {"name": kind.name, "is_active": kind.is_active}
    if name is not None:
        name = _checked_name(name)
        _refuse_twin(name, other_than=kind.pk)
        kind.name = name
    if is_active is not None:
        kind.is_active = is_active
    after = {"name": kind.name, "is_active": kind.is_active}
    if after == before:
        return kind
    _saved(kind, kind.name)
    record(
        actor=actor,
        action="expenses.type.change",
        summary=f"غيّر نوع المصروف «{before['name']}»",
        target=kind,
        data={"before": before, "after": after},
    )
    return kind
