import hashlib
import uuid
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.iam.services import active_grants_for_user
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.inventory.models import InventoryItem, StockBatch, Store

from .models import (
    AccountsPayableHandoff,
    ApHandoffStatus,
    GoodsReceipt,
    GoodsReceiptLine,
    ProcurementApprovalPolicy,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    PurchaseRequisition,
    PurchaseRequisitionLine,
    PurchaseReturn,
    PurchaseReturnLine,
    PurchaseReturnStatus,
    ReceiptInspectionStatus,
    ReceiptStatus,
    RequestForQuotation,
    RequisitionStatus,
    ReturnConditionSource,
    RfqStatus,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierInvoiceMatchStatus,
    SupplierQuotation,
    SupplierQuotationLine,
)

QTY_ZERO = Decimal("0.000")
AMT_ZERO = Decimal("0.00")


class ProcurementPolicyPending(Exception):
    """Raised when a transition requires an approved procurement policy that is missing."""


def _admin_self_approval_allowed(request) -> bool:
    """Allow explicitly scoped administrators to self-approve operational policy records."""
    if bool(getattr(request.user, "is_superuser", False)):
        return True
    grant = getattr(request, "active_grant", None)
    role_code = getattr(getattr(getattr(grant, "user_role", None), "role", None), "code", "")
    return role_code in {"R-01", "R-02"}


def _format_amount(value: Decimal) -> str:
    """Format exact Decimal amounts without insignificant zeros or rounding."""
    whole, _sep, fraction = format(value, "f").partition(".")
    fraction = fraction.rstrip("0")
    if len(fraction) < 2:
        fraction = fraction.ljust(2, "0")
    return f"{whole}.{fraction}"


def _resolve_hospital(request=None) -> HospitalProfile | None:
    grant = getattr(request, "active_grant", None) if request is not None else None
    dept = getattr(getattr(grant, "user_role", None), "department", None)
    if dept is not None and dept.hospital_id is not None and dept.hospital.is_active:
        return dept.hospital
    return HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()


@contextmanager
def _atomic_validated():
    try:
        with transaction.atomic():
            yield
    except IntegrityError as exc:
        raise ValidationError("The procurement record conflicts with an existing record.") from exc


def _audit(request, *, action, resource_type, instance, snapshot):
    grant = getattr(request, "active_grant", None)
    role_code = grant.user_role.role.code if grant is not None else ""
    record_audit_event(
        request=request,
        actor_user=request.user,
        actor_role_code=role_code,
        action=action,
        module_code="FR-PRO",
        resource_type=resource_type,
        resource_id=instance.id,
        after_snapshot=snapshot,
    )


