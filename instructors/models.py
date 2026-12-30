from django.db import models
from django.conf import settings

from branches.models import Branch


class Instructor(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="instructor_profile")
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on-leave", "On leave"
        INACTIVE = "inactive", "Inactive"

    code = models.SlugField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    mobile = models.CharField(max_length=32)
    emergency_contact_number = models.CharField(max_length=32, blank=True)
    email = models.EmailField()
    address = models.TextField()
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="instructors")
    experience_years = models.PositiveSmallIntegerField()
    licence_number = models.CharField(max_length=40, unique=True)
    licence_valid_until = models.DateField()
    joined_on = models.DateField()
    status = models.CharField(max_length=12, choices=Status, default=Status.ACTIVE)

    class Meta:
        ordering = ("code",)
