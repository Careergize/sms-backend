from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("students", "0019_alter_student_course"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Older receipts may already have been credited manually.
        migrations.AddField(
            model_name="feepaymentproof", name="review_status",
            field=models.CharField(max_length=12, default="legacy"),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="feepaymentproof", name="review_status",
            field=models.CharField(max_length=12, default="pending", choices=[
                ("pending", "Pending"), ("legacy", "Needs reconciliation"),
                ("approved", "Approved"), ("rejected", "Rejected"),
            ]),
        ),
        migrations.AddField(model_name="feepaymentproof", name="reviewed_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="feepaymentproof", name="review_note", field=models.CharField(max_length=300, blank=True)),
        migrations.AddField(
            model_name="feepaymentproof", name="reviewed_by",
            field=models.ForeignKey(to=settings.AUTH_USER_MODEL, null=True, blank=True, related_name="+", on_delete=models.SET_NULL),
        ),
    ]
