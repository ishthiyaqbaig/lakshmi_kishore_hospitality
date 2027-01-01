import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import DecimalField, F, Q, Sum, Value
from django.db.models.functions import Abs, Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.administration.services import resolve_active_tariff
from apps.audit.models import AuditOutcome
from apps.billing.models import BillingChargeRequest, OutpatientPayerSelection
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.inventory.contracts import (
    get_pharmacy_stock_availability,
    issue_reserved_stock_for_pharmacy,
    reserve_stock_for_pharmacy_fefo,
    reverse_pharmacy_issue_contract,
)
from apps.inventory.models import (
    InventoryItem,
    ReservationStatus,
    ReturnDisposition,
    ReturnSource,
    StockBatch,
    StockBatchStatus,
    StockMovement,
    StockMovementType,
    StockReservation,
    StockReturn,
    Store,
    StoreType,
)
from apps.ipd.models import Admission, AdmissionStatus
from apps.patients.models import IdentityStatus

from .models import (
    Medicine,
    PharmacyBillingServiceMapping,
    Prescription,
    PrescriptionItem,
    PrescriptionStatus,
)
from .permissions import PharmacyPortalPermission
from .serializers import PrescriptionSerializer
from .services import list_prescriptions_queryset


def _today_ist():
    return timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()


def _actor_display_name(user) -> str:
    if user is None:
        return ""
    full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    return full or getattr(user, "username", "") or ""


def _dispense_remaining_quantity(*, prescribed, issued, reserved, requested):
    remaining = prescribed - issued - reserved
    if requested > remaining:
        raise NextCareApiError(
            code="PRESCRIBED_QUANTITY_EXCEEDED",
            message="Requested dispense exceeds the unissued prescribed quantity.",
            status_code=409,
        )
    return remaining


def _resolve_pharmacy_payer_context(*, prescription, hospital_id):
    today = _today_ist()
    admission = (
        Admission.objects.select_for_update()
        .filter(
            encounter_id=prescription.encounter_id,
            patient_id=prescription.patient_id,
            hospital_id=hospital_id,
        )
        .exclude(status=AdmissionStatus.CANCELLED)
        .order_by("-created_at", "-id")
        .first()
    )
    if admission:
        payer_category = (admission.insurance_payer_category or "").strip().upper()
        if not payer_category:
            raise NextCareApiError(
                code="PAYER_CONTEXT_INVALID",
                message="Admission payer category is missing or invalid.",
                status_code=424,
            )
        return admission.id, payer_category
    selection = (
        OutpatientPayerSelection.objects.select_for_update(of=("self",))
        .select_related("insurance_policy", "insurance_policy__insurer")
        .filter(
            encounter_id=prescription.encounter_id,
            patient_id=prescription.patient_id,
            hospital_id=hospital_id,
        )
        .first()
    )
    if selection is None:
        raise NextCareApiError(
            code="PAYER_CONTEXT_REQUIRED",
            message="An authorized outpatient payer selection is required before dispensing medicines for billing.",
            status_code=424,
        )
    payer_category = (selection.payer_category or "").strip().upper()
    if not payer_category:
        raise NextCareApiError(
            code="PAYER_CONTEXT_INVALID",
            message="Selected outpatient payer category is missing or invalid.",
            status_code=424,
        )
    if payer_category != "SELF_PAY" and not selection.insurance_policy_id:
        raise NextCareApiError(
            code="PAYER_CONTEXT_INVALID",
            message="An active insurance policy is required for non-self-pay outpatient dispensing.",
            status_code=424,
        )
    if selection.insurance_policy_id:
        policy = selection.insurance_policy
        if (
            policy.status != "active"
            or policy.valid_from > today
            or policy.valid_to < today
            or policy.patient_id != prescription.patient_id
            or policy.hospital_id != hospital_id
            or not policy.insurer.is_active
        ):
            raise NextCareApiError(
                code="PAYER_CONTEXT_INVALID",
                message="The selected outpatient insurance policy is no longer active.",
                status_code=424,
            )
    return None, payer_category


def _emit_dispense_billing_events(*, issues, item, prescription, mapping, admission_id, payer_category, actor_id, correlation_id):
    event_ids = []
    for issue in issues:
        movement_id = uuid.UUID(issue["movement_id"])
        movement = StockMovement.objects.only("occurred_at", "performed_by_id", "correlation_id").get(id=movement_id)
        now = movement.occurred_at
        event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"nextcare:phm:dispense:{movement_id}")
        payload = {
            "event_id": str(event_id), "source_module": "FR-PHM",
            "source_record_id": str(movement_id), "charge_key": "phm-dispense",
            "patient_id": str(prescription.patient_id),
            "encounter_id": str(prescription.encounter_id),
            "admission_id": str(admission_id) if admission_id else None,
            "payer_category": payer_category,
            "service_code": mapping.service.service_code,
            "description": f"Dispensed {item.medicine_name_snapshot}"[:240],
            "quantity": str(issue["quantity_issued"]), "unit_price": None,
            "discount_amount": "0.00", "tax_code": mapping.service.tax_code or None,
            "performed_at": now.isoformat(),
            "ordered_by_user_id": str(prescription.prescribed_by_id),
            "approved_by_user_id": str(movement.performed_by_id or actor_id),
            "idempotency_key": f"phm-dispense:{movement_id}",
            "correlation_id": str(movement.correlation_id or correlation_id),
        }
        outbox, created = IntegrationOutbox.objects.get_or_create(
            event_id=event_id,
            defaults={"event_type": "billing.charge_requested.v1", "schema_version": 1,
                "aggregate_type": "StockMovement", "aggregate_id": movement_id,
                "payload": payload, "occurred_at": now, "available_at": now,
                "correlation_id": correlation_id},
        )
        if not created and outbox.payload != payload:
            raise NextCareApiError(code="PHM_BILLING_EVENT_IDENTITY_CONFLICT", message="Dispense billing replay conflicts with the original event.", status_code=409)
        if created:
            transaction.on_commit(lambda outbox_id=str(outbox.id): schedule_outbox_dispatch(outbox_id))
        event_ids.append(str(event_id))
    return event_ids


