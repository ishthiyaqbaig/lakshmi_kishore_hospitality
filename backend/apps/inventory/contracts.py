import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.administration.models import HospitalProfile, SystemConfiguration
from apps.administration.services import allocate_sequence_number
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.iam.models import User

from .models import (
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
from .services import (
    QTY_ZERO,
    _emit_outbox_safe_commit,
    _lock_store_pair,
    _maybe_emit_low_stock_alert,
    _record_batch_movement,
    _select_fefo_batches_locked,
    _today_ist,
    _validate_batch_eligible,
    build_stock_valuation,
)

FR_INV_DEFERRED_DEPENDENCIES = (
    "FR-AST / FR-CSSD: equipment maintenance spares and sterile pack cycle lifecycles "
    "are intentionally modeled in their respective canonical modules.",
)


DEFAULT_INVENTORY_GL_POLICY: dict[str, str] = {
    "stock_asset_account": "INVENTORY_STOCK_ASSET",
    "consumption_expense_account": "INVENTORY_COGS_CONSUMPTION",
    "adjustment_variance_account": "INVENTORY_ADJUSTMENT_VARIANCE",
    "disposal_loss_account": "INVENTORY_LOSS_AND_DISPOSAL",
    "grn_clearing_account": "INVENTORY_GRN_CLEARING",
}


def get_default_inventory_gl_policy(*, hospital_id: uuid.UUID) -> dict[str, Any]:
    """Return hospital-configured Inventory GL account mapping or safe default policy."""
    _resolve_active_hospital(hospital_id)
    now = timezone.now()
    cfg = (
        SystemConfiguration.objects.filter(
            config_key="inventory.gl_account_mapping",
            is_active=True,
            effective_from__lte=now,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
        .first()
    )
    if cfg is not None and isinstance(cfg.config_value, dict):
        merged = {**DEFAULT_INVENTORY_GL_POLICY, **{k: str(v) for k, v in cfg.config_value.items() if v}}
        return {"source": "system_configuration", "symbolic_only": True, "requires_chart_validation": True, "accounts": merged}
    return {"source": "default_policy", "symbolic_only": True, "requires_chart_validation": True, "accounts": dict(DEFAULT_INVENTORY_GL_POLICY)}


def _resolve_active_hospital(hospital_id: uuid.UUID) -> HospitalProfile:
    hospital = HospitalProfile.objects.filter(id=hospital_id, is_active=True).first()
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="Hospital profile was not found or is inactive.",
            status_code=409,
        )
    return hospital


def _resolve_contract_actor(actor_user_id: uuid.UUID) -> User:
    actor_user = User.objects.filter(id=actor_user_id, is_active=True).first()
    if actor_user is None:
        raise NextCareApiError(
            code="ACTOR_USER_NOT_FOUND",
            message="Active actor user was not found for inventory contract execution.",
            status_code=404,
        )
    return actor_user


# ---------------------------------------------------------------------------
# INT-04A: Pharmacy Contract Functions (FR-PHM)
# ---------------------------------------------------------------------------


def get_pharmacy_stock_availability(
    *,
    hospital_id: uuid.UUID,
    item_code: str,
    store_id: uuid.UUID | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """INT-04A: Return live FEFO-ordered stock availability for pharmacy SKUs."""
    _resolve_active_hospital(hospital_id)
    ref_day = as_of_date or _today_ist()
    item = InventoryItem.objects.filter(
        item_code__iexact=item_code.strip(), is_active=True
    ).first()
    if item is None:
        raise NextCareApiError(
            code="INVENTORY_ITEM_NOT_FOUND",
            message=f"Inventory item '{item_code}' is not registered or inactive.",
            status_code=404,
        )

    batch_qs = StockBatch.objects.select_related("store").filter(
        inventory_item=item,
        store__is_active=True,
        status=StockBatchStatus.AVAILABLE,
        quantity_on_hand__gt=QTY_ZERO,
    ).filter(
        Q(store__hospital_id=hospital_id) | Q(store__hospital__isnull=True)
    ).filter(
        Q(expiry_date__isnull=True) | Q(expiry_date__gte=ref_day)
    )
    if store_id is not None:
        batch_qs = batch_qs.filter(store_id=store_id)
    else:
        batch_qs = batch_qs.filter(store__store_type=StoreType.PHARMACY)

    batches = [b for b in batch_qs if b.available_quantity > QTY_ZERO]
    batches.sort(
        key=lambda b: (
            0 if b.expiry_date is not None else 1,
            b.expiry_date or date.max,
            b.received_at,
            b.batch_number or "",
            str(b.id),
        )
    )
    total_avail = sum((b.available_quantity for b in batches), QTY_ZERO)
    return {
        "item_id": str(item.id),
        "item_code": item.item_code,
        "item_name": item.item_name,
        "unit_of_measure": item.unit_of_measure,
        "total_available_quantity": format(total_avail, "f"),
        "batches": [
            {
                "batch_id": str(b.id),
                "store_id": str(b.store_id),
                "store_code": b.store.store_code,
                "batch_number": b.batch_number,
                "expiry_date": b.expiry_date.isoformat() if b.expiry_date else None,
                "available_quantity": format(b.available_quantity, "f"),
                "unit_cost": format(b.unit_cost, "f"),
            }
            for b in batches
        ],
    }


def reserve_stock_for_pharmacy_fefo(
    *,
    hospital_id: uuid.UUID,
    store_id: uuid.UUID,
    item_code: str,
    quantity: Decimal,
    reference_id: uuid.UUID,
    reference_number: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    expires_at=None,
) -> dict[str, Any]:
    """INT-04A: Atomically reserve FEFO batches in a pharmacy store for FR-PHM."""
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_QUANTITY",
            message="Reservation quantity must be positive.",
            status_code=400,
        )
    _resolve_active_hospital(hospital_id)
    actor_user = _resolve_contract_actor(actor_user_id)
    store = Store.objects.filter(
        id=store_id, is_active=True
    ).filter(Q(hospital_id=hospital_id) | Q(hospital__isnull=True)).first()
    if store is None:
        raise NextCareApiError(
            code="STORE_NOT_FOUND", message="Active pharmacy store was not found.", status_code=404
        )
    item = InventoryItem.objects.filter(
        item_code__iexact=item_code.strip(), is_active=True
    ).first()
    if item is None:
        raise NextCareApiError(
            code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404
        )

    with transaction.atomic():
        _lock_store_pair([store.id])
        plan = _select_fefo_batches_locked(store=store, item=item, required_quantity=quantity)
        now = timezone.now()
        reservations = []
        for batch, take in plan:
            batch.reserved_quantity = batch.reserved_quantity + take
            batch.save(update_fields=["reserved_quantity"])
            res_num, _, _ = allocate_sequence_number("INV_RES", default_prefix="INVRES")
            res = StockReservation.objects.create(
                reservation_number=res_num,
                hospital=store.hospital_id and store.hospital or HospitalProfile.objects.get(id=hospital_id),
                store=store,
                inventory_item=item,
                stock_batch=batch,
                source_module="FR-PHM",
                reference_type="Prescription",
                reference_id=reference_id,
                reference_number=reference_number,
                reserved_quantity=take,
                status=ReservationStatus.ACTIVE,
                expires_at=expires_at,
                reserved_by=actor_user,
                notes=f"Pharmacy FEFO reservation ({reference_number})",
            )
            _record_batch_movement(
                batch=batch,
                store=store,
                item=item,
                movement_type=StockMovementType.RESERVATION,
                quantity_delta=QTY_ZERO,
                reserved_delta=take,
                actor_user=actor_user,
                correlation_id=correlation_id,
                source_module="FR-PHM",
                reference_type="StockReservation",
                reference_id=res.id,
                reference_number=res.reservation_number,
                reason=f"PHM reservation {reference_number}",
                occurred_at=now,
            )
            reservations.append(res)

        record_audit_event(
            actor_user=actor_user,
            action="inventory.contract.phm_reserved",
            module_code="FR-INV",
            resource_type="StockReservation",
            resource_id=reservations[0].id,
            after_snapshot={
                "item_code": item.item_code,
                "quantity": str(quantity),
                "reference_number": reference_number,
            },
        )
        return {
            "reservation_ids": [str(r.id) for r in reservations],
            "reservation_numbers": [r.reservation_number for r in reservations],
            "total_reserved": format(quantity, "f"),
        }


def issue_reserved_stock_for_pharmacy(
    *,
    reservation_id: uuid.UUID,
    quantity: Decimal,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    reference_number: str = "",
) -> dict[str, Any]:
    """INT-04A: Atomically deduct reserved pharmacy stock at dispensing time."""
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_QUANTITY",
            message="Issue quantity must be positive.",
            status_code=400,
        )
    actor_user = _resolve_contract_actor(actor_user_id)
    with transaction.atomic():
        res = (
            StockReservation.objects.select_for_update()
            .select_related("store", "inventory_item")
            .filter(id=reservation_id)
            .first()
        )
        if res is None:
            raise NextCareApiError(
                code="RESERVATION_NOT_FOUND", message="Reservation was not found.", status_code=404
            )
        _lock_store_pair([res.store_id])
        batch = StockBatch.objects.select_for_update().get(id=res.stock_batch_id)
        if res.status not in (
            ReservationStatus.ACTIVE,
            ReservationStatus.PARTIALLY_FULFILLED,
        ) or quantity > res.remaining_quantity:
            raise NextCareApiError(
                code="RESERVATION_CANNOT_ISSUE",
                message="Requested quantity exceeds remaining active reservation.",
                status_code=409,
            )
        _validate_batch_eligible(batch)
        if batch.quantity_on_hand < quantity or batch.reserved_quantity < quantity:
            raise NextCareApiError(
                code="INSUFFICIENT_RESERVED_STOCK",
                message="Batch reserved stock is insufficient.",
                status_code=409,
            )

        now = timezone.now()
        batch.quantity_on_hand = batch.quantity_on_hand - quantity
        batch.reserved_quantity = batch.reserved_quantity - quantity
        batch.save(update_fields=["quantity_on_hand", "reserved_quantity"])

        res.fulfilled_quantity = res.fulfilled_quantity + quantity
        res.status = (
            ReservationStatus.FULFILLED
            if res.remaining_quantity == QTY_ZERO
            else ReservationStatus.PARTIALLY_FULFILLED
        )
        res.save(update_fields=["fulfilled_quantity", "status", "updated_at"])

        mov = _record_batch_movement(
            batch=batch,
            store=res.store,
            item=res.inventory_item,
            movement_type=StockMovementType.ISSUE,
            quantity_delta=-quantity,
            reserved_delta=-quantity,
            actor_user=actor_user,
            correlation_id=correlation_id,
            source_module="FR-PHM",
            reference_type="Dispensation",
            reference_id=res.reference_id,
            reference_number=reference_number or res.reference_number,
            reason="Pharmacy reserved dispense issue",
            occurred_at=now,
        )
        _maybe_emit_low_stock_alert(
            store=res.store,
            item=res.inventory_item,
            actor_user=actor_user,
            correlation_id=correlation_id,
            trigger_movement_number=mov.movement_number,
            occurred_at=now,
        )
        return {
            "movement_id": str(mov.id),
            "movement_number": mov.movement_number,
            "quantity_issued": format(quantity, "f"),
            "batch_id": str(batch.id),
        }


