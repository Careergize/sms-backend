from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.response import Response

from common.views import CollectionAPIView, DetailAPIView

from .models import Student
from .serializers import StudentDetailSerializer, StudentFilters, StudentSerializer
from rest_framework.views import APIView
from django.shortcuts import get_object_or_404
from io import BytesIO
from .models import FeePaymentProof
from .licences import attachment


class FeeProofDownloadAPIView(APIView):
    def get(self, request, identifier):
        proof = get_object_or_404(FeePaymentProof, pk=identifier)
        response = attachment(BytesIO(proof.data), proof.name, proof.content_type)
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class StudentCollectionAPIView(CollectionAPIView):
    queryset = Student.objects.all()
    serializer_class = StudentSerializer
    filter_serializer_class = StudentFilters
    filters = {"branch_active": "branch__is_active"}


class StudentDetailAPIView(DetailAPIView):
    queryset = Student.objects.select_related("branch", "instructor")
    serializer_class = StudentDetailSerializer

    def delete(self, request, identifier):
        if request.query_params.get("delete_lessons") != "1":
            return super().delete(request, identifier)
        try:
            with transaction.atomic():
                student = self.get_object(identifier)
                student.lessons.all().delete()
                student.delete()
        except IntegrityError:
            return Response({"detail": "The student has linked records."}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)
