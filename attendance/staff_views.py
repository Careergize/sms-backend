from calendar import monthrange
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
        if request.query_params.get("report") == "reception" and role != "manager":
            raise PermissionDenied("Reception attendance reports are available to managers only.")
        if role == "manager":
            if request.query_params.get("report") == "reception":
                period = request.query_params.get("period", "day")
                if period not in ("day", "month", "range"):
                    raise ValidationError({"period": "Choose day, month or range."})
                try:
                    selected = datetime.strptime(request.query_params.get("date", today.isoformat()), "%Y-%m-%d").date()
                except ValueError:
                    raise ValidationError({"date": "Enter a valid date."})
                start = selected.replace(day=1) if period == "month" else selected
                end = selected.replace(day=monthrange(selected.year, selected.month)[1]) if period == "month" else selected
                if period == "range":
                    try:
                        start = datetime.strptime(request.query_params["start"], "%Y-%m-%d").date()
                        end = datetime.strptime(request.query_params["end"], "%Y-%m-%d").date()
                    except (KeyError, ValueError):
                        raise ValidationError({"date": "Enter valid start and end dates."})
                    if start > end or (end - start).days > 365:
                        raise ValidationError({"date": "Choose a range of up to 366 days."})
                branch = request.query_params.get("branch")
                User = get_user_model()
                users = User.objects.filter(is_active=True, is_staff=True, groups__name__iexact="Reception")
                assignments = StaffBranch.objects.filter(user__in=users, branch__is_active=True).select_related("branch", "user")
                if branch:
                    assignments = assignments.filter(branch_id=branch)
                assignments = list(assignments)
                user_ids = [item.user_id for item in assignments]
                records = StaffAttendance.objects.filter(user_id__in=user_ids, date__range=(start, end)).select_related("user", "branch")
                by_day = {(item.user_id, item.date): item for item in records}
                days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
                rows = [{"id": assignment.user_id, "code": assignment.user.username,
                         "name": (" ".join(part for part in (assignment.user.first_name, assignment.user.last_name) if part).strip() or assignment.user.username),
                         "branch": assignment.branch_id,
                         "marks": {day.isoformat(): {"kind": by_day[(assignment.user_id, day)].kind,
                                                     "state": by_day[(assignment.user_id, day)].state,
                                                     "reason": by_day[(assignment.user_id, day)].reason,
                                                     "rejection_reason": by_day[(assignment.user_id, day)].rejection_reason}
                                   for day in days if (assignment.user_id, day) in by_day}}
                        for assignment in assignments]
                return Response({"today": today, "days": [day.isoformat() for day in days], "rows": rows}, headers={"Cache-Control": "no-store"})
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
