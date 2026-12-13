from calendar import monthrange
from datetime import timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from branches.models import Branch
from instructors.models import Instructor
from lessons.models import Lesson
from students.models import Student

from .models import Attendance
from .serializers import AttendanceMark, AttendanceQuery, TrainingPlanUpdate

PEOPLE = {
    "students": (Student, "student", "enrolled_on"),
    "instructors": (Instructor, "instructor", "joined_on"),
}


def lesson_marks(person_ids, start, end):
    lessons = Lesson.objects.filter(
        Q(student_id__in=person_ids) | Q(students__pk__in=person_ids) | Q(student_attendance__student_id__in=person_ids),
        starts_at__date__range=(start, end),
    ).distinct().prefetch_related("students", "student_attendance")
    marks = {}
    requested = set(person_ids)
    for lesson in lessons:
        ids = {person.pk for person in lesson.students.all()} | {lesson.student_id} | {mark.student_id for mark in lesson.student_attendance.all()}
        for person_id in ids & requested:
            status = lesson.attendance_for(person_id)
            if status == Lesson.Attendance.SCHEDULED:
                continue
            status = Attendance.Status.PRESENT if status == Lesson.Attendance.LATE else status
            key = (person_id, timezone.localdate(lesson.starts_at))
            if status == Attendance.Status.PRESENT or key not in marks:
                marks[key] = status
    return marks


def training_totals(people):
    now = timezone.now()
    ids = {person.pk for person in people}
    totals = {person.pk: {"planned": person.planned_classes, "completed": 0, "upcoming": 0, "absent": 0, "awaiting_mark": 0} for person in people}
    lessons = Lesson.objects.filter(Q(student_id__in=ids) | Q(students__pk__in=ids) | Q(student_attendance__student_id__in=ids)).distinct().prefetch_related("students", "student_attendance")
    for lesson in lessons:
        members = ({person.pk for person in lesson.students.all()} | {lesson.student_id} | {mark.student_id for mark in lesson.student_attendance.all()}) & ids
        for person_id in members:
            row = totals[person_id]
            attendance = lesson.attendance_for(person_id)
            if lesson.starts_at <= now and attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE):
                row["completed"] += 1
            elif lesson.starts_at <= now and attendance == Lesson.Attendance.ABSENT:
                row["absent"] += 1
            elif attendance == Lesson.Attendance.SCHEDULED:
                row["upcoming" if lesson.starts_at + timedelta(minutes=Lesson.DURATION_MINUTES) > now else "awaiting_mark"] += 1
    for row in totals.values():
        row["remaining"] = max(row["planned"] - row["completed"], 0) if row["planned"] is not None else None
        row["progress"] = min(round(row["completed"] * 100 / row["planned"]), 100) if row["planned"] else None
    return totals


class AttendanceAPIView(APIView):
    def get(self, request):
        query = AttendanceQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        selected_date = filters["date"]
        branch = filters.get("branch")
        branch_active = filters.get("branch_active")
        model, role, joined_field = PEOPLE[filters["kind"]]
        role_id = f"{role}_id"

        start = end = selected_date
        if filters["period"] == "month":
            start = selected_date.replace(day=1)
            end = selected_date.replace(day=monthrange(selected_date.year, selected_date.month)[1])
        days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]

        entries = Attendance.objects.filter(date__range=(start, end), **{f"{role}__isnull": False})
        people = model.objects.filter(**{f"{joined_field}__lte": end})
        if branch_active is not None:
            allowed_branches = set(Branch.objects.filter(is_active=branch_active).values_list("pk", flat=True))
            marked_people = entries.filter(branch_id__in=allowed_branches).values(role_id)
            people = people.filter(branch_id__in=allowed_branches) | people.filter(pk__in=marked_people)
        else:
            allowed_branches = None
        if branch:
            recorded_people = entries.filter(branch_id=branch).values(role_id)
            people = (people.filter(branch_id=branch) | people.filter(pk__in=recorded_people))
        people = list(people.select_related("branch").order_by("branch_id", "name", "pk"))
        ids = [person.pk for person in people]
        recorded = {
            (person_id, day): (branch_id, status)
            for person_id, day, branch_id, status in entries.filter(**{f"{role_id}__in": ids})
            .values_list(role_id, "date", "branch_id", "status")
        }
        inferred = lesson_marks(ids, start, end) if role == "student" else {}

        training = training_totals(people) if role == "student" else {}
        rows = []
        for person in people:
            marks = {}
            branches = {}
            for day in days:
                if day < getattr(person, joined_field):
                    continue
                current_branch, status = recorded.get(
                    (person.pk, day), (person.branch_id, inferred.get((person.pk, day))),
                )
                if (not branch or current_branch == branch) and (
                    allowed_branches is None or current_branch in allowed_branches
                ):
                    branches[day.isoformat()] = current_branch
                    if status is not None:
                        marks[day.isoformat()] = status
            if branches:
                rows.append({
                    "id": person.pk, "code": person.code, "name": person.name,
                    "branch": branches.get(selected_date.isoformat(), next(iter(branches.values()))),
                    "marks": marks,
                    **({"training": training[person.pk]} if role == "student" else {}),
                })
        return Response({"date": selected_date, "today": timezone.localdate(), "days": days, "rows": rows})

    def post(self, request):
        if request.data.get("action") == "training-plan":
            plan = TrainingPlanUpdate(data=request.data)
            plan.is_valid(raise_exception=True)
            person = get_object_or_404(Student, pk=plan.validated_data["person"])
            person.planned_classes = plan.validated_data["planned_classes"]
            person.save(update_fields=["planned_classes"])
            return Response({"person": person.pk, "planned_classes": person.planned_classes})
        mark = AttendanceMark(data=request.data)
        mark.is_valid(raise_exception=True)
        values = mark.validated_data
        model, role, joined_field = PEOPLE[values["kind"]]
        person = get_object_or_404(model, pk=values["person"])
        if values["date"] < getattr(person, joined_field):
            raise ValidationError({"date": "Attendance cannot be marked before the joining date."})
        record, _ = Attendance.objects.update_or_create(
            **{role: person}, date=values["date"],
            defaults={"status": values["status"]},
            create_defaults={"branch_id": person.branch_id, "status": values["status"]},
        )
        return Response({"date": record.date, "status": record.status})
