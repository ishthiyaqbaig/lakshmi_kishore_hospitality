from django.urls import path

from .measurements import QualityMeasurementView
from .operations import (
    QualityEntityHistoryView,
    QualityExportView,
    QualityFeedbackView,
    QualityOperationalMetadataView,
)
from .views import (
    InfectionControlCollectionView,
    InfectionControlStatusUpdateView,
    QualityAuditRunCollectionView,
    QualityAuditTemplateCollectionView,
    QualityAuditTemplateLifecycleView,
    QualityCapaCollectionView,
    QualityCapaStatusUpdateView,
    QualityCategoryCollectionView,
    QualityGrievanceAssignView,
    QualityGrievanceCloseView,
    QualityGrievanceCollectionView,
    QualityGrievanceHistoryView,
    QualityGrievanceResolveView,
    QualityIncidentAssignView,
    QualityIncidentCloseView,
    QualityIncidentCollectionView,
    QualityIncidentHistoryView,
    QualityIncidentInvestigateView,
    QualityIndicatorReportView,
)
from .workflows import QualityWorkflowView

urlpatterns = [
    path("measurements/", QualityMeasurementView.as_view(), name="qlt-measurements"),
    path("feedback/", QualityFeedbackView.as_view(), name="qlt-feedback"),
    path("workflow/<path:resource>/<uuid:record_id>/<str:operation>/", QualityWorkflowView.as_view(), name="qlt-workflow"),
    path("operations/", QualityOperationalMetadataView.as_view(), name="qlt-operations"),
    path("reports/<path:resource>/export/", QualityExportView.as_view(), name="qlt-export"),
    path("history/<path:resource>/<uuid:record_id>/", QualityEntityHistoryView.as_view(), name="qlt-history"),
    path("categories/", QualityCategoryCollectionView.as_view(), name="qlt-categories"),
    path("grievances/", QualityGrievanceCollectionView.as_view(), name="qlt-grievances"),
    path("grievances/<str:grievance_id>/assign/", QualityGrievanceAssignView.as_view(), name="qlt-grievance-assign"),
    path("grievances/<str:grievance_id>/resolve/", QualityGrievanceResolveView.as_view(), name="qlt-grievance-resolve"),
    path("grievances/<str:grievance_id>/close/", QualityGrievanceCloseView.as_view(), name="qlt-grievance-close"),
    path("grievances/<str:grievance_id>/history/", QualityGrievanceHistoryView.as_view(), name="qlt-grievance-history"),
    path("incidents/", QualityIncidentCollectionView.as_view(), name="qlt-incidents"),
    path("incidents/<str:incident_id>/assign/", QualityIncidentAssignView.as_view(), name="qlt-incident-assign"),
    path("incidents/<str:incident_id>/investigate/", QualityIncidentInvestigateView.as_view(), name="qlt-incident-investigate"),
    path("incidents/<str:incident_id>/close/", QualityIncidentCloseView.as_view(), name="qlt-incident-close"),
    path("incidents/<str:incident_id>/history/", QualityIncidentHistoryView.as_view(), name="qlt-incident-history"),
    path("infections/", InfectionControlCollectionView.as_view(), name="qlt-infections"),
    path("infections/<str:infection_id>/status/", InfectionControlStatusUpdateView.as_view(), name="qlt-infection-status"),
    path("capas/", QualityCapaCollectionView.as_view(), name="qlt-capas"),
    path("capas/<str:capa_id>/status/", QualityCapaStatusUpdateView.as_view(), name="qlt-capa-status"),
    path("checklists/templates/", QualityAuditTemplateCollectionView.as_view(), name="qlt-checklist-templates"),
    path("checklists/templates/<str:template_id>/<str:action_name>/", QualityAuditTemplateLifecycleView.as_view(), name="qlt-checklist-template-lifecycle"),
    path("checklists/runs/", QualityAuditRunCollectionView.as_view(), name="qlt-checklist-runs"),
    path("indicators/", QualityIndicatorReportView.as_view(), name="qlt-indicators"),
]