from django.urls import path

from .views import AttendanceAPIView, ClassHistoryAPIView

urlpatterns = [path("", AttendanceAPIView.as_view()), path("class-history/<int:student_id>/", ClassHistoryAPIView.as_view())]
