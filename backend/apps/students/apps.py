from django.apps import AppConfig
from django.db.models.signals import post_migrate


class StudentsConfig(AppConfig):
    name = "apps.students"
    label = "students"
    verbose_name = "الطلاب ومسيرتهم"

    def ready(self) -> None:
        from apps.students.reference import ensure_certificate_types

        post_migrate.connect(ensure_certificate_types, sender=self)
