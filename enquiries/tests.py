from datetime import date

from django.test import SimpleTestCase
from rest_framework import serializers

from .serializers import registration_birth_date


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
