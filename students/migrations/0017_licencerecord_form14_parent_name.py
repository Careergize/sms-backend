from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("students", "0016_student_course_plans"),
    ]

    operations = [
        migrations.AddField(
            model_name="licencerecord",
            name="form14_parent_name",
            field=models.CharField(blank=True, max_length=120),
        ),
    ]
