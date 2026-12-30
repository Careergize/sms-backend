from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .roles import staff_role
from .models import StaffBranch
from branches.models import Branch
from instructors.models import Instructor

User = get_user_model()
ROLES = {"instructor": "Instructor", "reception": "Reception"}


class ManageStaffPermission(BasePermission):
    def has_permission(self, request, view):
        return staff_role(request.user) == "manager"


def managed_users():
    return User.objects.filter(is_staff=True, is_superuser=False, groups__name__in=ROLES.values()).exclude(
        groups__name="Manager"
    ).distinct().select_related("branch_assignment__branch").prefetch_related("groups").order_by("username")


class StaffUserSerializer(serializers.ModelSerializer):
    instructor = serializers.PrimaryKeyRelatedField(queryset=Instructor.objects.all(), required=False, allow_null=True, write_only=True)
    instructor_id = serializers.SerializerMethodField()
    instructor_name = serializers.SerializerMethodField()
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False, allow_null=True, write_only=True)
    branch_id = serializers.SerializerMethodField()
    branch_name = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(required=False, default=True)
    role = serializers.ChoiceField(choices=tuple(ROLES), write_only=True, required=True)
    staff_role = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, trim_whitespace=False, max_length=128)

    class Meta:
        model = User
        fields = ("id", "username", "first_name", "last_name", "email", "is_active", "role", "staff_role", "branch", "branch_id", "branch_name", "instructor", "instructor_id", "instructor_name", "password", "last_login", "date_joined")
        read_only_fields = ("id", "last_login", "date_joined")

    def get_branch_id(self, user):
        assignment = getattr(user, "branch_assignment", None)
        return assignment.branch_id if assignment else None

    def get_instructor_id(self, user):
        profile = getattr(user, "instructor_profile", None)
        return profile.pk if profile else None

    def get_instructor_name(self, user):
        profile = getattr(user, "instructor_profile", None)
        return profile.name if profile else ""

    def get_branch_name(self, user):
        assignment = getattr(user, "branch_assignment", None)
        return assignment.branch.name if assignment else ""

    def get_staff_role(self, user):
        names = {group.name for group in user.groups.all()}
        return next((key for key, label in ROLES.items() if label in names), None)

    def validate(self, values):
        unknown = set(self.initial_data) - {"username", "first_name", "last_name", "email", "is_active", "role", "password", "branch", "instructor"}
        if unknown:
            raise serializers.ValidationError("Only username, name, email, status, role, branch, and password can be changed.")
        if not self.instance and "password" not in values:
            raise serializers.ValidationError({"password": "Set a password for the new user."})
        instructor = values.get("instructor")
        if instructor:
            if values.get("role") != "instructor":
                raise serializers.ValidationError({"instructor": "Only instructor accounts can link an instructor profile."})
            if instructor.user_id and instructor.user_id != getattr(self.instance, "pk", None):
                raise serializers.ValidationError({"instructor": "This instructor already has a login."})
        if "password" in values:
            candidate = User(**{key: values.get(key, getattr(self.instance, key, "")) for key in ("username", "first_name", "last_name", "email")})
            try:
                password_validation.validate_password(values["password"], candidate, password_validators=[
                    password_validation.UserAttributeSimilarityValidator(), password_validation.MinimumLengthValidator(8),
                    password_validation.CommonPasswordValidator(), password_validation.NumericPasswordValidator(),
                ])
            except DjangoValidationError as error:
                raise serializers.ValidationError({"password": error.messages})
        return values

    def create(self, values):
        role = values.pop("role")
        password = values.pop("password")
        branch = values.pop("branch", None)
        instructor = values.pop("instructor", None)
        user = User.objects.create_user(password=password, is_staff=True, is_superuser=False, **values)
        user.groups.set([Group.objects.get_or_create(name=ROLES[role])[0]])
        if branch is not None:
            StaffBranch.objects.create(user=user, branch=branch)
        if instructor:
            instructor.user = user
            instructor.save(update_fields=["user"])
        return user

    def update(self, user, values):
        branch_supplied = "branch" in values
        branch = values.pop("branch", None)
        role = values.pop("role", None)
        instructor_supplied = "instructor" in values
        instructor = values.pop("instructor", None)
        password = values.pop("password", None)
        for key, value in values.items():
            setattr(user, key, value)
        if password is not None:
            user.set_password(password)
        user.save()
        if instructor_supplied or role == "reception":
            Instructor.objects.filter(user=user).update(user=None)
            if instructor:
                instructor.user = user
                instructor.save(update_fields=["user"])
        if role:
            user.groups.set([Group.objects.get_or_create(name=ROLES[role])[0]])
        if branch_supplied:
            if branch is None:
                StaffBranch.objects.filter(user=user).delete()
            else:
                StaffBranch.objects.update_or_create(user=user, defaults={"branch": branch})
        user._state.fields_cache.pop("branch_assignment", None)
        # Revoke old credentials after every account edit, including role/status changes.
        Token.objects.filter(user=user).delete()
        return user


class StaffUserCollectionAPIView(APIView):
    permission_classes = [ManageStaffPermission]

    def get(self, request):
        return Response(StaffUserSerializer(managed_users(), many=True).data, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def post(self, request):
        serializer = StaffUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})


class StaffUserDetailAPIView(APIView):
    permission_classes = [ManageStaffPermission]

    def get_user(self, request, identifier, lock=False):
        queryset = managed_users().exclude(pk=request.user.pk)
        # Lock the base User row rather than the DISTINCT/group join queryset.
        user = get_object_or_404(queryset, pk=identifier)
        if lock:
            user = User.objects.select_for_update().get(pk=user.pk)
            if user.is_superuser or not managed_users().filter(pk=user.pk).exists():
                raise serializers.ValidationError("This account can no longer be managed here.")
        return user

    def get(self, request, identifier):
        return Response(StaffUserSerializer(self.get_user(request, identifier)).data, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def patch(self, request, identifier):
        serializer = StaffUserSerializer(self.get_user(request, identifier, lock=True), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def delete(self, request, identifier):
        self.get_user(request, identifier, lock=True).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
