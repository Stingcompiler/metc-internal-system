from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = "apps.payments"
    label = "payments"
    verbose_name = "التحصيل"

    def ready(self) -> None:
        from apps.payments.models import Receipt
        from apps.payments.services import paper_books_matched, receipts_on_statement
        from apps.treasury.services import before_closing, describe_bank_rows

        describe_bank_rows(Receipt._meta.label_lower, receipts_on_statement)
        before_closing(paper_books_matched)
