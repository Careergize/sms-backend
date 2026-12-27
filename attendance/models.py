from django.db import models
from django.db.models import Q

from branches.models import Branch
from instructors.models import Instructor
from students.models import Student
from django.conf import settings


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, null=True, blank=True)
    instructor = models.ForeignKey(Instructor, on_delete=models.CASCADE, null=True, blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    date = models.DateField(db_index=True)
    status = models.CharField(max_length=8, choices=Status)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(student__isnull=False, instructor__isnull=True) | Q(student__isnull=True, instructor__isnull=False),
                name="attendance_exactly_one_person",
            ),
            models.UniqueConstraint(fields=("student", "date"), name="unique_student_attendance_date"),
            models.UniqueConstraint(fields=("instructor", "date"), name="unique_instructor_attendance_date"),
        ]


class StaffAttendance(models.Model):
    class Kind(models.TextChoices):
        PRESENT = "present", "Present"
        LEAVE = "leave", "Leave"

    class State(models.TextChoices):
        APPROVED = "approved", "Recorded"
        PENDING = "pending", "Awaiting approval"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_attendance")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="staff_attendance")
    date = models.DateField(db_index=True)
    kind = models.CharField(max_length=8, choices=Kind)
    state = models.CharField(max_length=10, choices=State, default=State.APPROVED)
    reason = models.CharField(max_length=500, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_staff_attendance")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-date", "-created_at")
        constraints = [models.UniqueConstraint(fields=("user", "date"), name="unique_staff_attendance_date")]
