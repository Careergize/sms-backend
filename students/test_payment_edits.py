from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from branches.models import Branch
from .models import Student, FeePaymentProof


class PaymentEditTests(TestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_user(username="finance-manager", is_staff=True, is_superuser=True)
        self.student = Student.objects.create(code="edit-proof", name="Learner", branch=Branch.objects.create(code="edit", name="School"),
            course="manual", enrolled_on=date.today(), total_fee=10000, amount_paid=1000)
        self.proof = FeePaymentProof.objects.create(student=self.student, amount=1000, reference="OLD-REF",
            name="receipt.png", content_type="image/png", data=b"original receipt bytes")
        self.path = f"/api/students/fee-proofs/{self.proof.pk}/"
        self.client = APIClient()
        self.client.force_authenticate(self.manager)

    def test_manager_can_correct_receipt_details_without_crediting_fees_or_replacing_image(self):
        response = self.client.patch(self.path, {"amount": "1500.25", "reference": "RCPT-22", "payment_method": "office", "student": 999, "data": "replacement"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.proof.refresh_from_db()
        self.student.refresh_from_db()
        self.assertEqual(self.proof.amount, Decimal("1500.25"))
        self.assertEqual(self.proof.reference, "[Office payment] RCPT-22")
        self.assertEqual(self.proof.student, self.student)
        self.assertEqual(bytes(self.proof.data), b"original receipt bytes")
        self.assertEqual(self.student.amount_paid, Decimal("1000"))
        self.assertEqual(b"".join(self.client.get(self.path).streaming_content), b"original receipt bytes")
        self.assertEqual(self.client.get(f"/api/students/{self.student.pk}/").data["payment_proofs"][0]["reference"], "[Office payment] RCPT-22")
        self.client.patch(self.path, {"payment_method": "online", "reference": "UPI-123"}, format="json")
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.reference, "UPI-123")

    def test_invalid_receipt_changes_do_not_modify_the_record(self):
        for values in ({"amount": "0"}, {"amount": "-2"}, {"amount": "1000.123"}, {"reference": "x" * 101}, {"reference": "x" * 100, "payment_method": "office"}, {"payment_method": "unknown"}, {}):
            self.assertEqual(self.client.patch(self.path, values, format="json").status_code, 400, values)
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.amount, Decimal("1000"))
        self.assertEqual(self.proof.reference, "OLD-REF")

    def test_only_finance_managers_can_edit_proof_and_fee_totals_still_validate(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.patch(self.path, {"amount": "1500"}, format="json").status_code, 401)
        for role in ("Reception", "Instructor"):
            user = get_user_model().objects.create_user(username=role, is_staff=True)
            user.groups.add(Group.objects.get_or_create(name=role)[0])
            self.client.force_authenticate(user)
            self.assertEqual(self.client.patch(self.path, {"amount": "1500"}, format="json").status_code, 403)
        self.client.force_authenticate(self.manager)
        path = f"/api/students/{self.student.pk}/"
        self.assertEqual(self.client.patch(path, {"total_fee": "10000", "amount_paid": "12000"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"total_fee": "10000", "amount_paid": "2500"}, format="json").status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.amount_paid, Decimal("2500"))
        self.assertEqual(self.student.payment, "unpaid")
