from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core import signing
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError

from accounts.views import STUDENT_SESSION_SALT, student_session_stamp
from branches.models import Branch
from enquiries.models import Enquiry
from instructors.models import Instructor
from lessons.models import Lesson
from vehicles.models import Vehicle
from vehicles.services import save_reservation
from .models import Student


class StudentCourseTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(code="multi", name="School")
        self.manager = get_user_model().objects.create_user(username="manager", is_staff=True, is_superuser=True)
        self.client = APIClient()
        self.client.force_authenticate(self.manager)

    def create_student(self):
        response = self.client.post("/api/students/", {"code": "multi-student", "name": "Learner", "branch": self.branch.pk,
            "courses": ["manual", "two-wheeler"], "enrolled_on": "2026-12-12"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return Student.objects.get(pk=response.data["id"])

    def test_multiple_courses_are_saved_updated_and_preserved_by_unrelated_edits(self):
        student = self.create_student()
        self.assertEqual(student.course_codes, ["manual", "two-wheeler"])
        self.assertEqual(student.course, "manual")
        path = f"/api/students/{student.pk}/"
        self.assertEqual(self.client.get(path).data["courses"], ["manual", "two-wheeler"])
        self.client.patch(path, {"phone": "1234567890", "course": "manual"}, format="json")
        student.refresh_from_db()
        self.assertEqual(student.course_codes, ["manual", "two-wheeler"])
        response = self.client.patch(path, {"courses": ["automatic", "two-wheeler"]}, format="json")
        self.assertEqual(response.status_code, 200)
        student.refresh_from_db()
        self.assertEqual(student.course_codes, ["automatic", "two-wheeler"])
        self.assertEqual(student.course, "automatic")
        self.assertEqual(self.client.get("/api/students/licences/?course=two-wheeler").data["rows"][0]["id"], student.pk)

    def test_empty_duplicate_unknown_and_conflicting_courses_are_rejected(self):
        student = self.create_student()
        path = f"/api/students/{student.pk}/"
        for values in ({"courses": []}, {"courses": ["manual", "manual"]}, {"courses": ["unknown"]}, {"courses": ["manual"], "course": "two-wheeler"}):
            self.assertEqual(self.client.patch(path, values, format="json").status_code, 400)
        student.refresh_from_db()
        self.assertEqual(student.course_codes, ["manual", "two-wheeler"])

    def test_registration_approval_assigns_all_courses_and_student_portal_shows_them(self):
        enquiry = Enquiry.objects.create(name="Learner", phone="1234567890", message="Student registration request\nDate of birth: 1994-07-26")
        response = self.client.post(f"/api/enquiries/{enquiry.pk}/approve/", {"branch": self.branch.pk, "courses": ["manual", "two-wheeler"]}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        student = Student.objects.get(pk=response.data["id"])
        token = signing.dumps([student.pk, student_session_stamp(student)], salt=STUDENT_SESSION_SALT)
        portal = APIClient()
        portal.credentials(HTTP_AUTHORIZATION="Token " + token)
        profile = portal.get("/api/auth/student-portal/")
        self.assertEqual(profile.data["courses"], ["manual", "two-wheeler"])
        self.assertEqual(profile.data["course"], "Manual car, Two-wheeler")

    def test_car_and_two_wheeler_lessons_are_allowed_for_a_multi_course_student(self):
        student = self.create_student()
        instructor = Instructor.objects.create(code="multi-teacher", name="Teacher", branch=self.branch,
            mobile="1234567890", email="teacher@example.com", address="School", experience_years=2,
            licence_number="MULTI", licence_valid_until=date(2035, 1, 1), joined_on=date.today())
        start = (timezone.now() + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
        for offset, kind in enumerate(("manual", "two-wheeler", "automatic")):
            vehicle = Vehicle.objects.create(registration=kind, name=kind, branch=self.branch, kind=kind)
            lesson = Lesson.objects.create(student=student, instructor=instructor, starts_at=start + timedelta(hours=offset))
            values = {"vehicle": vehicle, "purpose": "lesson", "lesson": lesson}
            if kind == "automatic":
                with self.assertRaises(ValidationError):
                    save_reservation(values)
            else:
                self.assertEqual(save_reservation(values).vehicle, vehicle)
