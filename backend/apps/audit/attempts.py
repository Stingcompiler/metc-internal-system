"""A command runs once per attempt key, however many times the request arrives.

The interface makes a key before it sends a command and keeps it until it has
an answer. If the answer is lost and the request is sent again, the second
arrival finds the key and gets the document the first one produced.

The key row is written inside the command's own transaction, which gives two
guarantees without any extra state. A command that failed left no row, so it
can be tried again. And two arrivals with the same key cannot both run: the
second waits on the first one's uncommitted row, then finds it.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.apps import apps
from django.db import connection, models
from django.utils import timezone

from apps.audit.models import IdempotencyKey
from apps.identity.models import User
from apps.kernel.errors import Conflict, InvalidInput, InvalidState

_KEY = re.compile(r"^[A-Za-z0-9_-]{16,80}$")

_CLAIM = """
INSERT INTO audit_idempotencykey
    (actor_id, command, key, request_hash, result_type, result_id, created_at)
VALUES (%s, %s, %s, %s, '', '', %s)
ON CONFLICT (actor_id, command, key) DO NOTHING
RETURNING id
"""


@dataclass
class Attempt:
    row: IdempotencyKey
    replayed: bool
    """True when this key already completed: return `result()` and write nothing."""

    def complete(self, document: models.Model) -> None:
        """Tie the attempt to the document it produced. Call it last, in the same transaction."""
        self.row.result_type = document._meta.label_lower
        self.row.result_id = str(document.pk)
        self.row.save(update_fields=["result_type", "result_id"])

    def result(self) -> Any:
        """The document the first arrival of this key produced."""
        if not self.row.result_type:
            raise InvalidState(
                "ATTEMPT_WITHOUT_RESULT",
                "هذه المحاولة لم تُنتج مستنداً. أعد المحاولة بمفتاح جديد.",
            )
        model = apps.get_model(self.row.result_type)
        return model._default_manager.get(pk=self.row.result_id)


def _fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def typed(**texts: str) -> dict[str, str]:
    """Free text that is part of what was asked, for a command's payload.

    The same words spaced differently are one request. A text left empty is left
    out, so a request sent before the text was named keeps its fingerprint.
    """
    evened = {name: " ".join(text.split()) for name, text in texts.items()}
    return {name: text for name, text in evened.items() if text}


def claim(*, actor: User, command: str, key: str, payload: Mapping[str, Any]) -> Attempt:
    """Take the key for this command, or find what its first arrival produced.

    Call it first inside the command's transaction. `payload` is everything that
    defines the request, the text the document keeps included (`typed`); the same
    key with a different payload is refused, since it can only be a client fault.
    Answering it with the first document would say a corrected text was kept.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("An attempt key must be claimed inside the command's transaction.")
    if not _KEY.fullmatch(key or ""):
        raise InvalidInput(
            "ATTEMPT_KEY_INVALID",
            "تعذّر تمييز هذه المحاولة. حدّث الصفحة وأعد المحاولة.",
        )
    fingerprint = _fingerprint(payload)

    with connection.cursor() as cursor:
        cursor.execute(_CLAIM, [actor.pk, command, key, fingerprint, timezone.now()])
        inserted = cursor.fetchone()
    if inserted is not None:
        return Attempt(row=IdempotencyKey.objects.get(pk=inserted[0]), replayed=False)

    row = IdempotencyKey.objects.get(actor=actor, command=command, key=key)
    if row.request_hash != fingerprint:
        raise Conflict(
            "ATTEMPT_KEY_REUSED",
            "استُعمل مفتاح هذه المحاولة لطلب مختلف. حدّث الصفحة وأعد المحاولة.",
        )
    return Attempt(row=row, replayed=True)