class PharmacyQueueView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-RX", "prescription", PermissionAction.VIEW)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "Prescription"

    @extend_schema(
        summary="List finalized prescriptions for pharmacy review",
        parameters=[OpenApiParameter("search", str)],
        responses={200: PrescriptionSerializer(many=True), 403: dict},
        tags=["Pharmacy"],
    )
    def get(self, request):
        queryset = list_prescriptions_queryset(request).filter(
            Q(valid_until__isnull=True) | Q(valid_until__gte=_today_ist()),
            status=PrescriptionStatus.FINALIZED,
            finalized_at__isnull=False,
        )
        return paginate_queryset(queryset, request, PrescriptionSerializer)


class PharmacyDispenseSerializer(serializers.Serializer):
    item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )


class PharmacyDispenseView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-PHM", "dispensation", PermissionAction.DISPENSE)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "PrescriptionItem"

    @extend_schema(
        summary="Dispense a finalized prescription item from FEFO pharmacy stock",
        request=PharmacyDispenseSerializer,
        responses={200: dict, 201: dict, 400: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Pharmacy"],
    )
    def post(self, request, prescription_id):
        serializer = PharmacyDispenseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not idempotency_key:
            raise NextCareApiError(
                code="IDEMPOTENCY_KEY_REQUIRED",
                message="Idempotency-Key is required for pharmacy dispensing.",
                status_code=400,
            )
        department = request.active_grant.user_role.department
        if department is None or department.hospital_id is None:
            raise NextCareApiError(
                code="PHARMACY_DEPARTMENT_REQUIRED",
                message="An active hospital pharmacy department is required.",
                status_code=403,
            )
        prescription = Prescription.objects.filter(
            id=prescription_id,
            patient__hospital_id=department.hospital_id,
            department__hospital_id=department.hospital_id,
            encounter__department__hospital_id=department.hospital_id,
        ).first()
        if prescription is None:
            raise NextCareApiError(
                code="PRESCRIPTION_NOT_FOUND",
                message="Prescription was not found.",
                status_code=404,
            )
        encounter = getattr(prescription, "encounter", None)
        if encounter is not None and (
            encounter.patient_id != prescription.patient_id
            or encounter.department_id != prescription.department_id
        ):
            raise NextCareApiError(
                code="PRESCRIPTION_CONTEXT_MISMATCH",
                message="Prescription patient or department does not match its encounter.",
                status_code=409,
            )
        if getattr(getattr(prescription, "patient", None), "identity_status", None) == IdentityStatus.MERGED:
            raise NextCareApiError(
                code="PRESCRIPTION_PATIENT_MERGED",
                message="Cannot dispense prescriptions for a merged patient record.",
                status_code=409,
            )
        today = _today_ist()
        if (
            prescription.status != PrescriptionStatus.FINALIZED
            or prescription.finalized_at is None
            or (
                prescription.valid_until is not None
                and prescription.valid_until < today
            )
        ):
            raise NextCareApiError(
                code="PRESCRIPTION_NOT_DISPENSABLE",
                message="Only a valid, finalized prescription may be dispensed.",
                status_code=409,
            )
        store = Store.objects.filter(
            hospital_id=department.hospital_id,
            department_id=department.id,
            store_type=StoreType.PHARMACY,
            is_active=True,
        ).first()
        if store is None:
            raise NextCareApiError(
                code="PHARMACY_STORE_UNAVAILABLE",
                message="No active pharmacy store is assigned to this department.",
                status_code=424,
            )

        item_id = serializer.validated_data["item_id"]
        quantity = serializer.validated_data["quantity"]
        item = PrescriptionItem.objects.filter(
            id=item_id,
            prescription=prescription,
            medicine__isnull=False,
            is_non_formulary=False,
        ).first()
        if item is None or item.quantity is None:
            raise NextCareApiError(
                code="PRESCRIPTION_ITEM_NOT_DISPENSABLE",
                message="The prescription item has no formulary item or authoritative quantity.",
                status_code=424,
            )
        pre_med = getattr(item, "medicine", None)
        if pre_med is not None and not getattr(pre_med, "is_active", True):
            raise NextCareApiError(
                code="MEDICINE_UNAVAILABLE",
                message="This medicine is inactive or discontinued in the formulary and cannot be dispensed.",
                status_code=424,
            )

        correlation_id = getattr(request, "request_id", None)
        try:
            correlation_id = uuid.UUID(str(correlation_id))
        except (TypeError, ValueError, AttributeError):
            correlation_id = uuid.uuid4()

        def dispense():
            locked_prescription = Prescription.objects.select_for_update().get(
                id=prescription.id
            )
            locked_encounter = getattr(locked_prescription, "encounter", None)
            if locked_encounter is not None and (
                locked_encounter.patient_id != locked_prescription.patient_id
                or locked_encounter.department_id != locked_prescription.department_id
            ):
                raise NextCareApiError(
                    code="PRESCRIPTION_CONTEXT_MISMATCH",
                    message="Prescription patient or department does not match its encounter.",
                    status_code=409,
                )
            if (
                locked_prescription.status != PrescriptionStatus.FINALIZED
                or locked_prescription.finalized_at is None
                or (
                    locked_prescription.valid_until is not None
                    and locked_prescription.valid_until < today
                )
            ):
                raise NextCareApiError(
                    code="PRESCRIPTION_NOT_DISPENSABLE",
                    message="Only a valid, finalized prescription may be dispensed.",
                    status_code=409,
                )
            locked_item = PrescriptionItem.objects.select_for_update().get(
                id=item.id, prescription=locked_prescription
            )
            locked_med = getattr(locked_item, "medicine", None)
            if locked_med is not None and not getattr(locked_med, "is_active", True):
                raise NextCareApiError(
                    code="MEDICINE_UNAVAILABLE",
                    message="This medicine is inactive or discontinued in the formulary and cannot be dispensed.",
                    status_code=424,
                )
            issued_delta = StockMovement.objects.filter(
                source_module="FR-PHM",
                movement_type=StockMovementType.ISSUE,
                reference_type="Dispensation",
                reference_id=locked_item.id,
            ).aggregate(total=Sum("quantity_delta"))["total"]
            issued = abs(issued_delta or Decimal("0"))
            active_reservations = StockReservation.objects.filter(
                source_module="FR-PHM",
                reference_id=locked_item.id,
                status__in=(ReservationStatus.ACTIVE, ReservationStatus.PARTIALLY_FULFILLED),
            )
            reserved_remaining = sum(
                (
                    row.reserved_quantity - row.fulfilled_quantity - row.released_quantity
                    for row in active_reservations
                ),
                Decimal("0"),
            )
            _dispense_remaining_quantity(
                prescribed=locked_item.quantity,
                issued=issued,
                reserved=reserved_remaining,
                requested=quantity,
            )

            # Lock the pharmacy store before checking stock availability to align with
            # FR-INV's Store -> StockBatch locking order and prevent overselling races.
            locked_store = (
                Store.objects.select_for_update()
                .filter(
                    id=store.id,
                    hospital_id=department.hospital_id,
                    department_id=department.id,
                    store_type=StoreType.PHARMACY,
                    is_active=True,
                )
                .first()
            )
            if locked_store is None:
                raise NextCareApiError(
                    code="PHARMACY_STORE_UNAVAILABLE",
                    message="No active pharmacy store is assigned to this department.",
                    status_code=424,
                )

            availability = get_pharmacy_stock_availability(
                hospital_id=department.hospital_id,
                item_code=locked_item.medicine_code_snapshot,
                store_id=locked_store.id,
                as_of_date=today,
            )
            available = Decimal(availability["total_available_quantity"])
            fulfill_quantity = min(quantity, available)
            if fulfill_quantity <= Decimal("0"):
                return 200, {
                    "prescription_id": str(prescription.id),
                    "item_id": str(locked_item.id),
                    "requested_quantity": format(quantity, "f"),
                    "dispensed_quantity": "0",
                    "backorder_quantity": format(quantity, "f"),
                    "issue_movements": [],
                    "billing_handoff": "not_required_no_dispense",
                }

            mapping = PharmacyBillingServiceMapping.objects.select_for_update().select_related("service").filter(
                hospital_id=department.hospital_id, medicine_id=locked_item.medicine_id, is_active=True
            ).first()
            if mapping is None or not mapping.service.is_active:
                raise NextCareApiError(
                    code="PHARMACY_BILLING_MAPPING_REQUIRED",
                    message="An authorized medicine-to-billing-service mapping is required before dispensing.",
                    status_code=424,
                )
            admission_id, payer_category = _resolve_pharmacy_payer_context(
                prescription=locked_prescription, hospital_id=department.hospital_id
            )
            service_code = getattr(mapping.service, "service_code", None)
            if service_code:
                try:
                    tariff = resolve_active_tariff(
                        service_code=service_code,
                        payer_category=payer_category,
                        at=timezone.now(),
                    )
                    if tariff.unit_price is None or tariff.unit_price < Decimal("0.00"):
                        raise NextCareApiError(
                            code="INVALID_TARIFF_CONFIG",
                            message="Resolved tariff has an invalid negative or missing unit price.",
                            status_code=424,
                        )
                except NextCareApiError as exc:
                    if exc.code in (
                        "RESOURCE_NOT_FOUND",
                        "INVALID_TARIFF_CONFIG",
                        "TARIFF_NOT_CONFIGURED",
                    ):
                        raise NextCareApiError(
                            code=exc.code,
                            message=exc.message,
                            status_code=424,
                            details=exc.details,
                        ) from exc
                    raise

            reservation = reserve_stock_for_pharmacy_fefo(
                hospital_id=department.hospital_id,
                store_id=locked_store.id,
                item_code=locked_item.medicine_code_snapshot,
                quantity=fulfill_quantity,
                reference_id=locked_item.id,
                reference_number=prescription.prescription_number,
                actor_user_id=request.user.id,
                correlation_id=correlation_id,
            )
            issues = [
                issue_reserved_stock_for_pharmacy(
                    reservation_id=uuid.UUID(reservation_id),
                    quantity=StockReservation.objects.get(id=reservation_id).reserved_quantity,
                    actor_user_id=request.user.id,
                    correlation_id=correlation_id,
                    reference_number=prescription.prescription_number,
                )
                for reservation_id in reservation["reservation_ids"]
            ]
            dispensed = sum(
                (Decimal(row["quantity_issued"]) for row in issues), Decimal("0")
            )
            billing_event_ids = _emit_dispense_billing_events(
                issues=issues, item=locked_item, prescription=locked_prescription,
                mapping=mapping, admission_id=admission_id, payer_category=payer_category,
                actor_id=request.user.id, correlation_id=correlation_id,
            )
            body = {
                "prescription_id": str(prescription.id),
                "item_id": str(locked_item.id),
                "requested_quantity": format(quantity, "f"),
                "dispensed_quantity": format(dispensed, "f"),
                "backorder_quantity": format(quantity - dispensed, "f"),
                "issue_movements": issues,
                "billing_handoff": "queued_authoritative_tariff_resolution",
                "billing_event_ids": billing_event_ids,
            }
            return 201, body

        status_code, result, replayed = execute_idempotent_operation(
            scope=f"FR-PHM:dispense:{prescription.id}:{item.id}",
            actor_user=request.user,
            raw_idempotency_key=idempotency_key,
            payload={"prescription_id": str(prescription.id), "item_id": str(item.id), "quantity": str(quantity)},
            work_fn=dispense,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=request.active_grant.user_role.role.code,
            action="pharmacy.dispensed",
            module_code="FR-PHM",
            resource_type="PrescriptionItem",
            resource_id=item.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={**result, "idempotent_replay": replayed},
        )
        return api_success(result, request=request, status=status_code)


def _build_dispense_history_rows(
    *,
    movements: list[StockMovement],
    hospital_id: uuid.UUID,
    rx_context_by_item_id: dict[uuid.UUID, PrescriptionItem] | None = None,
) -> tuple[list[dict], list[dict]]:
    movement_ids = [row.id for row in movements]
    returns_by_movement: dict[uuid.UUID, list[StockReturn]] = {}
    all_returns_rows = []
    if movement_ids:
        returns_qs = (
            StockReturn.objects.filter(
                original_movement_id__in=movement_ids,
                return_source=ReturnSource.PHARMACY,
                store__hospital_id=hospital_id,
            )
            .select_related(
                "stock_batch",
                "inventory_item",
                "original_movement",
                "returned_by",
            )
            .order_by("created_at", "id")
        )
        for ret in returns_qs:
            returns_by_movement.setdefault(ret.original_movement_id, []).append(ret)
            all_returns_rows.append(
                {
                    "return_id": str(ret.id),
                    "return_number": ret.return_number,
                    "original_movement_id": str(ret.original_movement_id),
                    "original_movement_number": ret.original_movement.movement_number,
                    "prescription_item_id": str(ret.original_movement.reference_id),
                    "item_code": ret.inventory_item.item_code,
                    "item_name": ret.inventory_item.item_name,
                    "batch_number": ret.stock_batch.batch_number,
                    "quantity": format(ret.quantity, "f"),
                    "disposition": ret.disposition,
                    "reason": ret.reason,
                    "returned_by_name": _actor_display_name(ret.returned_by),
                    "returned_at": ret.created_at.isoformat(),
                }
            )

    event_ids = [
        uuid.uuid5(uuid.NAMESPACE_URL, f"nextcare:phm:dispense:{m_id}")
        for m_id in movement_ids
    ]
    outboxes_by_event = (
        {
            row.event_id: row
            for row in IntegrationOutbox.objects.filter(event_id__in=event_ids)
        }
        if event_ids
        else {}
    )
    charges_by_movement: dict[uuid.UUID, BillingChargeRequest] = {}
    if movement_ids:
        for charge in BillingChargeRequest.objects.filter(
            source_module="FR-PHM",
            source_record_id__in=movement_ids,
        ).order_by("is_reversed", "-created_at"):
            charges_by_movement.setdefault(charge.source_record_id, charge)

    rows = []
    for row in movements:
        issued_qty = abs(row.quantity_delta)
        mov_returns = returns_by_movement.get(row.id, [])
        returned_qty = sum((ret.quantity for ret in mov_returns), Decimal("0.000"))
        remaining_returnable = max(Decimal("0.000"), issued_qty - returned_qty)
        event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"nextcare:phm:dispense:{row.id}")
        outbox = outboxes_by_event.get(event_id)
        charge = charges_by_movement.get(row.id)
        billing_status = {
            "outbox_status": outbox.status if outbox else "not_emitted",
            "charge_status": charge.status if charge else None,
            "service_code": charge.service_code if charge else None,
            "payer_category": charge.payer_category if charge else None,
            "net_amount": format(charge.net_amount, "f") if charge else None,
            "last_error_code": (
                outbox.last_error_code if outbox and outbox.last_error_code else None
            ),
        }
        entry = {
            "movement_id": str(row.id),
            "movement_number": row.movement_number,
            "prescription_item_id": str(row.reference_id),
            "item_code": row.inventory_item.item_code,
            "item_name": row.inventory_item.item_name,
            "batch_number": row.stock_batch.batch_number,
            "expiry_date": (
                row.stock_batch.expiry_date.isoformat()
                if row.stock_batch.expiry_date
                else None
            ),
            "store_code": row.store.store_code,
            "store_name": row.store.name,
            "performed_by_name": _actor_display_name(row.performed_by),
            "quantity": format(issued_qty, "f"),
            "returned_quantity": format(returned_qty, "f"),
            "remaining_returnable_quantity": format(remaining_returnable, "f"),
            "returns": [
                {
                    "return_id": str(ret.id),
                    "return_number": ret.return_number,
                    "quantity": format(ret.quantity, "f"),
                    "disposition": ret.disposition,
                    "reason": ret.reason,
                    "returned_by_name": _actor_display_name(ret.returned_by),
                    "returned_at": ret.created_at.isoformat(),
                }
                for ret in mov_returns
            ],
            "billing_status": billing_status,
            "occurred_at": row.occurred_at.isoformat(),
        }
        if rx_context_by_item_id is not None:
            rx_item = rx_context_by_item_id.get(row.reference_id)
            if rx_item is not None and rx_item.prescription is not None:
                rx = rx_item.prescription
                pat = rx.patient
                pat_name = (
                    f"{getattr(pat, 'first_name', '')} {getattr(pat, 'last_name', '')}".strip()
                    if pat is not None
                    else ""
                )
                entry["prescription_id"] = str(rx.id)
                entry["prescription_number"] = rx.prescription_number
                entry["patient_uhid"] = pat.uhid if pat is not None else ""
                entry["patient_name"] = pat_name
            else:
                entry["prescription_id"] = ""
                entry["prescription_number"] = row.reference_number or ""
                entry["patient_uhid"] = ""
                entry["patient_name"] = ""
        rows.append(entry)
    return rows, all_returns_rows


