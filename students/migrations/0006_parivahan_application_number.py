import re

from django.db import migrations, models


def copy_approved_applications(apps, schema_editor):
    students = apps.get_model("students", "Student").objects.using(schema_editor.connection.alias)
    enquiries = apps.get_model("enquiries", "Enquiry").objects.using(schema_editor.connection.alias)
    approved = enquiries.filter(status="closed", message__startswith="Student registration request\n")
    for identifier, message in approved.values_list("pk", "message").iterator():
        application = re.search(r"^Parivahan application number: ([A-Za-z0-9_/-]{4,40})\r?$", message, re.MULTILINE)
        if application:
            students.filter(code=f"registration-{identifier}", parivahan_application_number="").update(
                parivahan_application_number=application.group(1),
            )


class Migration(migrations.Migration):
    dependencies = [
        ("students", "0005_student_licence_upload"),
        ("enquiries", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="student",
            name="parivahan_application_number",
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.RunPython(copy_approved_applications, migrations.RunPython.noop),
    ]
