"""The college directory. Programs, years and terms join it in later phases."""

from typing import Any, ClassVar

from django.db import models
from django.db.models.functions import Upper


class Department(models.Model):
    code = models.CharField(
        "الرمز", max_length=8, unique=True, help_text="يدخل في رقم النظام للطالب، مثل IT."
    )
    name = models.CharField("الاسم", max_length=120, unique=True)
    is_active = models.BooleanField("نشط", default=True)

    class Meta:
        verbose_name = "قسم"
        verbose_name_plural = "الأقسام"
        ordering: ClassVar = ["code"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")) & ~models.Q(code=""),
                name="college_department_code_upper",
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="college_department_name_not_blank"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)
