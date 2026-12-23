from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from students.models import Student
from vehicles.models import FuelEntry, Maintenance
from vehicles.fuel import expense
from .models import StaffBranch


class ReceptionFinanceAPIView(APIView):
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
