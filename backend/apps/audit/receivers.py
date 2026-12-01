from typing import Any

from django.dispatch import receiver

from apps.audit.services import record
from apps.identity.models import User
from apps.identity.signals import security_event


@receiver(security_event)
def record_security_event(sender: Any, user: User, action: str, summary: str, **extra: Any) -> None:
    record(actor=user, action=action, target=user, summary=summary)