class PharmacyDispenseHistoryView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-PHM", "dispensation", PermissionAction.DISPENSE)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "Prescription"

    @extend_schema(
        summary="Read inventory-backed patient dispense history for a prescription",
        responses={200: dict, 403: dict, 404: dict},
        tags=["Pharmacy"],
    )
    def get(self, request, prescription_id):
        department = request.active_grant.user_role.department
        if department is None or department.hospital_id is None:
            raise NextCareApiError(
                code="PHARMACY_DEPARTMENT_REQUIRED",
                message="An active hospital pharmacy department is required.",
                status_code=403,
            )
        prescription = Prescription.objects.filter(
            id=prescription_id,
            patient__hospital_id=department.hospital_id,
            department__hospital_id=department.hospital_id,
            encounter__department__hospital_id=department.hospital_id,
            encounter__patient_id=F("patient_id"),
            encounter__department_id=F("department_id"),
        ).first()
        if prescription is None:
            raise NextCareApiError(
                code="PRESCRIPTION_NOT_FOUND",
                message="Prescription was not found in this hospital.",
                status_code=404,
            )
        item_ids = list(
            prescription.items.values_list("id", flat=True)
        )
        movements = list(
            StockMovement.objects.filter(
                source_module="FR-PHM",
                movement_type=StockMovementType.ISSUE,
                reference_type="Dispensation",
                reference_id__in=item_ids,
                store__hospital_id=department.hospital_id,
            )
            .select_related("inventory_item", "stock_batch", "store", "performed_by")
            .order_by("occurred_at", "id")
        )
        rows, all_returns_rows = _build_dispense_history_rows(
            movements=movements,
            hospital_id=department.hospital_id,
        )
        return api_success(
            {
                "prescription_id": str(prescription.id),
                "prescription_number": prescription.prescription_number,
                "dispenses": rows,
                "returns": all_returns_rows,
            },
            request=request,
        )


