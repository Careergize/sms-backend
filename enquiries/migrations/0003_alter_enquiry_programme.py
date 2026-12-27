from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("enquiries", "0002_enquiry_rejection_reason_alter_enquiry_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="enquiry",
            name="programme",
            field=models.CharField(default="General enquiry", max_length=320),
        ),
    ]
