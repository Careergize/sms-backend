from datetime import date

import django.db.models.deletion
from django.db import migrations, models
from django.utils.text import slugify


def update_registration_codes(apps, schema_editor):
    students = apps.get_model("students", "Student").objects.using(schema_editor.connection.alias)
    enquiries = apps.get_model("enquiries", "Enquiry").objects.using(schema_editor.connection.alias)
    for student in students.filter(code__startswith="registration-").order_by("pk").iterator():
        identifier = student.code.removeprefix("registration-")
        if not identifier.isdigit():
            continue
        enquiry = enquiries.filter(pk=int(identifier)).first()
        if enquiry is None:
            continue
        birth_date = student.birth_date
        if not birth_date:
            for line in enquiry.message.splitlines()[1:3]:
                if line.startswith("Date of birth: "):
                    try:
                        birth_date = date.fromisoformat(line.removeprefix("Date of birth: "))
                    except ValueError:
                        pass
        first_name = slugify(student.name.split()[0] if student.name.split() else "student") or "student"
        base = f"{first_name[:18]}-{birth_date:%d%m%Y}" if birth_date else f"{first_name[:18]}-{identifier}"
        candidate, suffix = base, 1
        while students.exclude(pk=student.pk).filter(code__iexact=candidate).exists():
            ending = f"-{suffix}"
            candidate = base[:32 - len(ending)] + ending
            suffix += 1
        students.filter(pk=student.pk).update(code=candidate, registration_id=enquiry.pk)


class Migration(migrations.Migration):
    dependencies = [("students", "0008_feepaymentproof"), ("enquiries", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="student", name="registration",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                      related_name="approved_student", to="enquiries.enquiry"),
        ),
        migrations.RunPython(update_registration_codes, migrations.RunPython.noop),
    ]
