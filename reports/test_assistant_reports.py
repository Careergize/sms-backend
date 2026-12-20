from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import SavedAssistantReport


class SavedAssistantReportTests(TestCase):
    payload = {"question": "Who has pending fees?", "title": "Pending fees", "summary": "One student.",
               "columns": ["Student", "Pending"], "rows": [["Sample learner", "INR 500"]]}

    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="manager", is_staff=True, is_superuser=True)
        self.other = get_user_model().objects.create_user(username="other", is_staff=True, is_superuser=True)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_saved_report_downloads_from_fresh_client_and_preserves_snapshot(self):
        created = self.client.post("/api/assistant/reports/", self.payload, format="json")
        self.assertEqual(created.status_code, 201)
        identifier = created.data["id"]
        self.assertEqual(len(identifier), 32)
        fresh = APIClient()
        fresh.force_authenticate(self.owner)
        download = fresh.get(f"/api/assistant/reports/{identifier}/pdf/")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], "application/pdf")
        self.assertEqual(download["Cache-Control"], "no-store")
        self.assertTrue(b"".join(download.streaming_content).startswith(b"%PDF-"))
        self.assertEqual(SavedAssistantReport.objects.get(pk=identifier).payload, self.payload)

    def test_report_is_private_and_expired_links_do_not_download(self):
        identifier = self.client.post("/api/assistant/reports/", self.payload, format="json").data["id"]
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/assistant/reports/{identifier}/pdf/").status_code, 404)
        self.client.force_authenticate(self.owner)
        SavedAssistantReport.objects.filter(pk=identifier).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(f"/api/assistant/reports/{identifier}/pdf/").status_code, 404)
        self.client.post("/api/assistant/reports/", self.payload, format="json")
        self.assertFalse(SavedAssistantReport.objects.filter(pk=identifier).exists())

    def test_permissions_and_report_validation_are_required(self):
        invalid = {**self.payload, "rows": [["Wrong column count"]]}
        self.assertEqual(self.client.post("/api/assistant/reports/", invalid, format="json").status_code, 400)
        self.assertFalse(SavedAssistantReport.objects.exists())
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post("/api/assistant/reports/", self.payload, format="json").status_code, 401)
        self.other.is_superuser = False
        self.other.save()
        self.other.groups.add(Group.objects.get_or_create(name="Reception")[0])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post("/api/assistant/reports/", self.payload, format="json").status_code, 403)
