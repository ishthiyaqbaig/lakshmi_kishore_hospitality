from django.urls import path

from .approval_views import ApprovalPolicyTransitionView, ApprovalPolicyView
from .closure_views import ClosureView
from .presentation_views import (
    CurrentBrandingView,
    PresentationPreviewView,
    PresentationView,
)
from .views import (
    DepartmentDetailPatchView,
    DepartmentListCreateView,
    DocumentSequenceDetailPatchView,
    DocumentSequenceListCreateView,
    HospitalProfileView,
    ServiceCatalogDetailPatchView,
    ServiceCatalogListCreateView,
    SpecializationListCreateView,
    TariffDetailPatchView,
    TariffHistoryView,
    TariffListCreateView,
    TariffResolveView,
    TariffRevisionCreateView,
)

urlpatterns = [
    path("approval-policies/", ApprovalPolicyView.as_view()),
    path("approval-policies/<uuid:version_id>/<str:action>/", ApprovalPolicyTransitionView.as_view()),
    path("closures/", ClosureView.as_view()),
    path("closures/<uuid:closure_id>/", ClosureView.as_view()),
    path("presentation/", PresentationView.as_view()),
    path("presentation/preview/", PresentationPreviewView.as_view()),
    path("branding/current/", CurrentBrandingView.as_view()),
    path("hospital-profile/", HospitalProfileView.as_view(), name="admin-hospital-profile"),
    path("departments/", DepartmentListCreateView.as_view(), name="admin-departments"),
    path(
        "departments/<uuid:pk>/",
        DepartmentDetailPatchView.as_view(),
        name="admin-department-detail",
    ),
    path(
        "specializations/",
        SpecializationListCreateView.as_view(),
        name="admin-specializations",
    ),
    path(
        "specializations/<uuid:pk>/",
        SpecializationListCreateView.as_view(),
        name="admin-specialization-detail",
    ),
    path(
        "service-catalog/",
        ServiceCatalogListCreateView.as_view(),
        name="admin-service-catalog",
    ),
    path(
        "service-catalog/<uuid:pk>/",
        ServiceCatalogDetailPatchView.as_view(),
        name="admin-service-catalog-detail",
    ),
    path("tariffs/", TariffListCreateView.as_view(), name="admin-tariffs"),
    path("tariffs/resolve/", TariffResolveView.as_view(), name="admin-tariffs-resolve"),
    path(
        "tariffs/<uuid:pk>/",
        TariffDetailPatchView.as_view(),
        name="admin-tariff-detail",
    ),
    path("tariffs/<uuid:pk>/revisions/", TariffRevisionCreateView.as_view(), name="admin-tariff-revision"),
    path("tariffs/<uuid:pk>/history/", TariffHistoryView.as_view(), name="admin-tariff-history"),
    path(
        "document-sequences/",
        DocumentSequenceListCreateView.as_view(),
        name="admin-document-sequences",
    ),
    path(
        "document-sequences/<uuid:pk>/",
        DocumentSequenceDetailPatchView.as_view(),
        name="admin-document-sequence-detail",
    ),
]