def _emit_pro_outbox(
    *,
    request,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    occurred_at=None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=corr_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _execute_optional_idempotent(
    *,
    request,
    scope: str,
    payload: Any,
    work_fn,
    require_key: bool = False,
) -> tuple[int, Any]:
    raw_key = request.headers.get("Idempotency-Key") if hasattr(request, "headers") else None
    if not raw_key:
        if require_key:
            validate_idempotency_key(None)
        with transaction.atomic():
            status_code, body = work_fn()
            return status_code, body

    clean_key = validate_idempotency_key(raw_key)
    digest = hashlib.sha256(f"{scope}:{request.user.id}:{clean_key}".encode()).digest()
    lock_key = int.from_bytes(digest[:8], "big", signed=True)
    grant_id = getattr(getattr(request, "auth", None), "active_grant_id", None)

    def _verify_active() -> None:
        if grant_id and not active_grants_for_user(request.user).filter(id=grant_id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        status_code, body, _replayed = execute_idempotent_operation(
            scope=scope,
            actor_user=request.user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=_verify_active,
        )
        return status_code, body


def _create_with_audit(request, *, model, data, resource_type, action, snapshot):
    try:
        with transaction.atomic():
            instance = model.objects.create(**data)
            _audit(
                request,
                action=action,
                resource_type=resource_type,
                instance=instance,
                snapshot=snapshot(instance),
            )
    except IntegrityError as exc:
        raise ValidationError("The procurement record conflicts with an existing record.") from exc
    return instance


# ---------------------------------------------------------------------------
# Suppliers & Configurable Approval Policy
# ---------------------------------------------------------------------------


def create_supplier(*, request, data):
    payload = dict(data)
    if payload.get("hospital") is None:
        payload["hospital"] = _resolve_hospital(request)
    return _create_with_audit(
        request,
        model=Supplier,
        data=payload,
        resource_type="Supplier",
        action="procurement.supplier.created",
        snapshot=lambda supplier: {"supplier_code": supplier.supplier_code},
    )


def update_supplier(*, request, supplier: Supplier, data: dict[str, Any]) -> Supplier:
    before = {"name": supplier.name, "is_active": supplier.is_active}
    for k, v in data.items():
        setattr(supplier, k, v)
    with _atomic_validated():
        supplier.save(update_fields=[*data.keys(), "updated_at"])
        _audit(
            request,
            action="procurement.supplier.updated",
            resource_type="Supplier",
            instance=supplier,
            snapshot={**before, **data},
        )
    return supplier


def create_approval_policy(*, request, data: dict[str, Any]) -> ProcurementApprovalPolicy:
    payload = dict(data)
    payload.setdefault("hospital", _resolve_hospital(request))
    with _atomic_validated():
        policy = ProcurementApprovalPolicy.objects.create(
            configured_by=request.user,
            is_approved=False,
            **payload,
        )
        _audit(
            request,
            action="procurement.approval_policy.configured",
            resource_type="ProcurementApprovalPolicy",
            instance=policy,
            snapshot={
                "policy_code": policy.policy_code,
                "max_po_amount": str(policy.max_po_amount),
                "require_maker_checker": policy.require_maker_checker,
            },
        )
    return policy


def approve_policy(
    *, request, policy: ProcurementApprovalPolicy, notes: str = ""
) -> ProcurementApprovalPolicy:
    with transaction.atomic():
        locked = ProcurementApprovalPolicy.objects.select_for_update().get(pk=policy.pk)
        if locked.configured_by_id == request.user.id and not _admin_self_approval_allowed(request):
            raise PermissionDenied(
                "Maker-checker enforcement: policy configurator cannot approve their own policy."
            )
        if locked.is_approved:
            raise NextCareApiError(
                code="POLICY_ALREADY_APPROVED",
                message="Procurement approval policy is already approved.",
                status_code=409,
            )
        locked.is_approved = True
        locked.approved_by = request.user
        locked.approved_at = timezone.now()
        if notes:
            locked.notes = notes[:255]
        locked.save(update_fields=["is_approved", "approved_by", "approved_at", "notes", "updated_at"])
        _audit(
            request,
            action="procurement.approval_policy.approved",
            resource_type="ProcurementApprovalPolicy",
            instance=locked,
            snapshot={"policy_code": locked.policy_code, "is_approved": True},
        )
    return locked


def visible_approval_policies(request):
    from apps.administration.services import active_hospital_for_grant
    hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
    if hospital is None:
        return ProcurementApprovalPolicy.objects.none()
    return ProcurementApprovalPolicy.objects.filter(Q(hospital=hospital) | Q(hospital__isnull=True))


def is_adm_managed_policy(policy):
    from apps.administration.approval_policy import is_managed_purchase_policy
    return is_managed_purchase_policy(policy)


def resolve_active_approved_policy(hospital: HospitalProfile | None) -> ProcurementApprovalPolicy:
    from apps.administration.approval_policy import resolve_managed_purchase_policy
    managed, policy = resolve_managed_purchase_policy(hospital)
    if managed:
        if policy is None:
            raise ProcurementPolicyPending("The administrative purchase approval policy is inactive.")
        return policy
    qs = ProcurementApprovalPolicy.objects.filter(is_active=True, is_approved=True)
    if hospital is not None:
        qs = qs.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
    policy = qs.order_by("-approved_at", "-created_at").first()
    if policy is None:
        raise ProcurementPolicyPending(
            "Approval is unavailable until an active approved procurement policy is configured."
        )
    return policy


# ---------------------------------------------------------------------------
# Requisitions, RFQs & Quotations
# ---------------------------------------------------------------------------


def create_requisition(*, request, data):
    lines_data = list(data.pop("lines"))
    department = get_object_or_404(Department, id=data.pop("department_id"))
    with _atomic_validated():
        req_num, _, _ = allocate_sequence_number("PRO_REQ", default_prefix="PRQ")
        requisition = PurchaseRequisition.objects.create(
            requisition_number=req_num,
            department=department,
            requested_by=request.user,
            **data,
        )
        req_lines = []
        for entry in lines_data:
            line_copy = dict(entry)
            inv_item_id = line_copy.pop("inventory_item_id", None)
            inv_item = None
            if inv_item_id is not None:
                inv_item = InventoryItem.objects.filter(id=inv_item_id, is_active=True).first()
                if inv_item is None:
                    raise ValidationError({"lines": f"Active inventory item '{inv_item_id}' not found."})
            req_lines.append(
                PurchaseRequisitionLine(requisition=requisition, inventory_item=inv_item, **line_copy)
            )
        PurchaseRequisitionLine.objects.bulk_create(req_lines)
        _audit(
            request,
            action="procurement.requisition.created",
            resource_type="PurchaseRequisition",
            instance=requisition,
            snapshot={
                "requisition_number": req_num,
                "status": requisition.status,
                "line_count": len(req_lines),
            },
        )
    return requisition


def submit_requisition(*, request, requisition):
    with transaction.atomic():
        requisition = PurchaseRequisition.objects.select_for_update().get(pk=requisition.pk)
        if requisition.status != RequisitionStatus.DRAFT:
            raise ValidationError("Only a draft requisition can be submitted.")
        requisition.status = RequisitionStatus.SUBMITTED
        requisition.submitted_at = timezone.now()
        requisition.save(update_fields=["status", "submitted_at", "updated_at"])
        _audit(
            request,
            action="procurement.requisition.submitted",
            resource_type="PurchaseRequisition",
            instance=requisition,
            snapshot={"status": requisition.status},
        )
    return requisition


def create_rfq(*, request, data: dict[str, Any]) -> RequestForQuotation:
    payload = dict(data)
    requisition = get_object_or_404(PurchaseRequisition, id=payload.pop("requisition_id"))
    if requisition.status not in (RequisitionStatus.SUBMITTED, RequisitionStatus.APPROVED):
        raise ValidationError("RFQs require a submitted or approved requisition.")
    supplier_ids = payload.pop("invited_supplier_ids", [])
    suppliers = list(Supplier.objects.filter(id__in=supplier_ids, is_active=True))
    if len(suppliers) != len(set(supplier_ids)):
        raise ValidationError({"invited_supplier_ids": "All invited suppliers must exist and be active."})
    with _atomic_validated():
        rfq_num, _, _ = allocate_sequence_number("PRO_RFQ", default_prefix="RFQ")
        rfq = RequestForQuotation.objects.create(
            rfq_number=rfq_num,
            requisition=requisition,
            issued_by=request.user,
            status=RfqStatus.ISSUED,
            issued_at=timezone.now(),
            **payload,
        )
        if suppliers:
            rfq.invited_suppliers.set(suppliers)
        _audit(
            request,
            action="procurement.rfq.issued",
            resource_type="RequestForQuotation",
            instance=rfq,
            snapshot={
                "rfq_number": rfq.rfq_number,
                "requisition_id": str(requisition.id),
                "supplier_count": len(suppliers),
            },
        )
    return rfq


def close_rfq(*, request, rfq: RequestForQuotation) -> RequestForQuotation:
    with transaction.atomic():
        locked = RequestForQuotation.objects.select_for_update().get(pk=rfq.pk)
        if locked.status != RfqStatus.ISSUED:
            raise ValidationError("Only issued RFQs can be closed.")
        locked.status = RfqStatus.CLOSED
        locked.closed_at = timezone.now()
        locked.save(update_fields=["status", "closed_at", "updated_at"])
        _audit(
            request,
            action="procurement.rfq.closed",
            resource_type="RequestForQuotation",
            instance=locked,
            snapshot={"rfq_number": locked.rfq_number, "status": locked.status},
        )
    return locked


def create_quotation(*, request, data):
    payload = dict(data)
    lines_data = [dict(x) for x in payload.pop("lines")]
    requisition = get_object_or_404(PurchaseRequisition, id=payload.pop("requisition_id"))
    supplier = get_object_or_404(Supplier, id=payload.pop("supplier_id"), is_active=True)
    rfq_id = payload.pop("rfq_id", None)
    rfq = None
    if rfq_id is not None:
        rfq = get_object_or_404(RequestForQuotation, id=rfq_id)
        if rfq.requisition_id != requisition.id:
            raise ValidationError({"rfq_id": "RFQ does not belong to the selected requisition."})
        if rfq.status != RfqStatus.ISSUED:
            raise ValidationError({"rfq_id": "Quotations can only be captured for an issued RFQ."})
        if rfq.invited_suppliers.exists() and not rfq.invited_suppliers.filter(id=supplier.id).exists():
            raise ValidationError({"supplier_id": "Supplier was not invited on this RFQ."})

    if requisition.status not in (RequisitionStatus.SUBMITTED, RequisitionStatus.APPROVED):
        raise ValidationError("Quotations require a submitted requisition.")
    requisition_lines = {str(line.id): line for line in requisition.lines.all()}
    line_map = {}
    for line_data in lines_data:
        line_id = str(line_data.pop("requisition_line_id"))
        requisition_line = requisition_lines.get(line_id)
        if requisition_line is None:
            raise ValidationError({"lines": "Each quoted line must belong to the requisition."})
        line_map[requisition_line.id] = {**line_data, "requisition_line": requisition_line}
    if len(line_map) != len(lines_data):
        raise ValidationError({"lines": "A requisition line may appear once per quotation."})
    with _atomic_validated():
        quotation = SupplierQuotation.objects.create(
            rfq=rfq, requisition=requisition, supplier=supplier, **payload
        )
        SupplierQuotationLine.objects.bulk_create(
            [
                SupplierQuotationLine(quotation=quotation, **line)
                for line in line_map.values()
            ]
        )
        _audit(
            request,
            action="procurement.quotation.recorded",
            resource_type="SupplierQuotation",
            instance=quotation,
            snapshot={"requisition_id": str(requisition.id), "line_count": len(line_map)},
        )
    return quotation


def select_quotation(*, request, quotation: SupplierQuotation) -> SupplierQuotation:
    with transaction.atomic():
        locked = SupplierQuotation.objects.select_for_update().get(pk=quotation.pk)
        SupplierQuotation.objects.filter(requisition_id=locked.requisition_id).exclude(
            id=locked.id
        ).update(is_selected=False)
        locked.is_selected = True
        locked.save(update_fields=["is_selected"])
        _audit(
            request,
            action="procurement.quotation.selected",
            resource_type="SupplierQuotation",
            instance=locked,
            snapshot={
                "requisition_id": str(locked.requisition_id),
                "quotation_reference": locked.quotation_reference,
            },
        )
    return locked


def compare_quotations(requisition):
    lines = list(requisition.lines.order_by("id"))
    quotation_rows = []
    for quotation in requisition.quotations.select_related("supplier").prefetch_related(
        "lines__requisition_line"
    ):
        quote_lines = {line.requisition_line_id: line for line in quotation.lines.all()}
        quote_total = Decimal("0.00")
        comparisons = []
        for request_line in lines:
            quote_line = quote_lines.get(request_line.id)
            extended = (
                quote_line.quantity * quote_line.unit_price if quote_line is not None else None
            )
            if extended is not None:
                quote_total += extended
            comparisons.append(
                {
                    "requisition_line_id": str(request_line.id),
                    "description": request_line.description,
                    "requested_quantity": str(request_line.quantity),
                    "unit_of_measure": request_line.unit_of_measure,
                    "quoted_quantity": str(quote_line.quantity) if quote_line else None,
                    "unit_price": str(quote_line.unit_price) if quote_line else None,
                    "extended_amount": _format_amount(extended) if extended is not None else None,
                }
            )
        quotation_rows.append(
            {
                "quotation_id": str(quotation.id),
                "supplier_id": str(quotation.supplier_id),
                "supplier_name": quotation.supplier.name,
                "quotation_reference": quotation.quotation_reference,
                "quoted_at": quotation.quoted_at.isoformat(),
                "valid_until": quotation.valid_until.isoformat()
                if quotation.valid_until
                else None,
                "is_selected": quotation.is_selected,
                "quoted_total": _format_amount(quote_total),
                "lines": comparisons,
            }
        )
    return {
        "requisition_id": str(requisition.id),
        "comparison_basis": "Quoted unit prices and extended amounts only; no automatic award.",
        "quotations": quotation_rows,
    }


# ---------------------------------------------------------------------------
# Purchase Orders & Configurable Policy Approval / Rejection / Cancellation
# ---------------------------------------------------------------------------


def create_purchase_order(*, request, data):
    payload = dict(data)
    lines_data = [dict(x) for x in payload.pop("lines")]
    supplier = get_object_or_404(Supplier, id=payload.pop("supplier_id"), is_active=True)
    requisition_id = payload.pop("requisition_id", None)
    quotation_id = payload.pop("quotation_id", None)
    target_store_id = payload.pop("target_store_id", None)
    target_store = None
    if target_store_id is not None:
        target_store = Store.objects.filter(id=target_store_id, is_active=True).first()
        if target_store is None:
            raise ValidationError({"target_store_id": "Active target store was not found."})

    requisition = (
        get_object_or_404(PurchaseRequisition, id=requisition_id) if requisition_id else None
    )
    quotation = get_object_or_404(SupplierQuotation, id=quotation_id) if quotation_id else None
    if quotation and requisition is None:
        requisition = quotation.requisition
    if quotation and (
        quotation.supplier_id != supplier.id
        or (requisition and quotation.requisition_id != requisition.id)
    ):
        raise ValidationError("The selected quotation does not match this supplier and requisition.")
    if requisition and requisition.status in (
        RequisitionStatus.REJECTED,
        RequisitionStatus.CANCELLED,
    ):
        raise ValidationError("A rejected or cancelled requisition cannot be ordered.")
    mapped_lines = []
    req_lines = {str(line.id): line for line in requisition.lines.all()} if requisition else {}
    quote_lines = (
        {str(line.requisition_line_id): line for line in quotation.lines.all()}
        if quotation
        else {}
    )
    for line_data in lines_data:
        req_line_id = line_data.pop("requisition_line_id", None)
        req_line = req_lines.get(str(req_line_id)) if req_line_id else None
        if req_line_id and req_line is None:
            raise ValidationError(
                {"lines": "Each requisition line must belong to the selected requisition."}
            )
        inv_item_id = line_data.pop("inventory_item_id", None)
        inv_item = None
        if inv_item_id is not None:
            inv_item = InventoryItem.objects.filter(id=inv_item_id, is_active=True).first()
            if inv_item is None:
                raise ValidationError({"lines": f"Active inventory item '{inv_item_id}' not found."})
        elif req_line is not None and req_line.inventory_item_id is not None:
            inv_item = req_line.inventory_item

        if quotation:
            quoted_line = quote_lines.get(str(req_line_id))
            if quoted_line is None or (
                line_data["quantity"] != quoted_line.quantity
                or line_data["unit_price"] != quoted_line.unit_price
                or line_data["description"] != req_line.description
                or line_data["unit_of_measure"] != req_line.unit_of_measure
            ):
                raise ValidationError(
                    {"lines": "Order lines from a selected quotation must match that quotation."}
                )
        mapped_lines.append(
            {**line_data, "requisition_line": req_line, "inventory_item": inv_item}
        )
    with _atomic_validated():
        po_num, _, _ = allocate_sequence_number("PRO_PO", default_prefix="PO")
        order = PurchaseOrder.objects.create(
            po_number=po_num,
            supplier=supplier,
            requisition=requisition,
            quotation=quotation,
            target_store=target_store,
            created_by=request.user,
        )
        PurchaseOrderLine.objects.bulk_create(
            [PurchaseOrderLine(purchase_order=order, **line) for line in mapped_lines]
        )
        _audit(
            request,
            action="procurement.purchase_order.created",
            resource_type="PurchaseOrder",
            instance=order,
            snapshot={"po_number": po_num, "status": order.status, "line_count": len(mapped_lines)},
        )
    return order


def submit_purchase_order(*, request, order):
    with transaction.atomic():
        order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
        if order.status != PurchaseOrderStatus.DRAFT:
            raise ValidationError("Only a draft purchase order can be submitted for approval.")
        order.status = PurchaseOrderStatus.PENDING_APPROVAL
        order.save(update_fields=["status", "updated_at"])
        _audit(
            request,
            action="procurement.purchase_order.submitted",
            resource_type="PurchaseOrder",
            instance=order,
            snapshot={"status": order.status},
        )
    return order


def approve_record(*, request, record, record_type, decision_notes: str = ""):
    """Enforce active approved policy, monetary limits, and maker-checker separation."""
    hospital = _resolve_hospital(request)
    policy = resolve_active_approved_policy(hospital)
    if is_adm_managed_policy(policy):
        from apps.administration.services import active_hospital_for_grant
        authorized_hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        if not hospital or not authorized_hospital or authorized_hospital.id != hospital.id:
            raise PermissionDenied("A matching hospital assignment is required.")
        from apps.iam.models import PermissionAction
        from apps.iam.services import has_scoped_permission
        source = record if isinstance(record, PurchaseRequisition) else getattr(record, "requisition", None)
        department = getattr(source, "department", None)
        resource = "requisitions" if isinstance(record, PurchaseRequisition) else "purchase_orders"
        if (not department or not hospital or department.hospital_id != hospital.id
            or not has_scoped_permission(request.user, getattr(request, "active_grant", None),
                module_code="FR-PRO", resource_code=resource, action=PermissionAction.APPROVE,
                department_id=department.id)):
            raise PermissionDenied("A matching hospital and domain approval permission are required.")
    now = timezone.now()

    with transaction.atomic():
        if isinstance(record, PurchaseRequisition):
            locked = PurchaseRequisition.objects.select_for_update().get(pk=record.pk)
            if locked.status != RequisitionStatus.SUBMITTED:
                raise NextCareApiError(
                    code="REQUISITION_NOT_PENDING_APPROVAL",
                    message=f"Requisition cannot be approved from status '{locked.status}'.",
                    status_code=409,
                )
            if policy.require_maker_checker and locked.requested_by_id == request.user.id and (is_adm_managed_policy(policy) or not _admin_self_approval_allowed(request)):
                raise PermissionDenied(
                    "Maker-checker enforcement: requester cannot approve their own requisition."
                )
            est_total = sum(
                (
                    (ln.quantity * (ln.estimated_unit_price or AMT_ZERO))
                    for ln in locked.lines.all()
                ),
                AMT_ZERO,
            )
            if (
                policy.max_requisition_amount is not None
                and est_total > policy.max_requisition_amount
            ):
                raise NextCareApiError(
                    code="APPROVAL_LIMIT_EXCEEDED",
                    message=(
                        f"Requisition estimated total {est_total} exceeds approved policy "
                        f"limit {policy.max_requisition_amount}."
                    ),
                    status_code=403,
                )
            locked.status = RequisitionStatus.APPROVED
            locked.approved_by = request.user
            locked.approved_at = now
            locked.decision_notes = decision_notes[:255]
            locked.save(
                update_fields=["status", "approved_by", "approved_at", "decision_notes", "updated_at"]
            )
            _audit(
                request,
                action="procurement.requisition.approved",
                resource_type="PurchaseRequisition",
                instance=locked,
                snapshot={"policy_code": policy.policy_code, "status": locked.status},
            )
            return locked

        if isinstance(record, PurchaseOrder):
            locked = PurchaseOrder.objects.select_for_update().get(pk=record.pk)
            if locked.status != PurchaseOrderStatus.PENDING_APPROVAL:
                raise NextCareApiError(
                    code="PURCHASE_ORDER_NOT_PENDING_APPROVAL",
                    message=f"Purchase order cannot be approved from status '{locked.status}'.",
                    status_code=409,
                )
            if policy.require_maker_checker and locked.created_by_id == request.user.id and (is_adm_managed_policy(policy) or not _admin_self_approval_allowed(request)):
                raise PermissionDenied(
                    "Maker-checker enforcement: creator cannot approve their own purchase order."
                )
            po_total = sum(
                ((ln.quantity * ln.unit_price) for ln in locked.lines.all()),
                AMT_ZERO,
            )
            if policy.max_po_amount is not None and po_total > policy.max_po_amount:
                raise NextCareApiError(
                    code="APPROVAL_LIMIT_EXCEEDED",
                    message=(
                        f"Purchase order total {po_total} exceeds approved policy "
                        f"limit {policy.max_po_amount}."
                    ),
                    status_code=403,
                )
            locked.status = PurchaseOrderStatus.APPROVED
            locked.approved_by = request.user
            locked.approved_at = now
            locked.decision_notes = decision_notes[:255]
            locked.save(
                update_fields=["status", "approved_by", "approved_at", "decision_notes", "updated_at"]
            )
            _audit(
                request,
                action="procurement.purchase_order.approved",
                resource_type="PurchaseOrder",
                instance=locked,
                snapshot={
                    "policy_code": policy.policy_code,
                    "status": locked.status,
                    "po_total": str(po_total),
                },
            )
            return locked

        raise ProcurementPolicyPending(f"Unsupported record type '{record_type}'.")


def reject_record(*, request, record, reason: str):
    now = timezone.now()
    with transaction.atomic():
        if isinstance(record, PurchaseRequisition):
            locked = PurchaseRequisition.objects.select_for_update().get(pk=record.pk)
            if locked.status != RequisitionStatus.SUBMITTED:
                raise NextCareApiError(
                    code="REQUISITION_NOT_PENDING_APPROVAL",
                    message="Only submitted requisitions can be rejected.",
                    status_code=409,
                )
            locked.status = RequisitionStatus.REJECTED
            locked.rejected_by = request.user
            locked.rejected_at = now
            locked.decision_notes = reason[:255]
            locked.save(
                update_fields=["status", "rejected_by", "rejected_at", "decision_notes", "updated_at"]
            )
            _audit(
                request,
                action="procurement.requisition.rejected",
                resource_type="PurchaseRequisition",
                instance=locked,
                snapshot={"reason": reason},
            )
            return locked

        locked = PurchaseOrder.objects.select_for_update().get(pk=record.pk)
        if locked.status != PurchaseOrderStatus.PENDING_APPROVAL:
            raise NextCareApiError(
                code="PURCHASE_ORDER_NOT_PENDING_APPROVAL",
                message="Only pending-approval purchase orders can be rejected.",
                status_code=409,
            )
        locked.status = PurchaseOrderStatus.REJECTED
        locked.rejected_by = request.user
        locked.rejected_at = now
        locked.decision_notes = reason[:255]
        locked.save(
            update_fields=["status", "rejected_by", "rejected_at", "decision_notes", "updated_at"]
        )
        _audit(
            request,
            action="procurement.purchase_order.rejected",
            resource_type="PurchaseOrder",
            instance=locked,
            snapshot={"reason": reason},
        )
        return locked


def cancel_record(*, request, record, reason: str = ""):
    now = timezone.now()
    with transaction.atomic():
        if isinstance(record, PurchaseRequisition):
            locked = PurchaseRequisition.objects.select_for_update().get(pk=record.pk)
            if locked.status not in (RequisitionStatus.DRAFT, RequisitionStatus.SUBMITTED):
                raise NextCareApiError(
                    code="REQUISITION_CANNOT_CANCEL",
                    message=f"Requisition cannot be cancelled in status '{locked.status}'.",
                    status_code=409,
                )
            locked.status = RequisitionStatus.CANCELLED
            locked.cancelled_at = now
            locked.decision_notes = reason[:255]
            locked.save(update_fields=["status", "cancelled_at", "decision_notes", "updated_at"])
            _audit(
                request,
                action="procurement.requisition.cancelled",
                resource_type="PurchaseRequisition",
                instance=locked,
                snapshot={"reason": reason},
            )
            return locked

        locked = PurchaseOrder.objects.select_for_update().get(pk=record.pk)
        if locked.goods_receipts.exists():
            raise NextCareApiError(
                code="PURCHASE_ORDER_HAS_RECEIPTS",
                message="Cannot cancel purchase order that already has goods receipts.",
                status_code=409,
            )
        if locked.status in (PurchaseOrderStatus.CANCELLED, PurchaseOrderStatus.REJECTED):
            raise NextCareApiError(
                code="PURCHASE_ORDER_ALREADY_CLOSED",
                message=f"Purchase order is already in status '{locked.status}'.",
                status_code=409,
            )
        locked.status = PurchaseOrderStatus.CANCELLED
        locked.cancelled_at = now
        locked.decision_notes = reason[:255]
        locked.save(update_fields=["status", "cancelled_at", "decision_notes", "updated_at"])
        _audit(
            request,
            action="procurement.purchase_order.cancelled",
            resource_type="PurchaseOrder",
            instance=locked,
            snapshot={"reason": reason},
        )
        return locked


# ---------------------------------------------------------------------------
# GRN, Quality Inspection & Exact-Once FR-INV Contract Posting
# ---------------------------------------------------------------------------


def create_goods_receipt(*, request, data):
    payload = dict(data)
    lines_data = [dict(x) for x in payload.pop("lines")]
    target_store_id = payload.pop("target_store_id", None)
    with _atomic_validated():
        order = get_object_or_404(
            PurchaseOrder.objects.select_for_update().prefetch_related("lines"),
            id=payload.pop("purchase_order_id"),
        )
        if order.status == PurchaseOrderStatus.CANCELLED:
            raise ValidationError("Goods cannot be recorded against a cancelled purchase order.")
        if order.status != PurchaseOrderStatus.APPROVED:
            raise ValidationError("Goods can only be received against an approved purchase order.")

        target_store = order.target_store
        if target_store_id is not None:
            target_store = Store.objects.filter(id=target_store_id, is_active=True).first()
            if target_store is None:
                raise ValidationError({"target_store_id": "Active target store was not found."})

        order_lines = {str(line.id): line for line in order.lines.all()}
        receipt_lines = []
        requested_by_line = {}
        for line_data in lines_data:
            line_id = str(line_data.pop("purchase_order_line_id"))
            order_line = order_lines.get(line_id)
            if order_line is None:
                raise ValidationError({"lines": "Each receipt line must belong to the purchase order."})
            if line_id in requested_by_line:
                raise ValidationError({"lines": "A purchase order line may appear once per receipt."})
            requested_by_line[line_id] = line_data["quantity_received"]
            already_received = (
                GoodsReceiptLine.objects.filter(purchase_order_line=order_line).aggregate(
                    total=Sum("quantity_received")
                )["total"]
                or QTY_ZERO
            )
            if already_received + requested_by_line[line_id] > order_line.quantity:
                raise ValidationError(
                    {
                        "lines": "Received quantity cannot exceed the ordered quantity. Over-receipt policy is pending."
                    }
                )
            receipt_lines.append(
                GoodsReceiptLine(purchase_order_line=order_line, **line_data)
            )
        grn_num, _, _ = allocate_sequence_number("PRO_GRN", default_prefix="GRN")
        receipt = GoodsReceipt.objects.create(
            grn_number=grn_num,
            purchase_order=order,
            target_store=target_store,
            received_by=request.user,
            **payload,
        )
        for line in receipt_lines:
            line.goods_receipt = receipt
        GoodsReceiptLine.objects.bulk_create(receipt_lines)
        total_received = sum(
            (
                GoodsReceiptLine.objects.filter(purchase_order_line=line).aggregate(
                    total=Sum("quantity_received")
                )["total"]
                or QTY_ZERO
            )
            for line in order.lines.all()
        )
        total_ordered = sum((line.quantity for line in order.lines.all()), QTY_ZERO)
        if total_received == total_ordered:
            order.receipt_status = ReceiptStatus.RECEIVED
            order.save(update_fields=["receipt_status", "updated_at"])
        elif total_received > 0:
            order.receipt_status = ReceiptStatus.PARTIALLY_RECEIVED
            order.save(update_fields=["receipt_status", "updated_at"])
        _audit(
            request,
            action="procurement.goods_receipt.recorded",
            resource_type="GoodsReceipt",
            instance=receipt,
            snapshot={
                "grn_number": grn_num,
                "purchase_order_id": str(order.id),
                "line_count": len(receipt_lines),
            },
        )
    return receipt


def _post_grn_line_to_inventory_contract(
    *,
    request,
    receipt: GoodsReceipt,
    line: GoodsReceiptLine,
) -> bool:
    """Post accepted GRN line quantity exactly once through FR-INV receive_grn_stock_contract."""
    accepted_qty = line.effective_accepted_quantity()
    if accepted_qty <= QTY_ZERO or line.inventory_posted:
        return False
    store = receipt.target_store or receipt.purchase_order.target_store
    inv_item = line.purchase_order_line.inventory_item
    if store is None or inv_item is None:
        raise NextCareApiError(
            code="GRN_STOCK_MAPPING_REQUIRED",
            message="Posting accepted stock requires a target store and inventory item.",
            status_code=409,
        )

    from apps.inventory.contracts import receive_grn_stock_contract

    order = receipt.purchase_order
    hospital = (
        order.requisition.department.hospital if order.requisition_id
        else order.supplier.hospital or _resolve_hospital(request)
    )
    if store.hospital_id and hospital and store.hospital_id != hospital.id:
        raise NextCareApiError(
            code="GRN_STORE_SCOPE_MISMATCH",
            message="The receipt and target store must belong to the same hospital.",
            status_code=409,
        )
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="Active hospital profile is required for FR-INV GRN posting.",
            status_code=409,
        )
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    grn_ref = receipt.grn_number or str(receipt.id)
    res = receive_grn_stock_contract(
        hospital_id=hospital.id,
        store_id=store.id,
        item_code=inv_item.item_code,
        batch_number=line.batch_number or None,
        expiry_date=line.expiry_date,
        unit_cost=line.purchase_order_line.unit_price,
        quantity=accepted_qty,
        grn_reference=grn_ref,
        vendor_reference=receipt.purchase_order.supplier.supplier_code,
        actor_user_id=request.user.id,
        correlation_id=corr_id,
    )
    now = timezone.now()
    line.inventory_posted = True
    line.inventory_movement_number = res["movement_number"]
    line.inventory_batch_id = uuid.UUID(res["batch_id"])
    line.inventory_posted_at = now
    line.save(
        update_fields=[
            "inventory_posted",
            "inventory_movement_number",
            "inventory_batch_id",
            "inventory_posted_at",
        ]
    )
    _audit(
        request,
        action="procurement.goods_receipt.posted_to_inventory",
        resource_type="GoodsReceiptLine",
        instance=line,
        snapshot={
            "grn_number": grn_ref,
            "movement_number": line.inventory_movement_number,
            "accepted_quantity": str(accepted_qty),
            "store_id": str(store.id),
        },
    )
    return True


def inspect_goods_receipt(*, request, receipt, lines_data, post_to_inventory: bool = True):
    if not lines_data:
        raise ValidationError({"lines": "At least one receipt line is required."})
    with _atomic_validated():
        _lock_order(receipt.purchase_order_id)
        locked_receipt = (
            GoodsReceipt.objects.select_for_update()
            .select_related("purchase_order__supplier")
            .get(pk=receipt.pk)
        )
        receipt_lines = {
            str(line.id): line
            for line in locked_receipt.lines.select_for_update()
            .select_related("purchase_order_line")
            .order_by("id")
        }
        selected = []
        selected_ids = set()
        for data in lines_data:
            line_id = str(data["receipt_line_id"])
            if line_id in selected_ids:
                raise ValidationError({"lines": "A receipt line may be inspected once per request."})
            selected_ids.add(line_id)
            line = receipt_lines.get(line_id)
            if line is None:
                raise ValidationError({"lines": "Each inspection line must belong to the receipt."})
            if line.inspection_status != ReceiptInspectionStatus.PENDING:
                raise ValidationError({"lines": "This receipt line has already been inspected."})

            result = data["result"]
            has_split = any(
                k in data and data[k] is not None
                for k in ("accepted_quantity", "rejected_quantity", "quarantined_quantity")
            )
            if has_split:
                acc = data.get("accepted_quantity") or QTY_ZERO
                rej = data.get("rejected_quantity") or QTY_ZERO
                quar = data.get("quarantined_quantity") or QTY_ZERO
                if acc + rej + quar != line.quantity_received:
                    raise ValidationError(
                        {
                            "lines": (
                                "accepted_quantity + rejected_quantity + quarantined_quantity "
                                "must equal quantity_received."
                            )
                        }
                    )
            else:
                if result == ReceiptInspectionStatus.PASSED:
                    acc, rej, quar = line.quantity_received, QTY_ZERO, QTY_ZERO
                elif result == ReceiptInspectionStatus.QUARANTINED:
                    acc, rej, quar = QTY_ZERO, QTY_ZERO, line.quantity_received
                elif result == ReceiptInspectionStatus.REJECTED:
                    acc, rej, quar = QTY_ZERO, line.quantity_received, QTY_ZERO
                else:
                    raise ValidationError(
                        {
                            "lines": "Explicit split quantities are required for partially_accepted result."
                        }
                    )

            selected.append((line, data, acc, rej, quar))

        now = timezone.now()
        for line, data, acc, rej, quar in selected:
            line.inspection_status = data["result"]
            line.accepted_quantity = acc
            line.rejected_quantity = rej
            line.quarantined_quantity = quar
            if data.get("batch_number"):
                line.batch_number = data["batch_number"]
            if data.get("expiry_date"):
                line.expiry_date = data["expiry_date"]
            line.inspection_note = data.get("note", "")
            line.inspected_by = request.user
            line.inspected_at = now
            line.save(
                update_fields=[
                    "inspection_status",
                    "accepted_quantity",
                    "rejected_quantity",
                    "quarantined_quantity",
                    "batch_number",
                    "expiry_date",
                    "inspection_note",
                    "inspected_by",
                    "inspected_at",
                ]
            )
            _audit(
                request,
                action="procurement.goods_receipt.inspected",
                resource_type="GoodsReceiptLine",
                instance=line,
                snapshot={
                    "result": line.inspection_status,
                    "accepted_quantity": str(acc),
                    "rejected_quantity": str(rej),
                    "quarantined_quantity": str(quar),
                },
            )
            if post_to_inventory and acc > QTY_ZERO:
                _post_grn_line_to_inventory_contract(
                    request=request, receipt=locked_receipt, line=line
                )
    return locked_receipt


def post_goods_receipt_to_inventory(*, request, receipt: GoodsReceipt) -> GoodsReceipt:
    """Explicit exact-once INT-04C inventory posting for already-inspected GRN lines."""
    with _atomic_validated():
        _lock_order(receipt.purchase_order_id)
        locked_receipt = (
            GoodsReceipt.objects.select_for_update()
            .select_related("purchase_order__supplier")
            .get(pk=receipt.pk)
        )
        lines = list(
            locked_receipt.lines.select_for_update()
            .select_related("purchase_order_line")
            .order_by("id")
        )
        store = locked_receipt.target_store or locked_receipt.purchase_order.target_store
        if store is None:
            raise ValidationError("target_store is required to post GRN accepted stock to FR-INV.")

        eligible = [ln for ln in lines if ln.effective_accepted_quantity() > QTY_ZERO]
        if not eligible:
            raise NextCareApiError(
                code="NO_ACCEPTED_LINES",
                message="No accepted GRN lines are available for inventory posting.",
                status_code=409,
            )
        unposted = [ln for ln in eligible if not ln.inventory_posted]
        if not unposted:
            raise NextCareApiError(
                code="GRN_ALREADY_POSTED_TO_INVENTORY",
                message="All accepted GRN lines have already been posted to FR-INV.",
                status_code=409,
            )
        posted_count = 0
        for ln in unposted:
            if ln.purchase_order_line.inventory_item_id is None:
                raise ValidationError(
                    f"PO line '{ln.purchase_order_line.description}' is not linked to an FR-INV InventoryItem."
                )
            if _post_grn_line_to_inventory_contract(
                request=request, receipt=locked_receipt, line=ln
            ):
                posted_count += 1
        if posted_count == 0:
            raise NextCareApiError(
                code="GRN_POSTING_SKIPPED",
                message="No lines qualified for inventory posting.",
                status_code=409,
            )
    return locked_receipt


# ---------------------------------------------------------------------------
# Purchase Returns (Rejected / Quarantined Quantities Only)
# ---------------------------------------------------------------------------


def _lock_order(order_id):
    # Serialize inspection, AP matching and returns even across different invoices.
    return PurchaseOrder.objects.select_for_update().get(pk=order_id)


def _require_return_adjustment_available(order_id):
    if AccountsPayableHandoff.objects.filter(purchase_order_id=order_id).exists():
        raise NextCareApiError(
            code="AP_ADJUSTMENT_REQUIRED",
            message="Returning accepted goods after AP handoff requires a Finance adjustment.",
            status_code=409,
        )


def create_purchase_return(*, request, data: dict[str, Any]) -> PurchaseReturn:
    payload = dict(data)
    lines_data = [dict(x) for x in payload.pop("lines")]
    with _atomic_validated():
        preview = get_object_or_404(GoodsReceipt, id=payload["goods_receipt_id"])
        _lock_order(preview.purchase_order_id)
        receipt = get_object_or_404(
            GoodsReceipt.objects.select_for_update().select_related("purchase_order__supplier"),
            id=payload.pop("goods_receipt_id"),
        )
        grn_lines = {
            str(ln.id): ln
            for ln in receipt.lines.select_for_update()
            .select_related("purchase_order_line")
            .order_by("id")
        }
        seen: set[str] = set()
        ret_lines = []
        pending_batch_returns: dict[uuid.UUID, Decimal] = {}
        for entry in lines_data:
            lid = str(entry["goods_receipt_line_id"])
            if lid in seen:
                raise ValidationError({"lines": "Duplicate goods_receipt_line_id in purchase return."})
            seen.add(lid)
            grn_line = grn_lines.get(lid)
            if grn_line is None:
                raise ValidationError({"lines": "Each return line must belong to the goods receipt."})
            if grn_line.inspection_status == ReceiptInspectionStatus.PENDING:
                raise NextCareApiError(
                    code="RETURN_REQUIRES_INSPECTION",
                    message="Uninspected goods receipt lines cannot be returned directly.",
                    status_code=409,
                )
            source = entry.get("return_source", ReturnConditionSource.REJECTED)
            qty = entry["quantity_returned"]

            if source == ReturnConditionSource.ACCEPTED:
                _require_return_adjustment_available(receipt.purchase_order_id)
                if not grn_line.inventory_posted or grn_line.inventory_batch_id is None:
                    raise NextCareApiError(
                        code="RETURN_REQUIRES_POSTED_INVENTORY",
                        message=(
                            "Accepted stock return requires a previously inventory-posted GRN line "
                            "with tracked FR-INV batch traceability."
                        ),
                        status_code=409,
                    )
                cap = grn_line.effective_accepted_quantity()
                prior_returned = (
                    PurchaseReturnLine.objects.filter(
                        goods_receipt_line=grn_line,
                        return_source=ReturnConditionSource.ACCEPTED,
                    ).aggregate(total=Sum("quantity_returned"))["total"]
                    or QTY_ZERO
                )
                if prior_returned + qty > cap:
                    raise NextCareApiError(
                        code="RETURN_EXCEEDS_ACCEPTED_QUANTITY",
                        message=(
                            f"Return quantity {qty} exceeds remaining returnable accepted quantity "
                            f"{cap - prior_returned}."
                        ),
                        status_code=409,
                    )
                batch = StockBatch.objects.select_for_update().filter(
                    id=grn_line.inventory_batch_id
                ).first()
                if batch is None:
                    raise NextCareApiError(
                        code="INVENTORY_BATCH_NOT_FOUND",
                        message="Posted FR-INV stock batch for this GRN line was not found.",
                        status_code=404,
                    )
                unreversed_queued = (
                    PurchaseReturnLine.objects.filter(
                        goods_receipt_line__inventory_batch_id=batch.id,
                        return_source=ReturnConditionSource.ACCEPTED,
                        inventory_reversed=False,
                    ).aggregate(total=Sum("quantity_returned"))["total"]
                    or QTY_ZERO
                )
                already_queued = pending_batch_returns.get(batch.id, QTY_ZERO)
                if (
                    unreversed_queued + already_queued + qty > batch.available_quantity
                    or qty > batch.quantity_on_hand
                ):
                    raise NextCareApiError(
                        code="INSUFFICIENT_AVAILABLE_STOCK_FOR_RETURN",
                        message=(
                            f"Available batch quantity {batch.available_quantity} is insufficient "
                            f"for accepted return quantity {qty}."
                        ),
                        status_code=409,
                    )
                pending_batch_returns[batch.id] = already_queued + qty
            else:
                cap = (
                    grn_line.quarantined_quantity
                    if source == ReturnConditionSource.QUARANTINED
                    else grn_line.rejected_quantity
                )
                prior_returned = (
                    PurchaseReturnLine.objects.filter(
                        goods_receipt_line=grn_line, return_source=source
                    ).aggregate(total=Sum("quantity_returned"))["total"]
                    or QTY_ZERO
                )
                if prior_returned + qty > cap:
                    raise NextCareApiError(
                        code="RETURN_EXCEEDS_DEFECTIVE_QUANTITY",
                        message=(
                            f"Return quantity {qty} exceeds remaining {source} quantity "
                            f"{cap - prior_returned}."
                        ),
                        status_code=409,
                    )

            ret_lines.append(
                PurchaseReturnLine(
                    goods_receipt_line=grn_line,
                    return_source=source,
                    quantity_returned=qty,
                    unit_price=grn_line.purchase_order_line.unit_price,
                    reason=entry.get("reason", ""),
                )
            )
        ret_num, _, _ = allocate_sequence_number("PRO_RET", default_prefix="PRET")
        ret = PurchaseReturn.objects.create(
            return_number=ret_num,
            goods_receipt=receipt,
            purchase_order=receipt.purchase_order,
            supplier=receipt.purchase_order.supplier,
            reason=payload["reason"],
            created_by=request.user,
        )
        for ln in ret_lines:
            ln.purchase_return = ret
        PurchaseReturnLine.objects.bulk_create(ret_lines)
        _audit(
            request,
            action="procurement.purchase_return.created",
            resource_type="PurchaseReturn",
            instance=ret,
            snapshot={"return_number": ret.return_number, "line_count": len(ret_lines)},
        )
    return ret


def dispatch_purchase_return(
    *, request, purchase_return: PurchaseReturn, dispatch_reference: str = ""
) -> PurchaseReturn:
    from apps.inventory.contracts import reverse_procurement_receipt_contract

    with transaction.atomic():
        _lock_order(purchase_return.purchase_order_id)
        locked = (
            PurchaseReturn.objects.select_for_update()
            .select_related("goods_receipt", "purchase_order", "supplier")
            .get(pk=purchase_return.pk)
        )
        if locked.status != PurchaseReturnStatus.DRAFT:
            raise NextCareApiError(
                code="RETURN_ALREADY_DISPATCHED",
                message=f"Purchase return '{locked.return_number}' is in status '{locked.status}'.",
                status_code=409,
            )

        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        ret_lines = list(
            locked.lines.select_for_update()
            .select_related("goods_receipt_line__purchase_order_line")
            .order_by("id")
        )
        accepted_lines = [
            ln for ln in ret_lines if ln.return_source == ReturnConditionSource.ACCEPTED
        ]
        if accepted_lines:
            _require_return_adjustment_available(locked.purchase_order_id)
            store = locked.goods_receipt.target_store or locked.purchase_order.target_store
            if store is None:
                raise NextCareApiError(
                    code="STORE_NOT_FOUND",
                    message="Target store is required to reverse accepted inventory on return dispatch.",
                    status_code=409,
                )
            hospital = (
                store.hospital
                or _resolve_hospital(request)
                or HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
            )
            if hospital is None:
                raise NextCareApiError(
                    code="HOSPITAL_NOT_CONFIGURED",
                    message="Active hospital profile is required for FR-INV stock reversal.",
                    status_code=409,
                )
            grn_ref = locked.goods_receipt.grn_number or str(locked.goods_receipt_id)
            for ln in accepted_lines:
                if ln.inventory_reversed:
                    raise NextCareApiError(
                        code="RETURN_ALREADY_REVERSED",
                        message="Purchase return line has already reversed inventory stock.",
                        status_code=409,
                    )
                if not ln.goods_receipt_line.inventory_posted or ln.goods_receipt_line.inventory_batch_id is None:
                    raise NextCareApiError(
                        code="RETURN_REQUIRES_POSTED_INVENTORY",
                        message="Accepted purchase return requires inventory-posted GRN batch traceability.",
                        status_code=409,
                    )
                rev_res = reverse_procurement_receipt_contract(
                    hospital_id=hospital.id,
                    store_id=store.id,
                    batch_id=ln.goods_receipt_line.inventory_batch_id,
                    quantity=ln.quantity_returned,
                    return_id=locked.id,
                    return_number=locked.return_number,
                    grn_reference=grn_ref,
                    reason=ln.reason or locked.reason,
                    actor_user_id=request.user.id,
                    correlation_id=corr_id,
                )
                ln.inventory_reversed = True
                ln.inventory_movement_number = rev_res["movement_number"]
                ln.inventory_batch_id = uuid.UUID(rev_res["batch_id"])
                ln.inventory_reversed_at = now
                ln.save(
                    update_fields=[
                        "inventory_reversed",
                        "inventory_movement_number",
                        "inventory_batch_id",
                        "inventory_reversed_at",
                    ]
                )

        locked.status = PurchaseReturnStatus.DISPATCHED
        locked.dispatch_reference = dispatch_reference
        locked.dispatched_at = now
        locked.dispatched_by = request.user
        locked.save(
            update_fields=["status", "dispatch_reference", "dispatched_at", "dispatched_by", "updated_at"]
        )
        _audit(
            request,
            action="procurement.purchase_return.dispatched",
            resource_type="PurchaseReturn",
            instance=locked,
            snapshot={
                "return_number": locked.return_number,
                "dispatch_reference": dispatch_reference,
                "reversed_lines": len(accepted_lines),
            },
        )
        _emit_pro_outbox(
            request=request,
            event_type="procurement.purchase_return_dispatched.v1",
            aggregate_type="PurchaseReturn",
            aggregate_id=locked.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "return_id": str(locked.id),
                "return_number": locked.return_number,
                "purchase_order_id": str(locked.purchase_order_id),
                "supplier_id": str(locked.supplier_id),
                "occurred_at": now.isoformat(),
            },
            occurred_at=now,
        )
    return locked


