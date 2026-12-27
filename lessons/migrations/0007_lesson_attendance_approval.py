import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def approve_existing_present_marks(apps, schema_editor):
    Lesson = apps.get_model("lessons", "Lesson")
    Mark = apps.get_model("lessons", "LessonStudentAttendance")
    now = timezone.now()
    Mark.objects.filter(attendance__in=("present", "late"), approved_at__isnull=True).update(approved_at=now)
    for lesson in Lesson.objects.exclude(attendance="scheduled").prefetch_related("students").iterator(chunk_size=200):
        people = list(lesson.students.all()) or [lesson.student]
        for student in people:
            defaults = {"attendance": lesson.attendance}
            if lesson.attendance in ("present", "late"):
                defaults["approved_at"] = now
            Mark.objects.get_or_create(lesson_id=lesson.pk, student_id=student.pk, defaults=defaults)


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("lessons", "0006_lessonavailability"),
    ]

    operations = [
        migrations.AddField(
            model_name="lessonstudentattendance",
            name="approved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="lessonstudentattendance",
            name="approved_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="approved_lesson_attendance", to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(approve_existing_present_marks, migrations.RunPython.noop),
    ]
