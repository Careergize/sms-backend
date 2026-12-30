from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import signing
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import StaffBranch
from accounts.views import STUDENT_SESSION_SALT, student_session_stamp
from branches.models import Branch
from .models import Student, StudentMessage


class StudentMessageTests(TestCase):
    def setUp(self):
        branch = Branch.objects.create(code="messages", name="Messages branch")
        self.student = Student.objects.create(code="message-student", name="Learner", branch=branch, course="manual", enrolled_on=date.today(), access_code_digest="b" * 64)
        self.other = Student.objects.create(code="other-student", name="Other", branch=branch, course="manual", enrolled_on=date.today(), access_code_digest="c" * 64)
        self.staff = APIClient()
        self.portal = APIClient()
        token = signing.dumps([self.student.pk, student_session_stamp(self.student)], salt=STUDENT_SESSION_SALT)
        self.portal.credentials(HTTP_AUTHORIZATION="Token " + token)

    def user(self, role):
        user = get_user_model().objects.create_user(username=role, is_staff=True)
        user.groups.add(Group.objects.get_or_create(name=role.title())[0])
        return user

    def test_all_staff_roles_can_send_an_individual_private_message(self):
        for role in ("manager", "instructor", "reception"):
            sender = self.user(role)
            if role == "reception":
                StaffBranch.objects.create(user=sender, branch=self.student.branch)
            self.staff.force_authenticate(sender)
            response = self.staff.post("/api/students/messages/", {"student": self.student.pk, "title": "Fee payment pending", "body": "Please contact the office.", "sender_name": "Spoofed"}, format="json")
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data["sender_name"], sender.username)
            self.assertEqual(response.data["sender_role"], role)
        self.assertEqual(self.student.staff_messages.count(), 3)
        self.assertEqual(self.other.staff_messages.count(), 0)
        self.assertEqual(len(self.portal.get("/api/auth/student-portal/").data["messages"]), 3)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.amount_paid)

    def test_student_can_only_read_own_message_and_mark_it_read(self):
        own = StudentMessage.objects.create(student=self.student, title="Class reminder", body="Check your schedule.", sender_name="Office", sender_role="reception")
        other = StudentMessage.objects.create(student=self.other, title="Private", body="Other student", sender_name="Office", sender_role="reception")
        endpoint = "/api/auth/student-portal/?action=message-read"
        self.assertEqual(self.portal.post(endpoint, {"message": other.pk}).status_code, 404)
        self.assertEqual(self.portal.post(endpoint, {"message": own.pk}).status_code, 204)
        self.assertEqual(self.portal.post(endpoint, {"message": own.pk}).status_code, 204)
        self.assertEqual(self.portal.get("/api/auth/student-portal/").data["messages"], [])
        own.refresh_from_db()
        self.assertIsNotNone(own.read_at)
        self.assertEqual(APIClient().post(endpoint, {"message": own.pk}).status_code, 401)

    def test_history_is_own_messages_for_staff_and_all_for_manager(self):
        reception = self.user("reception")
        instructor = self.user("instructor")
        for sender in (reception, instructor):
            StudentMessage.objects.create(student=self.student, sender=sender, sender_name=sender.username, sender_role=sender.username, title="Reminder", body="Check portal")
        self.staff.force_authenticate(reception)
        self.assertEqual(len(self.staff.get("/api/students/messages/").data), 1)
        self.staff.force_authenticate(self.user("manager"))
        self.assertEqual(len(self.staff.get("/api/students/messages/").data), 2)

    def test_validation_and_authentication(self):
        self.assertEqual(APIClient().post("/api/students/messages/", {}).status_code, 401)
        self.staff.force_authenticate(self.user("instructor"))
        for values in ({"student": [self.student.pk, self.other.pk]}, {"body": " "}, {"title": "x" * 121}, {"body": "x" * 1001}):
            response = self.staff.post("/api/students/messages/", {"student": self.student.pk, "title": "Reminder", "body": "Check portal", **values}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(StudentMessage.objects.count(), 0)

    def test_bulk_delivery_is_private_scoped_and_atomic(self):
        reception = self.user("reception")
        StaffBranch.objects.create(user=reception, branch=self.student.branch)
        self.staff.force_authenticate(reception)
        branch = Branch.objects.create(code="other", name="Other branch")
        outside = Student.objects.create(code="outside", name="Outside", branch=branch, course="manual", enrolled_on=date.today())
        values = {"students": [self.student.pk, outside.pk], "title": "Notice", "body": "Check your schedule."}
        self.assertEqual(self.staff.post("/api/students/messages/", values, format="json").status_code, 400)
        self.assertFalse(StudentMessage.objects.exists())
        values["students"] = [self.student.pk, self.other.pk]
        result = self.staff.post("/api/students/messages/", values, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["sent_count"], 2)
        self.assertEqual(StudentMessage.objects.filter(sender=reception).count(), 2)
        self.assertEqual(len(self.portal.get("/api/auth/student-portal/").data["messages"]), 1)
        values["students"] = [self.student.pk, self.student.pk]
        self.assertEqual(self.staff.post("/api/students/messages/", values, format="json").status_code, 400)
        self.assertEqual(StudentMessage.objects.count(), 2)
