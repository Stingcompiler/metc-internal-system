"""Money as the college holds it. Currencies first; rates, the cash box and the ledger follow."""

from typing import Any, ClassVar

from django.db import models
from django.db.models.functions import Upper


class Currency(models.Model):
    """A currency the college charges or holds. Rows, not code: adding one needs no release."""

    code = models.CharField("الرمز", max_length=3, unique=True, help_text="مثل SDG أو USD.")
    name = models.CharField("الاسم", max_length=60, unique=True)
    is_base = models.BooleanField(
        "عملة الأساس", default=False, help_text="العملة التي تُقوَّم بها بقية العملات."
    )
    is_active = models.BooleanField("نشطة", default=True)

    class Meta:
        verbose_name = "عملة"
        verbose_name_plural = "العملات"
        ordering: ClassVar = ["-is_base", "code"]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(code=Upper("code")) & models.Q(code__regex=r"^[A-Z]{3}$"),
                name="treasury_currency_code_three_capitals",
            ),
            models.CheckConstraint(
                condition=~models.Q(name=""), name="treasury_currency_name_not_blank"
            ),
            models.UniqueConstraint(
                fields=["is_base"],
                condition=models.Q(is_base=True),
                name="treasury_currency_single_base",
            ),
        ]

    def __str__(self) -> str:
        return self.code

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        super().save(*args, **kwargs)
