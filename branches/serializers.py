from rest_framework import serializers
from django.core.validators import RegexValidator

from common.serializers import QueryBooleanField

from .models import Branch


class BranchSerializer(serializers.ModelSerializer):
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20, validators=[RegexValidator(r"^\+?[0-9]{7,15}$", "Enter 7-15 digits with an optional leading +.")])
    whatsapp = serializers.CharField(required=False, allow_blank=True, max_length=20, validators=[RegexValidator(r"^\+?[0-9]{7,15}$", "Enter 7-15 digits with an optional leading +.")])

    def validate_code(self, value):
        if self.instance is not None and value != self.instance.code:
            raise serializers.ValidationError("The branch code cannot be changed.")
        return value

    class Meta:
        model = Branch
        fields = (
            "code", "name", "area", "address", "phone", "whatsapp", "map_query", "contact_via", "is_active",
        )


class BranchFilters(serializers.Serializer):
    is_active = QueryBooleanField(required=False)
