from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fees", "0016_a_charge_is_kept")]

    operations = [
        migrations.AddConstraint(
            model_name="creditentry",
            constraint=models.UniqueConstraint(
                condition=models.Q(("source", "opening")),
                fields=("opening",),
                name="fees_credit_once_per_opening_balance",
            ),
        ),
    ]
