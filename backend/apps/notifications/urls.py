from django.urls import path

from .views import (
    CommunicationDispatchCollectionView,
    CommunicationDispatchRetryView,
    CommunicationEventIngestView,
    HospitalAnnouncementCollectionView,
    NotificationListView,
    NotificationMarkAllReadView,
    NotificationMarkReadView,
    NotificationPreferenceView,
    NotificationTemplateCollectionView,
    NotificationUnreadCountView,
)

from .views import AnnouncementDraftView, AnnouncementTransitionView, AnnouncementHistoryView
from .views import (TemplateHistoryView, TemplatePreviewView, CommunicationOverviewView,
                    ProviderHealthView, DispatchDetailView, DeliveryReceiptView, CommunicationOptionsView, CommunicationReportExportView)

from .views import StaffCommunicationView

from .views import CommunicationReminderConfigView, CommunicationConfigurationHistoryView, CommunicationDiagnosticsView

urlpatterns = [
    path("configuration/diagnostics/", CommunicationDiagnosticsView.as_view()),
    path("reminders/", CommunicationReminderConfigView.as_view()),
    path("configuration/history/", CommunicationConfigurationHistoryView.as_view()),
    path("staff/announcements/", StaffCommunicationView.as_view()),
    path("staff/options/", StaffCommunicationView.as_view(), {"operation": "options"}),
    path("staff/history/", StaffCommunicationView.as_view(), {"operation": "history"}),
    path("staff/announcements/<uuid:pk>/history/", StaffCommunicationView.as_view(), {"operation": "audit"}),
    path("staff/announcements/<uuid:pk>/draft/", StaffCommunicationView.as_view()),
    path("staff/announcements/<uuid:pk>/transition/", StaffCommunicationView.as_view()),

    path("announcements/drafts/", AnnouncementDraftView.as_view()),
    path("announcements/<uuid:announcement_id>/draft/", AnnouncementDraftView.as_view()),
    path("announcements/<uuid:announcement_id>/transition/", AnnouncementTransitionView.as_view()),
    path("announcements/<uuid:announcement_id>/history/", AnnouncementHistoryView.as_view()),
    path("options/", CommunicationOptionsView.as_view()),
    path("reports/export/", CommunicationReportExportView.as_view()),
    path("overview/", CommunicationOverviewView.as_view()),
    path("providers/", ProviderHealthView.as_view()),
    path("templates/preview/", TemplatePreviewView.as_view()),
    path("templates/<uuid:template_id>/history/", TemplateHistoryView.as_view()),
    path("dispatches/<uuid:dispatch_id>/", DispatchDetailView.as_view()),
    path("receipts/<str:channel>/", DeliveryReceiptView.as_view()),
    path("", NotificationListView.as_view(), name="notifications-list"),
    path("unread-count/", NotificationUnreadCountView.as_view(), name="notifications-unread-count"),
    path("read-all/", NotificationMarkAllReadView.as_view(), name="notifications-mark-all-read"),
    path(
        "<uuid:notification_id>/read/",
        NotificationMarkReadView.as_view(),
        name="notifications-mark-read",
    ),
    path("preferences/", NotificationPreferenceView.as_view(), name="notifications-preferences"),
    path("templates/", NotificationTemplateCollectionView.as_view(), name="notifications-templates"),
    path("dispatches/", CommunicationDispatchCollectionView.as_view(), name="notifications-dispatches"),
    path(
        "dispatches/<str:dispatch_id>/retry/",
        CommunicationDispatchRetryView.as_view(),
        name="notifications-dispatch-retry",
    ),
    path("announcements/", HospitalAnnouncementCollectionView.as_view(), name="notifications-announcements"),
    path("events/", CommunicationEventIngestView.as_view(), name="notifications-events-ingest"),
]
