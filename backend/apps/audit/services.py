from collections.abc import Mapping
from typing import Any

from django.db import models

from apps.audit.models import AuditEvent
from apps.identity.models import User


def record(
    *,
    actor: User | None,
    action: str,
    summary: str,
    target: models.Model | None = None,
    data: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Write one audit row. Call it inside the same transaction as the change it describes."""
    return AuditEvent.objects.create(
        actor=actor,
        action=action,
        object_type=target._meta.label_lower if target is not None else "",
        object_id=str(target.pk) if target is not None else "",
        summary=summary,
        data=dict(data or {}),
    )