def reverse_pharmacy_issue_contract(
    *,
    original_movement_id: uuid.UUID,
    idempotency_key: str,
    quantity: Decimal,
    disposition: str,
    reason: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
) -> dict[str, Any]:
    """INT-04A: Record pharmacy dispensing reversal/return against an original ISSUE movement."""
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_QUANTITY",
            message="Return quantity must be positive.",
            status_code=400,
        )
    if disposition not in ReturnDisposition.values:
        raise NextCareApiError(
            code="INVALID_DISPOSITION",
            message="Unsupported return disposition.",
            status_code=400,
        )
    actor_user = _resolve_contract_actor(actor_user_id)

    def reverse():
        orig = (
            StockMovement.objects.select_related("store", "inventory_item")
            .filter(
                id=original_movement_id, movement_type=StockMovementType.ISSUE,
                source_module="FR-PHM",
            )
            .first()
        )
        if orig is None:
            raise NextCareApiError(
                code="ORIGINAL_MOVEMENT_NOT_FOUND",
                message="Original ISSUE movement was not found.",
                status_code=404,
            )
        _lock_store_pair([orig.store_id])
        batch = StockBatch.objects.select_for_update().get(id=orig.stock_batch_id)
        returned = StockReturn.objects.filter(original_movement=orig).aggregate(
            total=Sum("quantity")
        )["total"] or QTY_ZERO
        if returned + quantity > abs(orig.quantity_delta):
            raise NextCareApiError(
                code="RETURN_EXCEEDS_ISSUED",
                message="Return quantity exceeds original issued quantity.",
                status_code=409,
            )
        today = _today_ist()
        if disposition == ReturnDisposition.RESTOCK and (
            batch.status in (StockBatchStatus.EXPIRED, StockBatchStatus.DISPOSED)
            or (batch.expiry_date is not None and batch.expiry_date < today)
        ):
            raise NextCareApiError(
                code="RETURN_CANNOT_RESTOCK_EXPIRED",
                message="Expired/disposed batch cannot be restocked.",
                status_code=409,
            )
        now = timezone.now()
        ret_num, _, _ = allocate_sequence_number("INV_RET", default_prefix="INVRET")
        ret = StockReturn.objects.create(
            return_number=ret_num,
            hospital=orig.hospital,
            store=orig.store,
            inventory_item=orig.inventory_item,
            stock_batch=batch,
            return_source=ReturnSource.PHARMACY,
            disposition=disposition,
            quantity=quantity,
            unit_cost=batch.unit_cost,
            reference_number=orig.movement_number,
            reason=reason,
            original_movement=orig,
            returned_by=actor_user,
        )
        batch.quantity_on_hand = batch.quantity_on_hand + quantity
        if disposition == ReturnDisposition.QUARANTINE:
            batch.status = StockBatchStatus.QUARANTINED
            batch.quarantine_reason = reason
            batch.quarantined_at = now
            batch.quarantined_by = actor_user
            batch.save(
                update_fields=[
                    "quantity_on_hand",
                    "status",
                    "quarantine_reason",
                    "quarantined_at",
                    "quarantined_by",
                ]
            )
        else:
            batch.save(update_fields=["quantity_on_hand"])

        mov_in = _record_batch_movement(
            batch=batch,
            store=orig.store,
            item=orig.inventory_item,
            movement_type=StockMovementType.RETURN_IN,
            quantity_delta=quantity,
            actor_user=actor_user,
            correlation_id=correlation_id,
            source_module="FR-PHM",
            reference_type="StockReturn",
            reference_id=ret.id,
            reference_number=ret.return_number,
            reason=reason,
            occurred_at=now,
        )
        if disposition == ReturnDisposition.DISPOSE:
            batch.quantity_on_hand = batch.quantity_on_hand - quantity
            batch.save(update_fields=["quantity_on_hand"])
            _record_batch_movement(
                batch=batch,
                store=orig.store,
                item=orig.inventory_item,
                movement_type=StockMovementType.DISPOSAL,
                quantity_delta=-quantity,
                actor_user=actor_user,
                correlation_id=correlation_id,
                source_module="FR-PHM",
                reference_type="StockReturn",
                reference_id=ret.id,
                reference_number=ret.return_number,
                reason=reason,
                occurred_at=now,
            )
        return 201, {
            "return_id": str(ret.id),
            "return_number": ret.return_number,
            "movement_number": mov_in.movement_number,
            "disposition": disposition,
        }

    _, result, _ = execute_idempotent_operation(
        scope=f"FR-INV:pharmacy-return:{original_movement_id}",
        actor_user=actor_user,
        raw_idempotency_key=idempotency_key,
        payload={"quantity": quantity, "disposition": disposition, "reason": reason},
        work_fn=reverse,
    )
    return result


