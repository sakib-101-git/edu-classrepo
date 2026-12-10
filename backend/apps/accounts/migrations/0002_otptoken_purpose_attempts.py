from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="otptoken",
            name="purpose",
            field=models.CharField(
                choices=[("VERIFY_EMAIL", "Verify Email"), ("RESET_PASSWORD", "Reset Password")],
                default="VERIFY_EMAIL",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="otptoken",
            name="attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
