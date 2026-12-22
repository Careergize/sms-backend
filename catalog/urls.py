from django.urls import path

from .views import CatalogEntryCollectionAPIView, CatalogEntryDetailAPIView
from .winners import WinnerCollectionAPIView, WinnerDetailAPIView, WinnerPhotoAPIView, PublicWinnersAPIView

urlpatterns = [
    path("winners/", WinnerCollectionAPIView.as_view()),
    path("winners/public/", PublicWinnersAPIView.as_view()),
    path("winners/<int:identifier>/", WinnerDetailAPIView.as_view()),
    path("winners/<int:identifier>/photo/", WinnerPhotoAPIView.as_view(), name="winner-photo"),
    path("", CatalogEntryCollectionAPIView.as_view()),
    path("<slug:identifier>/", CatalogEntryDetailAPIView.as_view()),
]
