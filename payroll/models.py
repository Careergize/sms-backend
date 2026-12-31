from django.conf import settings
from django.db import models


class PayrollProfile(models.Model):
    instructor = models.OneToOneField("instructors.Instructor", null=True, blank=True, on_delete=models.PROTECT)
    reception = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    monthly_salary = models.DecimalField(max_digits=12, decimal_places=2)
    daily_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    frequency = models.CharField(max_length=10, choices=[("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("custom", "As needed")])
    active = models.BooleanField(default=True)


class PayrollPayment(models.Model):
    class Kind(models.TextChoices):
        SALARY = "salary", "Salary"
        INCENTIVE = "incentive", "Incentive"

    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SALARY)
    profile = models.ForeignKey(PayrollProfile, on_delete=models.PROTECT, related_name="payments")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_on = models.DateField(db_index=True)
    period_start = models.DateField()
    period_end = models.DateField()
    daily_work_date = models.DateField(null=True, blank=True)
    reference = models.CharField(max_length=160, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("profile", "daily_work_date"), name="unique_instructor_daily_salary")]


class PayrollMonth(models.Model):
    profile = models.ForeignKey(PayrollProfile, on_delete=models.PROTECT, related_name="salary_months")
    month = models.DateField()
    salary = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("profile", "month"), name="unique_payroll_profile_month")]
