from django.db import models
from django.conf import settings
from datetime import timedelta
from django.core.validators import MinValueValidator, MaxValueValidator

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
    duration_minutes = models.PositiveSmallIntegerField(default=60, validators=[MinValueValidator(1), MaxValueValidator(1440)])
    attendance = models.CharField(max_length=12, choices=Attendance, default=Attendance.SCHEDULED)

    @property
    def ends_at(self):
        return self.starts_at + timedelta(minutes=self.duration_minutes)

    class Meta:
        ordering = ("starts_at", "pk")
        constraints = [
            models.CheckConstraint(condition=models.Q(learner_count__gte=1), name="lesson_positive_learner_count"),
            models.UniqueConstraint(fields=("student", "starts_at"), name="unique_student_lesson_slot"),
            models.UniqueConstraint(fields=("instructor", "starts_at"), name="unique_instructor_lesson_slot"),
        ]

    def availability_for(self, student_id):
        for response in self.availability_responses.all():
            if response.student_id == student_id and response.starts_at == self.starts_at:
                return response.availability
        return "pending"

    def attendance_for(self, student_id):
        for mark in self.student_attendance.all():
            if mark.student_id == student_id:
                return mark.attendance
        return self.attendance


class LessonStudentAttendance(models.Model):
    class ClassType(models.TextChoices):
        ROAD = "road", "Road class"
        H = "h", "H class"
        GENERAL = "general", "General class"

    class_type = models.CharField(max_length=10, choices=ClassType, blank=True, default="")
    course = models.CharField(max_length=16, choices=Student.Course.choices, blank=True, default="")
    lesson = models.ForeignKey(Lesson, related_name="student_attendance", on_delete=models.CASCADE)
    student = models.ForeignKey(Student, related_name="lesson_attendance", on_delete=models.CASCADE)
    attendance = models.CharField(max_length=12, choices=Lesson.Attendance.choices, default=Lesson.Attendance.SCHEDULED)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_lesson_attendance")

    @property
    def approved(self):
        return self.approved_at is not None

    class Meta:
        constraints = [models.UniqueConstraint(fields=("lesson", "student"), name="unique_lesson_student_attendance")]


class LessonAvailability(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Not confirmed"
        AVAILABLE = "available", "Available"
        UNAVAILABLE = "unavailable", "Not available"

    lesson = models.ForeignKey(Lesson, related_name="availability_responses", on_delete=models.CASCADE)
    student = models.ForeignKey(Student, related_name="lesson_availability", on_delete=models.CASCADE)
    starts_at = models.DateTimeField()
    availability = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("lesson", "student"), name="unique_lesson_student_availability")]
