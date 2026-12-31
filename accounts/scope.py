from django.db.models import Model, Q
from rest_framework.exceptions import PermissionDenied

from .roles import staff_role
from .models import StaffBranch


def reception_branch(request):
    if not request or staff_role(request.user) != "reception":
        return None
    if not hasattr(request, "_reception_branch"):
        request._reception_branch = StaffBranch.objects.filter(user=request.user, branch__is_active=True).values_list("branch_id", flat=True).first()
    if not request._reception_branch:
        raise PermissionDenied("Ask your manager to assign an active branch to your reception account.")
    return request._reception_branch


def scope_queryset(queryset, request):
    branch = reception_branch(request)
    if branch is None:
        return queryset
    label = queryset.model._meta.label_lower
    paths = {"branches.branch": "pk", "students.student": "branch_id", "instructors.instructor": "branch_id",
             "vehicles.vehicle": "branch_id", "vehicles.assignment": "vehicle__branch_id",
             "vehicles.reservation": "vehicle__branch_id", "vehicles.maintenance": "vehicle__branch_id",
             "vehicles.fuelentry": "branch_id", "students.studentmessage": "student__branch_id",
             "students.licencerecord": "student__branch_id", "students.licencedocument": "record__student__branch_id",
             "enquiries.enquiry": "branch_id", "students.feepaymentproof": "student__branch_id"}
    if label == "lessons.lesson":
        # Exclude mixed-branch history as well as current participants, preventing nested name leaks.
        queryset = queryset.filter(student__branch_id=branch, instructor__branch_id=branch)
        from students.models import Student
        foreign = Student.objects.exclude(branch_id=branch).values("pk")
        return queryset.exclude(students__pk__in=foreign).exclude(student_attendance__student_id__in=foreign).exclude(
            Q(vehicle_reservation__isnull=False) & ~Q(vehicle_reservation__vehicle__branch_id=branch)).distinct()
    if label in paths:
        queryset = queryset.filter(**{paths[label]: branch})
        if label == "students.student":
            queryset = queryset.exclude(Q(instructor__isnull=False) & ~Q(instructor__branch_id=branch))
        if label in ("vehicles.reservation", "vehicles.assignment"):
            queryset = queryset.exclude(Q(instructor__isnull=False) & ~Q(instructor__branch_id=branch))
        if label == "vehicles.reservation":
            from lessons.models import Lesson
            queryset = queryset.filter(Q(lesson__isnull=True) | Q(lesson__in=scope_queryset(Lesson.objects.all(), request)))
            queryset = queryset.exclude(moves__previous_vehicle__in=queryset.model._meta.get_field("vehicle").related_model.objects.exclude(branch_id=branch)).exclude(
                moves__next_vehicle__in=queryset.model._meta.get_field("vehicle").related_model.objects.exclude(branch_id=branch)).distinct()
        return queryset
    return queryset.none()


def validate_scope(values, request):
    if reception_branch(request) is None:
        return
    if isinstance(values, Model):
        if not scope_queryset(type(values).objects.all(), request).filter(pk=values.pk).exists():
            raise PermissionDenied("Select records from your assigned branch only.")
    elif isinstance(values, dict):
        for value in values.values():
            validate_scope(value, request)
    elif isinstance(values, (list, tuple)):
        for value in values:
            validate_scope(value, request)
