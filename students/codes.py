from django.utils.text import slugify


def registration_student_code(students, name, birth_date, identifier):
    first_name = slugify(name.split()[0] if name.split() else "student") or "student"
    base = f"{first_name[:18]}-{birth_date:%d%m%Y}" if birth_date else f"{first_name[:18]}-{identifier}"
    candidate = base
    suffix = 1
    while students.filter(code__iexact=candidate).exists():
        ending = f"-{suffix}"
        candidate = base[:32 - len(ending)] + ending
        suffix += 1
    return candidate
