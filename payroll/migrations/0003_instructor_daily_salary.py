from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0002_payrollpayment_kind_payrollmonth")]

    operations = [
        migrations.AddField(
            model_name="payrollprofile", name="daily_rate",
            field=models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="payrollpayment", name="daily_work_date",
            field=models.DateField(null=True, blank=True),
        ),
        migrations.AddConstraint(
            model_name="payrollpayment",
            constraint=models.UniqueConstraint(fields=("profile", "daily_work_date"), name="unique_instructor_daily_salary"),
        ),
    ]
