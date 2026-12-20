from django.urls import path

from .views import EnquiryCollectionAPIView, EnquiryDetailAPIView, RegistrationAccessAPIView, RegistrationApprovalAPIView, RegistrationRejectionAPIView

urlpatterns = [
    path("", EnquiryCollectionAPIView.as_view()),
    path("<int:identifier>/", EnquiryDetailAPIView.as_view()),
    path("<int:identifier>/approve/", RegistrationApprovalAPIView.as_view()),
    path("<int:identifier>/reject/", RegistrationRejectionAPIView.as_view()),
    path("<int:identifier>/access/", RegistrationAccessAPIView.as_view()),
]
