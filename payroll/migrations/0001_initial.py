from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("branches", "0004_import_website_contacts"),
        ("instructors", "0003_staff_roles"),
    ]
    operations = [
        migrations.CreateModel(name="PayrollProfile", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("monthly_salary", models.DecimalField(max_digits=12, decimal_places=2)),
            ("frequency", models.CharField(max_length=10, choices=[("daily","Daily"),("weekly","Weekly"),("monthly","Monthly"),("custom","As needed")])),
            ("active", models.BooleanField(default=True)),
            ("branch", models.ForeignKey(to="branches.branch", on_delete=django.db.models.deletion.PROTECT)),
            ("instructor", models.OneToOneField(to="instructors.instructor", null=True, blank=True, on_delete=django.db.models.deletion.PROTECT)),
            ("reception", models.OneToOneField(to=settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=django.db.models.deletion.PROTECT)),
        ]),
        migrations.CreateModel(name="PayrollPayment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("amount", models.DecimalField(max_digits=12, decimal_places=2)),
            ("paid_on", models.DateField(db_index=True)),
            ("period_start", models.DateField()),
            ("period_end", models.DateField()),
            ("reference", models.CharField(max_length=160, blank=True)),
            ("notes", models.TextField(blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("branch", models.ForeignKey(to="branches.branch", on_delete=django.db.models.deletion.PROTECT)),
            ("profile", models.ForeignKey(to="payroll.payrollprofile", related_name="payments", on_delete=django.db.models.deletion.PROTECT)),
            ("recorded_by", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
        ]),
    ]
