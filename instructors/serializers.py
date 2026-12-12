from rest_framework import serializers

from common.serializers import BranchFilterSerializer

from .models import Instructor


class InstructorSerializer(serializers.ModelSerializer):
    def get_fields(self):
        from accounts.roles import staff_role
        fields = super().get_fields()
        request = self.context.get("request")
        if request and staff_role(request.user) == "instructor":
            return {name: field for name, field in fields.items() if name in ("id", "code", "name", "branch", "status")}
        return fields

    class Meta:
        model = Instructor
        fields = (
            "id", "code", "name", "mobile", "emergency_contact_number", "email", "address",
            "branch", "experience_years", "licence_number", "licence_valid_until", "joined_on", "status",
        )


class InstructorFilters(BranchFilterSerializer):
    status = serializers.ChoiceField(choices=Instructor.Status.choices, required=False)
