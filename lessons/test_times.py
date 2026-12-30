from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from branches.models import Branch
from instructors.models import Instructor
from students.models import Student
from .models import Lesson
from .serializers import LessonSerializer


class LessonTimeTests(TestCase):
    def setUp(self):
        branch = Branch.objects.create(code="test", name="School")
        self.student = Student.objects.create(code="s", name="Student", branch=branch, course="manual", enrolled_on=timezone.localdate())
        self.instructor = Instructor.objects.create(code="i", name="Instructor", branch=branch, licence_number="L", licence_valid_until=timezone.localdate(), joined_on=timezone.localdate(), experience_years=1)
        self.start = (timezone.now() + timedelta(days=2)).replace(second=0, microsecond=0)

    def serializer(self, start, duration):
        return LessonSerializer(data={"student": self.student.pk, "instructor": self.instructor.pk, "starts_at": start, "duration_minutes": duration})

    def test_custom_duration_and_overlap(self):
        first = self.serializer(self.start, 90)
        self.assertTrue(first.is_valid(), first.errors)
        lesson = first.save()
        self.assertEqual(lesson.ends_at, self.start + timedelta(minutes=90))
        self.assertEqual(first.data['ends_at'], LessonSerializer(lesson).data['ends_at'])
        overlap = self.serializer(self.start + timedelta(minutes=60), 30)
        self.assertTrue(overlap.is_valid(), overlap.errors)
        from rest_framework.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            overlap.save()
        adjacent = self.serializer(lesson.ends_at, 30)
        self.assertTrue(adjacent.is_valid(), adjacent.errors)
        adjacent.save()

    def test_default_and_invalid_duration(self):
        self.assertFalse(self.serializer(self.start, 0).is_valid())
        self.assertFalse(self.serializer(self.start, 1441).is_valid())
        self.assertEqual(Lesson.objects.create(student=self.student, instructor=self.instructor, starts_at=self.start).duration_minutes, 60)
