from django.conf import settings
from django.db import models


class PayrollProfile(models.Model):
    instructor = models.OneToOneField("instructors.Instructor", null=True, blank=True, on_delete=models.PROTECT)
    reception = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    monthly_salary = models.DecimalField(max_digits=12, decimal_places=2)
    frequency = models.CharField(max_length=10, choices=[("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("custom", "As needed")])
    active = models.BooleanField(default=True)


class PayrollPayment(models.Model):
    profile = models.ForeignKey(PayrollProfile, on_delete=models.PROTECT, related_name="payments")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_on = models.DateField(db_index=True)
    period_start = models.DateField()
    period_end = models.DateField()
    reference = models.CharField(max_length=160, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
