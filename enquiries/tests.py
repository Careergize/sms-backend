from datetime import date

from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework import serializers

from .serializers import registration_birth_date
from .models import Enquiry
from .views import RegistrationApprovalAPIView, RegistrationAccessAPIView, RegistrationRejectionAPIView
from branches.models import Branch
from students.models import Student
from students.serializers import StudentSerializer
from django.contrib.auth.models import Group
from accounts.models import StaffBranch
from .views import EnquiryCollectionAPIView
from .serializers import PublicEnquirySerializer


class BranchEnquiryTests(TestCase):
    def setUp(self):
        self.a = Branch.objects.create(code="KUL", name="Kulathoor")
        self.b = Branch.objects.create(code="VAN", name="Vanchiyoor")
        self.user = get_user_model().objects.create_user(username="desk", is_staff=True)
        self.user.groups.add(Group.objects.get_or_create(name="Reception")[0])
        StaffBranch.objects.create(user=self.user, branch=self.a)
        self.factory = APIRequestFactory()

    def test_reception_sees_only_assigned_branch_including_pending(self):
        local = Enquiry.objects.create(name="Local", phone="123", branch=self.a, message="Student registration request\nDate of birth: 1994-07-26")
        Enquiry.objects.create(name="Other", phone="456", branch=self.b)
        Enquiry.objects.create(name="Unassigned", phone="789")
        request = self.factory.get("/api/enquiries/")
        force_authenticate(request, user=self.user)
        response = EnquiryCollectionAPIView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data], [local.pk])
        request = self.factory.get("/api/enquiries/?branch=VAN")
        force_authenticate(request, user=self.user)
        self.assertEqual(EnquiryCollectionAPIView.as_view()(request).data, [])

    def test_public_branch_and_legacy_registration(self):
        serializer = PublicEnquirySerializer(data={"name": "Applicant", "phone": "1234567890",
            "branch": "KUL", "message": "Student registration request\nDate of birth: 1994-07-26"})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.save().branch, self.a)
        legacy = PublicEnquirySerializer(data={"name": "Applicant", "phone": "1234567890",
            "message": "Student registration request\nDate of birth: 1994-07-26\nPreferred branch: Kulathoor (KUL)"})
        self.assertTrue(legacy.is_valid(), legacy.errors)
        self.assertEqual(legacy.save().branch, self.a)


class RegistrationStudentCodeTests(TestCase):
    def test_name_birth_date_ids_collisions_and_access(self):
        branch = Branch.objects.create(code="VCH", name="Vanchiyoor")
        user = get_user_model().objects.create_user(username="staff", is_staff=True, is_superuser=True)
        factory = APIRequestFactory()
        for expected in ("varun-26071994", "varun-26071994-1"):
            enquiry = Enquiry.objects.create(name="Varun Vasanthan", phone="1234567890",
                message="Student registration request\nDate of birth: 1994-07-26\nTest")
            request = factory.post("/", {"branch": branch.pk, "course": "two-wheeler"})
            force_authenticate(request, user=user)
            response = RegistrationApprovalAPIView.as_view()(request, identifier=enquiry.pk)
            self.assertEqual(response.status_code, 201)
            student = Student.objects.get(pk=response.data["id"])
            self.assertEqual(student.code, expected)
            self.assertEqual(student.registration_id, enquiry.pk)
            self.assertEqual(StudentSerializer(student).data["birth_date"], "1994-07-26")
            request = factory.post("/")
            force_authenticate(request, user=user)
            self.assertEqual(RegistrationAccessAPIView.as_view()(request, identifier=enquiry.pk).status_code, 200)

    def test_existing_registration_is_renamed_and_linked(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection

        branch = Branch.objects.create(code="VCH", name="Vanchiyoor")
        enquiry = Enquiry.objects.create(name="Varun Vasanthan", phone="1234567890", status="closed",
            message="Student registration request\nDate of birth: 1994-07-26")
        student = Student.objects.create(code=f"registration-{enquiry.pk}", name=enquiry.name,
            branch=branch, course="two-wheeler", enrolled_on=date.today(), birth_date=date(1994, 7, 26))
        migration = import_module("students.migrations.0009_registration_student_codes")
        migration.update_registration_codes(apps, connection.schema_editor())
        student.refresh_from_db()
        self.assertEqual(student.code, "varun-26071994")
        self.assertEqual(student.registration_id, enquiry.pk)


class RegistrationBirthDateTests(SimpleTestCase):
    def test_current_and_legacy_registration_formats(self):
        for separator in ("\n", "\r\n", "\n\n"):
            with self.subTest(separator=separator):
                message = f"Student registration request{separator}Date of birth: 1994-07-26\nTest"
                self.assertEqual(registration_birth_date(message), date(1994, 7, 26))

    def test_invalid_or_underage_birth_date_is_rejected(self):
        for value in ("invalid", "2020-07-26"):
            with self.subTest(value=value), self.assertRaises(serializers.ValidationError):
                registration_birth_date(f"Student registration request\nDate of birth: {value}")


class RegistrationRejectionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="reviewer", is_staff=True, is_superuser=True)
        self.enquiry = Enquiry.objects.create(name="Applicant", phone="1234567890",
            message="Student registration request\nDate of birth: 1994-07-26")
        self.factory = APIRequestFactory()

    def reject(self, data, authenticated=True):
        request = self.factory.post(f"/api/enquiries/{self.enquiry.pk}/reject/", data)
        if authenticated:
            force_authenticate(request, user=self.user)
        return RegistrationRejectionAPIView.as_view()(request, identifier=self.enquiry.pk)

    def test_rejection_requires_nonempty_bounded_reason(self):
        for data in ({}, {"reason": "   "}, {"reason": "x" * 1001}):
            self.assertEqual(self.reject(data).status_code, 400)
        self.enquiry.refresh_from_db()
        self.assertEqual(self.enquiry.status, "new")

    def test_rejection_saves_reason_without_creating_student_and_cannot_be_approved(self):
        response = self.reject({"reason": "  Duplicate registration  "})
        self.assertEqual(response.status_code, 200)
        self.enquiry.refresh_from_db()
        self.assertEqual(self.enquiry.status, "rejected")
        self.assertEqual(self.enquiry.rejection_reason, "Duplicate registration")
        self.assertFalse(Student.objects.filter(registration=self.enquiry).exists())
        self.assertEqual(self.reject({"reason": "Changed"}).status_code, 409)
        branch = Branch.objects.create(code="VCH", name="Vanchiyoor")
        request = self.factory.post("/", {"branch": branch.pk, "course": "manual"})
        force_authenticate(request, user=self.user)
        self.assertEqual(RegistrationApprovalAPIView.as_view()(request, identifier=self.enquiry.pk).status_code, 409)

    def test_only_pending_registrations_can_be_rejected(self):
        for status, message in (("closed", self.enquiry.message), ("new", "General enquiry")):
            self.enquiry.status, self.enquiry.message = status, message
            self.enquiry.save()
            self.assertEqual(self.reject({"reason": "Duplicate"}).status_code, 409)

    def test_rejection_requires_staff_permission(self):
        self.assertIn(self.reject({"reason": "Duplicate"}, authenticated=False).status_code, (401, 403))
        self.user.is_superuser = self.user.is_staff = False
        self.user.save()
        self.assertEqual(self.reject({"reason": "Duplicate"}).status_code, 403)

    def test_generic_status_update_cannot_bypass_review(self):
        from .serializers import EnquirySerializer
        serializer = EnquirySerializer(self.enquiry, data={"status": "rejected"}, partial=True)
        self.assertFalse(serializer.is_valid())