# ---------------------------------------------------------------------------
# Supplier Invoice 3-Way Matching & Finance AP Handoff Contract
# ---------------------------------------------------------------------------


def _consumed_quantities(order):
    totals = {}
    for line in SupplierInvoiceLine.objects.filter(
        invoice_id__in=order.ap_handoffs.values("supplier_invoice_id")
    ):
        key = line.purchase_order_line_id
        totals[key] = totals.get(key, QTY_ZERO) + line.invoiced_quantity
    return totals


def create_supplier_invoice(*, request, data):
    payload = dict(data)
    lines_data = [dict(x) for x in payload.pop("lines")]
    order = get_object_or_404(
        PurchaseOrder.objects.prefetch_related("lines"), id=payload.pop("purchase_order_id")
    )
    order_lines = {str(line.id): line for line in order.lines.all()}
    mapped_lines = []
    for line_data in lines_data:
        line_id = str(line_data.pop("purchase_order_line_id"))
        order_line = order_lines.get(line_id)
        if order_line is None:
            raise ValidationError({"lines": "Each invoice line must belong to the purchase order."})
        mapped_lines.append({**line_data, "purchase_order_line": order_line})
    with _atomic_validated():
        _lock_order(order.id)
        consumed = _consumed_quantities(order)
        for line in mapped_lines:
            pol = line["purchase_order_line"]
            receipts = GoodsReceiptLine.objects.filter(purchase_order_line=pol)
            accepted = sum(receipt.effective_accepted_quantity() for receipt in receipts)
            if pol.id in consumed or accepted:
                remaining = accepted - consumed.get(pol.id, QTY_ZERO)
                already_matched = SupplierInvoiceLine.objects.filter(
                    purchase_order_line=pol,
                    invoice__ap_handoff_status=ApHandoffStatus.NOT_POSTED,
                    invoiced_quantity=remaining, unit_price=pol.unit_price,
                ).exists()
                if already_matched or (
                    pol.id in consumed and line["invoiced_quantity"] > remaining
                ):
                    raise NextCareApiError(
                        code="RECEIPT_ALREADY_INVOICED",
                        message="Invoice exceeds the remaining accepted receipt quantity.",
                        status_code=409,
                    )
        invoice = SupplierInvoice.objects.create(
            hospital=_resolve_hospital(request),
            supplier=order.supplier,
            purchase_order=order,
            recorded_by=request.user,
            **payload,
        )
        SupplierInvoiceLine.objects.bulk_create(
            [SupplierInvoiceLine(invoice=invoice, **line) for line in mapped_lines]
        )
        _audit(
            request,
            action="procurement.supplier_invoice.recorded",
            resource_type="SupplierInvoice",
            instance=invoice,
            snapshot={"purchase_order_id": str(order.id), "line_count": len(mapped_lines)},
        )
    return invoice


