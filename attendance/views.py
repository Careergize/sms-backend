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
from lessons.models import Lesson, LessonStudentAttendance
from students.models import Student

from accounts.scope import scope_queryset, reception_branch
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


def training_totals(people, request=None):
    now = timezone.now()
    ids = {person.pk for person in people}
    def blank(planned):
        return {"planned": planned, "completed": 0, "upcoming": 0, "absent": 0, "awaiting_mark": 0, "awaiting_approval": 0}

    totals = {}
    for person in people:
        plans = {code: person.course_plans.get(code) for code in person.course_codes}
        if len(plans) == 1 and not person.course_plans:
            plans[person.course] = person.planned_classes
        total = sum(plans.values()) if all(value is not None for value in plans.values()) else person.planned_classes if not person.course_plans else None
        totals[person.pk] = {**blank(total), "courses": [
            {"course": code, "label": dict(Student.Course.choices)[code], **blank(value),
             **({"class_types": {"planned": person.class_type_plans.get(code) or
                  ({"road": 20, "h": 5} if value in (None, 25) else None),
                  "road": 0, "h": 0, "unclassified": 0}} if code in ("manual", "automatic") else {})}
            for code, value in plans.items()
        ], "unassigned": blank(None)}
    lessons = Lesson.objects.filter(Q(student_id__in=ids) | Q(students__pk__in=ids) | Q(student_attendance__student_id__in=ids)).distinct().select_related("vehicle_reservation__vehicle").prefetch_related("students", "student_attendance")
    lessons = scope_queryset(lessons, request)
    for lesson in lessons:
        members = ({person.pk for person in lesson.students.all()} | {lesson.student_id} | {mark.student_id for mark in lesson.student_attendance.all()}) & ids
        for person_id in members:
            row = totals[person_id]
            attendance = lesson.attendance_for(person_id)
            mark = next((item for item in lesson.student_attendance.all() if item.student_id == person_id), None)
            approved = mark.approved if mark else attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE)
            metric = None
            if lesson.starts_at <= now and attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE):
                metric = "completed" if approved else "awaiting_approval"
            elif lesson.starts_at <= now and attendance == Lesson.Attendance.ABSENT:
                metric = "absent"
            elif attendance == Lesson.Attendance.SCHEDULED:
                metric = "upcoming" if lesson.ends_at > now else "awaiting_mark"
            if metric:
                row[metric] += 1
                reservation = getattr(lesson, "vehicle_reservation", None)
                kind = reservation.vehicle.kind if reservation else None
                candidates = [course for course in row["courses"] if course["course"] == kind or (kind == "two-wheeler" and course["course"].startswith("two-wheeler"))]
                if mark and mark.course:
                    candidates = [course for course in row["courses"] if course["course"] == mark.course]
                if len(row["courses"]) == 1 and not kind:
                    candidates = row["courses"]
                target = candidates[0] if len(candidates) == 1 else row["unassigned"]
                target[metric] += 1
                if metric == "completed" and "class_types" in target:
                    kind = mark.class_type if mark else ""
                    target["class_types"][kind if kind in ("road", "h") else "unclassified"] += 1
    for row in totals.values():
        for part in [row, *row["courses"], row["unassigned"]]:
            part["remaining"] = max(part["planned"] - part["completed"], 0) if part["planned"] is not None else None
            part["progress"] = min(round(part["completed"] * 100 / part["planned"]), 100) if part["planned"] else None
    return totals


