from datetime import date

from django.utils import timezone
from rest_framework import serializers

from .models import Enquiry


class EnquirySerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        if "status" in attrs and attrs["status"] != getattr(self.instance, "status", None):
            message = attrs.get("message", getattr(self.instance, "message", ""))
            if message.startswith("Student registration request\n") or attrs["status"] == Enquiry.Status.REJECTED:
                raise serializers.ValidationError("Use the registration approval or rejection action to review registrations.")
        return attrs

    class Meta:
        model = Enquiry
        fields = (
            "id", "name", "phone", "email", "programme", "message",
            "status", "created_at", "rejection_reason",
        )
        read_only_fields = ("rejection_reason",)


class EnquiryFilters(serializers.Serializer):
    status = serializers.ChoiceField(choices=Enquiry.Status.choices, required=False)


def registration_birth_date(message):
    lines = message.splitlines()
    label = "Date of birth: "
    if not lines or lines[0] != "Student registration request":
        raise serializers.ValidationError("Enter a valid date of birth.")
    date_lines = [line for line in lines[1:3] if line.startswith(label)]
    if len(date_lines) != 1:
        raise serializers.ValidationError("Enter a valid date of birth.")
    try:
        birth_date = date.fromisoformat(date_lines[0].removeprefix(label))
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
