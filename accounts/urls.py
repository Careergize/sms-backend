from django.urls import path

from .views import LoginAPIView, LogoutAPIView, ProfileAPIView, StudentLoginAPIView, StudentPortalAPIView
from .finance import ReceptionFinanceAPIView
from .users import StaffUserCollectionAPIView, StaffUserDetailAPIView

urlpatterns = [
    path("finance/", ReceptionFinanceAPIView.as_view()),
    path("users/", StaffUserCollectionAPIView.as_view()),
    path("users/<int:identifier>/", StaffUserDetailAPIView.as_view()),
    path("login/", LoginAPIView.as_view()),
    path("student-login/", StudentLoginAPIView.as_view()),
    path("student-portal/", StudentPortalAPIView.as_view()),
    path("logout/", LogoutAPIView.as_view()),
    path("me/", ProfileAPIView.as_view()),
]
