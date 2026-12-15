from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

User = get_user_model()


class StaffUserTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_superuser(username="owner", password="Owner-Secret-586!")
        self.client.force_authenticate(self.admin)
        self.url = "/api/auth/users/"

    def create_staff(self, name="teacher", role="Instructor"):
        user = User.objects.create_user(username=name, password="Initial-Secret-586!", is_staff=True)
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        return user

    def test_create_list_login_and_role(self):
        response = self.client.post(self.url, {"username": "new-reception", "password": "Desk-Secret-586!", "role": "reception", "first_name": "Front desk"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["staff_role"], "reception")
        self.assertNotIn("password", response.data)
        user = User.objects.get(username="new-reception")
        self.assertTrue(user.check_password("Desk-Secret-586!"))
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.user_permissions.exists())
        anonymous = APIClient()
        login = anonymous.post("/api/auth/login/", {"username": user.username, "password": "Desk-Secret-586!"})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["role"], "reception")
        self.assertEqual(len(self.client.get(self.url).data), 1)
        self.assertNotIn("password", self.client.get(self.url).data[0])

    def test_non_managers_cannot_manage_staff(self):
        target = self.create_staff()
        for role in ("Instructor", "Reception"):
            self.client.force_authenticate(self.create_staff(role.lower(), role))
            for method, url in (("get", self.url), ("post", self.url), ("get", f"{self.url}{target.pk}/"), ("patch", f"{self.url}{target.pk}/"), ("delete", f"{self.url}{target.pk}/")):
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)

    def test_reset_password_edit_status_and_revoke_tokens(self):
        user = self.create_staff()
        token = Token.objects.create(user=user)
        response = self.client.patch(f"{self.url}{user.pk}/", {"password": "Replaced-Secret-982!"})
        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password("Replaced-Secret-982!"))
        self.assertFalse(user.check_password("Initial-Secret-586!"))
        expired = APIClient()
        expired.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self.assertEqual(expired.get("/api/auth/me/").status_code, 401)
        response = self.client.patch(f"{self.url}{user.pk}/", {"role": "reception", "is_active": False})
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Reception"])
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": user.username, "password": "Replaced-Secret-982!"}).status_code, 401)

    def test_protected_accounts_validation_and_delete(self):
        manager = self.create_staff("manager", "Manager")
        for protected in (self.admin, manager):
            for method in ("get", "patch", "delete"):
                self.assertEqual(getattr(self.client, method)(f"{self.url}{protected.pk}/").status_code, 404)
        for values in ({"password": "12345678"}, {"role": "manager"}, {"is_superuser": True}):
            response = self.client.post(self.url, {"username": "bad-user", "role": "instructor", "password": "Valid-Secret-586!", **values})
            self.assertEqual(response.status_code, 400, response.data)
        target = self.create_staff()
        self.assertEqual(self.client.delete(f"{self.url}{target.pk}/").status_code, 204)
        self.assertFalse(User.objects.filter(pk=target.pk).exists())
