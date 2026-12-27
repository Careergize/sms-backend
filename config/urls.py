from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from reports.assistant_pdf import AssistantPdfAPIView
from payroll.views import PayrollAPIView

def health_check(request):
    return JsonResponse({"status": "ok", "service": "SMS API"})

urlpatterns = [
    path("", health_check),
    path("admin/", admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/branches/", include("branches.urls")),
    path("api/catalog/", include("catalog.urls")),
    path("api/students/", include("students.urls")),
    path("api/instructors/", include("instructors.urls")),
    path("api/lessons/", include("lessons.urls")),
    path("api/attendance/", include("attendance.urls")),
    path("api/payroll/", PayrollAPIView.as_view()),
    path("api/staff-attendance/", include("attendance.staff_urls")),
    path("api/vehicles/", include("vehicles.urls")),
    path("api/assistant/pdf/", AssistantPdfAPIView.as_view()),
    path("api/enquiries/", include("enquiries.urls")),
    path("api/", include("reports.urls")),
]
