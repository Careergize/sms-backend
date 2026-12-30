from django.db import transaction
from datetime import timedelta
from django.db.models import F, Q
from django.utils import timezone
from rest_framework import serializers

from common.serializers import BranchFilterSerializer

from .models import Lesson, LessonStudentAttendance
from students.models import Student
from instructors.models import Instructor
from vehicles.models import Vehicle


class LessonSerializer(serializers.ModelSerializer):
    attendance_student = serializers.IntegerField(min_value=1, required=False, write_only=True)
    class_type = serializers.ChoiceField(choices=LessonStudentAttendance.ClassType.choices, required=False, write_only=True)
    class_course = serializers.ChoiceField(choices=Student.Course.choices, required=False, write_only=True)
    approve_attendance_student = serializers.IntegerField(min_value=1, required=False, write_only=True)
    student_attendance = serializers.SerializerMethodField()
    can_approve = serializers.SerializerMethodField()

    def get_can_approve(self, lesson):
        from accounts.roles import staff_role
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(staff_role(user) == "instructor" and lesson.instructor.user_id == user.pk)

    def get_student_attendance(self, lesson):
        people = list(lesson.students.all()) or [lesson.student]
        marks = {mark.student_id: mark for mark in lesson.student_attendance.all()}
        return [{"student": person.pk, "name": person.name, "courses": [{"code": code, "label": dict(Student.Course.choices)[code]} for code in person.course_codes], "course": marks[person.pk].course if person.pk in marks else "", "attendance": lesson.attendance_for(person.pk), "class_type": marks[person.pk].class_type if person.pk in marks else "", "attendance_approved": bool(marks.get(person.pk) and marks[person.pk].approved), "availability": lesson.availability_for(person.pk)} for person in people]

    previous_students = serializers.SerializerMethodField()

    def get_previous_students(self, lesson):
        active = {p.pk for p in lesson.students.all()} or {lesson.student_id}
        return [{"student": mark.student_id, "name": mark.student.name, "attendance": mark.attendance}
                for mark in lesson.student_attendance.all() if mark.student_id not in active]

    learner_count = serializers.IntegerField(min_value=1, max_value=32767, required=False)
    student = serializers.PrimaryKeyRelatedField(queryset=Student.objects.all(), required=False)
    students = serializers.PrimaryKeyRelatedField(queryset=Student.objects.all(), many=True, required=False, allow_empty=False)
    student_name = serializers.SerializerMethodField()
    student_names = serializers.SerializerMethodField()
    branch_id = serializers.CharField(write_only=True, required=False)
    vehicle = serializers.PrimaryKeyRelatedField(queryset=Vehicle.objects.all(), write_only=True, required=False, allow_null=True)

    def get_student_names(self, lesson):
        people = list(lesson.students.all())
        return [person.name for person in people] if people else [lesson.student.name]

    def get_student_name(self, lesson):
        return ", ".join(self.get_student_names(lesson))
    instructor_name = serializers.CharField(source="instructor.name", read_only=True)
    branch = serializers.CharField(source="student.branch_id", read_only=True)
    ends_at = serializers.DateTimeField(read_only=True)
    vehicle_registration = serializers.CharField(source="vehicle_reservation.vehicle.registration", read_only=True, default=None)

    def validate_starts_at(self, value):
        if value.second or value.microsecond:
            raise serializers.ValidationError("Choose a start time to the nearest minute.")
        if (self.instance is None or value != self.instance.starts_at) and timezone.localdate(value) < timezone.localdate():
            raise serializers.ValidationError("Choose today or a future date for the lesson.")
        return value

    def validate(self, attrs):
        participants = attrs.get("students")
        primary = attrs.get("student", getattr(self.instance, "student", None))
        if participants is not None:
            if len({person.pk for person in participants}) != len(participants):
                raise serializers.ValidationError({"students": "Select each student only once."})
            attrs["student"] = participants[0]
            primary = participants[0]
            attrs["learner_count"] = len(participants)
        elif "student" in attrs or self.instance is None:
            if primary is None:
                raise serializers.ValidationError({"students": "Select at least one student."})
            participants = [primary]
            attrs["students"] = participants
        else:
            participants = list(self.instance.students.all()) or [primary]
        instructor = attrs.get("instructor", getattr(self.instance, "instructor", None))
        branch_id = attrs.pop("branch_id", primary.branch_id)
        if str(primary.branch_id) != str(branch_id) or any(str(p.branch_id) != str(branch_id) for p in participants):
            raise serializers.ValidationError({"students": "Choose students from the selected branch."})
        if instructor and str(instructor.branch_id) != str(branch_id):
            raise serializers.ValidationError({"instructor": "Choose an instructor from the selected branch."})
        if (self.instance is None or "students" in attrs) and any(p.status == Student.Status.COMPLETED for p in participants):
            raise serializers.ValidationError({"students": "Completed students cannot be added to a lesson."})
        if instructor and (self.instance is None or "instructor" in attrs) and instructor.status != Instructor.Status.ACTIVE:
            raise serializers.ValidationError({"instructor": "Choose an active instructor."})
        if attrs.get("learner_count", getattr(self.instance, "learner_count", 1)) < len(participants):
            raise serializers.ValidationError({"learner_count": "The count cannot be smaller than the selected student list."})
        attendance = attrs.get("attendance")
        marking_student = attrs.get("attendance_student")
        approving_student = attrs.get("approve_attendance_student")
        if marking_student is not None and approving_student is not None:
            raise serializers.ValidationError("Mark or approve one student's attendance at a time.")
        if marking_student is not None:
            from accounts.roles import staff_role
            request = self.context.get("request")
            if request and staff_role(request.user) != "manager":
                raise serializers.ValidationError({"attendance_student": "Students mark attendance and instructors approve it."})
            if self.instance is None or attendance is None:
                raise serializers.ValidationError({"attendance_student": "Choose an existing lesson and an attendance status."})
            if marking_student not in {person.pk for person in participants}:
                raise serializers.ValidationError({"attendance_student": "This student is not in the lesson."})
            person = next(person for person in participants if person.pk == marking_student)
            reservation = getattr(self.instance, "vehicle_reservation", None)
            vehicle_kind = reservation.vehicle.kind if reservation else None
            matches = [code for code in person.course_codes if code == vehicle_kind or
                (vehicle_kind == "two-wheeler" and code.startswith("two-wheeler"))]
            course = attrs.get("class_course") or (matches[0] if len(matches) == 1 else
                person.course_codes[0] if len(person.course_codes) == 1 else "")
            if course and course not in person.course_codes:
                raise serializers.ValidationError({"class_course": "Choose one of this student's courses."})
            if course and vehicle_kind and not (course == vehicle_kind or
                (vehicle_kind == "two-wheeler" and course.startswith("two-wheeler"))):
                raise serializers.ValidationError({"class_course": "The course must match the reserved vehicle."})
            if attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE) and not course:
                raise serializers.ValidationError({"class_course": "Choose the course for this lesson."})
            if course:
                attrs["class_course"] = course
            car = course in ("manual", "automatic")
            if attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE) and car:
                if attrs.get("class_type") not in (LessonStudentAttendance.ClassType.ROAD, LessonStudentAttendance.ClassType.H):
                    raise serializers.ValidationError({"class_type": "Choose Road class or H class for a car lesson."})
            elif attendance in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE):
                if attrs.get("class_type") not in (None, LessonStudentAttendance.ClassType.GENERAL):
                    raise serializers.ValidationError({"class_type": "Road and H class apply to car courses."})
                attrs["class_type"] = LessonStudentAttendance.ClassType.GENERAL
        if ("class_type" in attrs or "class_course" in attrs) and marking_student is None:
            raise serializers.ValidationError({"class_type": "Select the student whose class type you are marking."})
        if approving_student is not None:
            from accounts.roles import staff_role
            request = self.context.get("request")
            user = getattr(request, "user", None)
            if staff_role(user) != "instructor" or not self.instance or self.instance.instructor.user_id != user.pk:
                raise serializers.ValidationError({"approve_attendance_student": "Only the instructor assigned to this lesson can approve attendance."})
            if self.instance is None or approving_student not in {person.pk for person in participants}:
                raise serializers.ValidationError({"approve_attendance_student": "This student is not in the lesson."})
        if marking_student is None and approving_student is None and attendance is not None:
            raise serializers.ValidationError({"attendance_student": "Choose the student whose attendance you are marking."})
        if self.instance and "students" in attrs:
            removed = self.instance.student_attendance.exclude(student_id__in=[p.pk for p in participants]).filter(attendance__in=[Lesson.Attendance.PRESENT, Lesson.Attendance.LATE])
            if removed.exists():
                raise serializers.ValidationError({"students": "A student marked Present or Late cannot be removed from this lesson."})
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        if attendance and attendance != Lesson.Attendance.SCHEDULED and starts_at and starts_at > timezone.now():
            raise serializers.ValidationError({"attendance": "Attendance can be marked once the lesson has started."})
        return attrs

    def check_availability(self, participants, instructor, starts_at, duration_minutes, instance=None):
        # Serialize scheduling against each named student and instructor.
        list(Student.objects.select_for_update().filter(pk__in=[p.pk for p in participants]).order_by("pk"))
        Instructor.objects.select_for_update().get(pk=instructor.pk)
        end = starts_at + timedelta(minutes=duration_minutes)
        candidates = Lesson.objects.filter(starts_at__lt=end, starts_at__gt=starts_at - timedelta(days=1)).exclude(pk=getattr(instance, "pk", None))
        conflicts = [lesson.pk for lesson in candidates if lesson.ends_at > starts_at]
        conflicts = Lesson.objects.filter(pk__in=conflicts)
        if conflicts.filter(instructor=instructor).exists():
            raise serializers.ValidationError({"instructor": "This instructor already has a lesson at this time."})
        ids = [p.pk for p in participants]
        if conflicts.filter(Q(student_id__in=ids) | Q(students__pk__in=ids)).exists():
            raise serializers.ValidationError({"students": "A selected student already has a lesson at this time."})

    @transaction.atomic
    def create(self, validated_data):
        participants = validated_data.pop("students")
        vehicle = validated_data.pop("vehicle", None)
        self.check_availability(participants, validated_data["instructor"], validated_data["starts_at"], validated_data.get("duration_minutes", 60))
        instance = Lesson.objects.create(**validated_data)
        instance.students.set(participants)
        if vehicle:
            from vehicles.services import save_reservation
            save_reservation({"vehicle": vehicle, "lesson": instance, "purpose": "lesson"})
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        if "vehicle" in validated_data:
            raise serializers.ValidationError({"vehicle": "Use vehicle reservations to assign or change the car."})
        Lesson.objects.filter(pk=instance.pk).update(starts_at=F("starts_at"))
        instance = Lesson.objects.get(pk=instance.pk)
        marking_student = validated_data.pop("attendance_student", None)
        class_type = validated_data.pop("class_type", "")
        class_course = validated_data.pop("class_course", "")
        approving_student = validated_data.pop("approve_attendance_student", None)
        individual_status = validated_data.pop("attendance", None) if marking_student is not None else None
        if marking_student is not None:
            if individual_status != Lesson.Attendance.SCHEDULED and instance.starts_at > timezone.now():
                raise serializers.ValidationError({"attendance": "Attendance can be marked once the lesson has started."})
            current_people = list(instance.students.all()) or [instance.student]
            for person in current_people:
                LessonStudentAttendance.objects.get_or_create(lesson=instance, student=person, defaults={"attendance": instance.attendance})
            if marking_student not in {p.pk for p in current_people}:
                raise serializers.ValidationError({"attendance_student": "This student is no longer in the lesson. Reload and try again."})
            LessonStudentAttendance.objects.filter(lesson=instance, student_id=marking_student).update(
                attendance=individual_status, class_type=class_type if individual_status in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE) else "",
                course=class_course if individual_status in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE) else "",
                approved_at=None, approved_by=None)
        if approving_student is not None:
            from accounts.roles import staff_role
            user = getattr(self.context.get("request"), "user", None)
            if staff_role(user) != "instructor" or instance.instructor.user_id != user.pk:
                raise serializers.ValidationError({"approve_attendance_student": "Only the instructor assigned to this lesson can approve attendance."})
            mark = LessonStudentAttendance.objects.filter(lesson=instance, student_id=approving_student).first()
            if mark is None or mark.attendance not in (Lesson.Attendance.PRESENT, Lesson.Attendance.LATE, Lesson.Attendance.ABSENT):
                raise serializers.ValidationError({"approve_attendance_student": "Mark attendance before approving it."})
            if instance.starts_at > timezone.now():
                raise serializers.ValidationError({"approve_attendance_student": "Attendance can be approved after the lesson starts."})
            mark.approved_at = timezone.now()
            mark.approved_by = self.context["request"].user
            mark.save(update_fields=["approved_at", "approved_by"])
        participants = validated_data.pop("students", None)
        if participants is not None and instance.student_attendance.exclude(student__in=participants).filter(attendance__in=[Lesson.Attendance.PRESENT, Lesson.Attendance.LATE]).exists():
            raise serializers.ValidationError({"students": "A student marked Present or Late cannot be removed from this lesson."})
        if validated_data.get("starts_at", instance.starts_at) > timezone.now() and (instance.attendance != Lesson.Attendance.SCHEDULED or instance.student_attendance.exclude(attendance=Lesson.Attendance.SCHEDULED).exists()):
            raise serializers.ValidationError({"starts_at": "Clear student attendance before moving this lesson into the future."})
        if participants is not None and instance.attendance != Lesson.Attendance.SCHEDULED:
            for person in list(instance.students.all()) or [instance.student]:
                LessonStudentAttendance.objects.get_or_create(lesson=instance, student=person, defaults={"attendance": instance.attendance})
        people = participants if participants is not None else (list(instance.students.all()) or [instance.student])
        self.check_availability(people, validated_data.get("instructor", instance.instructor), validated_data.get("starts_at", instance.starts_at), validated_data.get("duration_minutes", instance.duration_minutes), instance)
        changed = any(getattr(instance, field) != validated_data[field] for field in (
            "student", "instructor", "starts_at", "duration_minutes",
        ) if field in validated_data) or participants is not None
        reservation = getattr(instance, "vehicle_reservation", None)
        result = super().update(instance, validated_data)
        if participants is not None:
            result.students.set(participants)
            if result.student_attendance.exists():
                result.student_attendance.exclude(student__in=participants).filter(attendance=Lesson.Attendance.SCHEDULED).delete()
                for person in participants:
                    LessonStudentAttendance.objects.get_or_create(lesson=result, student=person)
        if changed and reservation:
            from vehicles.services import save_reservation
            save_reservation({"lesson": result}, instance=reservation)
        return result

    class Meta:
        model = Lesson
        validators = []  # Scheduling checks cover both primary and group students.
        fields = (
            "id", "student", "students", "student_name", "student_names", "branch_id", "vehicle", "attendance_student", "class_type", "class_course", "approve_attendance_student", "student_attendance", "previous_students", "can_approve", "instructor", "instructor_name", "branch",
            "starts_at", "ends_at", "duration_minutes", "attendance", "vehicle_registration", "route", "learner_count",
        )


class LessonFilters(BranchFilterSerializer):
    attendance = serializers.ChoiceField(choices=Lesson.Attendance.choices, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if "date_from" in attrs and "date_to" in attrs and attrs["date_from"] > attrs["date_to"]:
            raise serializers.ValidationError("date_to must be on or after date_from.")
        return attrs
