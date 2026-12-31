from django.db import models
from django.conf import settings

from branches.models import Branch
from instructors.models import Instructor


class Student(models.Model):
    class Course(models.TextChoices):
        MANUAL = "manual", "Manual car"
        AUTOMATIC = "automatic", "Automatic car"
        TWO_WHEELER = "two-wheeler", "Two-wheeler"
        TWO_WHEELER_GEAR = "two-wheeler-gear", "Two-wheeler with gear"
        TWO_WHEELER_AUTO = "two-wheeler-auto", "Two-wheeler without gear"
        PRACTICE_MANUAL = "practice-manual", "Practice · Manual"
        PRACTICE_AUTO = "practice-auto", "Practice · Automatic"
        REFRESHER = "refresher", "Practice (type not recorded)"

    class Status(models.TextChoices):
        ENROLLED = "enrolled", "Enrolled"
        IN_TRAINING = "in-training", "In training"
        COMPLETED = "completed", "Completed"

    class Payment(models.TextChoices):
        PAID = "paid", "Paid"
        UNPAID = "unpaid", "Unpaid"

    code = models.SlugField(max_length=32, unique=True)
    registration = models.OneToOneField(
        "enquiries.Enquiry", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="approved_student",
    )
    name = models.CharField(max_length=120)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="students")
    course = models.CharField(max_length=16, choices=Course)
    courses = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, choices=Status, default=Status.ENROLLED)
    payment = models.CharField(max_length=8, choices=Payment, default=Payment.UNPAID)
    enrolled_on = models.DateField()
    planned_classes = models.PositiveSmallIntegerField(null=True, blank=True)
    course_plans = models.JSONField(default=dict, blank=True)
    class_type_plans = models.JSONField(default=dict, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(max_length=500, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    parivahan_application_number = models.CharField(max_length=40, blank=True)
    access_code_digest = models.CharField(max_length=64, unique=True, null=True, blank=True)
    guardian_name = models.CharField(max_length=120, blank=True)
    guardian_phone = models.CharField(max_length=32, blank=True)
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=32, blank=True)
    emergency_contact_relationship = models.CharField(max_length=60, blank=True)
    instructor = models.ForeignKey(
        Instructor, on_delete=models.SET_NULL, related_name="assigned_students", null=True, blank=True,
    )
    total_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ("code",)

    @property
    def course_codes(self):
        return self.courses or [self.course]

    @property
    def course_names(self):
        labels = dict(self.Course.choices)
        return ", ".join(labels[code] for code in self.course_codes)


class StudentMessage(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="staff_messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    sender_name = models.CharField(max_length=150)
    sender_role = models.CharField(max_length=16)
    title = models.CharField(max_length=120)
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")


class FeePaymentProof(models.Model):
    class ReviewStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        LEGACY = "legacy", "Needs reconciliation"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="fee_proofs")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=100, blank=True)
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=32)
    data = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
    review_status = models.CharField(max_length=12, choices=ReviewStatus.choices, default=ReviewStatus.PENDING)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")


class LicenceRecord(models.Model):
    class Result(models.TextChoices):
        PENDING = "pending", "Pending"
        PASSED = "passed", "Passed"
        FAILED = "failed", "Failed"

    class Practice(models.TextChoices):
        NOT_STARTED = "not-started", "Not started"
        IN_PROGRESS = "in-progress", "In progress"
        COMPLETED = "completed", "Completed"

    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name="licence_record")
    form14_parent_name = models.CharField(max_length=120, blank=True)
    office = models.CharField(max_length=180, blank=True)
    coordinator = models.CharField(max_length=120, blank=True)
    admission_date = models.DateField(null=True, blank=True)
    ll_application = models.CharField(max_length=64, blank=True)
    ll_application_date = models.DateField(null=True, blank=True)
    ll_test_date = models.DateField(null=True, blank=True)
    ll_result = models.CharField(max_length=8, choices=Result, default=Result.PENDING)
    ll_number = models.CharField(max_length=64, blank=True)
    ll_issue_date = models.DateField(null=True, blank=True)
    ll_expiry_date = models.DateField(null=True, blank=True)
    awareness_completed_on = models.DateField(null=True, blank=True)
    practice_status = models.CharField(max_length=16, choices=Practice, default=Practice.NOT_STARTED)
    practice_completed_on = models.DateField(null=True, blank=True)
    instructor_approved = models.BooleanField(default=False)
    dl_application = models.CharField(max_length=64, blank=True)
    dl_application_date = models.DateField(null=True, blank=True)
    dl_booking_date = models.DateField(null=True, blank=True)
    dl_test_date = models.DateField(null=True, blank=True)
    dl_result = models.CharField(max_length=8, choices=Result, default=Result.PENDING)
    dl_number = models.CharField(max_length=64, blank=True)
    dl_issue_date = models.DateField(null=True, blank=True)
    remarks = models.TextField(max_length=3000, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class LicenceDocument(models.Model):
    class Kind(models.TextChoices):
        LL = "ll", "Learner's licence"
        DL = "dl", "Driving licence"
        SUPPORTING = "supporting", "Supporting document"
        STUDENT = "student", "Student upload"

    record = models.ForeignKey(LicenceRecord, on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=12, choices=Kind)
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=32)
    data = models.BinaryField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["record", "kind"], name="unique_student_licence_document")]
