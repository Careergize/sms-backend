from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework import status

from common.views import CollectionAPIView, DetailAPIView

from .models import Lesson
from .serializers import LessonFilters, LessonSerializer


class LessonCollectionAPIView(CollectionAPIView):
    queryset = Lesson.objects.select_related("student", "instructor", "vehicle_reservation__vehicle").prefetch_related("students")
    serializer_class = LessonSerializer
    filter_serializer_class = LessonFilters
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
        if lesson.attendance != Lesson.Attendance.SCHEDULED:
            raise ValidationError("Only scheduled lessons can be deleted.")
        reservation = getattr(lesson, "vehicle_reservation", None)
        if reservation and reservation.used_at:
            raise ValidationError("A lesson with recorded vehicle usage cannot be deleted.")
        lesson.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
