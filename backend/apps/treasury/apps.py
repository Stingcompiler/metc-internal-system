from django.apps import AppConfig
from django.db.models.signals import post_migrate


class TreasuryConfig(AppConfig):
    name = "apps.treasury"
    label = "treasury"
    verbose_name = "الخزينة وحركة الأموال"

    def ready(self) -> None:
        from apps.treasury.reference import ensure_base_currencies, ensure_document_kinds

        post_migrate.connect(ensure_base_currencies, sender=self)
        post_migrate.connect(ensure_document_kinds, sender=self)
