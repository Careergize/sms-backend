from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import signing
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.views import STUDENT_SESSION_SALT, student_session_stamp
from accounts.models import StaffBranch
from branches.models import Branch
from students.models import LicenceRecord, Student
from students.licences import LicenceRecordSerializer, licence_data


class AwarenessCompletionTests(TestCase):
    def setUp(self):
        branch = Branch.objects.create(code="aware", name="School")
        self.student = Student.objects.create(code="aware-one", name="Learner", branch=branch,
            course="manual", enrolled_on=date.today(), access_code_digest="a" * 64)
        self.other = Student.objects.create(code="aware-two", name="Other learner", branch=branch,
            course="manual", enrolled_on=date.today())
        self.client = APIClient()
        token = signing.dumps([self.student.pk, student_session_stamp(self.student)], salt=STUDENT_SESSION_SALT)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token)
        self.path = "/api/auth/student-portal/?action=awareness-complete"

    def test_completion_is_saved_for_the_authenticated_student_and_visible_to_staff(self):
        response = self.client.post(self.path, {"completed": True, "student": self.other.pk, "ll_result": "passed"}, format="json")
        self.assertEqual(response.status_code, 204)
        record = LicenceRecord.objects.get(student=self.student)
        self.assertEqual(record.awareness_completed_on, timezone.localdate())
        self.assertEqual(record.ll_result, "pending")
        self.assertFalse(LicenceRecord.objects.filter(student=self.other).exists())
        data = self.client.get("/api/auth/student-portal/").data
        self.assertEqual(data["licence"]["record"]["awareness_completed_on"], timezone.localdate().isoformat())
        self.student.refresh_from_db()
        self.assertEqual(licence_data(self.student)["record"]["awareness_completed_on"], timezone.localdate().isoformat())

    def test_repeat_completion_preserves_original_date_and_does_not_allow_reset(self):
        original = timezone.localdate() - timedelta(days=2)
        record = LicenceRecord.objects.create(student=self.student, awareness_completed_on=original)
        self.assertEqual(self.client.post(self.path, {"completed": True}, format="json").status_code, 204)
        record.refresh_from_db()
        self.assertEqual(record.awareness_completed_on, original)
        self.assertEqual(self.client.post(self.path, {"completed": False}, format="json").status_code, 400)
        serializer = LicenceRecordSerializer(record, data={"awareness_completed_on": None}, partial=True)
        self.assertTrue(serializer.is_valid())
        serializer.save()
        record.refresh_from_db()
        self.assertEqual(record.awareness_completed_on, original)

    def test_confirmation_and_student_authentication_are_required(self):
        for values in ({}, {"completed": False}, {"completed": "invalid"}):
            self.assertEqual(self.client.post(self.path, values, format="json").status_code, 400)
        self.client.credentials()
        self.assertEqual(self.client.post(self.path, {"completed": True}, format="json").status_code, 401)
        self.assertFalse(LicenceRecord.objects.exists())

    def test_student_can_change_awareness_status_in_both_directions(self):
        path = "/api/auth/student-portal/?action=awareness-status"
        self.assertEqual(self.client.post(path, {"completed": True}, format="json").status_code, 204)
        record = LicenceRecord.objects.get(student=self.student)
        self.assertEqual(record.awareness_completed_on, timezone.localdate())
        self.assertEqual(self.client.post(path, {"completed": False, "student": self.other.pk}, format="json").status_code, 204)
        record.refresh_from_db()
        self.assertIsNone(record.awareness_completed_on)
        self.assertFalse(LicenceRecord.objects.filter(student=self.other).exists())
        self.assertEqual(licence_data(self.student)["record"]["awareness_completed_on"], None)
        self.assertEqual(self.client.post(path, {}, format="json").status_code, 400)
        self.client.credentials()
        self.assertEqual(self.client.post(path, {"completed": False}, format="json").status_code, 401)

    def test_staff_register_tracks_and_filters_completion_with_branch_scope(self):
        self.assertEqual(self.client.post(self.path, {"completed": True}, format="json").status_code, 204)
        other_branch = Branch.objects.create(code="elsewhere", name="Other branch")
        Student.objects.create(code="outside", name="Outside", branch=other_branch, course="manual", enrolled_on=date.today())
        reception = get_user_model().objects.create_user(username="desk", is_staff=True)
        reception.groups.add(Group.objects.get_or_create(name="Reception")[0])
        StaffBranch.objects.create(user=reception, branch=self.student.branch)
        staff = APIClient()
        staff.force_authenticate(reception)
        endpoint = "/api/students/licences/"
        data = staff.get(endpoint).data
        self.assertEqual(data["summary"]["awareness_completed"], 1)
        self.assertEqual(data["summary"]["awareness_pending"], 1)
        completed = staff.get(endpoint, {"awareness": "completed"}).data["rows"]
        pending = staff.get(endpoint, {"awareness": "pending"}).data["rows"]
        self.assertEqual([row["id"] for row in completed], [self.student.pk])
        self.assertEqual([row["id"] for row in pending], [self.other.pk])
        self.assertEqual(completed[0]["record"]["awareness_completed_on"], timezone.localdate().isoformat())
        self.assertEqual(staff.get(endpoint, {"awareness": "invalid"}).status_code, 400)
