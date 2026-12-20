from django.urls import path, re_path
from .assistant_pdf import AssistantSavedReportAPIView, AssistantSavedPdfAPIView

from .views import BranchComparisonAPIView, DashboardAPIView, OperationsAPIView, TrendsAPIView

urlpatterns = [
    path("assistant/reports/", AssistantSavedReportAPIView.as_view()),
    re_path(r"^assistant/reports/(?P<identifier>[a-f0-9]{32})/pdf/$", AssistantSavedPdfAPIView.as_view()),
    path("dashboard/", DashboardAPIView.as_view()),
    path("reports/", TrendsAPIView.as_view()),
    path("reports/branch-comparison/", BranchComparisonAPIView.as_view()),
    path("operations/", OperationsAPIView.as_view()),
]
