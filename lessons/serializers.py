from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers

from common.serializers import BranchFilterSerializer

from .models import Lesson


class LessonSerializer(serializers.ModelSerializer):
    learner_count = serializers.IntegerField(min_value=1, max_value=32767, required=False)
    student_name = serializers.CharField(source="student.name", read_only=True)
    instructor_name = serializers.CharField(source="instructor.name", read_only=True)
    branch = serializers.CharField(source="student.branch_id", read_only=True)
    duration_minutes = serializers.SerializerMethodField()
    vehicle_registration = serializers.CharField(source="vehicle_reservation.vehicle.registration", read_only=True, default=None)

    def get_duration_minutes(self, lesson):
        return Lesson.DURATION_MINUTES

    def validate_starts_at(self, value):
        if value.minute or value.second or value.microsecond:
            raise serializers.ValidationError("Lessons must start on the hour in Asia/Kolkata.")
        if (self.instance is None or value != self.instance.starts_at) and timezone.localdate(value) < timezone.localdate():
            raise serializers.ValidationError("Choose today or a future date for the lesson.")
        return value

    def validate(self, attrs):
        attendance = attrs.get("attendance")
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        if attendance and attendance != Lesson.Attendance.SCHEDULED and starts_at and starts_at > timezone.now():
            raise serializers.ValidationError({"attendance": "Attendance can be marked once the lesson has started."})
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        Lesson.objects.filter(pk=instance.pk).update(starts_at=F("starts_at"))
        instance = Lesson.objects.get(pk=instance.pk)
        changed = any(getattr(instance, field) != validated_data[field] for field in (
            "student", "instructor", "starts_at",
        ) if field in validated_data)
        reservation = getattr(instance, "vehicle_reservation", None)
        result = super().update(instance, validated_data)
        if changed and reservation:
            from vehicles.services import save_reservation
            save_reservation({"lesson": result}, instance=reservation)
        return result

    class Meta:
        model = Lesson
        fields = (
            "id", "student", "student_name", "instructor", "instructor_name", "branch",
            "starts_at", "duration_minutes", "attendance", "vehicle_registration", "route", "learner_count",
        )


class LessonFilters(BranchFilterSerializer):
    attendance = serializers.ChoiceField(choices=Lesson.Attendance.choices, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if "date_from" in attrs and "date_to" in attrs and attrs["date_from"] > attrs["date_to"]:
            raise serializers.ValidationError("date_to must be on or after date_from.")
        return attrs
