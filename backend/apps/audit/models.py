"""Audit trail: who did what, to which record, and when.

Rows are only ever inserted. A database trigger (migration 0002) rejects
UPDATE and DELETE, so the application cannot rewrite its own history.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditEvent(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الفاعل",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="فارغ عندما ينفّذ النظام نفسه الإجراء.",
    )
    action = models.CharField("الإجراء", max_length=80)
    object_type = models.CharField("نوع السجل", max_length=80, blank=True)
    object_id = models.CharField("معرّف السجل", max_length=40, blank=True)
    summary = models.CharField("الوصف", max_length=300)
    data = models.JSONField("تفاصيل", default=dict, blank=True)
    at = models.DateTimeField("الوقت", default=timezone.now)

    class Meta:
        verbose_name = "حدث تدقيق"
        verbose_name_plural = "أحداث التدقيق"
        ordering: ClassVar = ["-at", "-id"]
        indexes: ClassVar = [
            models.Index(fields=["object_type", "object_id"], name="audit_event_object_idx"),
            models.Index(fields=["at"], name="audit_event_at_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.action} · {self.summary}"
