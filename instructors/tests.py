from datetime import date

from django.test import TestCase

from branches.models import Branch
from .models import Instructor
from .serializers import InstructorSerializer


class InstructorEmergencyContactTests(TestCase):
    def test_existing_instructor_can_save_and_clear_emergency_contact(self):
        branch = Branch.objects.create(code="VCH", name="Vanchiyoor")
        instructor = Instructor.objects.create(code="demo", name="Demo Instructor", mobile="9000000000",
            email="demo@example.com", address="Demo address", branch=branch, experience_years=5,
            licence_number="DEMO-LICENCE", licence_valid_until=date(2030, 12, 31), joined_on=date.today())
        self.assertEqual(instructor.emergency_contact_number, "")
        for number in ("+919000000001", ""):
            serializer = InstructorSerializer(instructor, data={"emergency_contact_number": number}, partial=True)
            self.assertTrue(serializer.is_valid(), serializer.errors)
            serializer.save()
            instructor.refresh_from_db()
            self.assertEqual(InstructorSerializer(instructor).data["emergency_contact_number"], number)
