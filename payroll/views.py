from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts.models import StaffBranch
from accounts.roles import staff_role
from branches.models import Branch
from instructors.models import Instructor
from .models import PayrollProfile, PayrollPayment, PayrollMonth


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
        fields = ("id", "profile", "branch", "kind", "amount", "paid_on", "period_start", "period_end", "reference", "notes")
        read_only_fields = ("branch",)

    def validate(self, data):
        if data["amount"] <= 0 or data["period_start"] > data["period_end"]:
            raise serializers.ValidationError("Enter a positive amount and a valid pay period.")
        if data["period_start"].replace(day=1) != data["period_end"].replace(day=1):
            raise serializers.ValidationError("Record separate payments for each salary month.")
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
        month_param = request.query_params.get("month")
        try:
            month = date.fromisoformat(month_param + "-01") if month_param else timezone.localdate().replace(day=1)
        except ValueError:
            raise serializers.ValidationError({"month": "Use YYYY-MM."}) from None
        monthly_payments = PayrollPayment.objects.filter(period_start__year=month.year, period_start__month=month.month)
        totals = {(row["profile_id"], row["kind"]): row["total"] for row in
                  monthly_payments.values("profile_id", "kind").annotate(total=Sum("amount"))}
        salaries = dict(PayrollMonth.objects.filter(month=month).values_list("profile_id", "salary"))
        balances = {}
        if month_param:
            running = {}
            for payment in monthly_payments.select_related("profile").order_by("paid_on", "id"):
                salary = salaries.get(payment.profile_id, payment.profile.monthly_salary)
                paid = running.get(payment.profile_id, Decimal("0"))
                if payment.kind == PayrollPayment.Kind.SALARY:
                    paid += payment.amount
                running[payment.profile_id] = paid
                balances[payment.pk] = str(max(salary - paid, Decimal("0")))
        summaries = []
        for profile in profiles:
            salary = salaries.get(profile.pk, profile.monthly_salary)
            paid = totals.get((profile.pk, PayrollPayment.Kind.SALARY), Decimal("0"))
            incentive = totals.get((profile.pk, PayrollPayment.Kind.INCENTIVE), Decimal("0"))
            summaries.append({"profile": profile.pk, "name": profile_data(profile)["name"],
                              "branch": profile.branch_id, "active": profile.active,
                              "salary": str(salary), "salary_paid": str(paid),
                              "balance": str(max(salary - paid, Decimal("0"))),
                              "incentives_paid": str(incentive), "total_paid": str(paid + incentive)})
        if month_param:
            payments = payments.filter(period_start__year=month.year, period_start__month=month.month)
        assigned_i = set(PayrollProfile.objects.values_list("instructor_id", flat=True))
        assigned_r = set(PayrollProfile.objects.values_list("reception_id", flat=True))
        instructors = [{"id": p.pk, "name": p.name, "branch": p.branch_id} for p in Instructor.objects.exclude(pk__in=assigned_i).exclude(status="inactive")]
        reception = [{"id": a.user_id, "name": a.user.get_full_name() or a.user.username, "branch": a.branch_id}
                     for a in StaffBranch.objects.filter(user__is_active=True, user__groups__name="Reception").exclude(user_id__in=assigned_r).select_related("user")]
        return Response({"month": month.strftime("%Y-%m"), "summaries": summaries,
                         "profiles": [profile_data(p) for p in profiles],
                         "payments": [{**PaymentSerializer(p).data, "name": profile_data(p.profile)["name"],
                                       "balance_after": balances.get(p.pk)} for p in payments.order_by("-paid_on", "-id")],
                         "available": {"instructors": instructors, "reception": reception}}, headers={"Cache-Control": "no-store"})

    @transaction.atomic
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
            data = serializer.validated_data
            profile = PayrollProfile.objects.select_for_update().get(pk=data["profile"].pk)
            month = data["period_start"].replace(day=1)
            salary_month, _ = PayrollMonth.objects.get_or_create(profile=profile, month=month, defaults={"salary": profile.monthly_salary})
            if data.get("kind", PayrollPayment.Kind.SALARY) == PayrollPayment.Kind.SALARY:
                paid = PayrollPayment.objects.filter(profile=profile, kind=PayrollPayment.Kind.SALARY,
                    period_start__year=month.year, period_start__month=month.month).aggregate(total=Sum("amount"))["total"] or Decimal("0")
                if data["amount"] > max(salary_month.salary - paid, Decimal("0")):
                    raise serializers.ValidationError({"amount": "Salary payment exceeds the remaining monthly balance. Record extra payments as incentives."})
            serializer.save(branch=profile.branch, recorded_by=request.user)
        else:
            return Response({"error": "Choose a payroll action."}, status=400)
        return Response(serializer.data, status=201)
