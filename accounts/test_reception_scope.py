from datetime import date, timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from branches.models import Branch
from students.models import Student, LicenceRecord, LicenceDocument, StudentMessage
from instructors.models import Instructor
from lessons.models import Lesson, LessonStudentAttendance
from vehicles.models import Vehicle, Reservation
from enquiries.models import Enquiry
from .models import StaffBranch


class ReceptionScopeTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username="branch-desk", is_staff=True)
        self.user.groups.add(Group.objects.get_or_create(name="Reception")[0])
        self.client.force_authenticate(self.user)
        self.branches = []
        self.students = []
        self.teachers = []
        self.lessons = []
        self.vehicles = []
        self.enquiries = []
        for code in ("scope-one", "scope-two"):
            branch = Branch.objects.create(code=code, name=code)
            enquiry = Enquiry.objects.create(name=code, phone="123", status="closed")
            student = Student.objects.create(code=code, name=code, branch=branch, course="manual", enrolled_on=date.today(), registration=enquiry)
            teacher = Instructor.objects.create(code=code, name=code, branch=branch, experience_years=1, licence_number=code,
                licence_valid_until=date.today() + timedelta(days=365), joined_on=date.today())
            vehicle = Vehicle.objects.create(registration=code, name=code, branch=branch, kind="manual")
            lesson = Lesson.objects.create(student=student, instructor=teacher, starts_at=timezone.now() - timedelta(hours=2))
            lesson.students.add(student)
            self.branches.append(branch)
            self.students.append(student)
            self.teachers.append(teacher)
            self.lessons.append(lesson)
            self.vehicles.append(vehicle)
            self.enquiries.append(enquiry)
        StaffBranch.objects.create(user=self.user, branch=self.branches[0])
        self.today = timezone.localdate().isoformat()

    def test_lists_and_details_never_return_other_branch(self):
        for path in ("/api/students/", "/api/instructors/", "/api/branches/", "/api/lessons/", "/api/vehicles/", "/api/enquiries/"):
            result = self.client.get(path)
            self.assertEqual(result.status_code, 200, (path, result.data))
            self.assertNotIn("scope-two", str(result.data))
            self.assertIn("scope-one", str(result.data))
            filtered = self.client.get(path + "?branch=scope-two")
            self.assertNotIn("scope-two", str(filtered.data))
        for path in (f"/api/students/{self.students[1].pk}/", f"/api/instructors/{self.teachers[1].pk}/",
                     f"/api/lessons/{self.lessons[1].pk}/", f"/api/vehicles/{self.vehicles[1].pk}/",
                     f"/api/enquiries/{self.enquiries[1].pk}/", "/api/branches/scope-two/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
            self.assertIn(self.client.patch(path, {}, format="json").status_code, (403, 404), path)
        register = self.client.get("/api/students/licences/")
        self.assertEqual(register.data["summary"]["total"], 1)
        self.assertEqual(register.data["rows"][0]["id"], self.students[0].pk)
        for suffix in ("", "documents/ll/"):
            self.assertEqual(self.client.get(f"/api/students/licences/{self.students[1].pk}/{suffix}").status_code, 404)
        self.assertEqual(self.client.post(f"/api/students/{self.students[1].pk}/access/", {}, format="json").status_code, 404)
        for kind in ("students", "instructors"):
            result = self.client.get(f"/api/attendance/?kind={kind}&branch=scope-two")
            self.assertEqual(len(result.data["rows"]), 1)
            self.assertNotIn("scope-two", str(result.data))
        self.assertEqual(self.client.get("/api/auth/me/").data["branch_id"], "scope-one")

    def test_cannot_move_records_or_reference_foreign_people(self):
        own = self.students[0]
        self.assertEqual(self.client.patch(f"/api/students/{own.pk}/", {"branch": "scope-two"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/students/{own.pk}/", {"instructor": self.teachers[1].pk}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/students/{own.pk}/", {"phone": "999"}, format="json").status_code, 200)
        payload = {"kind": "students", "person": self.students[1].pk, "date": self.today, "status": "present"}
        self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 404)
        self.assertEqual(self.client.post("/api/attendance/", {"action": "training-plan", "person": self.students[1].pk, "planned_classes": 20}, format="json").status_code, 404)
        self.assertEqual(self.client.post("/api/students/messages/", {"student": self.students[1].pk, "title": "Hello", "body": "Private"}, format="json").status_code, 403)
        self.assertFalse(StudentMessage.objects.exists())
        self.assertEqual(self.client.post(f"/api/enquiries/{self.enquiries[1].pk}/issue-access/", {}, format="json").status_code, 404)

    def test_nested_lessons_and_old_messages_do_not_leak_after_a_move(self):
        self.lessons[0].students.add(self.students[1])
        result = self.client.get(f"/api/students/{self.students[0].pk}/")
        self.assertNotIn("scope-two", str(result.data))
        self.assertEqual(result.data["lessons"], [])
        self.assertEqual(self.client.get(f"/api/lessons/{self.lessons[0].pk}/").status_code, 404)
        StudentMessage.objects.create(student=self.students[1], sender=self.user, title="Old", body="Other branch", sender_name="Desk", sender_role="reception")
        self.assertEqual(self.client.get("/api/students/messages/").data, [])

    def test_unassigned_reception_fails_closed_but_manager_sees_all(self):
        StaffBranch.objects.filter(user=self.user).delete()
        for path in ("/api/students/", "/api/branches/", "/api/lessons/", "/api/students/licences/", "/api/attendance/"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.user.groups.set([Group.objects.get_or_create(name="Manager")[0]])
        self.assertEqual(len(self.client.get("/api/students/").data), 2)
