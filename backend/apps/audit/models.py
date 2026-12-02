"""Audit trail: who did what, to which record, and when.

Rows are only ever inserted. A database trigger (migration 0002) rejects
UPDATE and DELETE, so the application cannot rewrite its own history.

Two more tables live here because every money command needs them: the keys
that make a repeated attempt return its first result, and the counters that
number documents without gaps.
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


class IdempotencyKey(models.Model):
    """One attempt at a command. The row exists only once that attempt has committed.

    It is written inside the command's own transaction, so there is no state to
    keep: an attempt that failed left no row and may be tried again.
    """

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="الفاعل",
        on_delete=models.PROTECT,
        related_name="+",
    )
    command = models.CharField("الأمر", max_length=60)
    key = models.CharField("مفتاح المحاولة", max_length=80)
    request_hash = models.CharField("بصمة الطلب", max_length=64)
    result_type = models.CharField("نوع المستند الناتج", max_length=80, blank=True)
    result_id = models.CharField("معرّف المستند الناتج", max_length=40, blank=True)
    created_at = models.DateTimeField("الوقت", default=timezone.now)

    class Meta:
        verbose_name = "مفتاح محاولة"
        verbose_name_plural = "مفاتيح المحاولات"
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["actor", "command", "key"], name="audit_idempotency_one_per_attempt"
            ),
            models.CheckConstraint(
                condition=~models.Q(key="") & ~models.Q(command=""),
                name="audit_idempotency_key_not_blank",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.command} · {self.key}"


class DocumentCounter(models.Model):
    """The last number given to a kind of document. Numbers are taken in the writing transaction."""

    document_type = models.CharField("نوع المستند", max_length=40)
    scope = models.CharField(
        "النطاق", max_length=40, blank=True, help_text="فارغ = تسلسل واحد متصل لهذا النوع."
    )
    last_number = models.PositiveBigIntegerField("آخر رقم", default=0)

    class Meta:
        verbose_name = "عدّاد ترقيم"
        verbose_name_plural = "عدّادات الترقيم"
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["document_type", "scope"], name="audit_counter_one_per_type_and_scope"
            ),
            models.CheckConstraint(
                condition=~models.Q(document_type=""), name="audit_counter_type_not_blank"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.document_type} {self.scope}: {self.last_number}"