# ---------------------------------------------------------------------------
# INT-04B: Operation Theatre Consumables Contract (FR-OT)
# ---------------------------------------------------------------------------


def consume_stock_for_ot(
    *,
    hospital_id: uuid.UUID,
    surgery_id: uuid.UUID,
    item_code: str,
    lot_number: str,
    quantity: Decimal,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
) -> dict[str, str]:
    """INT-04B: Consume surgical batch stock for FR-OT and return the issue movement number."""
    now = timezone.now()
    clean_code = (item_code or "").strip()
    clean_lot = (lot_number or "").strip()
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_QUANTITY",
            message="Surgical consumption quantity must be positive.",
            status_code=400,
        )

    item = InventoryItem.objects.filter(item_code__iexact=clean_code, is_active=True).first()
    if item is None:
        raise NextCareApiError(
            code="INVENTORY_CONTRACT_UNAVAILABLE",
            message="An active inventory item is required for surgical consumption.",
            status_code=424,
        )

    actor_user = _resolve_contract_actor(actor_user_id)
    with transaction.atomic():
        batches = list(
            StockBatch.objects.select_for_update()
            .select_related("store")
            .filter(
                inventory_item=item,
                batch_number=clean_lot,
                store__is_active=True,
            )
            .filter(Q(store__hospital_id=hospital_id) | Q(store__hospital__isnull=True))
            .order_by("id")
        )
        if not batches:
            raise NextCareApiError(
                code="INVENTORY_LOT_NOT_AVAILABLE",
                message=f"Stock lot '{clean_lot}' for item '{item.item_code}' is not available in FR-INV.",
                status_code=409,
            )
        batches.sort(
            key=lambda b: (
                0 if b.store.store_type == StoreType.DEPARTMENT else 1,
                0 if b.status == StockBatchStatus.AVAILABLE else 1,
                str(b.id),
            )
        )
        batch = batches[0]
        _validate_batch_eligible(batch)
        if batch.available_quantity < quantity:
            raise NextCareApiError(
                code="INSUFFICIENT_LOT_STOCK",
                message=(
                    f"Requested {quantity} exceeds available lot balance "
                    f"{batch.available_quantity} for '{item.item_code}' ({clean_lot})."
                ),
                status_code=409,
            )
        batch.quantity_on_hand = batch.quantity_on_hand - quantity
        batch.save(update_fields=["quantity_on_hand"])

        mov = _record_batch_movement(
            batch=batch,
            store=batch.store,
            item=item,
            movement_type=StockMovementType.CONSUMPTION,
            quantity_delta=-quantity,
            actor_user=actor_user,
            correlation_id=correlation_id,
            source_module="FR-OT",
            reference_type="OtSurgery",
            reference_id=surgery_id,
            reference_number=f"OT:{surgery_id}",
            reason=f"OT surgical consumption lot={clean_lot}",
            occurred_at=now,
        )
        record_audit_event(
            actor_user=actor_user,
            action="inventory.contract.ot_consumed",
            module_code="FR-INV",
            resource_type="StockMovement",
            resource_id=mov.id,
            after_snapshot={
                "surgery_id": str(surgery_id),
                "movement_number": mov.movement_number,
                "item_code": item.item_code,
                "lot_number": clean_lot,
                "quantity": str(quantity),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_consumed.v1",
            aggregate_type="StockMovement",
            aggregate_id=mov.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "movement_id": str(mov.id),
                "movement_number": mov.movement_number,
                "surgery_id": str(surgery_id),
                "item_code": item.item_code,
                "lot_number": clean_lot,
                "quantity": format(quantity, "f"),
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        _maybe_emit_low_stock_alert(
            store=batch.store,
            item=item,
            actor_user=actor_user,
            correlation_id=correlation_id,
            trigger_movement_number=mov.movement_number,
            occurred_at=now,
        )
        return {
            "issue_reference": mov.movement_number,
            "item_name": item.item_name[:160],
            "unit_of_measure": item.unit_of_measure[:30],
        }


def consume_stock_for_department(
    *,
    hospital_id: uuid.UUID,
    store_id: uuid.UUID,
    item_code: str,
    quantity: Decimal,
    source_module: str,
    reference_type: str,
    reference_id: uuid.UUID | None,
    reference_number: str,
    reason: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
) -> dict[str, Any]:
    """FEFO-backed departmental consumption contract (e.g. FR-DIE, FR-HSK, clinical units)."""
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_QUANTITY",
            message="Consumption quantity must be positive.",
            status_code=400,
        )
    _resolve_active_hospital(hospital_id)
    actor_user = _resolve_contract_actor(actor_user_id)
    store = (
        Store.objects.filter(id=store_id, is_active=True)
        .filter(Q(hospital_id=hospital_id) | Q(hospital__isnull=True))
        .first()
    )
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    item = InventoryItem.objects.filter(item_code__iexact=item_code.strip(), is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404)

    now = timezone.now()
    with transaction.atomic():
        _lock_store_pair([store.id])
        plan = _select_fefo_batches_locked(store=store, item=item, required_quantity=quantity)
        movements: list[StockMovement] = []
        for batch, take in plan:
            batch.quantity_on_hand = batch.quantity_on_hand - take
            batch.save(update_fields=["quantity_on_hand"])
            mov = _record_batch_movement(
                batch=batch,
                store=store,
                item=item,
                movement_type=StockMovementType.CONSUMPTION,
                quantity_delta=-take,
                actor_user=actor_user,
                correlation_id=correlation_id,
                source_module=source_module,
                reference_type=reference_type,
                reference_id=reference_id,
                reference_number=reference_number,
                reason=reason or f"{source_module} consumption",
                occurred_at=now,
            )
            movements.append(mov)

        record_audit_event(
            actor_user=actor_user,
            action="inventory.contract.department_consumed",
            module_code="FR-INV",
            resource_type="StockMovement",
            resource_id=movements[0].id,
            after_snapshot={
                "source_module": source_module,
                "reference_number": reference_number,
                "item_code": item.item_code,
                "quantity": str(quantity),
                "movement_numbers": [m.movement_number for m in movements],
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_consumed.v1",
            aggregate_type="StockMovement",
            aggregate_id=movements[0].id,
            payload={
                "event_id": str(uuid.uuid4()),
                "hospital_id": str(hospital_id),
                "store_id": str(store.id),
                "movement_ids": [str(m.id) for m in movements],
                "movement_numbers": [m.movement_number for m in movements],
                "source_module": source_module,
                "reference_number": reference_number,
                "item_code": item.item_code,
                "quantity": format(quantity, "f"),
                "total_value_inr": format(sum((abs(m.total_value) for m in movements), Decimal("0.00")), "f"),
                "default_gl_policy": get_default_inventory_gl_policy(hospital_id=hospital_id)["accounts"],
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        _maybe_emit_low_stock_alert(
            store=store,
            item=item,
            actor_user=actor_user,
            correlation_id=correlation_id,
            trigger_movement_number=movements[0].movement_number,
            occurred_at=now,
        )
        return {
            "movement_numbers": [m.movement_number for m in movements],
            "item_code": item.item_code,
            "consumed_quantity": format(quantity, "f"),
        }


# ---------------------------------------------------------------------------
# INT-04C: Procurement GRN Intake Contract (FR-PRO — Fail-Closed if Deferred)
# ---------------------------------------------------------------------------


def receive_grn_stock_contract(
    *,
    hospital_id: uuid.UUID,
    store_id: uuid.UUID,
    item_code: str,
    batch_number: str | None,
    expiry_date: date | None,
    unit_cost: Decimal,
    quantity: Decimal,
    grn_reference: str,
    vendor_reference: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
) -> dict[str, Any]:
    """INT-04C: Post verified FR-PRO GRN into store batch ledger; fails closed when FR-PRO is absent."""
    now = timezone.now()
    if not django_apps.is_installed("apps.procurement"):
        cfg = (
            SystemConfiguration.objects.filter(
                config_key="inventory.approved_procurement_contract",
                is_active=True,
                effective_from__lte=now,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
            .first()
        )
        if cfg is None or not isinstance(cfg.config_value, dict) or not cfg.config_value.get("contract_approved"):
            raise NextCareApiError(
                code="INVENTORY_PROCUREMENT_CONTRACT_UNAVAILABLE",
                message="FR-PRO procurement GRN integration is unavailable on this branch; external GRN posting is blocked.",
                status_code=424,
            )

    if quantity <= QTY_ZERO or unit_cost < Decimal("0.00"):
        raise NextCareApiError(
            code="INVALID_GRN_VALUES",
            message="GRN quantity must be positive and unit_cost must be non-negative.",
            status_code=400,
        )
    if expiry_date is not None and expiry_date < _today_ist():
        raise NextCareApiError(
            code="INVENTORY_BATCH_EXPIRED",
            message="Cannot accept expired batch via GRN contract.",
            status_code=409,
        )
    _resolve_active_hospital(hospital_id)
    actor_user = _resolve_contract_actor(actor_user_id)
    store = Store.objects.filter(id=store_id, is_active=True).filter(
        Q(hospital_id=hospital_id) | Q(hospital__isnull=True)
    ).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active target store not found.", status_code=404)
    item = InventoryItem.objects.filter(item_code__iexact=item_code.strip(), is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item not found.", status_code=404)

    with transaction.atomic():
        _lock_store_pair([store.id])
        clean_batch = (batch_number or "").strip() or None
        existing = None
        if clean_batch is not None:
            existing = StockBatch.objects.select_for_update().filter(
                store=store, inventory_item=item, batch_number=clean_batch
            ).first()
        if existing is not None:
            if existing.expiry_date != expiry_date or existing.unit_cost != unit_cost or existing.status != StockBatchStatus.AVAILABLE:
                raise NextCareApiError(code="BATCH_CONFLICT", message="GRN batch metadata conflicts with existing batch.", status_code=409)
            existing.quantity_on_hand = existing.quantity_on_hand + quantity
            existing.grn_reference = grn_reference
            existing.vendor_reference = vendor_reference
            existing.save(update_fields=["quantity_on_hand", "grn_reference", "vendor_reference"])
            batch = existing
        else:
            batch = StockBatch.objects.create(
                inventory_item=item,
                store=store,
                batch_number=clean_batch,
                received_at=now,
                expiry_date=expiry_date,
                unit_cost=unit_cost,
                quantity_on_hand=quantity,
                reserved_quantity=QTY_ZERO,
                status=StockBatchStatus.AVAILABLE,
                grn_reference=grn_reference,
                vendor_reference=vendor_reference,
            )
        mov = _record_batch_movement(
            batch=batch,
            store=store,
            item=item,
            movement_type=StockMovementType.RECEIPT,
            quantity_delta=quantity,
            actor_user=actor_user,
            correlation_id=correlation_id,
            source_module="FR-PRO",
            reference_type="GRN",
            reference_number=grn_reference,
            reason=f"GRN receipt ({vendor_reference})",
            occurred_at=now,
        )
        return {
            "batch_id": str(batch.id),
            "movement_id": str(mov.id),
            "movement_number": mov.movement_number,
        }


def reverse_procurement_receipt_contract(
    *,
    hospital_id: uuid.UUID,
    store_id: uuid.UUID,
    batch_id: uuid.UUID,
    quantity: Decimal,
    return_id: uuid.UUID,
    return_number: str,
    grn_reference: str,
    reason: str,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
) -> dict[str, Any]:
    """INT-04C: Reverse previously accepted GRN inventory batch stock back to supplier."""
    now = timezone.now()
    if quantity <= QTY_ZERO:
        raise NextCareApiError(
            code="INVALID_RETURN_QUANTITY",
            message="Purchase return reversal quantity must be positive.",
            status_code=400,
        )
    _resolve_active_hospital(hospital_id)
    actor_user = _resolve_contract_actor(actor_user_id)
    store = (
        Store.objects.filter(id=store_id, is_active=True)
        .filter(Q(hospital_id=hospital_id) | Q(hospital__isnull=True))
        .first()
    )
    if store is None:
        raise NextCareApiError(
            code="STORE_NOT_FOUND",
            message="Active inventory store was not found for purchase return reversal.",
            status_code=404,
        )

    with transaction.atomic():
        _lock_store_pair([store.id])
        batch = (
            StockBatch.objects.select_for_update()
            .select_related("inventory_item")
            .filter(id=batch_id, store=store)
            .first()
        )
        if batch is None:
            raise NextCareApiError(
                code="INVENTORY_BATCH_NOT_FOUND",
                message="Posted inventory batch for this GRN line was not found in target store.",
                status_code=404,
            )
        if batch.status == StockBatchStatus.DISPOSED:
            raise NextCareApiError(
                code="BATCH_DISPOSED",
                message="Disposed stock batch cannot be returned to supplier.",
                status_code=409,
            )
        if batch.available_quantity < quantity or batch.quantity_on_hand < quantity:
            raise NextCareApiError(
                code="INSUFFICIENT_AVAILABLE_STOCK_FOR_RETURN",
                message=(
                    f"Cannot reverse {quantity} for supplier return; batch available balance is "
                    f"{batch.available_quantity} (reserved={batch.reserved_quantity})."
                ),
                status_code=409,
            )

        batch.quantity_on_hand = batch.quantity_on_hand - quantity
        batch.save(update_fields=["quantity_on_hand"])

        mov = _record_batch_movement(
            batch=batch,
            store=store,
            item=batch.inventory_item,
            movement_type=StockMovementType.RETURN_OUT,
            quantity_delta=-quantity,
            actor_user=actor_user,
            correlation_id=correlation_id,
            source_module="FR-PRO",
            reference_type="PurchaseReturn",
            reference_id=return_id,
            reference_number=return_number,
            reason=f"Purchase return reversal ({grn_reference}): {reason}".strip()[:255],
            occurred_at=now,
        )
        record_audit_event(
            actor_user=actor_user,
            action="inventory.contract.pro_receipt_reversed",
            module_code="FR-INV",
            resource_type="StockMovement",
            resource_id=mov.id,
            after_snapshot={
                "return_number": return_number,
                "grn_reference": grn_reference,
                "movement_number": mov.movement_number,
                "batch_id": str(batch.id),
                "quantity": str(quantity),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_returned_out.v1",
            aggregate_type="StockMovement",
            aggregate_id=mov.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "movement_id": str(mov.id),
                "movement_number": mov.movement_number,
                "store_id": str(store.id),
                "inventory_item_id": str(batch.inventory_item_id),
                "batch_id": str(batch.id),
                "return_number": return_number,
                "quantity": format(quantity, "f"),
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        _maybe_emit_low_stock_alert(
            store=store,
            item=batch.inventory_item,
            actor_user=actor_user,
            correlation_id=correlation_id,
            trigger_movement_number=mov.movement_number,
            occurred_at=now,
        )
        return {
            "batch_id": str(batch.id),
            "movement_id": str(mov.id),
            "movement_number": mov.movement_number,
            "remaining_quantity_on_hand": format(batch.quantity_on_hand, "f"),
        }


# ---------------------------------------------------------------------------
# INT-04D: Reporting Summary Contract (FR-RPT)
# ---------------------------------------------------------------------------


def get_inventory_valuation_and_alert_summary(
    *,
    hospital_id: uuid.UUID,
    store_id: uuid.UUID | None = None,
    expiry_window_days: int = 30,
) -> dict[str, Any]:
    """INT-04D: Read-only INR valuation & low-stock/expiry counts for FR-RPT."""
    hospital = _resolve_active_hospital(hospital_id)
    valuation = build_stock_valuation(hospital=hospital, store_id=store_id)
    today = _today_ist()
    horizon = today + timedelta(days=expiry_window_days)
    batch_qs = StockBatch.objects.select_related("store", "inventory_item").filter(
        Q(store__hospital=hospital) | Q(store__hospital__isnull=True)
    )
    if store_id is not None:
        batch_qs = batch_qs.filter(store_id=store_id)

    near_expiry = batch_qs.filter(
        status=StockBatchStatus.AVAILABLE,
        quantity_on_hand__gt=QTY_ZERO,
        expiry_date__gte=today,
        expiry_date__lte=horizon,
    ).count()
    quarantined = batch_qs.filter(
        status=StockBatchStatus.QUARANTINED,
        quantity_on_hand__gt=QTY_ZERO,
    ).count()
    available = batch_qs.filter(
        status=StockBatchStatus.AVAILABLE, store__is_active=True, inventory_item__is_active=True,
    ).filter(Q(expiry_date__isnull=True) | Q(expiry_date__gte=today))
    low_stock = (
        available.filter(inventory_item__reorder_level__gt=QTY_ZERO)
        .values("store_id", "inventory_item_id", "inventory_item__reorder_level")
        .annotate(balance=Sum(F("quantity_on_hand") - F("reserved_quantity")))
        .filter(balance__lte=F("inventory_item__reorder_level"))
        .count()
    )
    active_skus = (
        available.filter(quantity_on_hand__gt=QTY_ZERO)
        .values("inventory_item_id")
        .distinct()
        .count()
    )
    return {
        "hospital_id": str(hospital.id),
        "as_of_date": today.isoformat(),
        "active_skus_in_stock": active_skus,
        "low_stock_alerts_count": low_stock,
        "near_expiry_batches_count": near_expiry,
        "quarantined_batches_count": quarantined,
        "valuation": valuation,
        "gl_policy": get_default_inventory_gl_policy(hospital_id=hospital.id),
        "deferred_dependencies": list(FR_INV_DEFERRED_DEPENDENCIES),
    }
