from rest_framework import serializers

CAR_COURSES = {"manual", "automatic", "practice-manual", "practice-auto"}


def matches_vehicle(course, vehicle_kind):
    if not vehicle_kind:
        return False
    if course == "practice-manual":
        return vehicle_kind == "manual"
    if course == "practice-auto":
        return vehicle_kind == "automatic"
    if course == "refresher":
        return vehicle_kind in ("manual", "automatic")
    return course == vehicle_kind or (vehicle_kind == "two-wheeler" and course.startswith("two-wheeler"))


def assign_courses(attrs, instance=None):
    if "courses" in attrs:
        courses = attrs["courses"]
        if len(courses) != len(set(courses)):
            raise serializers.ValidationError({"courses": "Select each course only once."})
        if {"two-wheeler-gear", "two-wheeler-auto"}.intersection(courses):
            courses = [course for course in courses if course != "two-wheeler"]
            attrs["courses"] = courses
        if "course" in attrs and attrs["course"] != courses[0]:
            raise serializers.ValidationError({"courses": "The first selected course must match course when both fields are supplied."})
        attrs["course"] = courses[0]
    elif "course" in attrs:
        attrs["courses"] = instance.course_codes if instance and attrs["course"] == instance.course else [attrs["course"]]
    elif instance is None:
        raise serializers.ValidationError({"courses": "Select at least one course."})
    return attrs
