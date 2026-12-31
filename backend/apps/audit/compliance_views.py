"""Security/compliance evidence reporting and gated retention/disposal workflow (GOV-022)."""
import csv
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.administration.services import (
    active_hospital_for_grant,
    allocate_sequence_number,
)
from apps.common.audit import record_audit_event
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import AuditOutcome, ComplianceEvidenceRecord, ComplianceEvidenceStatus


class ComplianceEvidenceSerializer(serializers.ModelSerializer):
    owner_username = serializers.CharField(source="owner_user.username", read_only=True)

    class Meta:
        model = ComplianceEvidenceRecord
        fields = [
            "id",
            "hospital",
            "evidence_number",
            "title",
            "category",
            "source_module",
            "source_reference",
            "owner_user",
            "owner_username",
            "status",
            "retention_policy_code",
            "retention_days",
            "retention_expires_at",
            "disposal_reason",
            "disposal_requested_by",
            "disposal_approved_by",
            "disposed_at",
            "metadata",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ComplianceEvidenceCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    category = serializers.ChoiceField(
        choices=[
            "security",
            "privacy",
            "clinical_governance",
            "financial_audit",
            "backup_retention",
            "other",
        ],
        default="security",
    )
    source_module = serializers.CharField(max_length=30, default="FR-SYS")
    source_reference = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    retention_policy_code = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    retention_days = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    metadata = serializers.DictField(required=False, default=dict)


class ComplianceEvidenceListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"
    audit_resource_type = "ComplianceEvidenceRecord"
    permission_map = {
        "GET": [("FR-SYS", "audit", PermissionAction.VIEW)],
        "POST": [("FR-SYS", "audit", PermissionAction.CONFIGURE)],
    }

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        qs = ComplianceEvidenceRecord.objects.select_related("owner_user").filter(hospital=hospital)
        category = (request.query_params.get("category") or "").strip()
        if category:
            qs = qs.filter(category=category)
        status_val = (request.query_params.get("status") or "").strip()
        if status_val:
            qs = qs.filter(status=status_val)
        return paginate_queryset(qs, request, ComplianceEvidenceSerializer)

    def post(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        ser = ComplianceEvidenceCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        retention_days = data.get("retention_days")
        expires_at = (
            timezone.now() + timedelta(days=retention_days)
            if retention_days is not None and data.get("retention_policy_code")
            else None
        )
        with transaction.atomic():
            number, _, _ = allocate_sequence_number("CMP_EVIDENCE", default_prefix="CMPEV", default_padding=6)
            obj = ComplianceEvidenceRecord.objects.create(
                hospital=hospital,
                evidence_number=number,
                title=data["title"],
                category=data["category"],
                source_module=data["source_module"],
                source_reference=data.get("source_reference", ""),
                owner_user=request.user,
                retention_policy_code=data.get("retention_policy_code", ""),
                retention_days=retention_days,
                retention_expires_at=expires_at,
                metadata=data.get("metadata") or {},
                created_by=request.user,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="sys.compliance_evidence.registered",
                module_code="FR-SYS",
                resource_type="ComplianceEvidenceRecord",
                resource_id=obj.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={"evidence_number": obj.evidence_number, "category": obj.category},
            )
        return api_success(ComplianceEvidenceSerializer(obj).data, request=request, status=201)


class ComplianceEvidenceExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"
    required_permissions = [("FR-SYS", "audit", PermissionAction.EXPORT)]

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        rows = ComplianceEvidenceRecord.objects.select_related("owner_user").filter(hospital=hospital)
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="sys.compliance_evidence.exported",
            module_code="FR-SYS",
            resource_type="ComplianceEvidenceRecord",
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"count": rows.count()},
        )
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="compliance-evidence.csv"'
        writer = csv.writer(resp)
        writer.writerow(["evidence_number", "title", "category", "source_module", "status", "retention_policy_code", "retention_days", "created_at"])
        for r in rows:
            writer.writerow([r.evidence_number, r.title, r.category, r.source_module, r.status, r.retention_policy_code, r.retention_days or "", r.created_at.isoformat()])
        return resp


class ComplianceEvidenceDisposalRequestView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"
    required_permissions = [("FR-SYS", "audit", PermissionAction.CONFIGURE)]

    def post(self, request, evidence_id):
        if not getattr(settings, "FR_SYS_RETENTION_POLICY_ENABLED", False):
            raise PermissionDenied("Retention disposal workflow is inactive pending hospital policy approval.")
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        hospital = active_hospital_for_grant(request.active_grant)
        with transaction.atomic():
            obj = ComplianceEvidenceRecord.objects.select_for_update().filter(id=evidence_id, hospital=hospital).first()
            if obj is None:
                raise ValidationError({"evidence_id": "Compliance evidence record not found."})
            if obj.status not in {ComplianceEvidenceStatus.REGISTERED, ComplianceEvidenceStatus.VERIFIED}:
                raise ValidationError({"status": "Only registered or verified evidence can request disposal."})
            if not obj.retention_policy_code or obj.retention_expires_at is None or obj.retention_expires_at > timezone.now():
                raise ValidationError({"retention": "Approved retention policy and expired retention period are required."})
            obj.status = ComplianceEvidenceStatus.DISPOSAL_REQUESTED
            obj.disposal_reason = reason
            obj.disposal_requested_by = request.user
            obj.save(update_fields=["status", "disposal_reason", "disposal_requested_by", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="sys.compliance_evidence.disposal_requested",
                module_code="FR-SYS",
                resource_type="ComplianceEvidenceRecord",
                resource_id=obj.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
            )
        return api_success(ComplianceEvidenceSerializer(obj).data, request=request)


class ComplianceEvidenceDisposalApproveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"
    required_permissions = [("FR-SYS", "audit", PermissionAction.APPROVE)]

    def post(self, request, evidence_id):
        if not getattr(settings, "FR_SYS_RETENTION_POLICY_ENABLED", False):
            raise PermissionDenied("Retention disposal workflow is inactive pending hospital policy approval.")
        hospital = active_hospital_for_grant(request.active_grant)
        with transaction.atomic():
            obj = ComplianceEvidenceRecord.objects.select_for_update().filter(id=evidence_id, hospital=hospital).first()
            if obj is None:
                raise ValidationError({"evidence_id": "Compliance evidence record not found."})
            if obj.status != ComplianceEvidenceStatus.DISPOSAL_REQUESTED:
                raise ValidationError({"status": "Disposal must be requested before approval."})
            if obj.disposal_requested_by_id == request.user.id:
                raise PermissionDenied("Maker-checker violation: requester cannot approve own disposal.")
            obj.status = ComplianceEvidenceStatus.DISPOSED
            obj.disposal_approved_by = request.user
            obj.disposed_at = timezone.now()
            obj.save(update_fields=["status", "disposal_approved_by", "disposed_at", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="sys.compliance_evidence.disposed",
                module_code="FR-SYS",
                resource_type="ComplianceEvidenceRecord",
                resource_id=obj.id,
                outcome=AuditOutcome.SUCCESS,
                reason=obj.disposal_reason,
            )
        return api_success(ComplianceEvidenceSerializer(obj).data, request=request)
