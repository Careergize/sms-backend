from datetime import date

from django.utils import timezone
from rest_framework import serializers

from .models import Enquiry


class EnquirySerializer(serializers.ModelSerializer):
    class Meta:
        model = Enquiry
        fields = (
            "id", "name", "phone", "email", "programme", "message",
            "status", "created_at",
        )


class EnquiryFilters(serializers.Serializer):
    status = serializers.ChoiceField(choices=Enquiry.Status.choices, required=False)


def registration_birth_date(message):
    lines = message.splitlines()
    label = "Date of birth: "
    if len(lines) < 3 or lines[0] != "Student registration request" or not lines[2].startswith(label):
        raise serializers.ValidationError("Enter a valid date of birth.")
    try:
        birth_date = date.fromisoformat(lines[2].removeprefix(label))
    except ValueError:
        raise serializers.ValidationError("Enter a valid date of birth.") from None
    today = timezone.localdate()
    if (birth_date.year + 18, birth_date.month, birth_date.day) > (today.year, today.month, today.day):
        raise serializers.ValidationError("You must be at least 18 years old to register.")
    return birth_date

class PublicEnquirySerializer(serializers.ModelSerializer):
    def validate_message(self, message):
        if message.splitlines()[:1] == ["Student registration request"]:
            registration_birth_date(message)
        return message

    class Meta:
        model = Enquiry
        fields = ("name", "phone", "email", "programme", "message")
