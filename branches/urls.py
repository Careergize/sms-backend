from django.urls import path

from .views import BranchCollectionAPIView, BranchDetailAPIView, PublicBranchCollectionAPIView

urlpatterns = [
    path("public/", PublicBranchCollectionAPIView.as_view()),
    path("", BranchCollectionAPIView.as_view()),
    path("<slug:identifier>/", BranchDetailAPIView.as_view()),
]
