from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from branches.models import Branch
from accounts.views import StudentPortalAPIView
from instructors.models import Instructor
from lessons.models import Lesson, LessonStudentAttendance
from lessons.serializers import LessonSerializer
from students.models import Student
from students.courses import matches_vehicle
from .views import ClassHistoryAPIView, training_totals
from .serializers import TrainingPlanUpdate


class ClassTrackingTests(TestCase):
    def test_practice_courses_match_vehicle_and_track_car_classes(self):
        self.assertTrue(matches_vehicle("practice-manual", "manual"))
        self.assertFalse(matches_vehicle("practice-manual", "automatic"))
        self.assertTrue(matches_vehicle("practice-auto", "automatic"))
        self.assertFalse(matches_vehicle("practice-auto", "manual"))
        self.assertFalse(matches_vehicle("practice-auto", "two-wheeler"))
        self.student.courses = ["practice-manual", "practice-auto"]
        self.student.course = "practice-manual"
        self.student.course_plans = {"practice-manual": 10, "practice-auto": 5}
        self.student.class_type_plans = {"practice-manual": {"road": 8, "h": 2}}
        self.student.save()
        serializer = LessonSerializer(self.lesson, data={"attendance": "present", "attendance_student": self.student.pk,
            "class_course": "practice-manual", "class_type": "road"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        mark = LessonStudentAttendance.objects.get(lesson=self.lesson, student=self.student)
        mark.approved_at = timezone.now()
        mark.save()
        courses = training_totals([self.student])[self.student.pk]["courses"]
        self.assertEqual(next(c for c in courses if c["course"] == "practice-manual")["class_types"]["road"], 1)
        self.assertEqual(next(c for c in courses if c["course"] == "practice-auto")["completed"], 0)
    def setUp(self):
        self.branch = Branch.objects.create(code="KUL", name="Kulathoor")
        self.student = Student.objects.create(code="student", name="Student", branch=self.branch,
            course="manual", courses=["manual", "two-wheeler-gear"], enrolled_on=timezone.localdate(),
            course_plans={"manual": 25, "two-wheeler-gear": 10}, class_type_plans={"manual": {"road": 20, "h": 5}})
        self.instructor = Instructor.objects.create(code="i", name="Instructor", branch=self.branch,
            licence_number="L", licence_valid_until=timezone.localdate(), joined_on=timezone.localdate(), experience_years=1)
        self.lesson = Lesson.objects.create(student=self.student, instructor=self.instructor, starts_at=timezone.now()-timedelta(days=1))
        self.user = get_user_model().objects.create_superuser(username="admin", password="test")
        self.factory = APIRequestFactory()

    def test_approved_classes_count_by_course_and_type(self):
        mark = LessonStudentAttendance.objects.create(lesson=self.lesson, student=self.student, course="manual",
            class_type="h", attendance="present", approved_at=timezone.now())
        total = training_totals([self.student])[self.student.pk]
        car = next(c for c in total["courses"] if c["course"] == "manual")
        self.assertEqual(car["class_types"]["h"], 1)
        self.assertEqual(car["class_types"]["road"], 0)
        mark.approved_at = None
        mark.save()
        self.assertEqual(training_totals([self.student])[self.student.pk]["completed"], 0)
        request = self.factory.get("/api/attendance/class-history/1/")
        force_authenticate(request, user=self.user)
        response = ClassHistoryAPIView.as_view()(request, student_id=self.student.pk)
        self.assertEqual(response.data["entries"][0]["class_type"], "h")
        self.assertFalse(response.data["entries"][0]["approved"])

    def test_car_mark_requires_type_and_course(self):
        serializer = LessonSerializer(self.lesson, data={"attendance": "present", "attendance_student": self.student.pk,
            "class_course": "manual"}, partial=True)
        self.assertFalse(serializer.is_valid())
        serializer = LessonSerializer(self.lesson, data={"attendance": "present", "attendance_student": self.student.pk,
            "class_course": "manual", "class_type": "road"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        mark = LessonStudentAttendance.objects.get(lesson=self.lesson, student=self.student)
        self.assertEqual((mark.course, mark.class_type), ("manual", "road"))

    def test_split_must_match_total(self):
        data = {"action": "training-plan", "person": self.student.pk, "course_plans": {"manual": 25},
                "class_type_plans": {"manual": {"road": 20, "h": 5}}}
        self.assertTrue(TrainingPlanUpdate(data=data).is_valid())
        data["class_type_plans"]["manual"]["h"] = 6
        self.assertFalse(TrainingPlanUpdate(data=data).is_valid())

    def test_student_marks_and_instructor_approves(self):
        view = StudentPortalAPIView.as_view()
        data = {"lesson": self.lesson.pk, "starts_at": self.lesson.starts_at.isoformat(),
                "attendance": "present", "class_course": "manual", "class_type": "h"}
        with patch.object(StudentPortalAPIView, "student", return_value=self.student):
            response = view(self.factory.post("/api/auth/student-portal/?action=attendance", data, format="json"))
        self.assertEqual(response.status_code, 204)
        mark = LessonStudentAttendance.objects.get(lesson=self.lesson, student=self.student)
        self.assertEqual((mark.course, mark.class_type, mark.approved), ("manual", "h", False))
        self.assertEqual(training_totals([self.student])[self.student.pk]["completed"], 0)
        instructor_user = get_user_model().objects.create_user(username="assigned", is_staff=True)
        instructor_user.groups.add(Group.objects.get_or_create(name="Instructor")[0])
        self.instructor.user = instructor_user
        self.instructor.save(update_fields=["user"])
        other_user = get_user_model().objects.create_user(username="other", is_staff=True)
        other_user.groups.add(Group.objects.get_or_create(name="Instructor")[0])
        for user in (other_user, self.user):
            serializer = LessonSerializer(self.lesson, data={"approve_attendance_student": self.student.pk},
                partial=True, context={"request": SimpleNamespace(user=user)})
            self.assertFalse(serializer.is_valid())
        serializer = LessonSerializer(self.lesson, data={"approve_attendance_student": self.student.pk},
            partial=True, context={"request": SimpleNamespace(user=instructor_user)})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        mark.refresh_from_db()
        self.assertTrue(mark.approved)
        self.assertEqual(training_totals([self.student])[self.student.pk]["completed"], 1)
        with patch.object(StudentPortalAPIView, "student", return_value=self.student):
            response = view(self.factory.post("/api/auth/student-portal/?action=attendance", data, format="json"))
        self.assertEqual(response.status_code, 400)

    def test_student_cannot_mark_future_or_unenrolled_course(self):
        data = {"lesson": self.lesson.pk, "starts_at": self.lesson.starts_at.isoformat(),
                "attendance": "present", "class_course": "automatic", "class_type": "road"}
        with patch.object(StudentPortalAPIView, "student", return_value=self.student):
            view = StudentPortalAPIView.as_view()
            self.assertEqual(view(self.factory.post("/?action=attendance", data, format="json")).status_code, 400)
            self.lesson.starts_at = timezone.now() + timedelta(days=1)
            self.lesson.save()
            data.update(starts_at=self.lesson.starts_at.isoformat(), attendance="absent")
            self.assertEqual(view(self.factory.post("/?action=attendance", data, format="json")).status_code, 400)
