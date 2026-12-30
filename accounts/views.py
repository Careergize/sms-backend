from django.db.models import Q
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from secrets import randbelow
import re
import unicodedata

from django.contrib.auth import authenticate
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework import serializers, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from lessons.models import Lesson, LessonAvailability, LessonStudentAttendance
from students.licences import document_response, licence_data, licence_students, validate_document
from students.models import FeePaymentProof, LicenceDocument, LicenceRecord, Student, StudentMessage
from .roles import staff_role
from .models import StudentLoginAttempt


def access_code_digest(code):
    if re.fullmatch(r"[A-Za-z]{1,16}[0-9]{4}", code):
        return salted_hmac("accounts.student-short-code", code.lower(), algorithm="sha256").hexdigest()
    return sha256(code.encode("utf-8")).hexdigest()


def issue_student_access(student, birth_date):
    first_name = unicodedata.normalize("NFKD", student.name.split()[0] if student.name.split() else "Student")
    prefix = re.sub(r"[^A-Za-z]", "", first_name.encode("ascii", "ignore").decode())[:16].title() or "Student"
    previous_digest = student.access_code_digest
    for _ in range(100):
        code = f"{prefix}{randbelow(10000):04d}"
        digest = access_code_digest(code)
        if digest == previous_digest:
            continue
        try:
            with transaction.atomic():
                student.birth_date = birth_date
                student.access_code_digest = digest
                student.save(update_fields=["birth_date", "access_code_digest"])
            return code
        except IntegrityError:
            continue
    raise RuntimeError("Unable to issue a unique student access code. Please try again.")


class StudentLoginSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    birth_date = serializers.DateField()
    access_code = serializers.RegexField(r"\A(?:[A-Za-z]{1,16}[0-9]{4}|[A-Za-z0-9_-]{24})\Z", max_length=24, write_only=True)


STUDENT_SESSION_SALT = "accounts.student-portal"


def student_session_stamp(student):
    return salted_hmac(STUDENT_SESSION_SALT, student.access_code_digest).hexdigest()


class StudentProfileSerializer(serializers.Serializer):
    guardian_name = serializers.CharField(max_length=120, allow_blank=True, required=False)
    guardian_phone = serializers.RegexField(r"\A[+0-9][0-9 ().-]*\Z", max_length=32, allow_blank=True, required=False)
    emergency_contact_name = serializers.CharField(max_length=120, allow_blank=True, required=False)
    emergency_contact_phone = serializers.RegexField(r"\A[+0-9][0-9 ().-]*\Z", max_length=32, allow_blank=True, required=False)
    emergency_contact_relationship = serializers.CharField(max_length=60, allow_blank=True, required=False)
    name = serializers.CharField(max_length=120)
    phone = serializers.RegexField(r"\A[+0-9][0-9 ().-]*\Z", max_length=32, allow_blank=True)
    email = serializers.EmailField(max_length=254, allow_blank=True, required=False)
    address = serializers.CharField(max_length=500, allow_blank=True, required=False)


class StudentLoginAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = StudentLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        credentials = serializer.validated_data
        if len(credentials["access_code"]) != 24:
            identity = salted_hmac(
                "accounts.student-login-attempt",
                " ".join(credentials["name"].casefold().split()) + "|" + credentials["birth_date"].isoformat(),
                algorithm="sha256",
            ).hexdigest()
            with transaction.atomic():
                now = timezone.now()
                attempt, _ = StudentLoginAttempt.objects.select_for_update().get_or_create(
                    identity_hash=identity, defaults={"window_started": now},
                )
                if now - attempt.window_started >= timedelta(minutes=15):
                    attempt.failures = 0
                    attempt.window_started = now
                if attempt.failures >= 5:
                    return Response({"detail": "Too many attempts. Try again in 15 minutes."}, status=status.HTTP_429_TOO_MANY_REQUESTS)
                student = self.find_student(credentials)
                if student is None:
                    attempt.failures += 1
                    attempt.save(update_fields=["failures", "window_started"])
                    return Response({"detail": "Invalid student credentials."}, status=status.HTTP_401_UNAUTHORIZED)
                attempt.delete()
        else:
            student = self.find_student(credentials)
        if student is None:
            return Response({"detail": "Invalid student credentials."}, status=status.HTTP_401_UNAUTHORIZED)
        session = signing.dumps([student.pk, student_session_stamp(student)], salt=STUDENT_SESSION_SALT)
        return Response({"session": session}, headers={"Cache-Control": "no-store"})

    @staticmethod
    def find_student(credentials):
        student = Student.objects.select_related("branch").filter(
            access_code_digest=access_code_digest(credentials["access_code"]),
            birth_date=credentials["birth_date"],
        ).first()
        if student is None or " ".join(student.name.casefold().split()) != " ".join(credentials["name"].casefold().split()):
            return None
        return student


class StudentPortalAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def student(self, request):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Token" or not token or len(token) > 300:
            return None
        try:
            student_id, stamp = signing.loads(token, salt=STUDENT_SESSION_SALT, max_age=8 * 60 * 60)
        except signing.BadSignature:
            return None
        student = licence_students().filter(
            pk=student_id, access_code_digest__isnull=False,
        ).first()
        if student and constant_time_compare(student_session_stamp(student), stamp):
            return student
        return None

    def get(self, request):
        student = self.student(request)
        if student is None:
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        kind = request.query_params.get("licence")
        if kind is not None:
            if kind not in {"ll", "dl"}:
                return Response(status=status.HTTP_404_NOT_FOUND)
            return document_response(student.pk, kind)
        licence = licence_data(student)
        for private_field in ("remarks", "coordinator", "updated_at"):
            licence["record"].pop(private_field)
        licence["documents"].pop("supporting", None)
        now = timezone.now()
        records = list(Lesson.objects.filter(Q(student=student) | Q(students=student) | Q(student_attendance__student=student)).distinct().select_related("instructor__branch", "vehicle_reservation__vehicle").prefetch_related("student_attendance", "availability_responses"))
        lessons = [
            lesson for lesson in records
            if lesson.attendance_for(student.pk) == Lesson.Attendance.SCHEDULED and lesson.ends_at > now
        ]
        def approved(lesson):
            mark = next((item for item in lesson.student_attendance.all() if item.student_id == student.pk), None)
            return mark.approved if mark else lesson.attendance_for(student.pk) in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE)

        late = sum(lesson.attendance_for(student.pk) == Lesson.Attendance.LATE and approved(lesson) for lesson in records)
        attended = late + sum(lesson.attendance_for(student.pk) == Lesson.Attendance.PRESENT and approved(lesson) for lesson in records)
        absent = sum(lesson.attendance_for(student.pk) == Lesson.Attendance.ABSENT for lesson in records)
        summary = {"total": len(records), "completed": attended, "remaining": len(lessons)}
        summary["total_fee"] = str(student.total_fee) if student.total_fee is not None else None
        summary["amount_paid"] = str(student.amount_paid) if student.amount_paid is not None else None
        summary["pending_fees"] = (
            str(student.total_fee - student.amount_paid)
            if student.total_fee is not None and student.amount_paid is not None else None
        )
        summary["payment_proofs"] = list(student.fee_proofs.values("id", "amount", "reference", "created_at"))
        instructors = {}
        if student.instructor:
            instructors[student.instructor_id] = student.instructor
        for lesson in lessons:
            instructors[lesson.instructor_id] = lesson.instructor
        upcoming_instructor_ids = {lesson.instructor_id for lesson in lessons}
        for lesson in reversed(records):
            instructors.setdefault(lesson.instructor_id, lesson.instructor)

        def lesson_data(lesson):
            reservation = getattr(lesson, "vehicle_reservation", None)
            return {
                "id": lesson.pk,
                "availability": lesson.availability_for(student.pk),
                "can_set_availability": lesson.starts_at > now and lesson.attendance_for(student.pk) == Lesson.Attendance.SCHEDULED,
                "starts_at": lesson.starts_at.isoformat(),
                "ends_at": lesson.ends_at.isoformat(),
                "date": timezone.localdate(lesson.starts_at),
                "in_progress": lesson.attendance_for(student.pk) == Lesson.Attendance.SCHEDULED and lesson.starts_at <= now < lesson.ends_at,
                "attendance_pending": lesson.attendance_for(student.pk) == Lesson.Attendance.SCHEDULED and lesson.ends_at <= now,
                "branch": student.branch.name,
                "instructor": lesson.instructor.name,
                "vehicle": reservation.vehicle.registration if reservation else None,
                "route": lesson.route,
                "learner_count": lesson.learner_count,
                "attendance": lesson.attendance_for(student.pk),
                "attendance_approved": approved(lesson),
                "can_mark_attendance": lesson.starts_at <= now and not approved(lesson) and (
                    lesson.attendance_for(student.pk) == Lesson.Attendance.SCHEDULED or
                    any(m.student_id == student.pk and not m.approved for m in lesson.student_attendance.all())),
                "class_courses": [{"code": code, "label": dict(Student.Course.choices)[code]} for code in student.course_codes
                    if not reservation or code == reservation.vehicle.kind or
                    (reservation.vehicle.kind == "two-wheeler" and code.startswith("two-wheeler"))],
            }

        upcoming_ids = {lesson.pk for lesson in lessons}
        return Response({
            "name": student.name,
            "phone": student.phone,
            "email": student.email,
            "address": student.address,
            "birth_date": student.birth_date,
            "student_code": student.code,
            "enrolled_on": student.enrolled_on,
            "training_status": student.get_status_display(),
            "planned_classes": student.planned_classes,
            "assigned_instructor": student.instructor.name if student.instructor else None,
            "guardian_name": student.guardian_name,
            "guardian_phone": student.guardian_phone,
            "emergency_contact_name": student.emergency_contact_name,
            "emergency_contact_phone": student.emergency_contact_phone,
            "emergency_contact_relationship": student.emergency_contact_relationship,
            "branch": student.branch.name,
            "messages": list(student.staff_messages.filter(read_at__isnull=True).values("id", "title", "body", "sender_name", "sender_role", "created_at")[:100]),
            "course": student.course_names,
            "courses": student.course_codes,
            "summary": summary,
            "licence": licence,
            "instructors": [{
                "name": instructor.name,
                "branch": instructor.branch.name,
                "assigned": instructor.pk == student.instructor_id,
                "upcoming": instructor.pk in upcoming_instructor_ids,
                "experience_years": instructor.experience_years,
                "mobile": instructor.mobile,
            } for instructor in instructors.values()],
            "attendance": {
                "attended": attended,
                "absent": absent,
                "late": late,
                "percentage": round(100 * attended / (attended + absent), 1) if attended + absent else None,
                "today": timezone.localdate(now),
                "history": [{
                    "starts_at": lesson.starts_at.isoformat(),
                    "date": timezone.localdate(lesson.starts_at),
                    "status": lesson.attendance_for(student.pk),
                    "instructor": lesson.instructor.name,
                } for lesson in records],
            },
            "lessons": [lesson_data(lesson) for lesson in lessons],
            "lesson_history": [lesson_data(lesson) for lesson in reversed(records) if lesson.pk not in upcoming_ids],
        }, headers={"Cache-Control": "no-store"})

    def patch(self, request):
        student = self.student(request)
        if student is None:
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        serializer = StudentProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(student, field, value)
        student.save(update_fields=serializer.validated_data.keys())
        return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def post(self, request):
        student = self.student(request)
        if student is None:
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        if request.query_params.get("action") == "attendance":
            class AttendanceFields(serializers.Serializer):
                lesson = serializers.IntegerField(min_value=1)
                starts_at = serializers.DateTimeField()
                attendance = serializers.ChoiceField(choices=(Lesson.Attendance.PRESENT, Lesson.Attendance.ABSENT))
                class_course = serializers.ChoiceField(choices=Student.Course.choices, required=False)
                class_type = serializers.ChoiceField(choices=LessonStudentAttendance.ClassType.choices, required=False)
            fields = AttendanceFields(data=request.data)
            fields.is_valid(raise_exception=True)
            values = fields.validated_data
            lesson = Lesson.objects.select_for_update().filter(pk=values["lesson"]).first()
            if lesson is None or not (lesson.student_id == student.pk or lesson.students.filter(pk=student.pk).exists()):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if lesson.starts_at != values["starts_at"] or lesson.starts_at > timezone.now():
                raise serializers.ValidationError("Attendance can be marked after the lesson starts. Refresh the schedule.")
            course, class_type = "", ""
            if values["attendance"] == Lesson.Attendance.PRESENT:
                course = values.get("class_course", "")
                if not course and len(student.course_codes) == 1:
                    course = student.course_codes[0]
                if course not in student.course_codes:
                    raise serializers.ValidationError({"class_course": "Choose one of your enrolled courses."})
                reservation = getattr(lesson, "vehicle_reservation", None)
                if reservation and not (course == reservation.vehicle.kind or
                        (reservation.vehicle.kind == "two-wheeler" and course.startswith("two-wheeler"))):
                    raise serializers.ValidationError({"class_course": "Choose the course matching this lesson's vehicle."})
                class_type = values.get("class_type", "")
                if course in ("manual", "automatic"):
                    if class_type not in ("road", "h"):
                        raise serializers.ValidationError({"class_type": "Choose Road or H class."})
                else:
                    class_type = "general"
            mark = LessonStudentAttendance.objects.filter(lesson=lesson, student=student).first()
            if (mark and mark.approved) or (mark is None and lesson.attendance != Lesson.Attendance.SCHEDULED):
                raise serializers.ValidationError("Approved attendance cannot be changed.")
            if mark is None:
                mark = LessonStudentAttendance.objects.create(lesson=lesson, student=student)
            mark.attendance = values["attendance"]
            mark.class_type = class_type
            mark.course = course
            mark.approved_at = None
            mark.approved_by = None
            mark.save(update_fields=["attendance", "class_type", "course", "approved_at", "approved_by"])
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        if request.query_params.get("action") == "awareness-status":
            class AwarenessStatusFields(serializers.Serializer):
                completed = serializers.BooleanField()

            fields = AwarenessStatusFields(data=request.data)
            fields.is_valid(raise_exception=True)
            record, _ = LicenceRecord.objects.get_or_create(student=student)
            if fields.validated_data["completed"]:
                LicenceRecord.objects.filter(pk=record.pk, awareness_completed_on__isnull=True).update(
                    awareness_completed_on=timezone.localdate(), updated_at=timezone.now(),
                )
            else:
                LicenceRecord.objects.filter(pk=record.pk).update(awareness_completed_on=None, updated_at=timezone.now())
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        if request.query_params.get("action") == "awareness-complete":
            class AwarenessFields(serializers.Serializer):
                completed = serializers.BooleanField()

                def validate_completed(self, value):
                    if not value:
                        raise serializers.ValidationError("Confirm that you have completed the awareness class.")
                    return value

            fields = AwarenessFields(data=request.data)
            fields.is_valid(raise_exception=True)
            record, _ = LicenceRecord.objects.get_or_create(student=student)
            LicenceRecord.objects.filter(pk=record.pk, awareness_completed_on__isnull=True).update(
                awareness_completed_on=timezone.localdate(), updated_at=timezone.now(),
            )
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        if request.query_params.get("action") == "message-read":
            class MessageReadFields(serializers.Serializer):
                message = serializers.IntegerField(min_value=1)
            fields = MessageReadFields(data=request.data)
            fields.is_valid(raise_exception=True)
            message = student.staff_messages.filter(pk=fields.validated_data["message"]).first()
            if message is None:
                return Response(status=status.HTTP_404_NOT_FOUND)
            if message.read_at is None:
                StudentMessage.objects.filter(pk=message.pk, student=student, read_at__isnull=True).update(read_at=timezone.now())
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        if request.query_params.get("action") == "availability":
            class AvailabilityFields(serializers.Serializer):
                lesson = serializers.IntegerField(min_value=1)
                starts_at = serializers.DateTimeField()
                availability = serializers.ChoiceField(choices=LessonAvailability.Status.choices)
            fields = AvailabilityFields(data=request.data)
            fields.is_valid(raise_exception=True)
            values = fields.validated_data
            # Lock the same lesson row as staff edits before checking membership and time.
            lesson = Lesson.objects.select_for_update().filter(pk=values["lesson"]).first()
            if lesson is None or not (lesson.student_id == student.pk or lesson.students.filter(pk=student.pk).exists()):
                return Response(status=status.HTTP_404_NOT_FOUND)
            if values["starts_at"] != lesson.starts_at:
                raise serializers.ValidationError("This lesson was rescheduled. Refresh and confirm the new time.")
            if lesson.starts_at <= timezone.now() or lesson.attendance_for(student.pk) != Lesson.Attendance.SCHEDULED:
                raise serializers.ValidationError("Availability can only be updated before a scheduled lesson starts.")
            LessonAvailability.objects.update_or_create(lesson=lesson, student=student,
                defaults={"starts_at": lesson.starts_at, "availability": values["availability"]})
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        if request.query_params.get("action") == "fee-proof":
            class ProofFields(serializers.Serializer):
                amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))
                reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
            fields = ProofFields(data=request.data)
            fields.is_valid(raise_exception=True)
            upload = request.FILES.get("document")
            if upload is None:
                raise serializers.ValidationError({"document": "Choose a payment screenshot."})
            document = validate_document(upload)
            if document["content_type"] not in {"image/png", "image/jpeg"}:
                raise serializers.ValidationError({"document": "Choose a PNG or JPEG screenshot."})
            if student.fee_proofs.count() >= 100:
                raise serializers.ValidationError({"document": "Contact the school before submitting further proof."})
            FeePaymentProof.objects.create(student=student, **fields.validated_data, **document)
            return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
        upload = request.FILES.get("document")
        if upload is None:
            raise serializers.ValidationError({"document": "Choose a file to upload."})
        document = validate_document(upload)
        record, _ = LicenceRecord.objects.get_or_create(student=student)
        LicenceDocument.objects.update_or_create(record=record, kind=LicenceDocument.Kind.STUDENT, defaults=document)
        record.save(update_fields=["updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class LoginAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        credentials = LoginSerializer(data=request.data)
        credentials.is_valid(raise_exception=True)
        user = authenticate(request=request, **credentials.validated_data)
        if user is None or not staff_role(user):
            return Response({"detail": "Invalid staff credentials."}, status=status.HTTP_401_UNAUTHORIZED)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "username": user.get_username(), "role": staff_role(user)})


class LogoutAPIView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileAPIView(APIView):
    def get(self, request):
        from .models import StaffBranch
        branch_id = StaffBranch.objects.filter(user=request.user, branch__is_active=True).values_list("branch_id", flat=True).first() if staff_role(request.user) == "reception" else None
        return Response({"username": request.user.get_username(), "is_staff": request.user.is_staff, "role": staff_role(request.user), "branch_id": branch_id})
