from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from branches.models import Branch
from instructors.models import Instructor
from .models import PayrollMonth, PayrollProfile
from .views import PayrollAPIView


class PayrollTests(TestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_superuser(username="manager", password="test")
        self.branch = Branch.objects.create(code="KUL", name="Kulathoor")
        self.staff = get_user_model().objects.create_user(username="reception")
        self.profile = PayrollProfile.objects.create(reception=self.staff, branch=self.branch,
            monthly_salary=Decimal("20000"), frequency="monthly")
        self.factory = APIRequestFactory()

    def request(self, method, data):
        request = getattr(self.factory, method)("/api/payroll/", data, format="json")
        force_authenticate(request, user=self.manager)
        return PayrollAPIView.as_view()(request)

    def payment(self, kind, amount, start="2026-12-01", end="2026-12-31"):
        return self.request("post", {"action": "payment", "profile": self.profile.pk,
            "kind": kind, "amount": amount, "paid_on": "2026-12-27",
            "period_start": start, "period_end": end})

    def test_salary_incentive_and_history(self):
        self.assertEqual(self.payment("salary", "8000").status_code, 201)
        self.assertEqual(self.payment("incentive", "500").status_code, 201)
        self.profile.monthly_salary = Decimal("25000")
        self.profile.save()
        self.assertEqual(self.payment("salary", "12000").status_code, 201)
        result = self.request("get", {"month": "2026-12"}).data
        summary = result["summaries"][0]
        self.assertEqual(Decimal(summary["salary"]), Decimal("20000"))
        self.assertEqual(Decimal(summary["balance"]), 0)
        self.assertEqual(Decimal(summary["incentives_paid"]), 500)
        self.assertEqual(Decimal(summary["total_paid"]), 20500)
        self.assertEqual(Decimal(result["payments"][1]["balance_after"]), 12000)
        self.assertEqual(self.payment("salary", "1").status_code, 400)
        self.assertEqual(PayrollMonth.objects.count(), 1)
        self.assertEqual(Decimal(self.request("get", {"month": "2027-01"}).data["summaries"][0]["salary"]), 25000)

    def test_reject_cross_month_and_invalid_type(self):
        self.assertEqual(self.payment("salary", "100", "2026-12-25", "2027-01-01").status_code, 400)
        self.assertEqual(self.payment("other", "100").status_code, 400)
        self.assertEqual(PayrollMonth.objects.count(), 0)

    def test_instructor_daily_salary_and_incentive(self):
        instructor = Instructor.objects.create(code="I1", name="Vivek", mobile="123",
            email="v@example.com", address="Test", branch=self.branch, experience_years=1,
            licence_number="L1", licence_valid_until=date(2030, 1, 1), joined_on=date(2026, 1, 1))
        profile = PayrollProfile.objects.create(instructor=instructor, branch=self.branch,
            monthly_salary=0, daily_rate=Decimal("800"), frequency="daily")
        payment = {"action": "payment", "profile": profile.pk, "kind": "salary", "amount": "800",
            "paid_on": "2026-12-27", "period_start": "2026-12-26", "period_end": "2026-12-26"}
        self.assertEqual(self.request("post", payment).status_code, 201)
        self.assertEqual(self.request("post", payment).status_code, 400)
        self.assertEqual(self.request("post", {**payment, "amount": "900", "period_start": "2026-12-27", "period_end": "2026-12-27"}).status_code, 400)
        self.assertEqual(self.request("post", {**payment, "kind": "incentive", "amount": "150"}).status_code, 201)
        result = self.request("get", {"month": "2026-12"}).data
        summary = next(s for s in result["summaries"] if s["profile"] == profile.pk)
        self.assertEqual(summary["paid_dates"], ["2026-12-26"])
        self.assertIsNone(summary["balance"])
        self.assertEqual(Decimal(summary["incentives_paid"]), 150)
        self.assertEqual(PayrollMonth.objects.count(), 0)
