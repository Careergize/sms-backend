from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from students.models import Student
from vehicles.models import FuelEntry, Maintenance
from vehicles.fuel import expense
from .models import StaffBranch


class ReceptionFinanceAPIView(APIView):
    @transaction.atomic
    def patch(self, request):
        assignment = StaffBranch.objects.select_related("branch").filter(user=request.user, branch__is_active=True).first()
        if not assignment:
            raise PermissionDenied("Ask your manager to assign an active branch.")
        class FeeUpdateSerializer(serializers.Serializer):
            student = serializers.IntegerField(min_value=1)
            total_fee = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal(0))
            amount_paid = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal(0))

            def validate(self, attrs):
                if attrs["amount_paid"] > attrs["total_fee"]:
                    raise serializers.ValidationError({"amount_paid": "Amount paid cannot exceed the total fee."})
                return attrs

        fields = FeeUpdateSerializer(data=request.data)
        fields.is_valid(raise_exception=True)
        values = fields.validated_data
        student = get_object_or_404(Student.objects.select_for_update().filter(branch=assignment.branch), pk=values["student"])
        student.total_fee = values["total_fee"]
        student.amount_paid = values["amount_paid"]
        student.payment = Student.Payment.PAID if student.amount_paid == student.total_fee else Student.Payment.UNPAID
        student.save(update_fields=["total_fee", "amount_paid", "payment"])
        return Response({"id": student.pk, "total_fee": student.total_fee, "amount_paid": student.amount_paid},
                        headers={"Cache-Control": "no-store"})

    def get(self, request):
        assignment = StaffBranch.objects.select_related("branch").filter(user=request.user, branch__is_active=True).first()
        if not assignment:
            raise PermissionDenied("Ask your manager to assign an active branch to your staff account before opening Finance.")
        branch = assignment.branch
        # Scope on the server. Browser filters and submitted branch IDs never select the scope.
        if request.query_params.get("branch") not in (None, "", branch.pk):
            raise PermissionDenied("Finance is available only for your assigned branch.")
        students = list(Student.objects.filter(branch=branch).values("id", "code", "name", "total_fee", "amount_paid"))
        fuel = [{"id": item.pk, "date": item.filled_on, "vehicle": item.vehicle.registration,
                 "category": "Fuel", "cost": expense(item)}
                for item in FuelEntry.objects.filter(branch=branch).select_related("vehicle")]
        maintenance = [{"id": item.pk, "date": item.completed_on or item.scheduled_on, "vehicle": item.vehicle.registration,
                        "category": "Maintenance", "cost": item.cost}
                       for item in Maintenance.objects.filter(vehicle__branch=branch).select_related("vehicle")]
        return Response({"branch": {"id": branch.pk, "name": branch.name}, "students": students,
                         "expenses": fuel + maintenance}, headers={"Cache-Control": "no-store"})
