import re

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from accounts.scope import scope_queryset, validate_scope
from accounts.roles import StaffRolePermission
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from common.views import CollectionAPIView, DetailAPIView
from accounts.views import issue_student_access
from branches.models import Branch
from students.models import Student
from students.codes import registration_student_code
from students.courses import assign_courses

from .models import Enquiry
from .serializers import EnquiryFilters, EnquirySerializer, PublicEnquirySerializer, registration_birth_date


class EnquiryCollectionAPIView(CollectionAPIView):
    queryset = Enquiry.objects.all()
    serializer_class = EnquirySerializer
    filter_serializer_class = EnquiryFilters

    def get_permissions(self):
        permission = AllowAny if self.request.method in ("POST",) else StaffRolePermission
        return [permission()]

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    throttle_scope = "enquiry"

    def post(self, request):
        serializer = PublicEnquirySerializer(data=request.data)
        self.save(serializer)
        return Response({"id": serializer.instance.pk}, status=status.HTTP_201_CREATED)


class EnquiryDetailAPIView(DetailAPIView):
    queryset = Enquiry.objects.all()
    serializer_class = EnquirySerializer


class RegistrationApprovalAPIView(CollectionAPIView):
    permission_classes = [StaffRolePermission]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, identifier):
        fields = serializers.Serializer(data=request.data)
        fields.fields["branch"] = serializers.SlugRelatedField(
            slug_field="code", queryset=Branch.objects.filter(is_active=True),
        )
        fields.fields["course"] = serializers.ChoiceField(choices=Student.Course.choices, required=False)
        fields.fields["courses"] = serializers.ListField(child=serializers.ChoiceField(choices=Student.Course.choices), required=False, allow_empty=False, max_length=len(Student.Course.values))
        fields.is_valid(raise_exception=True)
        validate_scope(fields.validated_data, request)
        assign_courses(fields.validated_data)
        pending = scope_queryset(Enquiry.objects.all(), request).filter(
            pk=identifier, status__in=[Enquiry.Status.NEW, Enquiry.Status.CONTACTED],
            message__startswith="Student registration request\n",
        )
        if not pending.update(status=Enquiry.Status.CLOSED, branch=fields.validated_data["branch"]):
            return Response({"detail": "This registration is no longer pending."}, status=status.HTTP_409_CONFLICT)
        enquiry = Enquiry.objects.get(pk=identifier)
        birth_date = registration_birth_date(enquiry.message) if "Date of birth: " in enquiry.message else None
        application = re.search(r"^Parivahan application number: ([A-Za-z0-9_/-]{4,40})\r?$", enquiry.message, re.MULTILINE)
        student = Student.objects.create(
            code=registration_student_code(Student.objects, enquiry.name, birth_date, identifier),
            registration=enquiry, name=enquiry.name, phone=enquiry.phone, email=enquiry.email,
            parivahan_application_number=application.group(1) if application else "",
            enrolled_on=timezone.localdate(), **fields.validated_data,
        )
        access_code = issue_student_access(student, birth_date) if birth_date else None
        return Response({"id": student.pk, "access_code": access_code, "name": student.name, "phone": student.phone},
                        status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})


class RegistrationRejectionAPIView(APIView):
    permission_classes = [StaffRolePermission]

    @transaction.atomic
    def post(self, request, identifier):
        fields = serializers.Serializer(data=request.data)
        fields.fields["reason"] = serializers.CharField(max_length=1000, allow_blank=False, trim_whitespace=True)
        fields.is_valid(raise_exception=True)
        pending = scope_queryset(Enquiry.objects.all(), request).filter(
            pk=identifier, status__in=[Enquiry.Status.NEW, Enquiry.Status.CONTACTED],
            message__startswith="Student registration request\n",
        )
        if not pending.update(status=Enquiry.Status.REJECTED, rejection_reason=fields.validated_data["reason"]):
            return Response({"detail": "This registration is no longer pending."}, status=status.HTTP_409_CONFLICT)
        return Response(EnquirySerializer(Enquiry.objects.get(pk=identifier)).data)


class RegistrationAccessAPIView(APIView):
    permission_classes = [StaffRolePermission]

    @transaction.atomic
    def post(self, request, identifier):
        enquiry = scope_queryset(Enquiry.objects.all(), request).filter(pk=identifier, status=Enquiry.Status.CLOSED).first()
        student = scope_queryset(Student.objects.select_for_update(), request).filter(registration_id=identifier).first()
        if enquiry is None or student is None:
            return Response({"detail": "No approved student was found."}, status=status.HTTP_404_NOT_FOUND)
        birth_date = student.birth_date or registration_birth_date(enquiry.message)
        return Response({"access_code": issue_student_access(student, birth_date), "name": student.name, "phone": student.phone},
                        headers={"Cache-Control": "no-store"})
