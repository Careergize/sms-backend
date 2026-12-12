from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.views import STUDENT_SESSION_SALT, student_session_stamp
from branches.models import Branch
from students.models import FeePaymentProof, Student


class FeeProofTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(
            code="fee-test", name="Fee Student", branch=Branch.objects.create(code="fee", name="Fee branch"),
            course="manual", enrolled_on=date.today(), access_code_digest="a" * 64,
            total_fee=Decimal("11000"), amount_paid=Decimal("6000"),
        )
        self.client = APIClient()
        token = signing.dumps([self.student.pk, student_session_stamp(self.student)], salt=STUDENT_SESSION_SALT)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token)

    def upload(self, data=b"\x89PNG\r\n\x1a\nproof", amount="1000"):
        return self.client.post("/api/auth/student-portal/?action=fee-proof", {
            "amount": amount, "reference": "UPI-123", "document": SimpleUploadedFile("proof.png", data, content_type="image/png"),
        }, format="multipart")

    def test_upload_is_private_and_does_not_credit_fees(self):
        self.assertEqual(self.upload().status_code, 204)
        proof = FeePaymentProof.objects.get()
        self.assertEqual(proof.student, self.student)
        self.student.refresh_from_db()
        self.assertEqual(self.student.amount_paid, Decimal("6000"))
        summary = self.client.get("/api/auth/student-portal/").data["summary"]
        self.assertEqual(summary["pending_fees"], "5000.00")
        self.assertEqual(len(summary["payment_proofs"]), 1)
        path = f"/api/students/fee-proofs/{proof.pk}/"
        self.assertIn(self.client.get(path).status_code, (401, 403))
        self.client.force_authenticate(get_user_model().objects.create_user(username="fee-staff", is_staff=True, is_superuser=True))
        self.assertEqual(self.client.get(path).status_code, 200)

    def test_rejects_invalid_files_amount_and_unauthenticated_uploads(self):
        self.assertEqual(self.upload(b"not an image").status_code, 400)
        self.assertEqual(self.upload(amount="0").status_code, 400)
        self.assertEqual(self.upload(b"%PDF-1.4").status_code, 400)
        self.client.credentials()
        self.assertEqual(self.upload().status_code, 401)
        self.assertFalse(FeePaymentProof.objects.exists())
