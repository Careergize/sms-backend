from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from branches.models import Branch
from students.models import Student
from instructors.models import Instructor
from lessons.models import Lesson
from django.utils import timezone
from datetime import timedelta


class StaffRoleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        branch = Branch.objects.create(code="roles", name="Roles branch")
        self.student = Student.objects.create(code="roles-student", name="Student", branch=branch,
            course="manual", enrolled_on=date.today(), total_fee=1000, amount_paid=500)
        Instructor.objects.create(code="roles-instructor", name="Instructor", mobile="9000000000", email="demo@example.com",
            address="Private address", emergency_contact_number="9000000001", branch=branch,
            experience_years=2, licence_number="DEMO", licence_valid_until=date(2030, 1, 1), joined_on=date.today())

    def login_role(self, role):
        user = get_user_model().objects.create_user(username=role, is_staff=True)
        if role != "unassigned":
            group, _ = Group.objects.get_or_create(name=role.title())
            user.groups.add(group)
        self.client.force_authenticate(user)
        return user

    def test_manager_retains_financial_and_full_access(self):
        self.login_role("manager")
        self.assertEqual(self.client.get("/api/auth/me/").data["role"], "manager")
        self.assertIn("total_fee", self.client.get("/api/students/").data[0])
        self.assertEqual(self.client.get("/api/vehicles/fuel/").status_code, 200)

    def test_reception_cannot_read_or_change_financial_information(self):
        self.login_role("reception")
        self.assertEqual(self.client.get("/api/students/").status_code, 200)
        for key in ("payment", "total_fee", "amount_paid"):
            self.assertNotIn(key, self.client.get("/api/students/").data[0])
        details = self.client.get(f"/api/students/{self.student.pk}/").data
        for key in ("pending_amount", "payment_proofs", "total_fee"):
            self.assertNotIn(key, details)
        for path in ("/api/dashboard/", "/api/reports/", "/api/operations/", "/api/vehicles/fuel/", "/api/vehicles/maintenance/", "/api/students/?payment=paid"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.patch(f"/api/students/{self.student.pk}/", {"amount_paid": 1000}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/students/{self.student.pk}/", {"phone": "9000000000"}, format="json").status_code, 200)

    def test_instructor_has_operational_read_access_and_limited_writes(self):
        self.login_role("instructor")
        for path in ("/api/vehicles/", "/api/lessons/", "/api/students/", "/api/instructors/"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(set(self.client.get("/api/students/").data[0]), {"id", "code", "name", "branch", "course", "status"})
        self.assertNotIn("licence_number", self.client.get("/api/instructors/").data[0])
        for path in ("/api/enquiries/", "/api/reports/", "/api/students/licences/", f"/api/students/{self.student.pk}/", "/api/vehicles/fuel/"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.post("/api/vehicles/", {}).status_code, 403)
        self.assertEqual(self.client.patch("/api/lessons/1/", {"student": self.student.pk}).status_code, 403)
        # Validation/lookup failures prove these permitted operations reached the view.
        self.assertEqual(self.client.patch("/api/lessons/1/", {"attendance": "present"}).status_code, 404)
        self.assertEqual(self.client.post("/api/attendance/", {}).status_code, 400)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(),
            starts_at=(timezone.now() - timedelta(days=1)).replace(minute=0, second=0, microsecond=0))
        self.assertEqual(self.client.patch(f"/api/lessons/{lesson.pk}/", {"attendance": "present"}).status_code, 200)
        self.assertEqual(self.client.post("/api/attendance/", {"kind": "students", "person": self.student.pk,
            "date": timezone.localdate().isoformat(), "status": "present"}, format="json").status_code, 200)

    def test_unassigned_staff_are_denied(self):
        self.login_role("unassigned")
        self.assertEqual(self.client.get("/api/students/").status_code, 403)
