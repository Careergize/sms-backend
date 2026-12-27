from django.urls import path

from .staff_views import StaffAttendanceAPIView

urlpatterns = [path("", StaffAttendanceAPIView.as_view())]
