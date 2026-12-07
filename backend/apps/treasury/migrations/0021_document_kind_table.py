from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("treasury", "0020_an_account_keeps_the_paper_it_opened_on")]

    operations = [
        migrations.CreateModel(
            name="DocumentKind",
            fields=[
                (
                    "code",
                    models.CharField(
                        max_length=60, primary_key=True, serialize=False, verbose_name="الرمز"
                    ),
                ),
            ],
            options={
                "verbose_name": "نوع مستند مالي",
                "verbose_name_plural": "أنواع المستندات المالية",
                "ordering": ["code"],
            },
        ),
    ]
