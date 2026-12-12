from django.db import models

from instructors.models import Instructor
from students.models import Student


class Lesson(models.Model):
    DURATION_MINUTES = 60

    class Attendance(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        PRESENT = "present", "Present"
        LATE = "late", "Late"
        ABSENT = "absent", "Absent"

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="lessons")
    students = models.ManyToManyField(Student, related_name="group_lessons", blank=True)
    instructor = models.ForeignKey(Instructor, on_delete=models.PROTECT, related_name="lessons")
    route = models.CharField(max_length=240, blank=True)
    learner_count = models.PositiveSmallIntegerField(default=1)
    starts_at = models.DateTimeField(db_index=True)
    attendance = models.CharField(max_length=12, choices=Attendance, default=Attendance.SCHEDULED)

    class Meta:
        ordering = ("starts_at", "pk")
        constraints = [
            models.CheckConstraint(condition=models.Q(learner_count__gte=1), name="lesson_positive_learner_count"),
            models.UniqueConstraint(fields=("student", "starts_at"), name="unique_student_lesson_slot"),
            models.UniqueConstraint(fields=("instructor", "starts_at"), name="unique_instructor_lesson_slot"),
        ]
