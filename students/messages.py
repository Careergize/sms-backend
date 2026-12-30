from accounts.scope import scope_queryset, validate_scope
from accounts.roles import staff_role
from django.db import transaction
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


class BulkStudentMessageSerializer(serializers.Serializer):
    students = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=5000)
    title = serializers.CharField(max_length=120)
    body = serializers.CharField(max_length=1000)

    def validate_students(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Select each student only once.")
        request = self.context["request"]
        students = list(scope_queryset(Student.objects.filter(branch__is_active=True, pk__in=ids), request))
        if len(students) != len(ids):
            raise serializers.ValidationError("One or more selected students are unavailable to your account.")
        return students

    @transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user
        students = validated_data.pop("students")
        StudentMessage.objects.bulk_create([
            StudentMessage(student=student, sender=user, sender_name=(user.get_full_name() or user.get_username())[:150],
                           sender_role=staff_role(user), **validated_data) for student in students
        ])
        return len(students)


class StudentMessageCollectionAPIView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "student_messages"

    def get(self, request):
        messages = scope_queryset(StudentMessage.objects.select_related("student"), request)
        if staff_role(request.user) != "manager":
            messages = messages.filter(sender=request.user)
        return Response(StudentMessageSerializer(messages[:100], many=True).data, headers={"Cache-Control": "no-store"})

    def post(self, request):
        if "students" in request.data:
            serializer = BulkStudentMessageSerializer(data=request.data, context={"request": request})
            serializer.is_valid(raise_exception=True)
            count = serializer.save()
            return Response({"sent_count": count}, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})
        serializer = StudentMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validate_scope(serializer.validated_data, request)
        serializer.save(sender=request.user, sender_name=(request.user.get_full_name() or request.user.get_username())[:150], sender_role=staff_role(request.user))
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})
