from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0007_case_insensitive_email_uniqueness")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="session_version",
            field=models.PositiveBigIntegerField(default=0, editable=False),
        ),
    ]