def compare_supplier_invoice(invoice):
    order_lines = {line.id: line for line in invoice.purchase_order.lines.all()}
    received: dict[uuid.UUID, Decimal] = {}
    accepted: dict[uuid.UUID, Decimal] = {}
    returned_accepted: dict[uuid.UUID, Decimal] = {}
    rejected_or_quarantined: dict[uuid.UUID, Decimal] = {}
    inspection_pending = False
    quarantined = False
    rejected_present = False

    for receipt_line in GoodsReceiptLine.objects.filter(
        purchase_order_line__purchase_order=invoice.purchase_order
    ):
        pol_id = receipt_line.purchase_order_line_id
        received[pol_id] = received.get(pol_id, QTY_ZERO) + receipt_line.quantity_received
        accepted[pol_id] = accepted.get(pol_id, QTY_ZERO) + receipt_line.effective_accepted_quantity()
        rejected_or_quarantined[pol_id] = (
            rejected_or_quarantined.get(pol_id, QTY_ZERO)
            + receipt_line.rejected_quantity
            + receipt_line.quarantined_quantity
        )
        inspection_pending |= receipt_line.inspection_status == ReceiptInspectionStatus.PENDING
        quarantined |= (
            receipt_line.inspection_status == ReceiptInspectionStatus.QUARANTINED
            or receipt_line.quarantined_quantity > QTY_ZERO
        )
        rejected_present |= (
            receipt_line.inspection_status == ReceiptInspectionStatus.REJECTED
            or receipt_line.rejected_quantity > QTY_ZERO
        )

    for ret_line in PurchaseReturnLine.objects.filter(
        purchase_return__purchase_order=invoice.purchase_order,
        purchase_return__status__in=[
            PurchaseReturnStatus.DISPATCHED,
            PurchaseReturnStatus.ACKNOWLEDGED,
        ],
        return_source=ReturnConditionSource.ACCEPTED,
    ).select_related("goods_receipt_line"):
        pol_id = ret_line.goods_receipt_line.purchase_order_line_id
        returned_accepted[pol_id] = returned_accepted.get(pol_id, QTY_ZERO) + ret_line.quantity_returned

    consumed = (
        _consumed_quantities(invoice.purchase_order)
        if invoice.ap_handoff_status == ApHandoffStatus.NOT_POSTED else {}
    )
    line_results = []
    line_sum = AMT_ZERO
    variances = []
    for invoice_line in invoice.lines.select_related("purchase_order_line"):
        order_line = order_lines[invoice_line.purchase_order_line_id]
        invoiced_value = invoice_line.invoiced_quantity * invoice_line.unit_price
        line_sum += invoiced_value
        line_variances = []
        received_qty = received.get(order_line.id, QTY_ZERO)
        accepted_qty = accepted.get(order_line.id, QTY_ZERO) - consumed.get(order_line.id, QTY_ZERO)
        ret_acc_qty = returned_accepted.get(order_line.id, QTY_ZERO)
        net_acc_qty = max(QTY_ZERO, accepted_qty - ret_acc_qty)
        if ret_acc_qty and order_line.id in consumed:
            # Historical AP records do not allocate credits by receipt line.
            line_variances.append("prior_return_credit_requires_reconciliation")
        if invoice_line.invoiced_quantity not in (accepted_qty, net_acc_qty):
            line_variances.append("invoiced_quantity_differs_from_received_quantity")
        if invoice_line.unit_price != order_line.unit_price:
            line_variances.append("invoice_unit_price_differs_from_order")
        if line_variances:
            variances.extend(line_variances)
        line_results.append(
            {
                "purchase_order_line_id": str(order_line.id),
                "description": order_line.description,
                "ordered_quantity": str(order_line.quantity),
                "received_quantity": str(received_qty),
                "accepted_quantity": str(accepted_qty),
                "returned_accepted_quantity": str(ret_acc_qty),
                "net_accepted_quantity": str(net_acc_qty),
                "invoiced_quantity": str(invoice_line.invoiced_quantity),
                "ordered_unit_price": str(order_line.unit_price),
                "invoiced_unit_price": str(invoice_line.unit_price),
                "line_variances": line_variances,
            }
        )
    invoiced_line_ids = {line.purchase_order_line_id for line in invoice.lines.all()}
    for order_line in invoice.purchase_order.lines.all():
        if order_line.id not in invoiced_line_ids:
            variances.append("purchase_order_line_missing_from_invoice")
    if invoice.submitted_amount != line_sum:
        variances.append("invoice_header_amount_differs_from_line_total")
    if rejected_present and not variances:
        # Partial acceptance where invoice billed ONLY accepted quantity still passes cleanly
        pass

    if inspection_pending:
        result = SupplierInvoiceMatchStatus.PENDING_INSPECTION
    elif quarantined and not variances and all(
        accepted.get(ln.purchase_order_line_id, QTY_ZERO) == ln.invoiced_quantity
        for ln in invoice.lines.all()
    ):
        # If there are quarantined quantities WITH zero accepted or unadjusted invoice -> flag quarantined_receipt
        result = (
            SupplierInvoiceMatchStatus.EXACT_MATCH
            if all(accepted.get(ln.purchase_order_line_id, QTY_ZERO) > QTY_ZERO for ln in invoice.lines.all())
            else SupplierInvoiceMatchStatus.QUARANTINED_RECEIPT
        )
    elif quarantined:
        result = SupplierInvoiceMatchStatus.QUARANTINED_RECEIPT
    elif variances:
        result = SupplierInvoiceMatchStatus.VARIANCE_DETECTED
    else:
        result = SupplierInvoiceMatchStatus.EXACT_MATCH

    return {
        "invoice_id": str(invoice.id),
        "purchase_order_id": str(invoice.purchase_order_id),
        "comparison_result": result,
        "variance_tolerance_applied": False,
        "invoice_total": str(invoice.submitted_amount),
        "line_total": str(line_sum),
        "variances": variances,
        "lines": line_results,
        "posting_status": invoice.ap_handoff_status,
    }


