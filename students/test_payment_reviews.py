from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from rest_framework.test import APITestCase

from accounts.models import StaffBranch
from branches.models import Branch
from .models import FeePaymentProof, Student


class PaymentReviewTests(APITestCase):
    def setUp(self):
        self.branch = Branch.objects.create(code="test-review-a", name="Test branch A")
        other = Branch.objects.create(code="test-review-b", name="Test branch B")
        self.student = Student.objects.create(code="one", name="Student", branch=self.branch,
            course="manual", enrolled_on=date.today(), total_fee=10000, amount_paid=2000)
        self.other = Student.objects.create(code="two", name="Other", branch=other,
            course="manual", enrolled_on=date.today(), total_fee=10000, amount_paid=0)
        self.proof = FeePaymentProof.objects.create(student=self.student, amount=1000,
            reference="REF1", name="receipt.png", content_type="image/png", data=b"image")
        self.foreign = FeePaymentProof.objects.create(student=self.other, amount=1000,
            name="other.png", content_type="image/png", data=b"image")
        self.staff = get_user_model().objects.create_user(username="reception", is_staff=True)
        self.staff.groups.add(Group.objects.get_or_create(name="Reception")[0])
        StaffBranch.objects.create(user=self.staff, branch=self.branch)
        self.client.force_authenticate(self.staff)
        self.url = "/api/students/payment-reviews/"

    def test_scope_and_approval_are_enforced(self):
        self.assertEqual(self.client.get(self.url).data["pending_count"], 1)
        self.assertEqual(self.client.get(f"/api/students/fee-proofs/{self.foreign.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"{self.url}{self.foreign.pk}/", {"decision": "approve"}, format="json").status_code, 404)
        path = f"{self.url}{self.proof.pk}/"
        self.assertEqual(self.client.post(path, {"decision": "approve"}, format="json").status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.amount_paid, Decimal("3000"))
        self.assertEqual(self.client.post(path, {"decision": "approve"}, format="json").status_code, 409)
        self.student.refresh_from_db()
        self.assertEqual(self.student.amount_paid, Decimal("3000"))

    def test_legacy_requires_reconciliation(self):
        self.proof.review_status = "legacy"
        self.proof.save(update_fields=["review_status"])
        path = f"{self.url}{self.proof.pk}/"
        self.assertEqual(self.client.post(path, {"decision": "approve"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(path, {"decision": "approve", "legacy_credit": False}, format="json").status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.amount_paid, Decimal("2000"))

    def test_manager_sees_all_branches(self):
        manager = get_user_model().objects.create_user(username="manager", is_staff=True, is_superuser=True)
        self.client.force_authenticate(manager)
        self.assertEqual(self.client.get(self.url).data["pending_count"], 2)
