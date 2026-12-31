from rest_framework.permissions import BasePermission, SAFE_METHODS


def staff_role(user):
    if not user or not user.is_authenticated or not user.is_active or not user.is_staff:
        return None
    if user.is_superuser:
        return "manager"
    groups = set(user.groups.values_list("name", flat=True))
    return next((role.lower() for role in ("Manager", "Reception", "Instructor") if role in groups), None)


class StaffRolePermission(BasePermission):
    message = "Your staff role does not have access to this action."

    def has_permission(self, request, view):
        role = staff_role(request.user)
        if not role:
            return False
        path = request.path
        if path in ("/api/auth/me/", "/api/auth/logout/"):
            return True
        if path == "/api/auth/finance/":
            return role == "reception" and request.method in (*SAFE_METHODS, "PATCH")
        if path.startswith("/api/students/payment-reviews/") or path.startswith("/api/students/fee-proofs/"):
            return role == "manager" or (role == "reception" and request.method in (*SAFE_METHODS, "POST") and
                (path.startswith("/api/students/payment-reviews/") or request.method in SAFE_METHODS))
        if role == "manager":
            return True
        if path == "/api/students/messages/":
            return request.method in ("GET", "POST", "HEAD", "OPTIONS")
        finance = path.startswith(("/api/reports/", "/api/operations/", "/api/assistant/", "/api/students/fee-proofs/",
                                   "/api/vehicles/fuel/", "/api/vehicles/maintenance/")) or "/finance/" in path
        if finance:
            return False
        if role == "reception":
            from .scope import reception_branch, scope_queryset
            reception_branch(request)
            if getattr(view, "queryset", None) is not None:
                view.queryset = scope_queryset(view.queryset.all(), request)
            if path.startswith("/api/branches/") and request.method not in SAFE_METHODS:
                return False
            if path == "/api/students/" and "payment" in request.query_params:
                return False
            if path == "/api/dashboard/":
                return False
            if request.method not in SAFE_METHODS and path.startswith("/api/students/"):
                if {"total_fee", "amount_paid", "payment", "pending_amount", "payment_proofs"} & set(request.data):
                    return False
            return path == "/api/staff-attendance/" or path.startswith(("/api/branches/", "/api/students/", "/api/instructors/", "/api/lessons/", "/api/attendance/", "/api/vehicles/", "/api/enquiries/", "/api/catalog/"))
        if path == "/api/staff-attendance/":
            return True
        if request.method in SAFE_METHODS:
            return path.startswith(("/api/lessons/", "/api/attendance/", "/api/vehicles/")) or path in (
                "/api/students/", "/api/instructors/", "/api/branches/",
            )
        if path.startswith("/api/lessons/") and path != "/api/lessons/" and request.method == "DELETE":
            return True
        if path == "/api/lessons/" and request.method == "POST":
            return bool(request.data) and set(request.data) <= {"students", "student", "instructor", "branch_id", "vehicle", "route", "learner_count", "starts_at"}
        if path == "/api/attendance/" and request.method == "POST":
            return True
        return (path.startswith("/api/lessons/") and path != "/api/lessons/" and request.method == "PATCH"
                and bool(request.data) and set(request.data) <= {"attendance", "attendance_student", "class_type", "class_course", "approve_attendance_student", "route", "learner_count", "starts_at", "duration_minutes", "students", "branch_id"})
