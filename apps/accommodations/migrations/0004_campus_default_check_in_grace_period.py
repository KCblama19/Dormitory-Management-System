from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accommodations", "0003_canonical_manual_strategy")]

    operations = [
        migrations.AddField(
            model_name="campus",
            name="default_check_in_grace_period_days",
            field=models.PositiveIntegerField(
                blank=True,
                default=0,
                help_text="Used for new housing reservations unless an authorized reviewer overrides it.",
                verbose_name="Default check-in grace period in days",
            ),
        ),
    ]
