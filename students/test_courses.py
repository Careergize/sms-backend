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

    def test_birth_date_and_both_two_wheeler_variants_can_be_recorded(self):
        response = self.client.post("/api/students/", {"code": "gear-student", "name": "New learner", "branch": self.branch.pk,
            "birth_date": "1994-07-26", "courses": ["manual", "two-wheeler-gear", "two-wheeler-auto"], "enrolled_on": "2026-12-12"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["birth_date"], "1994-07-26")
        student = Student.objects.get(pk=response.data["id"])
        self.assertEqual(student.course_codes, ["manual", "two-wheeler-gear", "two-wheeler-auto"])
        self.assertEqual(student.course_names, "Manual car, Two-wheeler with gear, Two-wheeler without gear")
        path = f"/api/students/{student.pk}/"
        future = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertEqual(self.client.patch(path, {"birth_date": future}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"birth_date": "invalid"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"birth_date": "1994-07-27"}, format="json").status_code, 200)
        self.assertEqual(self.client.get(path).data["birth_date"], "1994-07-27")
        access = self.client.post(f"/api/students/{student.pk}/access/", {}, format="json")
        self.assertEqual(access.status_code, 200, access.data)
        login = APIClient().post("/api/auth/student-login/", {"name": student.name, "birth_date": "1994-07-27", "access_code": access.data["access_code"]}, format="json")
        self.assertEqual(login.status_code, 200, login.data)

    def test_legacy_two_wheeler_is_preserved_until_a_gear_type_is_selected(self):
        student = self.create_student()
        path = f"/api/students/{student.pk}/"
        self.client.patch(path, {"birth_date": "1994-07-26"}, format="json")
        student.refresh_from_db()
        self.assertEqual(student.course_codes, ["manual", "two-wheeler"])
        response = self.client.patch(path, {"courses": ["manual", "two-wheeler", "two-wheeler-gear"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["courses"], ["manual", "two-wheeler-gear"])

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
        student.courses = ["manual", "two-wheeler-gear", "two-wheeler-auto"]
        student.save(update_fields=["courses"])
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

    def test_separate_training_plans_and_vehicle_progress(self):
        from attendance.views import training_totals
        from vehicles.models import Reservation
        student = self.create_student()
        student.courses = ["manual", "two-wheeler-gear"]
        student.save()
        payload = {"action": "training-plan", "person": student.pk,
                   "course_plans": {"manual": 20, "two-wheeler-gear": 10}}
        response = self.client.post("/api/attendance/", payload, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        student.refresh_from_db()
        self.assertEqual(student.planned_classes, 30)
        teacher = Instructor.objects.create(code="plans", name="Teacher", branch=self.branch, joined_on=date.today(), experience_years=2, licence_valid_until=date.today() + timedelta(days=365))
        start = timezone.now() - timedelta(days=2)
        for index, kind in enumerate(["manual", "two-wheeler", None]):
            lesson = Lesson.objects.create(student=student, instructor=teacher, starts_at=start + timedelta(hours=index), attendance="present")
            if kind:
                vehicle = Vehicle.objects.create(registration=f"PLAN-{index}", name=kind, branch=self.branch, kind=kind)
                Reservation.objects.create(vehicle=vehicle, lesson=lesson, purpose="lesson", starts_at=lesson.starts_at,
                                           ends_at=lesson.starts_at + timedelta(hours=1))
        total = training_totals([student])[student.pk]
        parts = {part["course"]: part for part in total["courses"]}
        self.assertEqual(total["completed"], 3)
        self.assertEqual(parts["manual"]["remaining"], 19)
        self.assertEqual(parts["two-wheeler-gear"]["remaining"], 9)
        self.assertEqual(total["unassigned"]["completed"], 1)
        for plans in ({"manual": 20}, {"manual": 20, "two-wheeler-gear": -1}, {"manual": 20, "unknown": 10}):
            payload["course_plans"] = plans
            self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 400)
        payload["course_plans"] = {"manual": None, "two-wheeler-gear": 10}
        self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 200)
        student.refresh_from_db()
        self.assertIsNone(student.planned_classes)
        self.assertIsNone(training_totals([student])[student.pk]["planned"])
