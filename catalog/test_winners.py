from io import BytesIO, StringIO

from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Winner
from .admin import WinnerForm


def photo(name="winner.png"):
    output = BytesIO()
    Image.new("RGB", (30, 40), "blue").save(output, format="PNG")
    return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")


class WinnerTests(TestCase):
    def setUp(self):
        self.manager = get_user_model().objects.create_user(username="manager", is_staff=True, is_superuser=True)
        self.client = APIClient()
        self.client.force_authenticate(self.manager)

    def create(self, **values):
        return self.client.post("/api/catalog/winners/", {"name": "New winner", "caption": "Congratulations!", "photo": photo(), **values}, format="multipart")

    def test_upload_appears_publicly_and_hiding_removes_both_card_and_photo(self):
        created = self.create()
        self.assertEqual(created.status_code, 201)
        identifier = created.data["id"]
        public = APIClient()
        listing = public.get("/api/catalog/winners/public/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing["Cache-Control"], "no-store")
        self.assertEqual(set(listing.data[0]), {"id", "name", "caption", "photo_url"})
        image = public.get(listing.data[0]["photo_url"])
        self.assertEqual(image["Content-Type"], "image/jpeg")
        self.assertTrue(image.content.startswith(b"\xff\xd8"))
        self.assertEqual(image["Cache-Control"], "no-store")
        record = Winner.objects.get(pk=identifier)
        original_photo = bytes(record.photo_data)
        updated = self.client.patch(f"/api/catalog/winners/{identifier}/", {"caption": "Updated", "is_active": False}, format="json")
        self.assertEqual(updated.status_code, 200)
        record.refresh_from_db()
        self.assertEqual(bytes(record.photo_data), original_photo)
        self.assertEqual(public.get("/api/catalog/winners/public/").data, [])
        self.assertEqual(public.get(f"/api/catalog/winners/{identifier}/photo/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/catalog/winners/{identifier}/photo/").status_code, 200)

    def test_reception_can_publish_but_cannot_edit_or_delete_winners(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.create().status_code, 401)
        for role in ("Reception", "Instructor"):
            user = get_user_model().objects.create_user(username=role, is_staff=True)
            user.groups.add(Group.objects.get_or_create(name=role)[0])
            self.client.force_authenticate(user)
            if role == "Instructor":
                self.assertEqual(self.create().status_code, 403)
                self.assertEqual(self.client.get("/api/catalog/winners/").status_code, 403)
                continue
            created = self.create(is_active=False, display_order=123)
            self.assertEqual(created.status_code, 201)
            self.assertTrue(created.data["is_active"])
            self.assertEqual(created.data["display_order"], 0)
            identifier = created.data["id"]
            self.assertEqual(self.client.get("/api/catalog/winners/").status_code, 200)
            self.assertEqual(self.client.patch(f"/api/catalog/winners/{identifier}/", {"name": "Changed"}).status_code, 403)
            self.assertEqual(self.client.delete(f"/api/catalog/winners/{identifier}/").status_code, 403)
            self.assertEqual(len(APIClient().get("/api/catalog/winners/public/").data), 1)

    def test_photos_are_required_validated_and_replaceable(self):
        self.assertEqual(self.client.post("/api/catalog/winners/", {"name": "Missing photo"}).status_code, 400)
        for invalid in (SimpleUploadedFile("fake.png", b"not an image"), SimpleUploadedFile("big.jpg", b"x" * (3 * 1024 * 1024 + 1))):
            self.assertEqual(self.create(photo=invalid).status_code, 400)
        identifier = self.create().data["id"]
        result = self.client.patch(f"/api/catalog/winners/{identifier}/", {"photo": photo("new.png"), "name": "Renamed"}, format="multipart")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["name"], "Renamed")

    def test_seed_preserves_existing_winners_and_admin_form_accepts_photo(self):
        call_command("seed_winners", stdout=StringIO())
        self.assertEqual(list(Winner.objects.values_list("name", flat=True)), ["Achuth Sanker", "Kiran", "Revathy"])
        first = Winner.objects.first()
        first.caption = "Admin edit"
        first.save()
        call_command("seed_winners", stdout=StringIO())
        self.assertEqual(Winner.objects.count(), 3)
        self.assertEqual(Winner.objects.get(pk=first.pk).caption, "Admin edit")
        form = WinnerForm(data={"name": "Admin photo", "caption": "Well done", "is_active": True, "display_order": 0}, files={"photo": photo()})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().photo_data)
