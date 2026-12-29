import uuid
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.administration.models import SystemConfiguration
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.iam.models import User

from .models import (
    AccountsPayableHandoff,
    ApHandoffStatus,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    PurchaseRequisition,
    PurchaseReturnLine,
    ReceiptInspectionStatus,
    SupplierInvoice,
)

FR_PRO_DEFERRED_DEPENDENCIES = (
    "FR-FIN (Finance / Accounts Payable GL Consumer): no approved AP ledger consumer contract is registered; "
    "FR-PRO emits verified AccountsPayableHandoff rows and IntegrationOutbox(procurement.ap_invoice_ready.v1) "
    "events with status='pending_finance_integration' without fabricating GL journal entries, and fails closed "
    "with HTTP 424 PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE for direct GL posting settlement.",
)


def get_ap_pending_handoffs_contract(*, hospital_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Publish pending Accounts Payable handoff records for future FR-FIN consumption."""
    qs = AccountsPayableHandoff.objects.select_related(
        "supplier", "purchase_order", "supplier_invoice"
    ).filter(status=ApHandoffStatus.PENDING_FINANCE_INTEGRATION)
    if hospital_id is not None:
        qs = qs.filter(hospital_id=hospital_id)

    rows = []
    for item in qs.order_by("created_at", "id"):
        rows.append(
            {
                "handoff_id": str(item.id),
                "handoff_number": item.handoff_number,
                "supplier_id": str(item.supplier_id),
                "supplier_code": item.supplier.supplier_code,
                "purchase_order_id": str(item.purchase_order_id),
                "supplier_invoice_id": str(item.supplier_invoice_id),
                "invoice_number": item.supplier_invoice.invoice_number,
                "gross_invoice_amount": format(item.gross_invoice_amount, "f"),
                "return_credit_amount": format(item.return_credit_amount, "f"),
                "net_payable_amount": format(item.net_payable_amount, "f"),
                "status": item.status,
                "created_at": item.created_at.isoformat(),
            }
        )
    return {
        "currency": "INR",
        "finance_app_installed": django_apps.is_installed("apps.finance"),
        "pending_count": len(rows),
        "handoffs": rows,
        "deferred_dependencies": list(FR_PRO_DEFERRED_DEPENDENCIES),
    }


def acknowledge_ap_posting_contract(
    *,
    handoff_id: uuid.UUID,
    finance_reference: str,
    actor_user_id: uuid.UUID,
) -> dict[str, Any]:
    """INT-04C/FIN callback: fail closed unless FR-FIN or approved finance contract exists."""
    now = timezone.now()
    configs = list(
        SystemConfiguration.objects.filter(
            config_key="procurement.approved_finance_contract",
            is_active=True,
            effective_from__lte=now,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
        [:2]
    )
    if (
        len(configs) != 1
        or not isinstance(configs[0].config_value, dict)
        or configs[0].config_value.get("contract_approved") is not True
    ):
        raise NextCareApiError(
            code="PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE",
            message="An explicitly approved FR-FIN accounts payable ledger consumer contract is required; cannot mark invoice posted.",
            status_code=424,
        )

    actor_user = User.objects.filter(id=actor_user_id, is_active=True).first()
    if actor_user is None:
        raise NextCareApiError(
            code="ACTOR_USER_NOT_FOUND", message="Active actor user was not found.", status_code=404
        )
    clean_ref = (finance_reference or "").strip()
    if not clean_ref:
        raise NextCareApiError(
            code="FINANCE_REFERENCE_REQUIRED",
            message="Authorized finance ledger reference is required.",
            status_code=400,
        )

    with transaction.atomic():
        handoff = AccountsPayableHandoff.objects.select_for_update().filter(id=handoff_id).first()
        if handoff is None:
            raise NextCareApiError(
                code="AP_HANDOFF_NOT_FOUND",
                message="AP handoff record was not found.",
                status_code=404,
            )
        if handoff.status == ApHandoffStatus.POSTED:
            raise NextCareApiError(
                code="AP_HANDOFF_ALREADY_POSTED",
                message="AP handoff has already been acknowledged as posted.",
                status_code=409,
            )
        handoff.status = ApHandoffStatus.POSTED
        handoff.notes = f"{handoff.notes} [FIN:{clean_ref}]".strip()[:255]
        handoff.save(update_fields=["status", "notes", "updated_at"])
        SupplierInvoice.objects.filter(id=handoff.supplier_invoice_id).update(
            ap_handoff_status=ApHandoffStatus.POSTED
        )
        record_audit_event(
            actor_user=actor_user,
            action="procurement.ap_handoff.acknowledged",
            module_code="FR-PRO",
            resource_type="AccountsPayableHandoff",
            resource_id=handoff.id,
            after_snapshot={"finance_reference": clean_ref, "status": handoff.status},
        )
        return {
            "handoff_id": str(handoff.id),
            "handoff_number": handoff.handoff_number,
            "status": handoff.status,
            "finance_reference": clean_ref,
        }


def get_procurement_summary_for_reporting(
    *,
    hospital_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Read-only procurement summary & 3-way reconciliation indicators for FR-RPT / API."""
    req_qs = PurchaseRequisition.objects.all()
    po_qs = PurchaseOrder.objects.all()
    po_lines_qs = PurchaseOrderLine.objects.select_related("purchase_order").all()
    grn_lines_qs = GoodsReceiptLine.objects.select_related("purchase_order_line__purchase_order").all()
    ret_lines_qs = PurchaseReturnLine.objects.select_related("purchase_return__purchase_order").all()
    inv_qs = SupplierInvoice.objects.all()

    if hospital_id is not None:
        req_qs = req_qs.filter(department__hospital_id=hospital_id)
        po_qs = po_qs.filter(
            Q(requisition__department__hospital_id=hospital_id)
            | Q(requisition__isnull=True, supplier__hospital_id=hospital_id)
        )
        po_lines_qs = po_lines_qs.filter(purchase_order__in=po_qs)
        grn_lines_qs = grn_lines_qs.filter(purchase_order_line__purchase_order__in=po_qs)
        ret_lines_qs = ret_lines_qs.filter(purchase_return__purchase_order__in=po_qs)
        inv_qs = inv_qs.filter(purchase_order__in=po_qs)

    if department_id is not None:
        req_qs = req_qs.filter(department_id=department_id)
        po_qs = po_qs.filter(requisition__department_id=department_id)
        po_lines_qs = po_lines_qs.filter(purchase_order__requisition__department_id=department_id)
        grn_lines_qs = grn_lines_qs.filter(
            purchase_order_line__purchase_order__requisition__department_id=department_id
        )
        ret_lines_qs = ret_lines_qs.filter(
            purchase_return__purchase_order__requisition__department_id=department_id
        )
        inv_qs = inv_qs.filter(purchase_order__requisition__department_id=department_id)

    approved_po_value = Decimal("0.00")
    for line in po_lines_qs.filter(purchase_order__status=PurchaseOrderStatus.APPROVED):
        approved_po_value += line.quantity * line.unit_price

    total_received = grn_lines_qs.aggregate(v=Sum("quantity_received"))["v"] or Decimal("0.000")
    total_accepted = Decimal("0.000")
    total_quarantined = Decimal("0.000")
    total_rejected = Decimal("0.000")
    posted_lines = 0
    pending_inspection_lines = 0
    for gl in grn_lines_qs:
        total_accepted += gl.effective_accepted_quantity()
        total_quarantined += gl.quarantined_quantity
        total_rejected += gl.rejected_quantity
        if gl.inventory_posted:
            posted_lines += 1
        if gl.inspection_status == ReceiptInspectionStatus.PENDING:
            pending_inspection_lines += 1

    total_returned = ret_lines_qs.aggregate(v=Sum("quantity_returned"))["v"] or Decimal("0.000")
    invoiced_total = inv_qs.aggregate(v=Sum("submitted_amount"))["v"] or Decimal("0.00")

    return {
        "currency": "INR",
        "requisitions_count": req_qs.count(),
        "purchase_orders_count": po_qs.count(),
        "approved_po_commitment_inr": format(approved_po_value.quantize(Decimal("0.01")), "f"),
        "pending_inspection_lines": pending_inspection_lines,
        "inventory_posted_lines": posted_lines,
        "quantities": {
            "received": format(total_received, "f"),
            "accepted": format(total_accepted, "f"),
            "quarantined": format(total_quarantined, "f"),
            "rejected": format(total_rejected, "f"),
            "returned_to_supplier": format(total_returned, "f"),
        },
        "supplier_invoices_count": inv_qs.count(),
        "invoiced_amount_inr": format(invoiced_total.quantize(Decimal("0.01")), "f"),
        "deferred_dependencies": list(FR_PRO_DEFERRED_DEPENDENCIES),
    }