class PharmacyDispenseHistoryListView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-PHM", "dispensation", PermissionAction.DISPENSE)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "StockMovement"

    @extend_schema(
        summary="List paginated dispensing and return history for the active pharmacy store",
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
            OpenApiParameter("return_status", str),
        ],
        responses={200: dict, 400: dict, 403: dict},
        tags=["Pharmacy"],
    )
    def get(self, request):
        department = request.active_grant.user_role.department
        if department is None or department.hospital_id is None:
            raise NextCareApiError(
                code="PHARMACY_DEPARTMENT_REQUIRED",
                message="An active hospital pharmacy department is required.",
                status_code=403,
            )

        ist = ZoneInfo("Asia/Kolkata")
        raw_from = (request.query_params.get("date_from") or "").strip()
        raw_to = (request.query_params.get("date_to") or "").strip()
        date_from = None
        date_to = None
        if raw_from:
            date_from = parse_date(raw_from)
            if date_from is None:
                raise ValidationError({"date_from": "Use YYYY-MM-DD format."})
        if raw_to:
            date_to = parse_date(raw_to)
            if date_to is None:
                raise ValidationError({"date_to": "Use YYYY-MM-DD format."})
        if date_from and date_to and date_from > date_to:
            raise ValidationError(
                {"date_to": "date_to must be on or after date_from."}
            )

        return_status = (request.query_params.get("return_status") or "").strip().lower()
        if return_status and return_status not in {
            "returnable",
            "has_returns",
            "fully_returned",
        }:
            raise ValidationError(
                {
                    "return_status": "Must be one of: returnable, has_returns, fully_returned."
                }
            )

        qs = (
            StockMovement.objects.filter(
                source_module="FR-PHM",
                movement_type=StockMovementType.ISSUE,
                reference_type="Dispensation",
                store__hospital_id=department.hospital_id,
                store__department_id=department.id,
                store__store_type=StoreType.PHARMACY,
            )
            .select_related("inventory_item", "stock_batch", "store", "performed_by")
            .order_by("-occurred_at", "-id")
        )
        if date_from:
            qs = qs.filter(occurred_at__gte=datetime.combine(date_from, time.min, tzinfo=ist))
        if date_to:
            qs = qs.filter(occurred_at__lte=datetime.combine(date_to, time.max, tzinfo=ist))

        search = (request.query_params.get("search") or "").strip()
        if search:
            matching_item_ids = list(
                PrescriptionItem.objects.filter(
                    prescription__patient__hospital_id=department.hospital_id
                )
                .filter(
                    Q(prescription__prescription_number__icontains=search)
                    | Q(prescription__patient__uhid__icontains=search)
                    | Q(prescription__patient__first_name__icontains=search)
                    | Q(prescription__patient__last_name__icontains=search)
                    | Q(medicine_name_snapshot__icontains=search)
                    | Q(medicine_code_snapshot__icontains=search)
                )
                .values_list("id", flat=True)
            )
            qs = qs.filter(
                Q(movement_number__icontains=search)
                | Q(reference_number__icontains=search)
                | Q(inventory_item__item_code__icontains=search)
                | Q(inventory_item__item_name__icontains=search)
                | Q(stock_batch__batch_number__icontains=search)
                | Q(reference_id__in=matching_item_ids)
            )

        if return_status:
            qs = qs.annotate(
                issued_qty=Abs(
                    F("quantity_delta"),
                    output_field=DecimalField(max_digits=12, decimal_places=3),
                ),
                returned_total=Coalesce(
                    Sum(
                        "returns__quantity",
                        filter=Q(
                            returns__return_source=ReturnSource.PHARMACY,
                            returns__store__hospital_id=department.hospital_id,
                        ),
                    ),
                    Value(Decimal("0.000")),
                    output_field=DecimalField(max_digits=12, decimal_places=3),
                ),
            )
            if return_status == "returnable":
                qs = qs.filter(issued_qty__gt=F("returned_total"))
            elif return_status == "has_returns":
                qs = qs.filter(returned_total__gt=Decimal("0.000"))
            elif return_status == "fully_returned":
                qs = qs.filter(issued_qty__lte=F("returned_total"))

        paginator = NextCarePageNumberPagination()
        page_movements = list(paginator.paginate_queryset(qs, request))
        ref_ids = [m.reference_id for m in page_movements if m.reference_id is not None]
        rx_item_map = (
            {
                item.id: item
                for item in PrescriptionItem.objects.filter(
                    id__in=ref_ids,
                    prescription__patient__hospital_id=department.hospital_id,
                ).select_related("prescription", "prescription__patient")
            }
            if ref_ids
            else {}
        )
        rows, _ = _build_dispense_history_rows(
            movements=page_movements,
            hospital_id=department.hospital_id,
            rx_context_by_item_id=rx_item_map,
        )
        return paginator.get_paginated_response(rows)


