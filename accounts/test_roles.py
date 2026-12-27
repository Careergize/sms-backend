from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from branches.models import Branch
from students.models import Student
from instructors.models import Instructor
from lessons.models import Lesson
from django.utils import timezone
from datetime import timedelta


class StaffRoleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        branch = Branch.objects.create(code="roles", name="Roles branch")
        self.student = Student.objects.create(code="roles-student", name="Student", branch=branch,
            course="manual", enrolled_on=date.today(), total_fee=1000, amount_paid=500)
        Instructor.objects.create(code="roles-instructor", name="Instructor", mobile="9000000000", email="demo@example.com",
            address="Private address", emergency_contact_number="9000000001", branch=branch,
            experience_years=2, licence_number="DEMO", licence_valid_until=date(2030, 1, 1), joined_on=date.today())

    def login_role(self, role):
        user = get_user_model().objects.create_user(username=role, is_staff=True)
        if role != "unassigned":
            group, _ = Group.objects.get_or_create(name=role.title())
            user.groups.add(group)
        if role == "reception":
            from accounts.models import StaffBranch
            StaffBranch.objects.create(user=user, branch=self.student.branch)
        self.client.force_authenticate(user)
        return user

    def test_manager_retains_financial_and_full_access(self):
        self.login_role("manager")
        self.assertEqual(self.client.get("/api/auth/me/").data["role"], "manager")
        self.assertIn("total_fee", self.client.get("/api/students/").data[0])
        self.assertEqual(self.client.get("/api/vehicles/fuel/").status_code, 200)

    def test_reception_cannot_read_or_change_financial_information(self):
        self.login_role("reception")
        self.assertEqual(self.client.get("/api/students/").status_code, 200)
        for key in ("payment", "total_fee", "amount_paid"):
            self.assertNotIn(key, self.client.get("/api/students/").data[0])
        details = self.client.get(f"/api/students/{self.student.pk}/").data
        for key in ("pending_amount", "payment_proofs", "total_fee"):
            self.assertNotIn(key, details)
        for path in ("/api/dashboard/", "/api/reports/", "/api/operations/", "/api/vehicles/fuel/", "/api/vehicles/maintenance/", "/api/students/?payment=paid"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.patch(f"/api/students/{self.student.pk}/", {"amount_paid": 1000}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/students/{self.student.pk}/", {"phone": "9000000000"}, format="json").status_code, 200)

    def test_instructor_has_operational_read_access_and_limited_writes(self):
        self.login_role("instructor")
        for path in ("/api/vehicles/", "/api/lessons/", "/api/students/", "/api/instructors/"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(set(self.client.get("/api/students/").data[0]), {"id", "code", "name", "branch", "course", "courses", "status"})
        self.assertNotIn("licence_number", self.client.get("/api/instructors/").data[0])
        for path in ("/api/enquiries/", "/api/reports/", "/api/students/licences/", f"/api/students/{self.student.pk}/", "/api/vehicles/fuel/"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.post("/api/vehicles/", {}).status_code, 403)
        self.assertEqual(self.client.patch("/api/lessons/1/", {"student": self.student.pk}).status_code, 403)
        # Validation/lookup failures prove these permitted operations reached the view.
        self.assertEqual(self.client.patch("/api/lessons/1/", {"attendance": "present"}).status_code, 404)
        self.assertEqual(self.client.post("/api/attendance/", {}).status_code, 400)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(),
            starts_at=(timezone.now() - timedelta(days=1)).replace(minute=0, second=0, microsecond=0))
        self.assertEqual(self.client.patch(f"/api/lessons/{lesson.pk}/", {"attendance": "present"}).status_code, 200)
        self.assertEqual(self.client.post("/api/attendance/", {"kind": "students", "person": self.student.pk,
            "date": timezone.localdate().isoformat(), "status": "present"}, format="json").status_code, 200)

    def test_unassigned_staff_are_denied(self):
        self.login_role("unassigned")
        self.assertEqual(self.client.get("/api/students/").status_code, 403)

    def test_instructor_updates_route_count_and_reserved_schedule_atomically(self):
        from vehicles.models import Vehicle, Reservation
        self.login_role("instructor")
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(), starts_at=start)
        vehicle = Vehicle.objects.create(registration="ROUTE-1", name="Training car", branch=self.student.branch, kind="manual")
        reservation = Reservation.objects.create(vehicle=vehicle, lesson=lesson, instructor=lesson.instructor,
            purpose="lesson", starts_at=start, ends_at=start + timedelta(hours=1))
        path = f"/api/lessons/{lesson.pk}/"
        moved = start + timedelta(hours=2)
        response = self.client.patch(path, {"route": "School to town", "learner_count": 4,
            "starts_at": moved.isoformat()}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        lesson.refresh_from_db()
        reservation.refresh_from_db()
        self.assertEqual((lesson.route, lesson.learner_count), ("School to town", 4))
        self.assertEqual(reservation.starts_at, moved)
        self.assertEqual(reservation.ends_at, moved + timedelta(hours=1))
        blocked = moved + timedelta(hours=2)
        Reservation.objects.create(vehicle=vehicle, purpose="block", starts_at=blocked, ends_at=blocked + timedelta(hours=1))
        response = self.client.patch(path, {"starts_at": blocked.isoformat(), "learner_count": 2}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        lesson.refresh_from_db()
        reservation.refresh_from_db()
        self.assertEqual(lesson.starts_at, moved)
        self.assertEqual(lesson.learner_count, 4)
        self.assertEqual(reservation.starts_at, moved)
        self.assertEqual(self.client.patch(path, {"learner_count": 0}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"instructor": lesson.instructor_id}, format="json").status_code, 403)

    def test_scheduling_with_vehicle_saves_route_and_count(self):
        from vehicles.models import Vehicle
        self.login_role("reception")
        vehicle = Vehicle.objects.create(registration="ROUTE-2", name="Training car", branch=self.student.branch, kind="manual")
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        response = self.client.post("/api/vehicles/reservations/", {"vehicle": vehicle.pk,
            "new_student": self.student.pk, "instructor": Instructor.objects.first().pk,
            "starts_at": start.isoformat(), "purpose": "lesson", "route": "Town loop", "learner_count": 4}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        lesson = Lesson.objects.get(pk=response.data["lesson"])
        self.assertEqual((lesson.route, lesson.learner_count), ("Town loop", 4))

    def test_instructor_schedules_named_group_and_checks_all_students(self):
        from attendance.views import lesson_marks
        self.login_role("instructor")
        second = Student.objects.create(code="second", name="Second learner", branch=self.student.branch,
            course="manual", enrolled_on=date.today())
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        payload = {"students": [self.student.pk, second.pk], "branch_id": self.student.branch_id,
            "instructor": Instructor.objects.first().pk, "starts_at": start.isoformat(), "route": "Town loop"}
        response = self.client.post("/api/lessons/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        lesson = Lesson.objects.get(pk=response.data["id"])
        self.assertEqual(set(lesson.students.values_list("pk", flat=True)), {self.student.pk, second.pk})
        self.assertEqual(response.data["learner_count"], 2)
        self.assertEqual(set(response.data["student_names"]), {self.student.name, second.name})
        self.assertEqual(self.client.get("/api/lessons/").data[0]["students"], response.data["students"])
        self.assertEqual(self.client.post("/api/lessons/", payload, format="json").status_code, 400)
        # A secondary participant also blocks scheduling with another instructor.
        teacher = Instructor.objects.first()
        teacher.pk = None
        teacher.code = "second-teacher"
        teacher.licence_number = "SECOND"
        teacher.save()
        payload.update(students=[second.pk], instructor=teacher.pk)
        blocked = self.client.post("/api/lessons/", payload, format="json")
        self.assertEqual(blocked.status_code, 400, blocked.data)
        self.assertIn("students", blocked.data)
        lesson.attendance = "present"
        lesson.save()
        marks = lesson_marks([self.student.pk, second.pk], timezone.localdate(start), timezone.localdate(start))
        self.assertEqual(len(marks), 2)

    def test_group_branch_and_vehicle_failures_do_not_create_lesson(self):
        from vehicles.models import Vehicle
        self.login_role("instructor")
        branch = Branch.objects.create(code="other", name="Other branch")
        outsider = Student.objects.create(code="outsider", name="Other student", branch=branch,
            course="manual", enrolled_on=date.today())
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        payload = {"students": [self.student.pk, outsider.pk], "branch_id": self.student.branch_id,
            "instructor": Instructor.objects.first().pk, "starts_at": start.isoformat()}
        response = self.client.post("/api/lessons/", payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Lesson.objects.exists())
        vehicle = Vehicle.objects.create(registration="OTHER", name="Other car", branch=branch, kind="manual")
        payload.update(students=[self.student.pk], vehicle=vehicle.pk)
        response = self.client.post("/api/lessons/", payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Lesson.objects.exists())
        payload.update(students=[], vehicle=None)
        self.assertEqual(self.client.post("/api/lessons/", payload, format="json").status_code, 400)

    def test_instructor_replaces_and_adds_students_to_reserved_lesson(self):
        from vehicles.models import Vehicle, Reservation
        self.login_role("instructor")
        branch = self.student.branch
        second = Student.objects.create(code="replacement", name="Replacement", branch=branch, course="manual", enrolled_on=date.today())
        third = Student.objects.create(code="additional", name="Additional", branch=branch, course="manual", enrolled_on=date.today())
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(), starts_at=start)
        lesson.students.add(self.student)
        vehicle = Vehicle.objects.create(registration="EDIT-GROUP", name="Training car", branch=branch, kind="manual")
        reservation = Reservation.objects.create(vehicle=vehicle, lesson=lesson, instructor=lesson.instructor, purpose="lesson",
            starts_at=start, ends_at=start + timedelta(hours=1))
        path = f"/api/lessons/{lesson.pk}/"
        response = self.client.patch(path, {"students": [second.pk, third.pk]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        lesson.refresh_from_db()
        self.assertEqual(lesson.student_id, second.pk)
        self.assertEqual(set(lesson.students.values_list("pk", flat=True)), {second.pk, third.pk})
        self.assertEqual(lesson.learner_count, 2)
        self.assertTrue(Reservation.objects.filter(pk=reservation.pk, lesson=lesson).exists())
        self.assertEqual(self.client.patch(path, {"students": []}, format="json").status_code, 400)
        conflict = Lesson.objects.create(student=self.student, instructor=lesson.instructor, starts_at=start + timedelta(hours=2))
        conflict.students.add(self.student)
        response = self.client.patch(path, {"students": [second.pk, third.pk, self.student.pk], "starts_at": conflict.starts_at.isoformat()}, format="json")
        self.assertEqual(response.status_code, 400)
        lesson.refresh_from_db()
        self.assertEqual(lesson.learner_count, 2)
        self.assertEqual(lesson.starts_at, start)

    def test_instructor_deletes_only_scheduled_unused_lessons(self):
        from vehicles.models import Vehicle, Reservation
        self.login_role("instructor")
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(), starts_at=start)
        lesson.students.add(self.student)
        vehicle = Vehicle.objects.create(registration="DELETE-GROUP", name="Training car", branch=self.student.branch, kind="manual")
        reservation = Reservation.objects.create(vehicle=vehicle, lesson=lesson, instructor=lesson.instructor, purpose="lesson",
            starts_at=start, ends_at=start + timedelta(hours=1))
        path = f"/api/lessons/{lesson.pk}/"
        lesson.attendance = "present"
        lesson.save()
        self.assertEqual(self.client.delete(path).status_code, 400)
        lesson.attendance = "scheduled"
        lesson.save()
        reservation.used_at = start
        reservation.save()
        self.assertEqual(self.client.delete(path).status_code, 400)
        reservation.used_at = None
        reservation.save()
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertFalse(Lesson.objects.filter(pk=lesson.pk).exists())
        self.assertFalse(Reservation.objects.filter(pk=reservation.pk).exists())
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())

    def test_attendance_training_totals_count_lessons_across_dates_and_groups(self):
        from attendance.models import Attendance
        self.login_role("instructor")
        self.student.planned_classes = 20
        self.student.save()
        second = Student.objects.create(code="progress-second", name="Second learner", branch=self.student.branch,
            course="manual", enrolled_on=date.today(), planned_classes=10)
        teacher = Instructor.objects.first()
        start = (timezone.localtime() - timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        for offset, mark in enumerate(["present", "late", "absent", "scheduled"]):
            lesson = Lesson.objects.create(student=self.student, instructor=teacher, starts_at=start + timedelta(hours=offset), attendance=mark)
            lesson.students.add(self.student, second)
        upcoming = Lesson.objects.create(student=self.student, instructor=teacher, starts_at=timezone.now() + timedelta(days=1))
        upcoming.students.add(self.student)
        Attendance.objects.create(student=self.student, branch=self.student.branch, date=timezone.localdate(), status="present")
        for period in ("day", "month"):
            response = self.client.get(f"/api/attendance/?kind=students&period={period}")
            self.assertEqual(response.status_code, 200, response.data)
            rows = {row["id"]: row for row in response.data["rows"]}
            self.assertEqual({key: value for key, value in rows[self.student.pk]["training"].items() if key not in ("courses", "unassigned")}, {"planned": 20, "completed": 2,
                "remaining": 18, "upcoming": 1, "absent": 1, "awaiting_mark": 1, "progress": 10})
            self.assertEqual(rows[second.pk]["training"]["completed"], 2)
            self.assertEqual(rows[second.pk]["training"]["remaining"], 8)
        # A daily presence mark does not create another completed class.
        self.assertEqual(rows[self.student.pk]["training"]["completed"], 2)

    def test_attendance_can_set_clear_and_validate_training_plan(self):
        self.login_role("instructor")
        payload = {"action": "training-plan", "person": self.student.pk, "planned_classes": 20}
        self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.planned_classes, 20)
        payload["planned_classes"] = -1
        self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 400)
        payload["planned_classes"] = None
        self.assertEqual(self.client.post("/api/attendance/", payload, format="json").status_code, 200)
        response = self.client.get("/api/attendance/?kind=students")
        row = next(row for row in response.data["rows"] if row["id"] == self.student.pk)
        self.assertIsNone(row["training"]["planned"])
        self.assertIsNone(row["training"]["remaining"])
        self.assertIsNone(row["training"]["progress"])
        self.assertNotIn("training", self.client.get("/api/attendance/?kind=instructors").data["rows"][0])

    def test_four_students_have_independent_lesson_attendance_and_balances(self):
        from attendance.views import training_totals, lesson_marks
        from lessons.models import LessonStudentAttendance
        self.login_role("instructor")
        people = [self.student]
        for index in range(3):
            people.append(Student.objects.create(code=f"individual-{index}", name=f"Learner {index}", branch=self.student.branch,
                course="manual", enrolled_on=date.today(), planned_classes=20))
        self.student.planned_classes = 20
        self.student.save()
        start = (timezone.localtime() - timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
        lesson = Lesson.objects.create(student=self.student, instructor=Instructor.objects.first(), starts_at=start, learner_count=4)
        lesson.students.set(people)
        path = f"/api/lessons/{lesson.pk}/"
        for person, mark in zip(people, ["present", "absent", "late", "scheduled"]):
            response = self.client.patch(path, {"attendance_student": person.pk, "attendance": mark}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
        # Re-saving the same mark must not add a completed class.
        self.client.patch(path, {"attendance_student": people[0].pk, "attendance": "present"}, format="json")
        response = self.client.get(path)
        marks = {item["student"]: item["attendance"] for item in response.data["student_attendance"]}
        self.assertEqual([marks[p.pk] for p in people], ["present", "absent", "late", "scheduled"])
        self.assertEqual(LessonStudentAttendance.objects.filter(lesson=lesson).count(), 4)
        totals = training_totals(people)
        self.assertEqual([totals[p.pk]["completed"] for p in people], [1, 0, 1, 0])
        self.assertEqual([totals[p.pk]["remaining"] for p in people], [19, 20, 19, 20])
        daily = lesson_marks([p.pk for p in people], timezone.localdate(start), timezone.localdate(start))
        self.assertEqual(daily[(people[1].pk, timezone.localdate(start))], "absent")
        self.assertNotIn((people[3].pk, timezone.localdate(start)), daily)
        self.assertEqual(self.client.patch(path, {"attendance": "present"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"attendance_student": 999999, "attendance": "present"}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(path).status_code, 400)
        self.assertEqual(self.client.patch(path, {"students": [people[0].pk]}, format="json").status_code, 400)
        for mark in ("present", "absent", "late", "scheduled"):
            filtered = self.client.get(f"/api/lessons/?attendance={mark}")
            self.assertEqual([row["id"] for row in filtered.data], [lesson.pk])
        future = Lesson.objects.create(student=self.student, instructor=lesson.instructor, starts_at=start + timedelta(days=3), learner_count=4)
        future.students.set(people)
        denied = self.client.patch(f"/api/lessons/{future.pk}/", {"attendance_student": people[0].pk, "attendance": "present"}, format="json")
        self.assertEqual(denied.status_code, 400)
        self.assertFalse(future.student_attendance.exists())

    def test_manual_student_can_receive_access_code_without_registration(self):
        from accounts.views import access_code_digest
        self.login_role("reception")
        self.assertIsNone(self.student.registration_id)
        path = f"/api/students/{self.student.pk}/access/"
        response = self.client.post(path, {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.access_code_digest)
        response = self.client.post(path, {"birth_date": "2000-01-15"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response["Cache-Control"], "no-store")
        code = response.data["access_code"]
        self.student.refresh_from_db()
        self.assertEqual(self.student.birth_date, date(2000, 1, 15))
        self.assertEqual(self.student.access_code_digest, access_code_digest(code))
        self.assertNotIn("access_code", self.client.get(f"/api/students/{self.student.pk}/").data)
        self.assertEqual(self.client.post(path, {"birth_date": "2001-01-15"}, format="json").status_code, 400)
        renewed = self.client.post(path, {}, format="json")
        self.assertEqual(renewed.status_code, 200)
        self.assertNotEqual(renewed.data["access_code"], code)

    def test_instructors_cannot_issue_student_keys(self):
        self.login_role("instructor")
        self.assertEqual(self.client.post(f"/api/students/{self.student.pk}/access/", {"birth_date": "2000-01-15"}, format="json").status_code, 403)

    def test_student_availability_is_owned_and_rescheduling_requires_reconfirmation(self):
        from django.core import signing
        from accounts.views import STUDENT_SESSION_SALT, issue_student_access, student_session_stamp
        from lessons.models import LessonAvailability
        from rest_framework.test import APIClient
        issue_student_access(self.student, date(2000, 1, 15))
        token = signing.dumps([self.student.pk, student_session_stamp(self.student)], salt=STUDENT_SESSION_SALT)
        portal = APIClient()
        portal.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        start = (timezone.localtime() + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        teacher = Instructor.objects.first()
        lesson = Lesson.objects.create(student=self.student, instructor=teacher, starts_at=start)
        lesson.students.add(self.student)
        path = "/api/auth/student-portal/?action=availability"
        payload = {"lesson": lesson.pk, "starts_at": start.isoformat(), "availability": "unavailable"}
        self.assertEqual(portal.post(path, payload, format="json").status_code, 204)
        lesson.refresh_from_db()
        self.assertEqual(lesson.availability_for(self.student.pk), "unavailable")
        self.assertEqual(lesson.attendance_for(self.student.pk), "scheduled")
        self.assertEqual(portal.get("/api/auth/student-portal/").data["lessons"][0]["availability"], "unavailable")
        self.login_role("instructor")
        staff = self.client.get(f"/api/lessons/{lesson.pk}/")
        self.assertEqual(staff.data["student_attendance"][0]["availability"], "unavailable")
        moved = start + timedelta(hours=2)
        self.assertEqual(self.client.patch(f"/api/lessons/{lesson.pk}/", {"starts_at": moved.isoformat()}, format="json").status_code, 200)
        lesson.refresh_from_db()
        self.assertEqual(lesson.availability_for(self.student.pk), "pending")
        self.assertEqual(portal.post(path, payload, format="json").status_code, 400)
        payload.update(starts_at=moved.isoformat(), availability="available")
        self.assertEqual(portal.post(path, payload, format="json").status_code, 204)
        self.assertEqual(LessonAvailability.objects.filter(lesson=lesson).count(), 1)
        outsider = Student.objects.create(code="availability-other",name="Other student",branch=self.student.branch,course="manual",enrolled_on=date.today())
        other = Lesson.objects.create(student=outsider,instructor=teacher,starts_at=moved + timedelta(hours=1))
        payload.update(lesson=other.pk, starts_at=other.starts_at.isoformat())
        self.assertEqual(portal.post(path, payload, format="json").status_code, 404)
        lesson.starts_at = start - timedelta(days=3)
        lesson.save()
        payload.update(lesson=lesson.pk, starts_at=lesson.starts_at.isoformat())
        self.assertEqual(portal.post(path, payload, format="json").status_code, 400)

    def test_replacing_absent_student_preserves_history_and_balance(self):
        from attendance.views import training_totals
        from lessons.models import LessonStudentAttendance
        self.login_role("instructor")
        replacement = Student.objects.create(code="slot-replacement",name="Replacement student",branch=self.student.branch,course="manual",enrolled_on=date.today(),planned_classes=20)
        self.student.planned_classes=20
        self.student.save()
        start=(timezone.localtime()-timedelta(days=1)).replace(minute=0,second=0,microsecond=0)
        lesson=Lesson.objects.create(student=self.student,instructor=Instructor.objects.first(),starts_at=start)
        lesson.students.add(self.student)
        path=f"/api/lessons/{lesson.pk}/"
        self.assertEqual(self.client.patch(path,{"attendance_student":self.student.pk,"attendance":"absent"},format="json").status_code,200)
        response=self.client.patch(path,{"students":[replacement.pk]},format="json")
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data["students"],[replacement.pk])
        self.assertEqual(response.data["previous_students"][0]["attendance"],"absent")
        self.assertTrue(LessonStudentAttendance.objects.filter(lesson=lesson,student=self.student,attendance="absent").exists())
        self.assertEqual(self.client.patch(path,{"attendance_student":replacement.pk,"attendance":"present"},format="json").status_code,200)
        totals=training_totals([self.student,replacement])
        self.assertEqual(totals[self.student.pk]["absent"],1)
        self.assertEqual(totals[self.student.pk]["remaining"],20)
        self.assertEqual(totals[replacement.pk]["completed"],1)
        self.assertEqual(totals[replacement.pk]["remaining"],19)

    def test_student_profile_saves_emergency_contacts_and_exposes_enrolment_details(self):
        from django.core import signing
        from accounts.views import STUDENT_SESSION_SALT, issue_student_access, student_session_stamp
        from rest_framework.test import APIClient
        issue_student_access(self.student,date(2000,1,15))
        token=signing.dumps([self.student.pk,student_session_stamp(self.student)],salt=STUDENT_SESSION_SALT)
        portal=APIClient()
        portal.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        payload={"name":self.student.name,"phone":"9000000000","emergency_contact_name":"Family contact",
            "emergency_contact_phone":"+91 9000000001","emergency_contact_relationship":"Sibling",
            "guardian_name":"Guardian","guardian_phone":"9000000002","birth_date":"1990-01-01"}
        response=portal.patch("/api/auth/student-portal/",payload,format="json")
        self.assertEqual(response.status_code,204,response.data)
        self.student.refresh_from_db()
        self.assertEqual(self.student.emergency_contact_name,"Family contact")
        self.assertEqual(self.student.emergency_contact_phone,"+91 9000000001")
        self.assertEqual(self.student.emergency_contact_relationship,"Sibling")
        self.assertEqual(self.student.guardian_phone,"9000000002")
        self.assertEqual(self.student.birth_date,date(2000,1,15))
        profile=portal.get("/api/auth/student-portal/").data
        self.assertEqual(profile["emergency_contact_name"],"Family contact")
        self.assertEqual(profile["student_code"],self.student.code)
        self.assertIn("enrolled_on",profile)
        self.assertIn("planned_classes",profile)
        payload["emergency_contact_phone"]="not a phone"
        self.assertEqual(portal.patch("/api/auth/student-portal/",payload,format="json").status_code,400)
        self.student.refresh_from_db()
        self.assertEqual(self.student.emergency_contact_phone,"+91 9000000001")
