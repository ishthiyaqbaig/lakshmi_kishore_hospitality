"""Administration configuration for domain-owned approval execution."""
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.common.audit import record_audit_event
from apps.iam.models import PermissionAction
from apps.iam.services import has_scoped_permission
from apps.procurement import services as procurement

from .approval_models import DepartmentalApprovalVersion
from .services import active_hospital_for_grant

WORKFLOW = "procurement.purchase_approval"
CATALOGUE = {
    WORKFLOW: {
        "owner": "FR-PRO", "name": "Requisition and purchase order approval",
        "service": "procurement.services.approve_record",
        "states": ["submitted → approved", "pending_approval → approved"],
        "actions": ["approve"], "scope": "hospital", "department_configuration": False,
        "configure_permission": ["FR-PRO", "approval_policies", "configure"],
        "approve_permission": ["FR-PRO", "approval_policies", "approve"],
        "execution_permissions": [["FR-PRO", "requisitions", "approve"], ["FR-PRO", "purchase_orders", "approve"]],
        "maker_checker": "required", "delegation": False, "escalation": False,
        "fields": ["max_requisition_amount", "max_po_amount"],
    }
}
# Domain workflows without a shared configurable policy contract remain domain-owned.
UNSUPPORTED = {
    "FR-INV": "Department issue approval uses domain authorization.",
    "FR-FIN": "Voucher, journal and expense authorities remain Finance-owned.",
    "FR-QLT": "Quality approval and verification remain Quality-owned.",
    "FR-HR": "HR decisions remain HR-owned.",
    "FR-AST": "Asset transfer and disposal controls remain asset-owned.",
    "FR-ADM": "Administration has no separate operational approval contract.",
    "FR-IAM": "IAM access and emergency approvals retain their own controls.",
}


def require_domain(request, action):
    if not has_scoped_permission(request.user, request.active_grant,
            module_code="FR-PRO", resource_code="approval_policies", action=action):
        raise PermissionDenied("The domain policy permission is required.")


class PolicyInput(serializers.Serializer):
    workflow = serializers.ChoiceField(choices=[WORKFLOW])
    reason = serializers.CharField(max_length=250)
    max_requisition_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, allow_null=True)
    max_po_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, allow_null=True)

    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise ValidationError({key: "Unsupported configuration field." for key in unknown})
        return super().to_internal_value(data)


def describe(row):
    p = row.procurement_policy
    return {"id": str(row.id), "workflow": row.workflow, "version": row.version,
            "hospital_id": str(row.hospital_id), "status": row.status, "reason": row.reason,
            "created_at": row.created_at, "activated_at": row.activated_at, "ended_at": row.ended_at,
            "max_requisition_amount": p.max_requisition_amount, "max_po_amount": p.max_po_amount,
            "require_maker_checker": p.require_maker_checker, "policy_code": p.policy_code}


def audit(request, row, action):
    record_audit_event(request=request, action="adm.approval_policy." + action, module_code="FR-ADM",
        resource_type="DepartmentalApprovalVersion", resource_id=row.id, reason=row.reason,
        after_snapshot={"workflow": row.workflow, "version": row.version, "status": row.status})


@transaction.atomic
def create_version(request, values):
    import uuid
    require_domain(request, PermissionAction.CONFIGURE)
    hospital = active_hospital_for_grant(request.active_grant)
    from .models import HospitalProfile
    HospitalProfile.objects.select_for_update().get(pk=hospital.pk)
    last = DepartmentalApprovalVersion.objects.filter(hospital=hospital, workflow=WORKFLOW).order_by("-version").first()
    version = last.version + 1 if last else 1
    policy = procurement.create_approval_policy(request=request, data={
        "hospital": hospital, "policy_code": "ADM-" + uuid.uuid4().hex[:32],
        "name": "Administrative purchase approval v" + str(version),
        "max_requisition_amount": values["max_requisition_amount"], "max_po_amount": values["max_po_amount"],
        "require_maker_checker": True, "notes": values["reason"],
    })
    row = DepartmentalApprovalVersion.objects.create(hospital=hospital, workflow=WORKFLOW,
        version=version, procurement_policy=policy, reason=values["reason"], created_by=request.user)
    audit(request, row, "drafted")
    return row


@transaction.atomic
def transition(request, row_id, action):
    from .models import HospitalProfile
    hospital = active_hospital_for_grant(request.active_grant)
    HospitalProfile.objects.select_for_update().get(pk=hospital.pk)
    row = DepartmentalApprovalVersion.objects.select_for_update().filter(id=row_id, hospital=hospital).first()
    if row is None:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    if action == "activate":
        require_domain(request, PermissionAction.APPROVE)
        if row.status != "draft" or row.created_by_id == request.user.id:
            raise PermissionDenied("An independent approver must activate a draft.")
        policy = row.procurement_policy
        if not policy.require_maker_checker or policy.is_approved:
            raise ValidationError("The domain policy is not an eligible draft.")
        procurement.approve_policy(request=request, policy=policy, notes=row.reason)
        DepartmentalApprovalVersion.objects.filter(hospital=hospital, workflow=row.workflow, status="active").update(
            status="superseded", ended_at=timezone.now())
        row.status, row.activated_at = "active", timezone.now()
    elif action == "deactivate":
        if not has_scoped_permission(request.user, request.active_grant, module_code="FR-ADM",
                resource_code="master_data", action=PermissionAction.CONFIGURE):
            raise PermissionDenied("Administration configuration permission is required.")
        require_domain(request, PermissionAction.CONFIGURE)
        if row.status != "active":
            raise ValidationError("Only an active version can be deactivated.")
        row.status, row.ended_at = "inactive", timezone.now()
    else:
        raise ValidationError("Unsupported transition.")
    row.save(update_fields=["status", "activated_at", "ended_at"])
    audit(request, row, action)
    return row


def resolve_managed_purchase_policy(hospital):
    """Return (managed, policy); an inactive managed workflow fails closed."""
    if hospital is None:
        return False, None
    versions = DepartmentalApprovalVersion.objects.filter(hospital=hospital, workflow=WORKFLOW)
    if not versions.filter(activated_at__isnull=False).exists():
        return False, None
    active = versions.filter(status="active", procurement_policy__is_active=True,
        procurement_policy__is_approved=True).select_related("procurement_policy").first()
    return True, active.procurement_policy if active else None


def is_managed_purchase_policy(policy):
    return DepartmentalApprovalVersion.objects.filter(procurement_policy=policy).exists()
