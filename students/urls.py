from django.urls import path, re_path
from .messages import StudentMessageCollectionAPIView

from .licences import LicenceDownloadAPIView, LicenceForm14APIView, LicenceRecordAPIView, LicenceRegisterAPIView

from .views import StudentAccessAPIView, FeeProofDownloadAPIView, StudentCollectionAPIView, StudentDetailAPIView
from .payment_reviews import PaymentReviewCollectionAPIView, PaymentReviewAPIView

urlpatterns = [
    path("messages/", StudentMessageCollectionAPIView.as_view()),
    path("fee-proofs/<int:identifier>/", FeeProofDownloadAPIView.as_view()),
    path("payment-reviews/", PaymentReviewCollectionAPIView.as_view()),
    path("payment-reviews/<int:identifier>/", PaymentReviewAPIView.as_view()),
    path("", StudentCollectionAPIView.as_view()),
    path("licences/", LicenceRegisterAPIView.as_view()),
    re_path(r"^licences/export\.(?P<extension>xlsx|pdf)$", LicenceRegisterAPIView.as_view()),
    path("licences/<int:identifier>/", LicenceRecordAPIView.as_view()),
    path("licences/<int:identifier>/form14.pdf", LicenceForm14APIView.as_view()),
    re_path(r"^licences/(?P<identifier>[0-9]+)/documents/(?P<kind>ll|dl|supporting|student)/$", LicenceDownloadAPIView.as_view()),
    path("<int:identifier>/access/", StudentAccessAPIView.as_view()),
    path("<int:identifier>/", StudentDetailAPIView.as_view()),
]
