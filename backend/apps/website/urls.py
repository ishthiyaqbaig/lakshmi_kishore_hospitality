from .presentation_views import (PresentationCollection, PresentationTransition, PresentationHistory, PresentationTargets, MediaCollection, MediaPublication, PublicMedia, MediaPreview, WebsiteAuditHistory, PresentationPreview, DocumentCollection, DocumentPublication, PublicDocuments, DocumentPreview, ContentVersions, PublicBrandingLogo)
from django.urls import path

from .views import (
    AdminWebsiteAppointmentRequestDecideView,
    AdminWebsiteAppointmentRequestListView,
    AdminWebsiteEnquiryListView,
    AdminWebsiteEnquiryUpdateView,
    AdminWebsitePageCollectionView,
    AdminWebsitePageDetailView,
    AdminWebsitePagePublishView,
    AdminWebsiteServiceCollectionView,
    AdminWebsiteServiceDetailView,
    AdminWebsiteServicePublishView,
    AdminWebsiteSettingsView,
    PublicWebsiteAppointmentRequestCreateView,
    PublicWebsiteDoctorAvailabilityView,
    PublicWebsiteDoctorListView,
    PublicWebsiteEnquiryCreateView,
    PublicWebsiteOverviewView,
    PublicWebsitePageDetailView,
    PublicWebsitePageListView,
    PublicWebsiteServiceListView,
)

urlpatterns = [
    path("admin/versions/<str:kind>/<uuid:content_id>/", ContentVersions.as_view()),
    path("admin/documents/", DocumentCollection.as_view()),
    path("admin/documents/<uuid:document_id>/publish/", DocumentPublication.as_view()),
    path("admin/documents/<uuid:document_id>/preview/", DocumentPreview.as_view()),
    path("public/documents/", PublicDocuments.as_view()),
    path("public/documents/<uuid:document_id>/", PublicDocuments.as_view()),
    path("admin/audit/", WebsiteAuditHistory.as_view()),
    path("admin/presentations/<uuid:row_id>/preview/", PresentationPreview.as_view()),
    path("admin/presentations/", PresentationCollection.as_view()),
    path("admin/presentations/targets/", PresentationTargets.as_view()),
    path("admin/presentations/<uuid:row_id>/transition/", PresentationTransition.as_view()),
    path("admin/presentations/<uuid:row_id>/history/", PresentationHistory.as_view()),
    path("admin/media/", MediaCollection.as_view()),
    path("admin/media/<uuid:media_id>/preview/", MediaPreview.as_view()),
    path("admin/media/<uuid:media_id>/publish/", MediaPublication.as_view()),
    path("public/branding-logo/<uuid:version_id>/", PublicBrandingLogo.as_view()),
    path("public/media/<uuid:media_id>/", PublicMedia.as_view()),
    # Public read-only & visitor intake (FR-WEB)
    path("public/overview/", PublicWebsiteOverviewView.as_view(), name="web-public-overview"),
    path("public/pages/", PublicWebsitePageListView.as_view(), name="web-public-pages"),
    path(
        "public/pages/<slug:slug>/",
        PublicWebsitePageDetailView.as_view(),
        name="web-public-page-detail",
    ),
    path("public/services/", PublicWebsiteServiceListView.as_view(), name="web-public-services"),
    path("public/doctors/", PublicWebsiteDoctorListView.as_view(), name="web-public-doctors"),
    path(
        "public/doctors/<str:doctor_id>/availability/",
        PublicWebsiteDoctorAvailabilityView.as_view(),
        name="web-public-doctor-availability",
    ),
    path(
        "public/enquiries/",
        PublicWebsiteEnquiryCreateView.as_view(),
        name="web-public-enquiries",
    ),
    path(
        "public/appointment-requests/",
        PublicWebsiteAppointmentRequestCreateView.as_view(),
        name="web-public-appointment-requests",
    ),
    # Staff CMS, publication & triage (FR-WEB)
    path("admin/pages/", AdminWebsitePageCollectionView.as_view(), name="web-admin-pages"),
    path(
        "admin/pages/<str:page_id>/publish/",
        AdminWebsitePagePublishView.as_view(),
        name="web-admin-page-publish",
    ),
    path(
        "admin/pages/<str:page_id>/",
        AdminWebsitePageDetailView.as_view(),
        name="web-admin-page-detail",
    ),
    path("admin/services/", AdminWebsiteServiceCollectionView.as_view(), name="web-admin-services"),
    path(
        "admin/services/<str:highlight_id>/publish/",
        AdminWebsiteServicePublishView.as_view(),
        name="web-admin-service-publish",
    ),
    path(
        "admin/services/<str:highlight_id>/",
        AdminWebsiteServiceDetailView.as_view(),
        name="web-admin-service-detail",
    ),
    path("admin/settings/", AdminWebsiteSettingsView.as_view(), name="web-admin-settings"),
    path("admin/enquiries/", AdminWebsiteEnquiryListView.as_view(), name="web-admin-enquiries"),
    path(
        "admin/enquiries/<str:enquiry_id>/update/",
        AdminWebsiteEnquiryUpdateView.as_view(),
        name="web-admin-enquiry-update",
    ),
    path(
        "admin/appointment-requests/",
        AdminWebsiteAppointmentRequestListView.as_view(),
        name="web-admin-appointment-requests",
    ),
    path(
        "admin/appointment-requests/<str:req_id>/decide/",
        AdminWebsiteAppointmentRequestDecideView.as_view(),
        name="web-admin-appointment-request-decide",
    ),
]
