"""Spending: the kinds of expense finance pays, the requests and their vouchers.

A kind is a row, not code: finance adds one when the college starts paying for
something new, and stops one it no longer uses. A kind is never deleted, so what
was paid under it keeps its name.
"""

from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim


class ExpenseType(models.Model):
    name = models.CharField("الاسم", max_length=120)
    is_active = models.BooleanField("قيد الاستعمال", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="أضافه", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("أُضيف في", auto_now_add=True)

    class Meta:
        verbose_name = "نوع مصروف"
        verbose_name_plural = "أنواع المصروفات"
        ordering: ClassVar = ["name", "id"]
        constraints: ClassVar = [
            models.UniqueConstraint(Lower("name"), name="expenses_type_name_once"),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")), name="expenses_type_named"
            ),
        ]

    def __str__(self) -> str:
        return self.name
