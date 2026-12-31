from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.response import Response

from accounts.scope import scope_queryset
from common.views import CollectionAPIView, DetailAPIView

from .models import Student
from .serializers import StudentDetailSerializer, StudentFilters, StudentSerializer, FeePaymentProofEditSerializer
from rest_framework.views import APIView
from django.shortcuts import get_object_or_404
from io import BytesIO
from .models import FeePaymentProof
from .licences import attachment


class FeeProofDownloadAPIView(APIView):
    @transaction.atomic
    def patch(self, request, identifier):
        proof = get_object_or_404(FeePaymentProof.objects.select_for_update(), pk=identifier)
        if proof.review_status in (FeePaymentProof.ReviewStatus.APPROVED, FeePaymentProof.ReviewStatus.REJECTED):
            return Response({"detail": "Reviewed payment details cannot be changed."}, status=409)
        serializer = FeePaymentProofEditSerializer(proof, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, headers={"Cache-Control": "no-store"})

    def get(self, request, identifier):
        proof = get_object_or_404(scope_queryset(FeePaymentProof.objects.all(), request), pk=identifier)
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


class StudentAccessAPIView(APIView):
    @transaction.atomic
    def post(self, request, identifier):
        from accounts.views import issue_student_access
        from django.utils import timezone
        from rest_framework import serializers

        class AccessDetails(serializers.Serializer):
            birth_date = serializers.DateField(required=False)

            def validate_birth_date(self, value):
                if value > timezone.localdate():
                    raise serializers.ValidationError("Date of birth cannot be in the future.")
                return value

        details = AccessDetails(data=request.data)
        details.is_valid(raise_exception=True)
        student = get_object_or_404(scope_queryset(Student.objects.select_for_update(), request), pk=identifier)
        supplied = details.validated_data.get("birth_date")
        if supplied and student.birth_date and supplied != student.birth_date:
            raise serializers.ValidationError({"birth_date": "The date of birth does not match the student record."})
        birth_date = student.birth_date or supplied
        if not birth_date:
            raise serializers.ValidationError({"birth_date": "Enter the student's date of birth to issue a login code."})
        return Response({"id": student.pk, "access_code": issue_student_access(student, birth_date),
            "name": student.name, "phone": student.phone}, headers={"Cache-Control": "no-store"})
