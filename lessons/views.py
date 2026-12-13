from django.db import transaction
from django.db.models import F, Q
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework import status

from common.views import CollectionAPIView, DetailAPIView

from .models import Lesson
from .serializers import LessonFilters, LessonSerializer


class LessonCollectionAPIView(CollectionAPIView):
    queryset = Lesson.objects.select_related("student", "instructor", "vehicle_reservation__vehicle").prefetch_related("students", "student_attendance__student", "availability_responses")
    serializer_class = LessonSerializer
    filter_serializer_class = LessonFilters
    def get(self, request):
        params = self.filter_serializer_class(data=request.query_params)
        params.is_valid(raise_exception=True)
        values = dict(params.validated_data)
        attendance = values.pop("attendance", None)
        queryset = self.queryset.filter(**{self.filters.get(key, key): value for key, value in values.items()})
        if attendance:
            queryset = queryset.filter(Q(student_attendance__attendance=attendance) | Q(student_attendance__isnull=True, attendance=attendance)).distinct()
        return Response(self.serializer_class(queryset, many=True, context={"request": request}).data)

    filters = {
        "branch": "student__branch_id", "branch_active": "student__branch__is_active",
        "date_from": "starts_at__date__gte", "date_to": "starts_at__date__lte",
    }


class LessonDetailAPIView(DetailAPIView):
    queryset = LessonCollectionAPIView.queryset
    serializer_class = LessonSerializer

    @transaction.atomic
    def delete(self, request, identifier):
        lesson = self.get_object(identifier)
        Lesson.objects.filter(pk=lesson.pk).update(attendance=F("attendance"))
        lesson.refresh_from_db()
        if lesson.attendance != Lesson.Attendance.SCHEDULED or lesson.student_attendance.exclude(attendance=Lesson.Attendance.SCHEDULED).exists():
            raise ValidationError("Only scheduled lessons can be deleted.")
        reservation = getattr(lesson, "vehicle_reservation", None)
        if reservation and reservation.used_at:
            raise ValidationError("A lesson with recorded vehicle usage cannot be deleted.")
        lesson.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