class PharmacyReturnSerializer(serializers.Serializer):
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    disposition = serializers.ChoiceField(choices=ReturnDisposition.choices)
    reason = serializers.CharField(min_length=1, max_length=255, trim_whitespace=True)


class PharmacyDispenseReturnView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-PHM", "dispensation", PermissionAction.DISPENSE)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "StockMovement"

    @extend_schema(
        summary="Record a pharmacy return against a committed FR-PHM issue",
        request=PharmacyReturnSerializer,
        responses={201: dict, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Pharmacy"],
    )
    def post(self, request, original_movement_id):
        serializer = PharmacyReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not idempotency_key:
            raise NextCareApiError(
                code="IDEMPOTENCY_KEY_REQUIRED",
                message="Idempotency-Key is required for pharmacy returns.",
                status_code=400,
            )

        department = request.active_grant.user_role.department
        if department is None or department.hospital_id is None:
            raise NextCareApiError(
                code="PHARMACY_DEPARTMENT_REQUIRED",
                message="An active hospital pharmacy department is required.",
                status_code=403,
            )
        movement = (
            StockMovement.objects.select_related("store")
            .filter(
                id=original_movement_id,
                movement_type=StockMovementType.ISSUE,
                source_module="FR-PHM",
                store__store_type=StoreType.PHARMACY,
                store__hospital_id=department.hospital_id,
                store__department_id=department.id,
            )
            .first()
        )
        if movement is None:
            raise NextCareApiError(
                code="ORIGINAL_MOVEMENT_NOT_FOUND",
                message="Original pharmacy issue was not found.",
                status_code=404,
            )
        movement_delta = getattr(movement, "quantity_delta", None)
        if movement_delta is not None and serializer.validated_data["quantity"] > abs(movement_delta):
            raise NextCareApiError(
                code="RETURN_EXCEEDS_ISSUED",
                message="Return quantity exceeds original issued quantity.",
                status_code=409,
            )

        correlation_id = getattr(request, "request_id", None)
        try:
            correlation_id = uuid.UUID(str(correlation_id))
        except (TypeError, ValueError, AttributeError):
            correlation_id = uuid.uuid4()
        with transaction.atomic():
            result = reverse_pharmacy_issue_contract(
                original_movement_id=movement.id,
                idempotency_key=idempotency_key,
                quantity=serializer.validated_data["quantity"],
                disposition=serializer.validated_data["disposition"],
                reason=serializer.validated_data["reason"],
                actor_user_id=request.user.id,
                correlation_id=correlation_id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                actor_role_code=request.active_grant.user_role.role.code,
                action="pharmacy.dispense_reversed",
                module_code="FR-PHM",
                resource_type="StockMovement",
                resource_id=movement.id,
                outcome=AuditOutcome.SUCCESS,
                reason=serializer.validated_data["reason"],
                after_snapshot=result,
            )
        return api_success(result, request=request, status=201)


class PharmacyStockView(APIView):
    permission_classes = [PharmacyPortalPermission]
    allowed_workspaces = ("pharmacy",)
    allowed_role_codes = ("R-06",)
    required_permissions = [("FR-PHM", "dispensation", PermissionAction.DISPENSE)]
    audit_module_code = "FR-PHM"
    audit_resource_type = "StockBatch"

    @extend_schema(
        summary="Read FEFO stock availability and batch status for the active pharmacy store",
        parameters=[
            OpenApiParameter("item_codes", str),
            OpenApiParameter("search", str),
            OpenApiParameter("status", str),
        ],
        responses={200: dict, 403: dict},
        tags=["Pharmacy"],
    )
    def get(self, request):
        department = request.active_grant.user_role.department
        if department is None or department.hospital_id is None:
            raise NextCareApiError(
                code="PHARMACY_DEPARTMENT_REQUIRED",
                message="An active hospital pharmacy department is required.",
                status_code=403,
            )
        today = timezone.now().astimezone(ZoneInfo("Asia/Kolkata")).date()
        horizon = today + timedelta(days=30)
        store = Store.objects.filter(
            hospital_id=department.hospital_id,
            department_id=department.id,
            store_type=StoreType.PHARMACY,
            is_active=True,
        ).first()
        if store is None:
            return api_success(
                {
                    "store_configured": False,
                    "store": None,
                    "as_of_date": today.isoformat(),
                    "items": [],
                    "batches": [],
                    "summary": {
                        "total_batches": 0,
                        "available_batches": 0,
                        "near_expiry_batches": 0,
                        "expired_batches": 0,
                        "quarantined_batches": 0,
                        "blocked_batches": 0,
                        "low_stock_items": 0,
                        "unmapped_billing_items": 0,
                    },
                },
                request=request,
            )

        raw_codes = (request.query_params.get("item_codes") or "").strip()
        requested_codes = [c.strip() for c in raw_codes.split(",") if c.strip()]
        search = (request.query_params.get("search") or "").strip()
        status_filter = (request.query_params.get("status") or "").strip().lower()

        batch_qs = (
            StockBatch.objects.filter(store=store)
            .select_related("inventory_item", "store")
            .order_by("expiry_date", "batch_number", "id")
        )
        if requested_codes:
            code_query = Q()
            for code in requested_codes:
                code_query |= Q(inventory_item__item_code__iexact=code)
            batch_qs = batch_qs.filter(code_query)
        if search:
            batch_qs = batch_qs.filter(
                Q(inventory_item__item_code__icontains=search)
                | Q(inventory_item__item_name__icontains=search)
                | Q(batch_number__icontains=search)
            )
        if status_filter:
            valid_statuses = {choice for choice, _ in StockBatchStatus.choices}
            if status_filter not in valid_statuses:
                raise ValidationError(
                    {"status": f"Status must be one of: {', '.join(sorted(valid_statuses))}."}
                )
            if status_filter == StockBatchStatus.AVAILABLE:
                batch_qs = batch_qs.filter(status=StockBatchStatus.AVAILABLE).filter(
                    Q(expiry_date__isnull=True) | Q(expiry_date__gte=today)
                )
            elif status_filter == StockBatchStatus.EXPIRED:
                batch_qs = batch_qs.filter(
                    Q(status=StockBatchStatus.EXPIRED)
                    | (Q(status=StockBatchStatus.AVAILABLE) & Q(expiry_date__lt=today))
                )
            else:
                batch_qs = batch_qs.filter(status=status_filter)

        all_store_batches = list(batch_qs)
        item_map: dict[str, dict] = {}
        batch_rows = []
        available_batches_count = 0
        near_expiry_count = 0
        expired_count = 0
        quarantined_count = 0
        blocked_count = 0

        for batch in all_store_batches:
            is_expired = batch.status == StockBatchStatus.EXPIRED or (
                batch.expiry_date is not None and batch.expiry_date < today
            )
            is_dispensable = (
                batch.status == StockBatchStatus.AVAILABLE and not is_expired
            )
            effective_avail = batch.available_quantity if is_dispensable else Decimal("0.000")
            is_near_expiry = (
                is_dispensable
                and batch.expiry_date is not None
                and today <= batch.expiry_date <= horizon
            )
            if batch.status == StockBatchStatus.QUARANTINED:
                quarantined_count += 1
            elif batch.status == StockBatchStatus.BLOCKED:
                blocked_count += 1
            elif is_expired and batch.quantity_on_hand > Decimal("0"):
                expired_count += 1
            elif is_dispensable and batch.available_quantity > Decimal("0"):
                available_batches_count += 1
                if is_near_expiry:
                    near_expiry_count += 1

            effective_status = (
                StockBatchStatus.EXPIRED
                if is_expired and batch.status == StockBatchStatus.AVAILABLE
                else batch.status
            )
            batch_rows.append(
                {
                    "batch_id": str(batch.id),
                    "store_id": str(store.id),
                    "store_code": store.store_code,
                    "store_name": store.name,
                    "item_code": batch.inventory_item.item_code,
                    "item_name": batch.inventory_item.item_name,
                    "unit_of_measure": batch.inventory_item.unit_of_measure,
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                    "quantity_on_hand": format(batch.quantity_on_hand, "f"),
                    "reserved_quantity": format(batch.reserved_quantity, "f"),
                    "available_quantity": format(effective_avail, "f"),
                    "status": effective_status,
                    "is_expired": is_expired,
                    "is_near_expiry": is_near_expiry,
                    "quarantine_reason": batch.quarantine_reason or "",
                }
            )
            code_key = batch.inventory_item.item_code.upper()
            if code_key not in item_map:
                item_map[code_key] = {
                    "item_id": str(batch.inventory_item_id),
                    "item_code": batch.inventory_item.item_code,
                    "item_name": batch.inventory_item.item_name,
                    "unit_of_measure": batch.inventory_item.unit_of_measure,
                    "reorder_level": format(batch.inventory_item.reorder_level, "f"),
                    "registered_in_inventory": True,
                    "total_available_quantity": Decimal("0"),
                    "expired_batch_count": 0,
                    "quarantined_batch_count": 0,
                    "blocked_batch_count": 0,
                    "eligible_batches": [],
                }
            if batch.status == StockBatchStatus.QUARANTINED and batch.quantity_on_hand > Decimal("0"):
                item_map[code_key]["quarantined_batch_count"] += 1
            elif batch.status == StockBatchStatus.BLOCKED and batch.quantity_on_hand > Decimal("0"):
                item_map[code_key]["blocked_batch_count"] += 1
            elif is_expired and batch.quantity_on_hand > Decimal("0"):
                item_map[code_key]["expired_batch_count"] += 1
            if is_dispensable and batch.available_quantity > Decimal("0"):
                item_map[code_key]["total_available_quantity"] += batch.available_quantity

        inv_by_code: dict[str, InventoryItem] = {}
        active_inv_qs = InventoryItem.objects.filter(is_active=True)
        if requested_codes:
            code_filter = Q()
            for code in requested_codes:
                code_filter |= Q(item_code__iexact=code)
            for inv in active_inv_qs.filter(code_filter):
                inv_by_code[inv.item_code.upper()] = inv
            codes_to_resolve = requested_codes
        else:
            codes_to_resolve = [entry["item_code"] for entry in item_map.values()]
            if not status_filter:
                medicine_codes = list(
                    Medicine.objects.filter(is_active=True).values_list("medicine_code", flat=True)
                )
                med_filter = (
                    Q(category__iexact="MEDICINE")
                    | Q(category__iexact="PHARMACY")
                    | Q(category__iexact="PHARMA")
                )
                for med_code in medicine_codes:
                    med_filter |= Q(item_code__iexact=med_code)
                moved_item_ids = StockMovement.objects.filter(store=store).values_list(
                    "inventory_item_id", flat=True
                )
                zero_qs = active_inv_qs.filter(med_filter | Q(id__in=moved_item_ids))
                if search:
                    zero_qs = zero_qs.filter(
                        Q(item_code__icontains=search) | Q(item_name__icontains=search)
                    )
                for inv in zero_qs.order_by("item_code"):
                    upper_code = inv.item_code.upper()
                    inv_by_code[upper_code] = inv
                    if upper_code not in item_map:
                        codes_to_resolve.append(inv.item_code)
            for inv in active_inv_qs.filter(
                item_code__in=[entry["item_code"] for entry in item_map.values()]
            ):
                inv_by_code.setdefault(inv.item_code.upper(), inv)

        billing_service_by_code = {
            row.medicine.medicine_code.upper(): row.service.service_code
            for row in PharmacyBillingServiceMapping.objects.filter(
                hospital_id=department.hospital_id,
                is_active=True,
                service__is_active=True,
            ).select_related("medicine", "service")
        }
        med_active_by_code = {
            med_code.upper(): is_act
            for med_code, is_act in Medicine.objects.values_list("medicine_code", "is_active")
        }

        seen_resolved: set[str] = set()
        items_payload = []
        low_stock_count = 0
        unmapped_billing_count = 0
        for code in codes_to_resolve:
            upper_code = code.upper()
            if upper_code in seen_resolved:
                continue
            seen_resolved.add(upper_code)
            mapped_service_code = billing_service_by_code.get(upper_code)
            has_billing_mapping = mapped_service_code is not None
            medicine_active = med_active_by_code.get(upper_code, True)
            try:
                avail = get_pharmacy_stock_availability(
                    hospital_id=department.hospital_id,
                    item_code=code,
                    store_id=store.id,
                    as_of_date=today,
                )
                meta = item_map.get(upper_code, {})
                inv_obj = inv_by_code.get(upper_code)
                reorder_str = meta.get("reorder_level") or (
                    format(inv_obj.reorder_level, "f") if inv_obj is not None else "0.000"
                )
                reorder_dec = Decimal(reorder_str)
                total_avail_dec = Decimal(avail["total_available_quantity"])
                is_low_stock = reorder_dec > Decimal("0") and total_avail_dec <= reorder_dec
                if is_low_stock:
                    low_stock_count += 1
                if not has_billing_mapping:
                    unmapped_billing_count += 1
                items_payload.append(
                    {
                        "item_id": avail["item_id"],
                        "item_code": avail["item_code"],
                        "item_name": avail["item_name"],
                        "unit_of_measure": avail["unit_of_measure"],
                        "reorder_level": reorder_str,
                        "is_low_stock": is_low_stock,
                        "registered_in_inventory": True,
                        "medicine_active": medicine_active,
                        "expired_batch_count": meta.get("expired_batch_count", 0),
                        "quarantined_batch_count": meta.get("quarantined_batch_count", 0),
                        "blocked_batch_count": meta.get("blocked_batch_count", 0),
                        "has_billing_mapping": has_billing_mapping,
                        "billing_service_code": mapped_service_code,
                        "total_available_quantity": avail["total_available_quantity"],
                        "batches": avail["batches"],
                    }
                )
            except NextCareApiError as exc:
                if exc.code != "INVENTORY_ITEM_NOT_FOUND":
                    raise
                items_payload.append(
                    {
                        "item_id": None,
                        "item_code": code,
                        "item_name": code,
                        "unit_of_measure": "",
                        "reorder_level": "0.000",
                        "is_low_stock": False,
                        "registered_in_inventory": False,
                        "medicine_active": medicine_active,
                        "expired_batch_count": 0,
                        "quarantined_batch_count": 0,
                        "blocked_batch_count": 0,
                        "has_billing_mapping": has_billing_mapping,
                        "billing_service_code": mapped_service_code,
                        "total_available_quantity": "0.000",
                        "batches": [],
                    }
                )

        return api_success(
            {
                "store_configured": True,
                "store": {
                    "id": str(store.id),
                    "store_code": store.store_code,
                    "name": store.name,
                },
                "as_of_date": today.isoformat(),
                "items": items_payload,
                "batches": batch_rows,
                "summary": {
                    "total_batches": len(batch_rows),
                    "available_batches": available_batches_count,
                    "near_expiry_batches": near_expiry_count,
                    "expired_batches": expired_count,
                    "quarantined_batches": quarantined_count,
                    "blocked_batches": blocked_count,
                    "low_stock_items": low_stock_count,
                    "unmapped_billing_items": unmapped_billing_count,
                },
            },
            request=request,
        )
