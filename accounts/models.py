from django.conf import settings
from django.db import models


class StaffBranch(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="branch_assignment")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
