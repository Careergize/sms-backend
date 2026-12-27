from accounts.scope import scope_queryset, validate_scope
from accounts.roles import staff_role
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import Student, StudentMessage


class StudentMessageSerializer(serializers.ModelSerializer):
    student = serializers.PrimaryKeyRelatedField(queryset=Student.objects.filter(branch__is_active=True))
    student_name = serializers.CharField(source="student.name", read_only=True)
    student_code = serializers.CharField(source="student.code", read_only=True)
    title = serializers.CharField(max_length=120, allow_blank=False)
    body = serializers.CharField(max_length=1000, allow_blank=False)

    class Meta:
        model = StudentMessage
        fields = ("id", "student", "student_name", "student_code", "title", "body", "sender_name", "sender_role", "created_at", "read_at")
        read_only_fields = ("id", "sender_name", "sender_role", "created_at", "read_at")


class StudentMessageCollectionAPIView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "student_messages"

    def get(self, request):
        messages = scope_queryset(StudentMessage.objects.select_related("student"), request)
        if staff_role(request.user) != "manager":
            messages = messages.filter(sender=request.user)
        return Response(StudentMessageSerializer(messages[:100], many=True).data, headers={"Cache-Control": "no-store"})

    def post(self, request):
        serializer = StudentMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validate_scope(serializer.validated_data, request)
        serializer.save(sender=request.user, sender_name=(request.user.get_full_name() or request.user.get_username())[:150], sender_role=staff_role(request.user))
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})
