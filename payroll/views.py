from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import StaffBranch
from accounts.roles import staff_role
from branches.models import Branch
from instructors.models import Instructor
from .models import PayrollProfile, PayrollPayment


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollProfile
        fields = ("id", "instructor", "reception", "branch", "monthly_salary", "frequency", "active")

    def validate(self, data):
        if bool(data.get("instructor")) == bool(data.get("reception")):
            raise serializers.ValidationError("Select exactly one instructor or reception user.")
        if data.get("reception") and staff_role(data["reception"]) != "reception":
            raise serializers.ValidationError("Select a reception user.")
        if data["monthly_salary"] < 0:
            raise serializers.ValidationError("Salary cannot be negative.")
        return data


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollPayment
        fields = ("id", "profile", "branch", "amount", "paid_on", "period_start", "period_end", "reference", "notes")
        read_only_fields = ("branch",)

    def validate(self, data):
        if data["amount"] <= 0 or data["period_start"] > data["period_end"]:
            raise serializers.ValidationError("Enter a positive amount and a valid pay period.")
        return data


def profile_data(profile):
    user = profile.reception
    name = profile.instructor.name if profile.instructor_id else (" ".join(filter(None, [user.first_name, user.last_name])) or user.username)
    return {**ProfileSerializer(profile).data, "name": name, "role": "Instructor" if profile.instructor_id else "Reception"}


class PayrollAPIView(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if staff_role(request.user) != "manager":
            raise PermissionDenied()

    def get(self, request):
        profiles = PayrollProfile.objects.select_related("instructor", "reception")
        payments = PayrollPayment.objects.select_related("profile__instructor", "profile__reception")
        branch = request.query_params.get("branch")
        if branch:
            profiles = profiles.filter(branch_id=branch)
            payments = payments.filter(branch_id=branch)
        assigned_i = set(PayrollProfile.objects.values_list("instructor_id", flat=True))
        assigned_r = set(PayrollProfile.objects.values_list("reception_id", flat=True))
        instructors = [{"id": p.pk, "name": p.name, "branch": p.branch_id} for p in Instructor.objects.exclude(pk__in=assigned_i).exclude(status="inactive")]
        reception = [{"id": a.user_id, "name": a.user.get_full_name() or a.user.username, "branch": a.branch_id}
                     for a in StaffBranch.objects.filter(user__is_active=True, user__groups__name="Reception").exclude(user_id__in=assigned_r).select_related("user")]
        return Response({"profiles": [profile_data(p) for p in profiles],
                         "payments": [{**PaymentSerializer(p).data, "name": profile_data(p.profile)["name"]} for p in payments.order_by("-paid_on", "-id")],
                         "available": {"instructors": instructors, "reception": reception}}, headers={"Cache-Control": "no-store"})

    def post(self, request):
        action = request.data.get("action")
        if action == "profile":
            instance = PayrollProfile.objects.filter(pk=request.data.get("id")).first() if request.data.get("id") else None
            if request.data.get("id") and not instance:
                return Response({"error": "Profile not found."}, status=404)
            serializer = ProfileSerializer(instance, data={k: v for k, v in request.data.items() if k not in ("action", "id")})
            serializer.is_valid(raise_exception=True)
            serializer.save()
        elif action == "payment":
            serializer = PaymentSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            serializer.save(branch=serializer.validated_data["profile"].branch, recorded_by=request.user)
        else:
            return Response({"error": "Choose a payroll action."}, status=400)
        return Response(serializer.data, status=201)
