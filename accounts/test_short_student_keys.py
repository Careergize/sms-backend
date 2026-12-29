from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import StudentLoginAttempt
from accounts.views import access_code_digest, issue_student_access
from branches.models import Branch
from students.models import Student


class ShortStudentKeyTests(TestCase):
    def setUp(self):
        branch = Branch.objects.create(code="keys", name="School")
        self.student = Student.objects.create(code="key-one", name="Akhil Kumar", branch=branch,
                                              course="manual", enrolled_on=date.today())
        self.birth = date(2000, 1, 15)
        self.client = APIClient()

    @patch("accounts.views.randbelow", return_value=4821)
    def test_short_key_and_legacy_login(self, _random):
        code = issue_student_access(self.student, self.birth)
        self.assertEqual(code, "Akhil4821")
        self.assertNotEqual(self.student.access_code_digest, code)
        payload = {"name": self.student.name, "birth_date": self.birth.isoformat(), "access_code": "akhil4821"}
        self.assertEqual(self.client.post("/api/auth/student-login/", payload, format="json").status_code, 200)
        legacy = "Abcdefghijklmnopqrstuv12"
        self.student.access_code_digest = access_code_digest(legacy)
        self.student.save(update_fields=["access_code_digest"])
        payload["access_code"] = legacy
        self.assertEqual(self.client.post("/api/auth/student-login/", payload, format="json").status_code, 200)

    @patch("accounts.views.randbelow", return_value=4821)
    def test_short_code_attempts_are_limited_and_expire(self, _random):
        code = issue_student_access(self.student, self.birth)
        payload = {"name": self.student.name, "birth_date": self.birth.isoformat(), "access_code": "Akhil0000"}
        for _ in range(5):
            self.assertEqual(self.client.post("/api/auth/student-login/", payload, format="json").status_code, 401)
        payload["access_code"] = code
        self.assertEqual(self.client.post("/api/auth/student-login/", payload, format="json").status_code, 429)
        StudentLoginAttempt.objects.update(window_started=timezone.now() - timedelta(minutes=16))
        self.assertEqual(self.client.post("/api/auth/student-login/", payload, format="json").status_code, 200)
