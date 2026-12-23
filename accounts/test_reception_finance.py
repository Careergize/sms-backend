from datetime import date
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token
from branches.models import Branch
from students.models import Student
from vehicles.models import Vehicle, FuelEntry, Maintenance
from .models import StaffBranch


class ReceptionFinanceTests(TestCase):
    def setUp(self):
        self.one = Branch.objects.get_or_create(code="kulathoor", defaults={"name": "Kulathoor"})[0]
        self.two = Branch.objects.create(code="other", name="Other")
        self.user = get_user_model().objects.create_user(username="desk", is_staff=True)
        self.user.groups.add(Group.objects.get_or_create(name="Reception")[0])
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        for branch in (self.one, self.two):
            Student.objects.create(code=branch.pk, name=branch.name, branch=branch, course="manual", enrolled_on=date.today(), total_fee=10000, amount_paid=2000)
            vehicle = Vehicle.objects.create(registration=branch.pk, name="Car", branch=branch, kind="manual")
            FuelEntry.objects.create(vehicle=vehicle, branch=branch, filled_on=date.today(), litres=10, price_per_litre=100, odometer=100)
            Maintenance.objects.create(vehicle=vehicle, kind="service", scheduled_on=date.today(), cost=500)

    def test_scope_is_required_and_cannot_be_overridden(self):
        self.assertEqual(self.client.get("/api/auth/finance/").status_code, 403)
        StaffBranch.objects.create(user=self.user, branch=self.one)
        result = self.client.get("/api/auth/finance/")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result["Cache-Control"], "no-store")
        self.assertEqual(result.data["branch"]["id"], "kulathoor")
        self.assertEqual([item["code"] for item in result.data["students"]], ["kulathoor"])
        self.assertEqual(len(result.data["expenses"]), 2)
        self.assertTrue(all(item["vehicle"] == "kulathoor" for item in result.data["expenses"]))
        self.assertEqual(self.client.get("/api/auth/finance/?branch=other").status_code, 403)
        self.assertEqual(self.client.post("/api/auth/finance/", {}, format="json").status_code, 403)
        for path in ("/api/vehicles/fuel/", "/api/vehicles/maintenance/", "/api/students/fee-proofs/1/", "/api/reports/"):
            self.assertEqual(self.client.get(path).status_code, 403)
        self.one.is_active = False
        self.one.save()
        self.assertEqual(self.client.get("/api/auth/finance/").status_code, 403)

    def test_only_manager_assigns_branch_and_assignment_revokes_token(self):
        self.assertEqual(self.client.patch(f"/api/auth/users/{self.user.pk}/", {"branch": self.one.pk}, format="json").status_code, 403)
        manager = get_user_model().objects.create_superuser(username="owner")
        self.client.force_authenticate(manager)
        token = Token.objects.create(user=self.user)
        path = f"/api/auth/users/{self.user.pk}/"
        result = self.client.patch(path, {"branch": self.one.pk}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["branch_id"], self.one.pk)
        self.assertFalse(Token.objects.filter(pk=token.pk).exists())
        self.assertEqual(self.client.patch(path, {"branch": "missing"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"branch": None}, format="json").data["branch_id"], None)

    def test_instructor_cannot_read_finances(self):
        self.user.groups.set([Group.objects.get_or_create(name="Instructor")[0]])
        StaffBranch.objects.create(user=self.user, branch=self.one)
        self.assertEqual(self.client.get("/api/auth/finance/").status_code, 403)
