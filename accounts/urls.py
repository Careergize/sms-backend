from django.urls import path

from .views import LoginAPIView, LogoutAPIView, ProfileAPIView, StudentLoginAPIView, StudentPortalAPIView

urlpatterns = [
    path("login/", LoginAPIView.as_view()),
    path("student-login/", StudentLoginAPIView.as_view()),
    path("student-portal/", StudentPortalAPIView.as_view()),
    path("logout/", LogoutAPIView.as_view()),
    path("me/", ProfileAPIView.as_view()),
]
