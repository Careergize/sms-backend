from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffBranch
from accounts.roles import staff_role
from branches.models import Branch
from .models import StaffAttendance


def row_data(record):
    user = record.user
    name = " ".join(part for part in (user.first_name, user.last_name) if part).strip() or user.username
    return {"id": record.pk, "name": name, "username": user.username, "role": staff_role(user),
            "branch": record.branch.name, "date": record.date, "kind": record.kind, "state": record.state,
            "reason": record.reason, "rejection_reason": record.rejection_reason}


class StaffAttendanceAPIView(APIView):
    def get(self, request):
        role = staff_role(request.user)
        today = timezone.localdate()
        if role == "manager":
            pending = StaffAttendance.objects.filter(state=StaffAttendance.State.PENDING).select_related("user", "branch")
            return Response({"today": today, "pending": [row_data(item) for item in pending],
                             "pending_count": pending.count()}, headers={"Cache-Control": "no-store"})
        branch_id = StaffBranch.objects.filter(user=request.user, branch__is_active=True).values_list("branch_id", flat=True).first()
        if not branch_id:
            return Response({"today": today, "branch": None, "branch_required": True, "records": []}, headers={"Cache-Control": "no-store"})
        recent = StaffAttendance.objects.filter(user=request.user, date__gte=today - timedelta(days=14)).select_related("branch")
        return Response({"today": today, "branch": Branch.objects.filter(pk=branch_id).values_list("name", flat=True).first(),
                         "records": [row_data(item) for item in recent]}, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def post(self, request):
        role = staff_role(request.user)
        action = request.data.get("action")
        if role == "manager":
            if action not in ("approve", "reject"):
                raise ValidationError({"action": "Choose approve or reject for a staff request."})
            try:
                record_id = int(request.data.get("id"))
            except (TypeError, ValueError):
                raise ValidationError({"id": "Select a staff attendance request."})
            record = get_object_or_404(StaffAttendance.objects.select_for_update(), pk=record_id, state=StaffAttendance.State.PENDING)
            reason = str(request.data.get("reason", "")).strip()[:500]
            if action == "reject" and not reason:
                raise ValidationError({"reason": "Enter a reason for rejecting this request."})
            record.state = StaffAttendance.State.APPROVED if action == "approve" else StaffAttendance.State.REJECTED
            record.reviewed_by = request.user
            record.reviewed_at = timezone.now()
            record.rejection_reason = reason if action == "reject" else ""
            record.save(update_fields=("state", "reviewed_by", "reviewed_at", "rejection_reason"))
            return Response(row_data(record))

        if role not in ("reception", "instructor"):
            raise PermissionDenied("Only reception and instructors can record their staff attendance.")
        branch_id = StaffBranch.objects.filter(user=request.user, branch__is_active=True).values_list("branch_id", flat=True).first()
        if not branch_id:
            raise PermissionDenied("Ask your manager to assign an active branch to your staff account.")
        try:
            marked_date = datetime.strptime(str(request.data.get("date", "")), "%Y-%m-%d").date()
        except ValueError:
            raise ValidationError({"date": "Enter a valid date."})
        today = timezone.localdate()
        if marked_date > today:
            raise ValidationError({"date": "Attendance cannot be marked for a future date."})
        kind = request.data.get("kind")
        if kind not in StaffAttendance.Kind.values:
            raise ValidationError({"kind": "Choose present or leave."})
        reason = str(request.data.get("reason", "")).strip()[:500]
        is_past = marked_date < today
        if is_past and not reason:
            raise ValidationError({"reason": "Explain why you need to record a previous day."})
        existing = StaffAttendance.objects.filter(user=request.user, date=marked_date).first()
        if existing and existing.state == StaffAttendance.State.PENDING:
            raise ValidationError({"date": "A request for this date is already waiting for admin approval."})
        if existing and existing.state == StaffAttendance.State.APPROVED:
            raise ValidationError({"date": "Attendance has already been recorded for this date."})
        record, _ = StaffAttendance.objects.update_or_create(
            user=request.user, date=marked_date,
            defaults={"branch_id": branch_id, "kind": kind,
                      "state": StaffAttendance.State.PENDING if is_past else StaffAttendance.State.APPROVED,
                      "reason": reason, "rejection_reason": "", "reviewed_by": None, "reviewed_at": None},
        )
        return Response(row_data(record), status=status.HTTP_201_CREATED)
