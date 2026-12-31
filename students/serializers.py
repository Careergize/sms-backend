from django.db.models import Q
from django.db import transaction
from decimal import Decimal
from django.utils import timezone

from rest_framework import serializers

from common.serializers import BranchFilterSerializer
from lessons.serializers import LessonSerializer

from .models import Student, FeePaymentProof, LicenceRecord
from .courses import assign_courses


class StudentSerializer(serializers.ModelSerializer):
    def get_fields(self):
        from accounts.roles import staff_role
        fields = super().get_fields()
        request = self.context.get("request")
        role = staff_role(request.user) if request else "manager"
        if role != "manager":
            for name in ("total_fee", "amount_paid", "payment", "pending_amount", "payment_proofs"):
                fields.pop(name, None)
        if role == "instructor":
            fields = {name: field for name, field in fields.items() if name in ("id", "code", "name", "branch", "course", "courses", "status")}
        return fields

    planned_classes = serializers.IntegerField(min_value=1, max_value=32767, required=False, allow_null=True)
    course = serializers.ChoiceField(choices=Student.Course.choices, required=False)
    courses = serializers.ListField(child=serializers.ChoiceField(choices=Student.Course.choices), required=False, allow_empty=False, max_length=len(Student.Course.values))
    birth_date = serializers.DateField(required=False, allow_null=True)
    total_fee = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal(0), required=False, allow_null=True)
    amount_paid = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal(0), required=False, allow_null=True)

    class Meta:
        model = Student
        fields = (
            "id", "code", "registration", "name", "branch", "course", "courses", "status",
            "payment", "enrolled_on", "phone", "guardian_name", "guardian_phone",
            "emergency_contact_name", "emergency_contact_phone", "emergency_contact_relationship",
            "parivahan_application_number", "birth_date",
            "instructor", "total_fee", "amount_paid", "planned_classes",
        )
        read_only_fields = ("registration",)

    def validate_birth_date(self, value):
        if value and value > timezone.localdate():
            raise serializers.ValidationError("Date of birth cannot be in the future.")
        return value

    def validate(self, attrs):
        assign_courses(attrs, self.instance)
        if "planned_classes" in attrs and self.instance and (self.instance.course_plans or len(self.instance.course_codes) > 1):
            raise serializers.ValidationError({"planned_classes": "Edit course plans in Attendance."})
        fee = attrs.get("total_fee", getattr(self.instance, "total_fee", None))
        paid = attrs.get("amount_paid", getattr(self.instance, "amount_paid", None))
        if (fee is None) != (paid is None):
            raise serializers.ValidationError({"amount_paid": "Enter both the total fee and the amount paid, or leave both blank."})
        if fee is not None:
            if paid > fee:
                raise serializers.ValidationError({"amount_paid": "The amount paid cannot exceed the total fee."})
            attrs["payment"] = Student.Payment.PAID if paid == fee else Student.Payment.UNPAID
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["courses"] = instance.course_codes
        return data

    @transaction.atomic
    def update(self, instance, validated_data):
        previous = instance.parivahan_application_number
        student = super().update(instance, validated_data)
        if "parivahan_application_number" in validated_data and student.parivahan_application_number != previous:
            LicenceRecord.objects.filter(student=student, ll_application__in=("", previous)).update(
                ll_application=student.parivahan_application_number
            )
        return student


class StudentDetailSerializer(StudentSerializer):
    payment_proofs = serializers.SerializerMethodField()
    pending_amount = serializers.SerializerMethodField()
    instructor_name = serializers.CharField(source="instructor.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    branch_area = serializers.CharField(source="branch.area", read_only=True)
    lessons = serializers.SerializerMethodField()

    class Meta(StudentSerializer.Meta):
        fields = StudentSerializer.Meta.fields + ("pending_amount", "instructor_name", "branch_name", "branch_area", "lessons", "payment_proofs")

    def get_payment_proofs(self, student):
        return list(student.fee_proofs.values("id", "amount", "reference", "created_at", "review_status", "review_note"))

    def get_pending_amount(self, student):
        if student.total_fee is not None and student.amount_paid is not None:
            return str(student.total_fee - student.amount_paid)
        return None

    def get_lessons(self, student):
        from lessons.models import Lesson
        lessons = Lesson.objects.filter(Q(student=student) | Q(students=student) | Q(student_attendance__student=student)).distinct().select_related("instructor", "student", "vehicle_reservation__vehicle").prefetch_related("students", "student_attendance__student", "availability_responses")
        from accounts.scope import scope_queryset
        lessons = scope_queryset(lessons, self.context.get("request"))
        data = LessonSerializer(lessons, many=True, context=self.context).data
        for item, lesson in zip(data, lessons):
            item["attendance"] = lesson.attendance_for(student.pk)
        return data


class StudentFilters(BranchFilterSerializer):
    payment = serializers.ChoiceField(choices=Student.Payment.choices, required=False)
    status = serializers.ChoiceField(choices=Student.Status.choices, required=False)


class FeePaymentProofEditSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'), required=False)
    payment_method = serializers.ChoiceField(choices=("office", "online"), write_only=True, required=False)

    def validate(self, attrs):
        method = attrs.pop("payment_method", None)
        if method:
            prefix = "[Office payment] "
            reference = attrs.get("reference", self.instance.reference)
            if reference.startswith(prefix):
                reference = reference[len(prefix):]
            reference = (prefix if method == "office" else "") + reference.strip()
            if len(reference) > 100:
                raise serializers.ValidationError({"reference": "The receipt or transaction reference is too long for this payment method."})
            attrs["reference"] = reference
        if not attrs:
            raise serializers.ValidationError("Enter the payment details to update.")
        return attrs

    class Meta:
        model = FeePaymentProof
        fields = ("id", "amount", "reference", "payment_method")
        read_only_fields = ("id",)
