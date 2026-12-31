"""Explicit investigation/review and audit completion using canonical statuses/history."""

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from . import services as svc
from .models import (
    AuditChecklistStatus,
    CapaStatus,
    GrievanceStatus,
    IncidentStatus,
)
from .permissions import (
    QLT_READ_WORKSPACES,
    QLT_STAFF_WORKFLOW_ROLES,
    QualityPortalPermission,
)
from .serializers import (
    QualityAuditRunSerializer,
    QualityGrievanceSerializer,
    QualityIncidentSerializer,
)


class QualityReviewInput(serializers.Serializer):
    notes = serializers.CharField(max_length=4000)


class QualityInvestigationInput(serializers.Serializer):
    findings = serializers.CharField(max_length=4000)
    contributing_factors = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )
    root_cause = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )
    recommendations = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )


class QualityWorkflowView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES + ("R-15",)

    @extend_schema(
        summary="Record Quality investigation, review or audit completion",
        request=QualityReviewInput,
        responses={200: dict},
        tags=["Quality"],
    )
    def post(self, request, resource, record_id, operation):
        contract = {
            ("incidents", "start"): (
                "incident",
                PermissionAction.UPDATE,
                svc._scoped_incidents_queryset,
                QualityIncidentSerializer,
            ),
            ("incidents", "review"): (
                "incident",
                PermissionAction.APPROVE,
                svc._scoped_incidents_queryset,
                QualityIncidentSerializer,
            ),
            ("grievances", "investigate"): (
                "grievance",
                PermissionAction.UPDATE,
                svc._scoped_grievances_queryset,
                QualityGrievanceSerializer,
            ),
            ("checklists/runs", "complete"): (
                "audit_checklist",
                PermissionAction.APPROVE,
                None,
                QualityAuditRunSerializer,
            ),
        }.get((resource, operation))
        if contract is None:
            raise NotFound()
        code, permission, factory, output = contract
        actor = svc.resolve_quality_actor_context(
            request, required_permissions=[("FR-QLT", code, permission)]
        )
        form = (
            QualityInvestigationInput
            if resource == "grievances"
            else QualityReviewInput
        )(data=request.data)
        form.is_valid(raise_exception=True)
        with transaction.atomic():
            qs = factory(actor) if factory else svc.list_audit_runs_queryset(request)
            obj = qs.select_for_update(of=("self",)).filter(id=record_id).first()
            if obj is None:
                raise NotFound()
            previous = obj.status
            if resource == "incidents":
                if operation == "start":
                    if obj.status != IncidentStatus.ASSIGNED:
                        raise ValidationError(
                            "Only assigned incidents can begin investigation."
                        )
                    if obj.investigator_id != actor.user.id and not (
                        actor.is_hospital_scoped and actor.role_code in ("R-01", "R-02")
                    ):
                        raise PermissionDenied(
                            "Assigned investigator or Quality lead required."
                        )
                    obj.status = IncidentStatus.UNDER_INVESTIGATION
                else:
                    if (
                        obj.status != IncidentStatus.UNDER_INVESTIGATION
                        or not obj.investigation_findings.strip()
                        or not obj.root_cause_analysis.strip()
                    ):
                        raise ValidationError(
                            "Complete investigation findings and root cause analysis before review."
                        )
                    if not (
                        actor.is_hospital_scoped and actor.role_code in ("R-01", "R-02")
                    ):
                        raise PermissionDenied(
                            "Authorized hospital Quality approver required."
                        )
                    obj.reviewed_by = actor.user
                    obj.reviewed_at = timezone.now()
                    obj.status = (
                        IncidentStatus.CAPA_PENDING
                        if obj.capa_actions.filter(
                            status__in=[
                                CapaStatus.OPEN,
                                CapaStatus.IN_PROGRESS,
                                CapaStatus.IMPLEMENTED,
                            ]
                        ).exists()
                        else IncidentStatus.INVESTIGATION_REVIEWED
                    )
            elif resource == "grievances":
                if obj.status not in (
                    GrievanceStatus.ASSIGNED,
                    GrievanceStatus.UNDER_REVIEW,
                ):
                    raise ValidationError(
                        "Grievance must be assigned before investigation."
                    )
                if obj.assigned_to_user_id != actor.user.id and not (
                    actor.is_hospital_scoped and actor.role_code in ("R-01", "R-02")
                ):
                    raise PermissionDenied(
                        "Assigned grievance investigator or Quality lead required."
                    )
                obj.status = GrievanceStatus.UNDER_REVIEW
            else:
                if obj.status != AuditChecklistStatus.CAPA_REQUIRED:
                    raise ValidationError(
                        "Only audits requiring CAPA can be completed."
                    )
                if (
                    not obj.capa_actions.exists()
                    or obj.capa_actions.exclude(
                        status__in=[CapaStatus.VERIFIED, CapaStatus.CANCELLED]
                    ).exists()
                ):
                    raise ValidationError(
                        "Link and independently verify required CAPA actions before audit completion."
                    )
                obj.status = AuditChecklistStatus.COMPLETED
            obj.save()
            svc._record_status_history(
                hospital=actor.hospital,
                entity_type=type(obj).__name__,
                entity_id=obj.id,
                from_status=previous,
                to_status=obj.status,
                action_code=f"{code}.{operation}",
                actor=actor,
                reason_or_notes=form.validated_data.get(
                    "notes", form.validated_data.get("findings", "")
                ),
                metadata=dict(form.validated_data),
            )
            record_audit_event(
                request=request,
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                action=f"qlt.{code}.{operation}",
                module_code="FR-QLT",
                resource_type=type(obj).__name__,
                resource_id=obj.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={"status": obj.status},
            )
        return api_success(output(obj).data, request=request)
