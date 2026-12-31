from django.urls import path

from .backup_views import (
    SystemBackupListCreateView,
    SystemBackupScheduleView,
    SystemBackupVerifyView,
    SystemRestoreDecisionView,
    SystemRestoreRejectView,
    SystemRestoreRequestListCreateView,
)
from .health import (
    SystemConfigurationHistoryView,
    SystemConfigurationRollbackView,
    SystemConfigurationView,
    SystemHealthView,
)
from .notice import OperationalNoticeView
from .retention import RetireBackupView
from .views import AuditEventExportView, AuditEventListView

urlpatterns = [
    path("notice/", OperationalNoticeView.as_view(), name="system-operational-notice"),
    path("configuration/history/", SystemConfigurationHistoryView.as_view(), name="system-configuration-history"),
    path("configuration/rollback/", SystemConfigurationRollbackView.as_view(), name="system-configuration-rollback"),
    path("health/", SystemHealthView.as_view(), name="system-health"),
    path("configuration/", SystemConfigurationView.as_view(), name="system-configuration"),
    path("events/export/", AuditEventExportView.as_view(), name="audit-events-export"),
    path("events/", AuditEventListView.as_view(), name="audit-events-list"),
    path("backups/", SystemBackupListCreateView.as_view(), name="system-backups"),
    path("backups/schedule/", SystemBackupScheduleView.as_view(), name="system-backup-schedule"),
    path("backups/retirement-policy/", RetireBackupView.as_view()),
    path("backups/<uuid:backup_id>/retire/", RetireBackupView.as_view()),
    path("backups/<uuid:backup_id>/verify/", SystemBackupVerifyView.as_view(), name="system-backup-verify"),
    path("restores/", SystemRestoreRequestListCreateView.as_view(), name="system-restores"),
    path("restores/<uuid:restore_id>/approve/", SystemRestoreDecisionView.as_view(), name="system-restore-approve"),
    path("restores/<uuid:restore_id>/reject/", SystemRestoreRejectView.as_view(), name="system-restore-reject"),
]