def handoff_supplier_invoice_to_ap(
    *, request, invoice: SupplierInvoice, notes: str = ""
) -> AccountsPayableHandoff:
    """Publish verified AccountsPayableHandoff + outbox event without fabricating GL posting."""
    with transaction.atomic():
        _lock_order(invoice.purchase_order_id)
        locked = (
            SupplierInvoice.objects.select_for_update(of=("self",))
            .select_related("supplier", "purchase_order")
            .prefetch_related("purchase_order__lines", "lines__purchase_order_line")
            .get(pk=invoice.pk)
        )
        if locked.ap_handoff_status != ApHandoffStatus.NOT_POSTED or AccountsPayableHandoff.objects.filter(
            supplier_invoice=locked
        ).exists():
            raise NextCareApiError(
                code="AP_HANDOFF_ALREADY_EXISTS",
                message="Supplier invoice has already been handed off to Finance AP.",
                status_code=409,
            )

        match_data = compare_supplier_invoice(locked)
        if match_data["comparison_result"] != SupplierInvoiceMatchStatus.EXACT_MATCH:
            raise NextCareApiError(
                code="INVOICE_THREE_WAY_MATCH_FAILED",
                message=(
                    f"AP handoff blocked: 3-way match result is '{match_data['comparison_result']}'."
                ),
                status_code=409,
            )

        now = timezone.now()
        # Deduct dispatched return credits; if an accepted return was already deducted on
        # a net-billed supplier invoice line, avoid double-crediting that accepted return.
        net_billed_pol_ids: set[uuid.UUID] = set()
        for ln_res in match_data["lines"]:
            inv_q = Decimal(ln_res["invoiced_quantity"])
            ret_q = Decimal(ln_res["returned_accepted_quantity"])
            net_q = Decimal(ln_res["net_accepted_quantity"])
            gross_q = Decimal(ln_res["accepted_quantity"])
            if ret_q > QTY_ZERO and inv_q == net_q and inv_q != gross_q:
                net_billed_pol_ids.add(uuid.UUID(ln_res["purchase_order_line_id"]))

        return_credit = AMT_ZERO
        for ret_line in PurchaseReturnLine.objects.filter(
            purchase_return__purchase_order=locked.purchase_order,
            return_source=ReturnConditionSource.ACCEPTED,
            purchase_return__status__in=[
                PurchaseReturnStatus.DISPATCHED,
                PurchaseReturnStatus.ACKNOWLEDGED,
            ],
        ).select_related("goods_receipt_line"):
            if ret_line.goods_receipt_line.purchase_order_line_id in net_billed_pol_ids:
                continue
            return_credit += ret_line.quantity_returned * ret_line.unit_price
        net_payable = max(AMT_ZERO, locked.submitted_amount - return_credit)

        handoff_num, _, _ = allocate_sequence_number("PRO_AP", default_prefix="PROAP")
        handoff = AccountsPayableHandoff.objects.create(
            handoff_number=handoff_num,
            hospital=locked.hospital or _resolve_hospital(request),
            supplier_invoice=locked,
            supplier=locked.supplier,
            purchase_order=locked.purchase_order,
            gross_invoice_amount=locked.submitted_amount,
            return_credit_amount=return_credit.quantize(Decimal("0.01")),
            net_payable_amount=net_payable.quantize(Decimal("0.01")),
            status=ApHandoffStatus.PENDING_FINANCE_INTEGRATION,
            initiated_by=request.user,
            notes=notes[:255],
        )
        outbox = _emit_pro_outbox(
            request=request,
            event_type="procurement.ap_invoice_ready.v1",
            aggregate_type="AccountsPayableHandoff",
            aggregate_id=handoff.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "handoff_id": str(handoff.id),
                "handoff_number": handoff.handoff_number,
                "supplier_id": str(locked.supplier_id),
                "purchase_order_id": str(locked.purchase_order_id),
                "supplier_invoice_id": str(locked.id),
                "invoice_number": locked.invoice_number,
                "gross_invoice_amount": format(handoff.gross_invoice_amount, "f"),
                "return_credit_amount": format(handoff.return_credit_amount, "f"),
                "net_payable_amount": format(handoff.net_payable_amount, "f"),
                "status": handoff.status,
                "occurred_at": now.isoformat(),
            },
            occurred_at=now,
        )
        handoff.outbox_event_id = outbox.event_id
        handoff.save(update_fields=["outbox_event_id"])

        locked.match_status = SupplierInvoiceMatchStatus.EXACT_MATCH
        locked.matched_at = now
        locked.ap_handoff_status = ApHandoffStatus.PENDING_FINANCE_INTEGRATION
        locked.save(update_fields=["match_status", "matched_at", "ap_handoff_status"])

        _audit(
            request,
            action="procurement.supplier_invoice.ap_handoff_published",
            resource_type="AccountsPayableHandoff",
            instance=handoff,
            snapshot={
                "handoff_number": handoff.handoff_number,
                "net_payable_amount": str(handoff.net_payable_amount),
                "status": handoff.status,
            },
        )
    return handoff