class AttendanceAPIView(APIView):
    def get(self, request):
        query = AttendanceQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        selected_date = filters["date"]
        branch = reception_branch(request) or filters.get("branch")
        branch_active = filters.get("branch_active")
        model, role, joined_field = PEOPLE[filters["kind"]]
        role_id = f"{role}_id"

        start = end = selected_date
        if filters["period"] == "month":
            start = selected_date.replace(day=1)
            end = selected_date.replace(day=monthrange(selected_date.year, selected_date.month)[1])
        elif filters["period"] == "range":
            start, end = filters["start"], filters["end"]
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
        people = scope_queryset(people, request)
        people = list(people.select_related("branch").order_by("branch_id", "name", "pk"))
        ids = [person.pk for person in people]
        recorded = {
            (person_id, day): (branch_id, status)
            for person_id, day, branch_id, status in entries.filter(**{f"{role_id}__in": ids})
            .values_list(role_id, "date", "branch_id", "status")
        }
        inferred = lesson_marks(ids, start, end) if role == "student" else {}

        training = training_totals(people, request) if role == "student" else {}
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
            person = get_object_or_404(scope_queryset(Student.objects.all(), request), pk=plan.validated_data["person"])
            if "course_plans" in plan.validated_data:
                values = plan.validated_data["course_plans"]
                if set(values) != set(person.course_codes):
                    raise ValidationError({"course_plans": "Set a plan for each enrolled course only."})
                if sum(value or 0 for value in values.values()) > 32767:
                    raise ValidationError({"course_plans": "Total planned classes cannot exceed 32767."})
                person.course_plans = values
                person.planned_classes = sum(values.values()) if all(value is not None for value in values.values()) else None
                person.class_type_plans = plan.validated_data.get("class_type_plans", {})
            else:
                if len(person.course_codes) > 1 or person.course_plans:
                    raise ValidationError({"course_plans": "Edit planned classes separately for each enrolled course."})
                person.planned_classes = plan.validated_data["planned_classes"]
            person.save(update_fields=["planned_classes", "course_plans", "class_type_plans"])
            return Response({"person": person.pk, "planned_classes": person.planned_classes, "course_plans": person.course_plans})
        mark = AttendanceMark(data=request.data)
        mark.is_valid(raise_exception=True)
        values = mark.validated_data
        model, role, joined_field = PEOPLE[values["kind"]]
        person = get_object_or_404(scope_queryset(model.objects.all(), request), pk=values["person"])
        if values["date"] < getattr(person, joined_field):
            raise ValidationError({"date": "Attendance cannot be marked before the joining date."})
        record, _ = Attendance.objects.update_or_create(
            **{role: person}, date=values["date"],
            defaults={"status": values["status"]},
            create_defaults={"branch_id": person.branch_id, "status": values["status"]},
        )
        return Response({"date": record.date, "status": record.status})


class ClassHistoryAPIView(APIView):
    def get(self, request, student_id):
        student = get_object_or_404(scope_queryset(Student.objects.all(), request), pk=student_id)
        lessons = Lesson.objects.filter(Q(student_id=student_id) | Q(students__pk=student_id) |
            Q(student_attendance__student_id=student_id)).distinct().select_related(
            "instructor", "vehicle_reservation__vehicle").prefetch_related("student_attendance", "students")
        entries = []
        for lesson in scope_queryset(lessons, request).order_by("-starts_at", "-id"):
            mark = next((m for m in lesson.student_attendance.all() if m.student_id == student_id), None)
            status = lesson.attendance_for(student_id)
            reservation = getattr(lesson, "vehicle_reservation", None)
            vehicle_kind = reservation.vehicle.kind if reservation else None
            courses = [code for code in student.course_codes if code == vehicle_kind or
                (vehicle_kind == "two-wheeler" and code.startswith("two-wheeler"))]
            if mark and mark.course:
                courses = [mark.course]
            if not vehicle_kind and len(student.course_codes) == 1:
                courses = student.course_codes
            course = dict(Student.Course.choices).get(courses[0], "") if len(courses) == 1 else "Not identified"
            approved = mark.approved if mark else status in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE)
            entries.append({"id": lesson.pk, "date": timezone.localtime(lesson.starts_at).date().isoformat(),
                "course": course, "class_type": mark.class_type if mark else "", "attendance": status,
                "approved": approved, "instructor": lesson.instructor.name})
        return Response({"student": student.pk, "name": student.name, "code": student.code, "entries": entries},
                        headers={"Cache-Control": "no-store"})
