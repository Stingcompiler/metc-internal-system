from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("permits", "0012_certificate_permit")]

    operations = [
        migrations.AddConstraint(
            model_name="permit",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["issued", "collected", "cancelled", "replaced"])
                ),
                name="permits_permit_status_known",
            ),
        ),
    ]
