from django.utils import timezone
from rest_framework import serializers
from students.courses import CAR_COURSES

from common.serializers import BranchFilterSerializer

from .models import Attendance

KINDS = ("students", "instructors")


class AttendanceQuery(BranchFilterSerializer):
    kind = serializers.ChoiceField(choices=KINDS, default="students")
    period = serializers.ChoiceField(choices=("day", "month", "range"), default="day")
    date = serializers.DateField(default=timezone.localdate)
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs['period'] == 'range':
            if not attrs.get('start') or not attrs.get('end') or attrs['start'] > attrs['end'] or (attrs['end'] - attrs['start']).days > 365:
                raise serializers.ValidationError('Choose a valid date range of up to 366 days.')
        return attrs


class AttendanceMark(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KINDS)
    person = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    date = serializers.DateField()
    status = serializers.ChoiceField(choices=Attendance.Status.choices)

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Attendance can only be marked for today or an earlier date.")
        return value


class TrainingPlanUpdate(serializers.Serializer):
    action = serializers.ChoiceField(choices=("training-plan",))
    person = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    planned_classes = serializers.IntegerField(min_value=1, max_value=32767, allow_null=True, required=False)
    course_plans = serializers.DictField(child=serializers.IntegerField(min_value=1, max_value=32767, allow_null=True), required=False)
    class_type_plans = serializers.DictField(required=False)

    def validate(self, attrs):
        if ("planned_classes" in attrs) == ("course_plans" in attrs):
            raise serializers.ValidationError("Supply either a total plan or course plans.")
        if "class_type_plans" in attrs:
            if "course_plans" not in attrs:
                raise serializers.ValidationError("Class type plans require course plans.")
            for code, split in attrs["class_type_plans"].items():
                if code not in CAR_COURSES or not isinstance(split, dict) or set(split) != {"road", "h"}:
                    raise serializers.ValidationError("Enter Road and H class plans for car courses.")
                if any(type(value) is not int or not 0 <= value <= 32767 for value in split.values()):
                    raise serializers.ValidationError("Class counts must be non-negative whole numbers.")
                total = sum(split.values())
                if not 1 <= total <= 32767 or attrs["course_plans"].get(code) != total:
                    raise serializers.ValidationError("Road and H class counts must add up to the course total.")
        return attrs
