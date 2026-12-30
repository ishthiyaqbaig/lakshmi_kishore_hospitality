import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import IntegrityError, connection, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.iam.models import (
    AccountState,
    PermissionAction,
    RolePermission,
    ScopeType,
    User,
    WorkspaceGrant,
)
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.notifications.models import NotificationPriority
from apps.notifications.services import create_notifications_for_users

from .models import (
    AdjustmentStatus,
    AdjustmentType,
    DepartmentIssueRequest,
    InventoryCategory,
    InventoryItem,
    IssueRequestStatus,
    PhysicalVerificationCount,
    PhysicalVerificationLine,
    ReservationStatus,
    ReturnDisposition,
    StockAdjustmentRequest,
    StockBatch,
    StockBatchStatus,
    StockMovement,
    StockMovementType,
    StockReservation,
    StockReturn,
    StockTransfer,
    StockTransferDiscrepancy,
    StockTransferReceipt,
    Store,
    StoreUserAssignment,
    TransferDiscrepancyKind,
    TransferDiscrepancyResolution,
    TransferDiscrepancyStatus,
    TransferStatus,
    VerificationStatus,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")
QTY_ZERO = Decimal("0.000")
MONEY_QUANT = Decimal("0.01")


@dataclass(frozen=True)
class InventoryActorContext:
    user: User
    grant: WorkspaceGrant
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile | None
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def _today_ist() -> date:
    return timezone.now().astimezone(IST_ZONE).date()


def _quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def _record_change(
    request,
    *,
    action: str,
    resource_type: str,
    obj,
    snapshot: dict[str, Any],
    actor_user=None,
    actor_role_code: str = "",
) -> None:
    record_audit_event(
        request=request,
        actor_user=actor_user or (getattr(request, "user", None) if request is not None else None),
        actor_role_code=actor_role_code,
        action=action,
        module_code="FR-INV",
        resource_type=resource_type,
        resource_id=getattr(obj, "id", None),
        after_snapshot=snapshot,
    )


def resolve_inventory_hospital(request=None, *, grant=None, required: bool = False) -> HospitalProfile | None:
    """Resolve only the active grant's hospital; unassigned grants have no tenant scope."""
    grant = grant or getattr(request, "active_grant", None)
    dept = getattr(getattr(grant, "user_role", None), "department", None)
    if dept is not None and dept.hospital_id and dept.hospital.is_active:
        return dept.hospital
    if required:
        raise PermissionDenied("An active hospital assignment is required for Inventory.")
    return None


def resolve_inventory_actor(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    allowed_workspaces: tuple[str, ...] = ("supply-chain",),
    allowed_role_codes: tuple[str, ...] | None = None,
    audit_resource_type: str = "InventoryOperation",
    audit_resource_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    require_all: bool = True,
) -> InventoryActorContext:
    user = getattr(request, "user", None)
    session = getattr(request, "auth", None)
    grant = (
        active_grants_for_user(user).filter(id=session.active_grant_id).first()
        if session is not None and user is not None and getattr(user, "is_authenticated", False)
        else None
    )
    if (
        user is None
        or not getattr(user, "is_authenticated", False)
        or not user.is_active
        or user.account_state != AccountState.ACTIVE
        or grant is None
    ):
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    role = grant.user_role.role
    role_code = role.code
    ws_slug = grant.workspace.slug

    if allowed_workspaces and ws_slug not in allowed_workspaces:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason=f"workspace_forbidden:{ws_slug}",
        )
        raise PermissionDenied("Workspace is not authorized for this inventory operation.")

    if allowed_role_codes and role_code not in allowed_role_codes:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason=f"role_forbidden:{role_code}",
        )
        raise PermissionDenied("Role is not authorized for this inventory operation.")

    if role_code in ("R-11", "R-15") and any(
        action not in (PermissionAction.VIEW, PermissionAction.EXPORT)
        for _, _, action in required_permissions
    ):
        raise PermissionDenied("Inventory oversight access is read-only.")

    permission_results = [
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=department_id,
        )
        for mod, res, act in required_permissions
    ]
    authorized = bool(permission_results) and (all(permission_results) if require_all else any(permission_results))
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_inventory_permission",
        )
        raise PermissionDenied("Required FR-INV permission is not granted.")

    is_hospital_scoped = RolePermission.objects.filter(
        role_id=role.id,
        permission__module_code="FR-INV",
        scope_type=ScopeType.HOSPITAL,
    ).exists()

    return InventoryActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=ws_slug,
        hospital=resolve_inventory_hospital(request, grant=grant, required=True),
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: InventoryActorContext,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
    extra_replay_check=None,
) -> tuple[int, Any, bool]:
    clean_key = validate_idempotency_key(raw_idempotency_key)
    lock_key = _idempotency_lock_key(scope, actor.user.id, clean_key)

    def _verify_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")
        if extra_replay_check is not None:
            extra_replay_check()

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        return execute_idempotent_operation(
            scope=scope,
            actor_user=actor.user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=_verify_active,
        )


def assert_store_operator_access(
    *,
    request=None,
    actor: InventoryActorContext,
    store: Store,
    require_transact: bool = False,
    require_approve_adjustment: bool = False,
) -> None:
    """Enforce strict fail-closed R-13 assigned-store authorization."""
    if actor.hospital is None or store.hospital_id is None or store.hospital_id != actor.hospital.id:
        raise PermissionDenied("Store has no authorized hospital assignment.")

    # R-01 / R-02 / R-16 hold hospital-wide governance; R-15 / R-11 are read-only oversight.
    if actor.role_code in ("R-01", "R-02", "R-16") or (
        actor.role_code in ("R-11", "R-15")
        and not require_transact
        and not require_approve_adjustment
    ):
        return

    if actor.role_code != "R-13":
        raise PermissionDenied("Role is not authorized to operate on this store.")

    assignment = StoreUserAssignment.objects.filter(
        store=store,
        user=actor.user,
        is_active=True,
        revoked_at__isnull=True,
    ).first()

    if assignment is None:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type="Store",
            resource_id=store.id,
            outcome=AuditOutcome.DENIED,
            reason="store_assignment_required",
        )
        raise PermissionDenied(
            f"Operator is not assigned to store '{store.store_code}'."
        )

    if not assignment.can_view:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type="Store",
            resource_id=store.id,
            outcome=AuditOutcome.DENIED,
            reason="store_view_disabled",
        )
        raise PermissionDenied(
            f"View access is disabled for operator on store '{store.store_code}'."
        )
    if require_transact and not assignment.can_transact:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type="Store",
            resource_id=store.id,
            outcome=AuditOutcome.DENIED,
            reason="store_transact_disabled",
        )
        raise PermissionDenied(
            f"Transaction permission is disabled for operator on store '{store.store_code}'."
        )
    if require_approve_adjustment and not assignment.can_approve_adjustment:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type="Store",
            resource_id=store.id,
            outcome=AuditOutcome.DENIED,
            reason="store_adjustment_approval_disabled",
        )
        raise PermissionDenied(
            f"Adjustment approval permission is disabled on store '{store.store_code}'."
        )


def scope_store_queryset_for_actor(
    queryset,
    *,
    actor: InventoryActorContext,
    store_field: str = "store",
    request=None,
    allow_hospital_read: bool = False,
):
    """Scope inventory data, allowing explicit hospital-wide read access when requested.

    Mutations continue to use the strict store-assignment path. Read endpoints can opt
    into hospital-wide visibility so authenticated staff can view operational data
    without being granted transactional access to a store.
    """
    if actor.hospital is None:
        raise PermissionDenied("An active hospital assignment is required for Inventory.")
    prefix = f"{store_field}__" if store_field else ""
    queryset = queryset.filter(**{f"{prefix}hospital": actor.hospital})

    if actor.role_code != "R-13":
        return queryset

    assigned_store_ids = list(
        StoreUserAssignment.objects.filter(
            user=actor.user,
            is_active=True,
            revoked_at__isnull=True,
            can_view=True,
        ).values_list("store_id", flat=True)
    )
    if not assigned_store_ids:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-INV",
            resource_type="Store",
            outcome=AuditOutcome.DENIED,
            reason="store_assignment_required",
        )
        raise PermissionDenied("Operator has no active inventory store assignments.")

    id_lookup = f"{store_field}_id__in" if store_field else "id__in"
    return queryset.filter(**{id_lookup: assigned_store_ids})


# ---------------------------------------------------------------------------
# Baseline Master CRUD (preserved for backward compatibility)
# ---------------------------------------------------------------------------


def create_category(*, request, actor: InventoryActorContext, data: dict[str, Any]) -> InventoryCategory:
    payload = dict(data)
    payload.setdefault("hospital", actor.hospital)
    payload["created_by"] = actor.user
    try:
        with transaction.atomic():
            cat = InventoryCategory.objects.create(**payload)
            _record_change(
                request,
                action="inventory.category.created",
                resource_type="InventoryCategory",
                obj=cat,
                snapshot={"code": cat.code, "name": cat.name},
            )
    except IntegrityError as exc:
        raise ValidationError({"code": "An inventory category with this code already exists."}) from exc
    return cat


def update_category(*, request, category: InventoryCategory, data: dict[str, Any]) -> InventoryCategory:
    before = {
        "name": category.name,
        "description": category.description,
        "default_is_batch_tracked": category.default_is_batch_tracked,
        "default_is_expiry_tracked": category.default_is_expiry_tracked,
        "is_active": category.is_active,
    }
    for field, value in data.items():
        setattr(category, field, value)
    category.save(update_fields=[*data.keys(), "updated_at"])
    _record_change(
        request,
        action="inventory.category.updated",
        resource_type="InventoryCategory",
        obj=category,
        snapshot={"before": before, "after": {field: getattr(category, field) for field in data}},
    )
    return category


def create_store(*, request, data: dict) -> Store:
    payload = dict(data)
    if payload.get("hospital") is None and payload.get("hospital_id") is None:
        payload["hospital"] = resolve_inventory_hospital(request, required=False)
    try:
        with transaction.atomic():
            store = Store.objects.create(**payload)
            _record_change(
                request,
                action="inventory.store.created",
                resource_type="Store",
                obj=store,
                snapshot={"store_code": store.store_code, "store_type": store.store_type},
            )
    except IntegrityError as exc:
        raise ValidationError({"store_code": "A store with this code already exists."}) from exc
    return store


def update_store(*, request, store: Store, data: dict) -> Store:
    before = {"name": store.name, "store_type": store.store_type, "is_active": store.is_active}
    for field, value in data.items():
        setattr(store, field, value)
    try:
        with transaction.atomic():
            store.save(update_fields=[*data.keys(), "updated_at"])
            _record_change(
                request,
                action="inventory.store.updated",
                resource_type="Store",
                obj=store,
                snapshot={**before, **{k: str(v) if isinstance(v, uuid.UUID) else v for k, v in data.items()}},
            )
    except IntegrityError as exc:
        raise ValidationError("Store update conflicts with an existing record.") from exc
    return store


def assign_store_operator(
    *,
    request,
    actor: InventoryActorContext,
    store: Store,
    data: dict[str, Any],
) -> StoreUserAssignment:
    target_user = User.objects.filter(id=data["user_id"], is_active=True).first()
    if target_user is None or target_user.account_state != AccountState.ACTIVE:
        raise ValidationError({"user_id": "Target user must exist and be active."})

    with transaction.atomic():
        assignment = (
            StoreUserAssignment.objects.select_for_update()
            .filter(store=store, user=target_user, is_active=True, revoked_at__isnull=True)
            .first()
        )
        if assignment is None:
            assignment = StoreUserAssignment.objects.create(
                store=store,
                user=target_user,
                can_view=data.get("can_view", True),
                can_transact=data.get("can_transact", True),
                can_approve_adjustment=data.get("can_approve_adjustment", False),
                assigned_by=actor.user,
                notes=data.get("notes", ""),
            )
        else:
            assignment.can_view = data.get("can_view", assignment.can_view)
            assignment.can_transact = data.get("can_transact", assignment.can_transact)
            assignment.can_approve_adjustment = data.get(
                "can_approve_adjustment", assignment.can_approve_adjustment
            )
            if "notes" in data:
                assignment.notes = data["notes"]
            assignment.save(
                update_fields=[
                    "can_view",
                    "can_transact",
                    "can_approve_adjustment",
                    "notes",
                    "updated_at",
                ]
            )
        _record_change(
            request,
            action="inventory.store_assignment.granted",
            resource_type="StoreUserAssignment",
            obj=assignment,
            snapshot={
                "store_code": store.store_code,
                "user_id": str(target_user.id),
                "can_transact": assignment.can_transact,
                "can_approve_adjustment": assignment.can_approve_adjustment,
            },
        )
    return assignment


def revoke_store_operator(
    *,
    request,
    actor: InventoryActorContext,
    assignment: StoreUserAssignment,
) -> StoreUserAssignment:
    with transaction.atomic():
        locked = StoreUserAssignment.objects.select_for_update().get(id=assignment.id)
        if not locked.is_active or locked.revoked_at is not None:
            raise NextCareApiError(
                code="STORE_ASSIGNMENT_ALREADY_REVOKED",
                message="Store assignment is already revoked.",
                status_code=409,
            )
        locked.is_active = False
        locked.revoked_at = timezone.now()
        locked.save(update_fields=["is_active", "revoked_at", "updated_at"])
        _record_change(
            request,
            action="inventory.store_assignment.revoked",
            resource_type="StoreUserAssignment",
            obj=locked,
            snapshot={
                "store_id": str(locked.store_id),
                "user_id": str(locked.user_id),
            },
        )
    return locked


def create_inventory_item(*, request, data: dict) -> InventoryItem:
    payload = dict(data)
    cat_ref = payload.get("category_ref")
    if cat_ref is not None and not payload.get("category"):
        payload["category"] = cat_ref.name
    try:
        with transaction.atomic():
            item = InventoryItem.objects.create(**payload)
            _record_change(
                request,
                action="inventory.item.created",
                resource_type="InventoryItem",
                obj=item,
                snapshot={"item_code": item.item_code, "category": item.category},
            )
    except IntegrityError as exc:
        raise ValidationError({"item_code": "An item with this code already exists."}) from exc
    return item


def update_inventory_item(*, request, item: InventoryItem, data: dict) -> InventoryItem:
    before = {
        "item_name": item.item_name,
        "category": item.category,
        "unit_of_measure": item.unit_of_measure,
        "reorder_level": str(item.reorder_level),
        "is_active": item.is_active,
    }
    for field, value in data.items():
        setattr(item, field, value)
    if item.maximum_level is not None and item.maximum_level < item.reorder_level:
        raise ValidationError({"maximum_level": "maximum_level must be >= reorder_level."})
    try:
        with transaction.atomic():
            item.save(update_fields=[*data.keys(), "updated_at"])
            _record_change(
                request,
                action="inventory.item.updated",
                resource_type="InventoryItem",
                obj=item,
                snapshot={
                    **before,
                    **{
                        k: str(v) if isinstance(v, (Decimal, uuid.UUID)) else v
                        for k, v in data.items()
                    },
                },
            )
    except IntegrityError as exc:
        raise ValidationError("Item update conflicts with an existing record.") from exc
    return item


# ---------------------------------------------------------------------------
# Core Atomic Stock Ledger Helpers
# ---------------------------------------------------------------------------


def _lock_store_pair(store_ids: list[uuid.UUID]) -> dict[uuid.UUID, Store]:
    unique_ids = sorted(set(store_ids))
    locked = (
        Store.objects.select_for_update()
        .filter(id__in=unique_ids)
        .order_by("id")
    )
    return {s.id: s for s in locked}


def _emit_outbox_safe_commit(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at: datetime | None = None,
) -> IntegrationOutbox:
    ts = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=ts,
        available_at=ts,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _record_batch_movement(
    *,
    batch: StockBatch,
    store: Store,
    item: InventoryItem,
    movement_type: str,
    quantity_delta: Decimal,
    reserved_delta: Decimal = QTY_ZERO,
    actor_user: User,
    correlation_id: uuid.UUID,
    source_module: str = "FR-INV",
    counterparty_store: Store | None = None,
    reference_type: str = "",
    reference_id: uuid.UUID | None = None,
    reference_number: str = "",
    reason: str = "",
    occurred_at: datetime | None = None,
) -> StockMovement:
    hospital = store.hospital
    if hospital is None:
        raise PermissionDenied("Stock movements require a hospital-assigned store.")
    mov_num, _, _ = allocate_sequence_number("INV_MOV", default_prefix="INVMOV")
    abs_qty = abs(quantity_delta)
    total_val = _quantize_money(abs_qty * batch.unit_cost)
    return StockMovement.objects.create(
        movement_number=mov_num,
        hospital=hospital,
        store=store,
        counterparty_store=counterparty_store,
        inventory_item=item,
        stock_batch=batch,
        movement_type=movement_type,
        quantity_delta=quantity_delta,
        reserved_delta=reserved_delta,
        quantity_on_hand_after=batch.quantity_on_hand,
        reserved_quantity_after=batch.reserved_quantity,
        unit_cost=batch.unit_cost,
        total_value=total_val,
        source_module=source_module,
        reference_type=reference_type,
        reference_id=reference_id,
        reference_number=reference_number,
        reason=reason[:255],
        performed_by=actor_user,
        correlation_id=correlation_id,
        occurred_at=occurred_at or timezone.now(),
    )


def _store_item_available_qty(store: Store, item: InventoryItem, *, today: date | None = None) -> Decimal:
    ref_day = today or _today_ist()
    batches = StockBatch.objects.filter(
        store=store,
        inventory_item=item,
        status=StockBatchStatus.AVAILABLE,
        quantity_on_hand__gt=QTY_ZERO,
    ).filter(Q(expiry_date__isnull=True) | Q(expiry_date__gte=ref_day))
    total = QTY_ZERO
    for batch in batches:
        total += batch.available_quantity
    return total


def _maybe_emit_low_stock_alert(
    *,
    store: Store,
    item: InventoryItem,
    actor_user: User,
    correlation_id: uuid.UUID,
    trigger_movement_number: str,
    occurred_at: datetime | None = None,
) -> IntegrationOutbox | None:
    if item.reorder_level <= QTY_ZERO:
        return None
    available_qty = _store_item_available_qty(store, item)
    if available_qty > item.reorder_level:
        return None

    ts = occurred_at or timezone.now()
    event_id = uuid.uuid5(
        store.id, f"inv.low_stock_alert:{item.id}:{trigger_movement_number}"
    )
    payload = {
        "event_id": str(event_id),
        "source_module": "FR-INV",
        "event_type": "inv.low_stock_alert",
        "hospital_id": str(store.hospital_id) if store.hospital_id else None,
        "store_id": str(store.id),
        "store_code": store.store_code,
        "store": store.name,
        "inventory_item_id": str(item.id),
        "item_code": item.item_code,
        "available_quantity": format(available_qty, "f"),
        "reorder_level": format(item.reorder_level, "f"),
        "occurred_at": ts.isoformat(),
        "actor_user_id": str(actor_user.id),
        "correlation_id": str(correlation_id),
    }
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="inv.low_stock_alert",
        schema_version=1,
        aggregate_type="InventoryItem",
        aggregate_id=item.id,
        payload=payload,
        occurred_at=ts,
        available_at=ts,
        correlation_id=correlation_id,
    )
    from apps.notifications.com_services import consume_in_app_outbox

    consume_in_app_outbox(outbox.pk)
    return outbox


def deliver_low_stock_notification(event, event_type):
    store = Store.objects.get(pk=event.payload["store_id"])
    item = InventoryItem.objects.get(pk=event.aggregate_id)
    if (
        (str(store.hospital_id) if store.hospital_id else None) != event.payload.get("hospital_id")
        or item.item_code != event.payload.get("item_code")
        or store.store_code != event.payload.get("store_code")
    ):
        raise NextCareApiError(
            code="STOCK_EVENT_MISMATCH", message="Stock alert scope mismatch.", status_code=409
        )
    assigned_users = list(
        User.objects.filter(
            inventory_store_assignments__store=store,
            inventory_store_assignments__is_active=True,
            inventory_store_assignments__revoked_at__isnull=True,
            is_active=True,
            account_state=AccountState.ACTIVE,
        ).distinct()
    )
    if assigned_users:
        create_notifications_for_users(
            recipient_users=assigned_users,
            event_type=event_type,
            event_key=f"inv.low_stock:{store.id}:{item.id}:{event.event_id}",
            title=f"Low Stock Alert: {item.item_code}",
            message=f"Inventory item {item.item_code} is below reorder level in {store.name}.",
            resource_type="InventoryItem",
            resource_id=item.id,
            module_code="FR-INV",
            workspace_slug="supply-chain",
            hospital_id=store.hospital_id,
            department_id=store.department_id,
            priority=NotificationPriority.HIGH,
            action_path="/supply-chain",
            correlation_id=event.correlation_id,
            created_by=User.objects.get(pk=event.payload["actor_user_id"]),
        )



def _validate_batch_eligible(batch: StockBatch, *, today: date | None = None) -> None:
    ref_day = today or _today_ist()
    if batch.status == StockBatchStatus.EXPIRED or (
        batch.expiry_date is not None and batch.expiry_date < ref_day
    ):
        raise NextCareApiError(
            code="INVENTORY_BATCH_EXPIRED",
            message=f"Stock batch '{batch.batch_number or batch.id}' is expired and cannot be issued.",
            status_code=409,
        )
    if batch.status != StockBatchStatus.AVAILABLE:
        raise NextCareApiError(
            code="INVENTORY_BATCH_UNAVAILABLE",
            message=f"Stock batch '{batch.batch_number or batch.id}' is in status '{batch.status}'.",
            status_code=409,
        )


def _select_fefo_batches_locked(
    *,
    store: Store,
    item: InventoryItem,
    required_quantity: Decimal,
    explicit_batch_id: uuid.UUID | None = None,
    today: date | None = None,
) -> list[tuple[StockBatch, Decimal]]:
    ref_day = today or _today_ist()
    base_qs = StockBatch.objects.select_for_update().filter(
        store=store, inventory_item=item
    )
    if explicit_batch_id is not None:
        batch = base_qs.filter(id=explicit_batch_id).first()
        if batch is None:
            raise NextCareApiError(
                code="INVENTORY_BATCH_NOT_FOUND",
                message="Requested stock batch does not exist in the specified store.",
                status_code=404,
            )
        _validate_batch_eligible(batch, today=ref_day)
        if batch.available_quantity < required_quantity:
            raise NextCareApiError(
                code="INSUFFICIENT_STOCK",
                message=(
                    f"Requested quantity {required_quantity} exceeds available batch balance "
                    f"{batch.available_quantity}."
                ),
                status_code=409,
            )
        return [(batch, required_quantity)]

    candidates = list(base_qs.filter(quantity_on_hand__gt=QTY_ZERO).order_by("id"))
    eligible: list[StockBatch] = []
    for batch in candidates:
        if batch.status != StockBatchStatus.AVAILABLE:
            continue
        if batch.expiry_date is not None and batch.expiry_date < ref_day:
            continue
        if batch.available_quantity > QTY_ZERO:
            eligible.append(batch)

    eligible.sort(
        key=lambda b: (
            0 if b.expiry_date is not None else 1,
            b.expiry_date or date.max,
            b.received_at,
            b.batch_number or "",
            str(b.id),
        )
    )
    total_avail = sum((b.available_quantity for b in eligible), QTY_ZERO)
    if total_avail < required_quantity:
        raise NextCareApiError(
            code="INSUFFICIENT_STOCK",
            message=(
                f"Insufficient available non-expired stock for '{item.item_code}' in "
                f"store '{store.store_code}' (requested {required_quantity}, available {total_avail})."
            ),
            status_code=409,
        )

    remaining = required_quantity
    plan: list[tuple[StockBatch, Decimal]] = []
    for batch in eligible:
        if remaining <= QTY_ZERO:
            break
        take = min(batch.available_quantity, remaining)
        if take > QTY_ZERO:
            plan.append((batch, take))
            remaining -= take
    return plan


# ---------------------------------------------------------------------------
# Stock Receipt / Opening Stock Operations
# ---------------------------------------------------------------------------


def receive_or_open_stock(
    *,
    request,
    data: dict[str, Any],
    is_opening: bool,
    source_module: str = "FR-INV",
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "stock", PermissionAction.CREATE),
            ("FR-INV", "batches", PermissionAction.CREATE),
        ],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockBatch",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(
            code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404
        )
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )

    item = InventoryItem.objects.filter(id=data["inventory_item_id"], is_active=True).first()
    if item is None:
        raise NextCareApiError(
            code="INVENTORY_ITEM_NOT_FOUND",
            message="Active inventory item was not found.",
            status_code=404,
        )

    batch_number = (data.get("batch_number") or "").strip() or None
    expiry_date = data.get("expiry_date")
    if item.is_batch_tracked and not batch_number:
        raise ValidationError({"batch_number": "Batch number is required for batch-tracked items."})
    if item.is_expiry_tracked and expiry_date is None:
        raise ValidationError({"expiry_date": "Expiry date is required for expiry-tracked items."})
    if expiry_date is not None and expiry_date < _today_ist():
        raise ValidationError({"expiry_date": "Cannot receive already-expired stock batch."})

    scope = "inventory.opening_stock" if is_opening else "inventory.receipt"
    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([store.id])
        now = timezone.now()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        qty = data["quantity"]
        unit_cost = data["unit_cost"]
        received_at = data.get("received_at") or now

        existing_batch = None
        if batch_number is not None:
            existing_batch = (
                StockBatch.objects.select_for_update()
                .filter(store=store, inventory_item=item, batch_number=batch_number)
                .first()
            )
        if existing_batch is not None:
            if is_opening:
                raise NextCareApiError(
                    code="OPENING_STOCK_DUPLICATE_BATCH",
                    message=f"Opening stock batch '{batch_number}' already exists in store '{store.store_code}'.",
                    status_code=409,
                )
            if (
                existing_batch.expiry_date != expiry_date
                or existing_batch.unit_cost != unit_cost
                or existing_batch.status != StockBatchStatus.AVAILABLE
            ):
                raise NextCareApiError(
                    code="BATCH_CONFLICT",
                    message=(
                        f"Batch '{batch_number}' already exists with different expiry, unit_cost, "
                        f"or status '{existing_batch.status}'."
                    ),
                    status_code=409,
                )
            existing_batch.quantity_on_hand = existing_batch.quantity_on_hand + qty
            if data.get("grn_reference"):
                existing_batch.grn_reference = data["grn_reference"]
            if data.get("vendor_reference"):
                existing_batch.vendor_reference = data["vendor_reference"]
            existing_batch.save(
                update_fields=["quantity_on_hand", "grn_reference", "vendor_reference"]
            )
            batch = existing_batch
        else:
            batch = StockBatch.objects.create(
                inventory_item=item,
                store=store,
                batch_number=batch_number,
                received_at=received_at,
                expiry_date=expiry_date,
                unit_cost=unit_cost,
                quantity_on_hand=qty,
                reserved_quantity=QTY_ZERO,
                status=StockBatchStatus.AVAILABLE,
                vendor_reference=(data.get("vendor_reference") or "").strip(),
                grn_reference=(data.get("grn_reference") or "").strip(),
            )

        mov = _record_batch_movement(
            batch=batch,
            store=store,
            item=item,
            movement_type=(
                StockMovementType.OPENING_STOCK if is_opening else StockMovementType.RECEIPT
            ),
            quantity_delta=qty,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module=source_module,
            reference_type="GRN" if data.get("grn_reference") else (
                "OpeningStock" if is_opening else "StockReceipt"
            ),
            reference_number=(data.get("grn_reference") or data.get("reference_number") or ""),
            reason=(data.get("reason") or ("Opening stock" if is_opening else "Stock receipt")),
            occurred_at=received_at,
        )
        _record_change(
            request,
            action=f"inventory.stock.{'opened' if is_opening else 'received'}",
            resource_type="StockMovement",
            obj=mov,
            snapshot={
                "movement_number": mov.movement_number,
                "store_code": store.store_code,
                "item_code": item.item_code,
                "quantity": str(qty),
                "batch_id": str(batch.id),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_received.v1",
            aggregate_type="StockMovement",
            aggregate_id=mov.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "movement_id": str(mov.id),
                "movement_number": mov.movement_number,
                "movement_type": mov.movement_type,
                "store_id": str(store.id),
                "store_code": store.store_code,
                "inventory_item_id": str(item.id),
                "item_code": item.item_code,
                "batch_id": str(batch.id),
                "quantity": format(qty, "f"),
                "unit_cost": format(unit_cost, "f"),
                "total_value": format(mov.total_value, "f"),
                "occurred_at": mov.occurred_at.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=mov.occurred_at,
        )
        from .serializers import StockBatchSerializer, StockMovementSerializer

        return 201, {
            "batch": StockBatchSerializer(batch).data,
            "movement": StockMovementSerializer(mov).data,
        }

    status_code, body, _ = _execute_serialized_idempotent(
        scope=scope,
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Reservations & Releases
# ---------------------------------------------------------------------------


def create_stock_reservation_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "reservation", PermissionAction.CREATE)],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockReservation",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if actor.hospital and store.hospital_id and store.hospital_id != actor.hospital.id:
        raise PermissionDenied("Requests may only target an active store in the actor's hospital.")
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )
    item = InventoryItem.objects.filter(id=data["inventory_item_id"], is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404)

    department = None
    if data.get("department_id"):
        department = Department.objects.filter(id=data["department_id"], is_active=True).first()
        if department is None:
            raise NextCareApiError(code="DEPARTMENT_NOT_FOUND", message="Active department was not found.", status_code=404)

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([store.id])
        plan = _select_fefo_batches_locked(
            store=store,
            item=item,
            required_quantity=data["quantity"],
            explicit_batch_id=data.get("stock_batch_id"),
        )
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        created_reservations: list[StockReservation] = []
        created_movements: list[StockMovement] = []
        now = timezone.now()

        for batch, take in plan:
            batch.reserved_quantity = batch.reserved_quantity + take
            batch.save(update_fields=["reserved_quantity"])
            res_num, _, _ = allocate_sequence_number("INV_RES", default_prefix="INVRES")
            res = StockReservation.objects.create(
                reservation_number=res_num,
                hospital=store.hospital or actor.hospital,
                store=store,
                inventory_item=item,
                stock_batch=batch,
                department=department,
                source_module=(data.get("source_module") or "FR-INV"),
                reference_type=(data.get("reference_type") or "ManualReservation"),
                reference_id=data.get("reference_id"),
                reference_number=(data.get("reference_number") or ""),
                reserved_quantity=take,
                status=ReservationStatus.ACTIVE,
                expires_at=data.get("expires_at"),
                reserved_by=actor.user,
                notes=(data.get("notes") or ""),
            )
            mov = _record_batch_movement(
                batch=batch,
                store=store,
                item=item,
                movement_type=StockMovementType.RESERVATION,
                quantity_delta=QTY_ZERO,
                reserved_delta=take,
                actor_user=actor.user,
                correlation_id=correlation_id,
                source_module=res.source_module,
                reference_type="StockReservation",
                reference_id=res.id,
                reference_number=res.reservation_number,
                reason=res.notes or "Stock reserved",
                occurred_at=now,
            )
            created_reservations.append(res)
            created_movements.append(mov)

        _record_change(
            request,
            action="inventory.stock.reserved",
            resource_type="StockReservation",
            obj=created_reservations[0],
            snapshot={
                "reservation_numbers": [r.reservation_number for r in created_reservations],
                "item_code": item.item_code,
                "quantity": str(data["quantity"]),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_reserved.v1",
            aggregate_type="StockReservation",
            aggregate_id=created_reservations[0].id,
            payload={
                "event_id": str(uuid.uuid4()),
                "reservation_ids": [str(r.id) for r in created_reservations],
                "store_id": str(store.id),
                "inventory_item_id": str(item.id),
                "quantity": format(data["quantity"], "f"),
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        from .serializers import StockReservationSerializer

        return 201, {
            "reservations": StockReservationSerializer(created_reservations, many=True).data,
            "total_reserved": format(data["quantity"], "f"),
        }

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.reservation.create",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


def release_stock_reservation_op(
    *, request, reservation_id: uuid.UUID, data: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "reservation", PermissionAction.RELEASE),
            ("FR-INV", "reservation", PermissionAction.UPDATE),
        ],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockReservation",
        audit_resource_id=reservation_id,
    )
    res_lookup = StockReservation.objects.select_related("store", "inventory_item").filter(id=reservation_id).first()
    if res_lookup is None:
        raise NextCareApiError(code="RESERVATION_NOT_FOUND", message="Stock reservation was not found.", status_code=404)
    assert_store_operator_access(
        request=request, actor=actor, store=res_lookup.store, require_transact=True
    )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([res_lookup.store_id])
        res = (
            StockReservation.objects.select_for_update()
            .select_related("store", "inventory_item", "stock_batch")
            .get(id=reservation_id)
        )
        batch = StockBatch.objects.select_for_update().get(id=res.stock_batch_id)
        if res.status not in (
            ReservationStatus.ACTIVE,
            ReservationStatus.PARTIALLY_FULFILLED,
        ) or res.remaining_quantity <= QTY_ZERO:
            raise NextCareApiError(
                code="RESERVATION_NOT_RELEASABLE",
                message=f"Reservation '{res.reservation_number}' is in status '{res.status}'.",
                status_code=409,
            )

        release_qty = data.get("quantity") or res.remaining_quantity
        if release_qty > res.remaining_quantity:
            raise NextCareApiError(
                code="RELEASE_EXCEEDS_REMAINING",
                message="Release quantity exceeds remaining reserved quantity.",
                status_code=409,
            )
        if batch.reserved_quantity < release_qty:
            raise NextCareApiError(
                code="BATCH_RESERVED_MISMATCH",
                message="Batch reserved quantity is lower than requested release quantity.",
                status_code=409,
            )

        now = timezone.now()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        batch.reserved_quantity = batch.reserved_quantity - release_qty
        batch.save(update_fields=["reserved_quantity"])

        res.released_quantity = res.released_quantity + release_qty
        res.released_by = actor.user
        res.released_at = now
        if res.remaining_quantity == QTY_ZERO:
            res.status = (
                ReservationStatus.FULFILLED
                if res.fulfilled_quantity > QTY_ZERO and res.released_quantity == QTY_ZERO
                else ReservationStatus.RELEASED
            )
        res.save(
            update_fields=["released_quantity", "released_by", "released_at", "status", "updated_at"]
        )

        mov = _record_batch_movement(
            batch=batch,
            store=res.store,
            item=res.inventory_item,
            movement_type=StockMovementType.RESERVATION_RELEASE,
            quantity_delta=QTY_ZERO,
            reserved_delta=-release_qty,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module=res.source_module,
            reference_type="StockReservation",
            reference_id=res.id,
            reference_number=res.reservation_number,
            reason=data.get("reason") or "Reservation released",
            occurred_at=now,
        )
        _record_change(
            request,
            action="inventory.stock.reservation_released",
            resource_type="StockReservation",
            obj=res,
            snapshot={
                "reservation_number": res.reservation_number,
                "released_quantity": str(release_qty),
                "status": res.status,
            },
        )
        from .serializers import StockMovementSerializer, StockReservationSerializer

        return 200, {
            "reservation": StockReservationSerializer(res).data,
            "movement": StockMovementSerializer(mov).data,
        }

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.reservation.release:{reservation_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data or {},
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=res_lookup.store, require_transact=True
        ),
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Departmental Requisitions, Issue & Consumption
# ---------------------------------------------------------------------------


# Existing approval endpoint persists this state alongside the model choices.
ISSUE_REQUEST_APPROVED = "approved"

def create_department_issue_request_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "issue_request", PermissionAction.CREATE)],
        department_id=data["requesting_department_id"],
        allowed_workspaces=(
            "supply-chain",
            "doctor",
            "nursing",
            "pharmacy",
            "operation-theatre",
            "icu",
            "emergency",
            "maternity",
            "ipd",
            "laboratory",
            "radiology",
        ),
        allowed_role_codes=("R-01", "R-03", "R-04", "R-06", "R-07", "R-08", "R-09", "R-13"),
        audit_resource_type="DepartmentIssueRequest",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if store.hospital_id != actor.hospital.id:
        raise PermissionDenied("Store belongs to a different hospital.")
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        )
    item = InventoryItem.objects.filter(id=data["inventory_item_id"], is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404)
    dept = Department.objects.filter(id=data["requesting_department_id"], is_active=True).first()
    if dept is None or dept.hospital_id != actor.hospital.id:
        raise NextCareApiError(code="DEPARTMENT_NOT_FOUND", message="Active requesting department was not found in the authorized hospital.", status_code=404)

    if actor.role_code in ("R-03", "R-04", "R-06", "R-07", "R-08", "R-09") and (
        actor.department_id is None or actor.department_id != dept.id
    ):
        raise PermissionDenied(
            "Department-scoped clinical roles may only submit requisitions for their own department."
        )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        req_num, _, _ = allocate_sequence_number("INV_REQ", default_prefix="INVREQ")
        req_obj = DepartmentIssueRequest.objects.create(
            request_number=req_num,
            hospital=store.hospital or actor.hospital,
            store=store,
            requesting_department=dept,
            inventory_item=item,
            requested_quantity=data["requested_quantity"],
            priority=data.get("priority", "normal"),
            justification=data.get("justification", ""),
            requested_by=actor.user,
        )
        _record_change(
            request,
            action="inventory.issue_request.created",
            resource_type="DepartmentIssueRequest",
            obj=req_obj,
            snapshot={
                "request_number": req_obj.request_number,
                "store_code": store.store_code,
                "department_code": dept.code,
                "item_code": item.item_code,
                "requested_quantity": str(req_obj.requested_quantity),
            },
        )
        from .serializers import DepartmentIssueRequestSerializer

        return 201, DepartmentIssueRequestSerializer(req_obj).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.issue_request.create",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
    )
    return status_code, body


def reject_department_issue_request_op(
    *, request, issue_request_id: uuid.UUID, reason: str
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "issue_request", PermissionAction.REJECT),
            ("FR-INV", "stock", PermissionAction.UPDATE),
        ],
        allowed_role_codes=("R-01", "R-02", "R-13"),
        audit_resource_type="DepartmentIssueRequest",
        audit_resource_id=issue_request_id,
    )
    req_lookup = (
        DepartmentIssueRequest.objects.select_related("store", "inventory_item")
        .filter(id=issue_request_id)
        .first()
    )
    if req_lookup is None:
        raise NextCareApiError(code="ISSUE_REQUEST_NOT_FOUND", message="Department issue request was not found.", status_code=404)
    assert_store_operator_access(
        request=request, actor=actor, store=req_lookup.store, require_transact=True
    )
    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        req_obj = DepartmentIssueRequest.objects.select_for_update().get(id=issue_request_id)
        if req_obj.status != IssueRequestStatus.SUBMITTED:
            raise NextCareApiError(
                code="ISSUE_REQUEST_NOT_PENDING",
                message=f"Issue request '{req_obj.request_number}' is in status '{req_obj.status}'.",
                status_code=409,
            )
        req_obj.status = IssueRequestStatus.REJECTED
        req_obj.reviewed_by = actor.user
        req_obj.reviewed_at = timezone.now()
        req_obj.rejection_reason = reason
        req_obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"])
        _record_change(
            request,
            action="inventory.issue_request.rejected",
            resource_type="DepartmentIssueRequest",
            obj=req_obj,
            snapshot={"request_number": req_obj.request_number, "reason": reason},
        )
        from .serializers import DepartmentIssueRequestSerializer

        return 200, DepartmentIssueRequestSerializer(req_obj).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.issue_request.reject:{issue_request_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=req_lookup.store, require_transact=True
        ),
    )
    return status_code, body


def approve_department_issue_request_op(
    *, request, issue_request_id: uuid.UUID, note: str = ""
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "issue_request", PermissionAction.APPROVE),
            ("FR-INV", "stock", PermissionAction.UPDATE),
        ],
        allowed_role_codes=("R-01", "R-02", "R-13"),
        audit_resource_type="DepartmentIssueRequest",
        audit_resource_id=issue_request_id,
    )
    req_lookup = (
        DepartmentIssueRequest.objects.select_related("store", "inventory_item")
        .filter(id=issue_request_id)
        .first()
    )
    if req_lookup is None:
        raise NextCareApiError(code="ISSUE_REQUEST_NOT_FOUND", message="Department issue request was not found.", status_code=404)
    assert_store_operator_access(
        request=request, actor=actor, store=req_lookup.store, require_transact=True
    )
    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        req_obj = DepartmentIssueRequest.objects.select_for_update().get(id=issue_request_id)
        if req_obj.status != IssueRequestStatus.SUBMITTED:
            raise NextCareApiError(
                code="ISSUE_REQUEST_NOT_PENDING",
                message=f"Issue request '{req_obj.request_number}' is in status '{req_obj.status}'.",
                status_code=409,
            )
        req_obj.status = ISSUE_REQUEST_APPROVED
        req_obj.reviewed_by = actor.user
        req_obj.reviewed_at = timezone.now()
        req_obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
        _record_change(
            request,
            action="inventory.issue_request.approved",
            resource_type="DepartmentIssueRequest",
            obj=req_obj,
            snapshot={"request_number": req_obj.request_number, "note": note},
        )
        from .serializers import DepartmentIssueRequestSerializer

        return 200, DepartmentIssueRequestSerializer(req_obj).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.issue_request.approve:{issue_request_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=req_lookup.store, require_transact=True
        ),
    )
    return status_code, body


def cancel_department_issue_request_op(
    *, request, issue_request_id: uuid.UUID, reason: str = ""
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request, require_all=False,
        required_permissions=[
            ("FR-INV", "issue_request", PermissionAction.CANCEL),
            ("FR-INV", "issue_request", PermissionAction.UPDATE),
            ("FR-INV", "stock", PermissionAction.UPDATE),
        ],
        allowed_workspaces=(
            "supply-chain",
            "doctor",
            "nursing",
            "pharmacy",
            "operation-theatre",
            "icu",
            "emergency",
            "maternity",
            "ipd",
            "laboratory",
            "radiology",
        ),
        allowed_role_codes=("R-01", "R-02", "R-03", "R-04", "R-06", "R-07", "R-08", "R-09", "R-13"),
        audit_resource_type="DepartmentIssueRequest",
        audit_resource_id=issue_request_id,
    )
    req_lookup = (
        DepartmentIssueRequest.objects.select_related("store", "inventory_item")
        .filter(id=issue_request_id)
        .first()
    )
    if req_lookup is None:
        raise NextCareApiError(code="ISSUE_REQUEST_NOT_FOUND", message="Department issue request was not found.", status_code=404)
    if actor.role_code in ("R-03", "R-04", "R-06", "R-07", "R-08", "R-09") and (
        actor.department_id is None or actor.department_id != req_lookup.requesting_department_id
    ):
        raise PermissionDenied("Department-scoped roles may only cancel requisitions for their own department.")
    if req_lookup.store.hospital_id != actor.hospital.id:
        raise PermissionDenied("Store belongs to a different hospital.")
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=req_lookup.store, require_transact=True
        )
    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        req_obj = DepartmentIssueRequest.objects.select_for_update().get(id=issue_request_id)
        if req_obj.status not in (IssueRequestStatus.SUBMITTED, ISSUE_REQUEST_APPROVED):
            raise NextCareApiError(
                code="ISSUE_REQUEST_NOT_CANCELLABLE",
                message=f"Issue request '{req_obj.request_number}' cannot be cancelled in status '{req_obj.status}'.",
                status_code=409,
            )
        req_obj.status = IssueRequestStatus.CANCELLED
        req_obj.reviewed_by = actor.user
        req_obj.reviewed_at = timezone.now()
        if reason:
            req_obj.rejection_reason = reason
        req_obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"])
        _record_change(
            request,
            action="inventory.issue_request.cancelled",
            resource_type="DepartmentIssueRequest",
            obj=req_obj,
            snapshot={"request_number": req_obj.request_number, "reason": reason},
        )
        from .serializers import DepartmentIssueRequestSerializer

        return 200, DepartmentIssueRequestSerializer(req_obj).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.issue_request.cancel:{issue_request_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
    )
    return status_code, body


def _execute_outbound_issue_or_consumption(
    *,
    request,
    actor: InventoryActorContext,
    store: Store,
    item: InventoryItem,
    quantity: Decimal,
    movement_type: str,
    reservation_id: uuid.UUID | None = None,
    issue_request_id: uuid.UUID | None = None,
    explicit_batch_id: uuid.UUID | None = None,
    source_module: str = "FR-INV",
    reference_type: str = "",
    reference_id: uuid.UUID | None = None,
    reference_number: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Atomic FEFO or reservation-backed outbound deduction with low-stock alert & outbox."""
    _lock_store_pair([store.id])
    now = timezone.now()
    correlation_id = getattr(request, "request_id", None) if request is not None else None
    correlation_id = correlation_id or uuid.uuid4()

    plan: list[tuple[StockBatch, Decimal, StockReservation | None]] = []

    if reservation_id is not None:
        res = (
            StockReservation.objects.select_for_update()
            .filter(id=reservation_id, store=store, inventory_item=item)
            .first()
        )
        if res is None:
            raise NextCareApiError(
                code="RESERVATION_NOT_FOUND",
                message="Matching stock reservation was not found in store.",
                status_code=404,
            )
        if res.status not in (ReservationStatus.ACTIVE, ReservationStatus.PARTIALLY_FULFILLED):
            raise NextCareApiError(
                code="RESERVATION_INACTIVE",
                message=f"Reservation '{res.reservation_number}' cannot be issued in status '{res.status}'.",
                status_code=409,
            )
        if quantity > res.remaining_quantity:
            raise NextCareApiError(
                code="ISSUE_EXCEEDS_RESERVATION",
                message="Requested issue quantity exceeds remaining reserved quantity.",
                status_code=409,
            )
        batch = StockBatch.objects.select_for_update().get(id=res.stock_batch_id)
        _validate_batch_eligible(batch)
        if batch.quantity_on_hand < quantity or batch.reserved_quantity < quantity:
            raise NextCareApiError(
                code="INSUFFICIENT_RESERVED_STOCK",
                message="Batch balance cannot satisfy reservation quantity.",
                status_code=409,
            )
        plan.append((batch, quantity, res))
    else:
        for batch, take in _select_fefo_batches_locked(
            store=store,
            item=item,
            required_quantity=quantity,
            explicit_batch_id=explicit_batch_id,
        ):
            plan.append((batch, take, None))

    req_obj = None
    if issue_request_id is not None:
        req_obj = (
            DepartmentIssueRequest.objects.select_for_update()
            .filter(id=issue_request_id, store=store, inventory_item=item)
            .first()
        )
        if req_obj is None:
            raise NextCareApiError(
                code="ISSUE_REQUEST_NOT_FOUND",
                message="Department issue request does not match store/item.",
                status_code=404,
            )
        if req_obj.status not in (
            IssueRequestStatus.SUBMITTED,
            ISSUE_REQUEST_APPROVED,
            IssueRequestStatus.PARTIALLY_ISSUED,
        ):
            raise NextCareApiError(
                code="ISSUE_REQUEST_CLOSED",
                message=f"Issue request '{req_obj.request_number}' is already '{req_obj.status}'.",
                status_code=409,
            )
        remaining_req = req_obj.requested_quantity - req_obj.issued_quantity
        if quantity > remaining_req:
            raise NextCareApiError(
                code="ISSUE_EXCEEDS_REQUEST",
                message=f"Issue quantity {quantity} exceeds remaining requested quantity {remaining_req}.",
                status_code=409,
            )

    movements: list[StockMovement] = []
    for batch, take, res in plan:
        batch.quantity_on_hand = batch.quantity_on_hand - take
        reserved_delta = QTY_ZERO
        if res is not None:
            batch.reserved_quantity = batch.reserved_quantity - take
            reserved_delta = -take
            batch.save(update_fields=["quantity_on_hand", "reserved_quantity"])
            res.fulfilled_quantity = res.fulfilled_quantity + take
            if res.remaining_quantity == QTY_ZERO:
                res.status = ReservationStatus.FULFILLED
            else:
                res.status = ReservationStatus.PARTIALLY_FULFILLED
            res.save(update_fields=["fulfilled_quantity", "status", "updated_at"])
        else:
            batch.save(update_fields=["quantity_on_hand"])

        mov = _record_batch_movement(
            batch=batch,
            store=store,
            item=item,
            movement_type=movement_type,
            quantity_delta=-take,
            reserved_delta=reserved_delta,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module=source_module,
            reference_type=reference_type or ("DepartmentIssueRequest" if req_obj else movement_type),
            reference_id=reference_id or (req_obj.id if req_obj else None),
            reference_number=reference_number or (req_obj.request_number if req_obj else ""),
            reason=reason or f"Stock {movement_type}",
            occurred_at=now,
        )
        movements.append(mov)

    if req_obj is not None:
        req_obj.issued_quantity = req_obj.issued_quantity + quantity
        req_obj.reviewed_by = actor.user
        req_obj.reviewed_at = now
        req_obj.status = (
            IssueRequestStatus.ISSUED
            if req_obj.issued_quantity >= req_obj.requested_quantity
            else IssueRequestStatus.PARTIALLY_ISSUED
        )
        req_obj.save(
            update_fields=["issued_quantity", "reviewed_by", "reviewed_at", "status", "updated_at"]
        )

    _record_change(
        request,
        action=f"inventory.stock.{movement_type}",
        resource_type="StockMovement",
        obj=movements[0],
        snapshot={
            "movement_numbers": [m.movement_number for m in movements],
            "store_code": store.store_code,
            "item_code": item.item_code,
            "quantity": str(quantity),
        },
        actor_user=actor.user,
        actor_role_code=actor.role_code,
    )
    _emit_outbox_safe_commit(
        event_type=f"inventory.stock_{movement_type}.v1",
        aggregate_type="StockMovement",
        aggregate_id=movements[0].id,
        payload={
            "event_id": str(uuid.uuid4()),
            "movement_ids": [str(m.id) for m in movements],
            "movement_numbers": [m.movement_number for m in movements],
            "store_id": str(store.id),
            "inventory_item_id": str(item.id),
            "item_code": item.item_code,
            "quantity": format(quantity, "f"),
            "source_module": source_module,
            "occurred_at": now.isoformat(),
            "correlation_id": str(correlation_id),
        },
        correlation_id=correlation_id,
        occurred_at=now,
    )
    alert_outbox = _maybe_emit_low_stock_alert(
        store=store,
        item=item,
        actor_user=actor.user,
        correlation_id=correlation_id,
        trigger_movement_number=movements[0].movement_number,
        occurred_at=now,
    )
    from .serializers import StockMovementSerializer

    return {
        "movements": StockMovementSerializer(movements, many=True).data,
        "total_quantity": format(quantity, "f"),
        "low_stock_alert_triggered": alert_outbox is not None,
    }


def issue_or_consume_stock_op(
    *, request, data: dict[str, Any], is_consumption: bool
) -> tuple[int, dict[str, Any]]:
    perm_action = (
        ("FR-INV", "stock", PermissionAction.UPDATE),
        ("FR-INV", "issue_request", PermissionAction.APPROVE),
    )
    actor = resolve_inventory_actor(
        request,
        required_permissions=list(perm_action),
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockMovement",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        )
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )
    item = InventoryItem.objects.filter(id=data["inventory_item_id"], is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404)

    movement_type = (
        StockMovementType.CONSUMPTION if is_consumption else StockMovementType.ISSUE
    )
    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        body = _execute_outbound_issue_or_consumption(
            request=request,
            actor=actor,
            store=store,
            item=item,
            quantity=data["quantity"],
            movement_type=movement_type,
            reservation_id=data.get("reservation_id"),
            issue_request_id=data.get("issue_request_id"),
            explicit_batch_id=data.get("stock_batch_id"),
            source_module=data.get("source_module") or "FR-INV",
            reference_type=data.get("reference_type") or "",
            reference_id=data.get("reference_id"),
            reference_number=data.get("reference_number") or "",
            reason=data.get("reason") or "",
        )
        return 201, body

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.{movement_type}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Inter-Store Transfers & Returns
# ---------------------------------------------------------------------------


def transfer_stock_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "stock", PermissionAction.TRANSFER),
            ("FR-INV", "stock", PermissionAction.UPDATE),
        ],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockTransfer",
    )
    src_store = Store.objects.filter(id=data["source_store_id"], is_active=True).first()
    dst_store = Store.objects.filter(id=data["destination_store_id"], is_active=True).first()
    if src_store is None or dst_store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Both source and destination stores must exist and be active.", status_code=404)
    if src_store.id == dst_store.id:
        raise ValidationError({"destination_store_id": "Destination store must differ from source store."})

    # R-13 strict assigned-store authorization for BOTH source and destination stores!
    assert_store_operator_access(
        request=request, actor=actor, store=src_store, require_transact=True
    )
    assert_store_operator_access(
        request=request, actor=actor, store=dst_store, require_transact=True
    )

    item = InventoryItem.objects.filter(id=data["inventory_item_id"], is_active=True).first()
    if item is None:
        raise NextCareApiError(code="INVENTORY_ITEM_NOT_FOUND", message="Active inventory item was not found.", status_code=404)

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([src_store.id, dst_store.id])
        now = timezone.now()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        plan = _select_fefo_batches_locked(
            store=src_store,
            item=item,
            required_quantity=data["quantity"],
            explicit_batch_id=data.get("stock_batch_id"),
        )
        transfers: list[StockTransfer] = []
        movements: list[StockMovement] = []

        for src_batch, take in plan:
            src_batch.quantity_on_hand = src_batch.quantity_on_hand - take
            src_batch.save(update_fields=["quantity_on_hand"])

            trf_num, _, _ = allocate_sequence_number("INV_TRF", default_prefix="INVTRF")
            trf = StockTransfer.objects.create(
                transfer_number=trf_num,
                hospital=src_store.hospital or actor.hospital,
                source_store=src_store,
                destination_store=dst_store,
                inventory_item=item,
                source_batch=src_batch,
                destination_batch=None,
                quantity=take,
                status=TransferStatus.DISPATCHED,
                unit_cost=src_batch.unit_cost,
                performed_by=actor.user,
                notes=data.get("notes", ""),
            )
            mov_out = _record_batch_movement(
                batch=src_batch,
                store=src_store,
                counterparty_store=dst_store,
                item=item,
                movement_type=StockMovementType.TRANSFER_OUT,
                quantity_delta=-take,
                actor_user=actor.user,
                correlation_id=correlation_id,
                source_module="FR-INV",
                reference_type="StockTransfer",
                reference_id=trf.id,
                reference_number=trf.transfer_number,
                reason=trf.notes or f"Transfer to {dst_store.store_code}",
                occurred_at=now,
            )
            transfers.append(trf)
            movements.append(mov_out)

        _record_change(
            request,
            action="inventory.stock.transferred",
            resource_type="StockTransfer",
            obj=transfers[0],
            snapshot={
                "transfer_numbers": [t.transfer_number for t in transfers],
                "source_store_code": src_store.store_code,
                "destination_store_code": dst_store.store_code,
                "item_code": item.item_code,
                "quantity": str(data["quantity"]),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_transferred.v1",
            aggregate_type="StockTransfer",
            aggregate_id=transfers[0].id,
            payload={
                "event_id": str(uuid.uuid4()),
                "transfer_ids": [str(t.id) for t in transfers],
                "source_store_id": str(src_store.id),
                "destination_store_id": str(dst_store.id),
                "inventory_item_id": str(item.id),
                "quantity": format(data["quantity"], "f"),
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        alert_outbox = _maybe_emit_low_stock_alert(
            store=src_store,
            item=item,
            actor_user=actor.user,
            correlation_id=correlation_id,
            trigger_movement_number=movements[0].movement_number,
            occurred_at=now,
        )
        from .serializers import StockMovementSerializer, StockTransferSerializer

        return 201, {
            "transfers": StockTransferSerializer(transfers, many=True).data,
            "movements": StockMovementSerializer(movements, many=True).data,
            "low_stock_alert_triggered": alert_outbox is not None,
        }

    def _replay_guard() -> None:
        assert_store_operator_access(request=request, actor=actor, store=src_store, require_transact=True)
        assert_store_operator_access(request=request, actor=actor, store=dst_store, require_transact=True)

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.transfer.create",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=_replay_guard,
    )
    return status_code, body


def receive_stock_transfer_op(*, request, transfer_id: uuid.UUID, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Receive a dispatched transfer. Destination stock does not exist before this point."""
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "stock", PermissionAction.UPDATE)], allowed_role_codes=("R-01", "R-13", "R-16"), audit_resource_type="StockTransfer", audit_resource_id=transfer_id)
    transfer = StockTransfer.objects.select_related("destination_store").filter(id=transfer_id).first()
    if transfer is None:
        raise NextCareApiError(code="TRANSFER_NOT_FOUND", message="Stock transfer was not found.", status_code=404)
    assert_store_operator_access(request=request, actor=actor, store=transfer.destination_store, require_transact=True)

    def _work():
        _lock_store_pair([transfer.source_store_id, transfer.destination_store_id])
        trf = StockTransfer.objects.select_for_update().select_related("source_batch", "destination_store", "source_store", "inventory_item").get(id=transfer_id)
        if trf.status not in (TransferStatus.DISPATCHED, TransferStatus.PARTIALLY_RECEIVED):
            raise NextCareApiError(code="TRANSFER_NOT_RECEIVABLE", message="Transfer is already completed.", status_code=409)
        qty = data["accepted_quantity"]
        damaged = data.get("damaged_quantity", QTY_ZERO)
        missing = data.get("missing_quantity", QTY_ZERO)
        accounted = trf.received_quantity + (StockTransferDiscrepancy.objects.filter(transfer=trf).aggregate(total=Sum("quantity"))["total"] or QTY_ZERO)
        if qty + damaged + missing > trf.quantity - accounted:
            raise NextCareApiError(code="TRANSFER_OVER_RECEIPT", message="Receipt quantities exceed the outstanding dispatched quantity.", status_code=409)
        source = trf.source_batch
        batch = StockBatch.objects.select_for_update().filter(store=trf.destination_store, inventory_item=trf.inventory_item, batch_number=source.batch_number, expiry_date=source.expiry_date, unit_cost=source.unit_cost, status=StockBatchStatus.AVAILABLE).first()
        if batch is None:
            batch = StockBatch.objects.create(inventory_item=trf.inventory_item, store=trf.destination_store, batch_number=source.batch_number, received_at=timezone.now(), expiry_date=source.expiry_date, unit_cost=source.unit_cost, quantity_on_hand=QTY_ZERO, reserved_quantity=QTY_ZERO, status=StockBatchStatus.AVAILABLE, vendor_reference=source.vendor_reference, grn_reference=source.grn_reference)
        batch.quantity_on_hand += qty
        batch.save(update_fields=["quantity_on_hand"])
        now = timezone.now()
        receipt = StockTransferReceipt.objects.create(transfer=trf, accepted_quantity=qty, damaged_quantity=damaged, missing_quantity=missing, received_by=actor.user, notes=data.get("notes", ""), idempotency_key=request.headers.get("Idempotency-Key", ""))
        for kind, amount in ((TransferDiscrepancyKind.DAMAGED, damaged), (TransferDiscrepancyKind.MISSING, missing)):
            if amount > QTY_ZERO:
                StockTransferDiscrepancy.objects.create(transfer=trf, receipt=receipt, kind=kind, quantity=amount)
        trf.received_quantity += qty
        trf.destination_batch = batch
        trf.received_by = actor.user
        trf.received_at = now
        total_accounted = trf.received_quantity + (
            StockTransferDiscrepancy.objects.filter(transfer=trf).aggregate(total=Sum("quantity"))["total"] or QTY_ZERO
        )
        has_open_discrepancies = StockTransferDiscrepancy.objects.filter(
            transfer=trf, status=TransferDiscrepancyStatus.OPEN
        ).exists()
        trf.status = (
            TransferStatus.COMPLETED
            if total_accounted == trf.quantity and not has_open_discrepancies
            else TransferStatus.PARTIALLY_RECEIVED
        )
        trf.save(update_fields=["received_quantity", "destination_batch", "received_by", "received_at", "status"])
        movement = _record_batch_movement(batch=batch, store=trf.destination_store, counterparty_store=trf.source_store, item=trf.inventory_item, movement_type=StockMovementType.TRANSFER_IN, quantity_delta=qty, actor_user=actor.user, correlation_id=getattr(request, "request_id", None) or uuid.uuid4(), source_module="FR-INV", reference_type="StockTransfer", reference_id=trf.id, reference_number=trf.transfer_number, reason=data.get("notes", "") or "Transfer receipt", occurred_at=now)
        _record_change(request, action="inventory.transfer.received", resource_type="StockTransfer", obj=trf, snapshot={"transfer_number": trf.transfer_number, "receipt_id": str(receipt.id), "accepted_quantity": str(qty)})
        from .serializers import (
            StockMovementSerializer,
            StockTransferReceiptSerializer,
            StockTransferSerializer,
        )
        return 201, {"receipt": StockTransferReceiptSerializer(receipt).data, "transfer": StockTransferSerializer(trf).data, "movement": StockMovementSerializer(movement).data, "idempotent_replay": False}
    return _execute_serialized_idempotent(scope="inventory.transfer.receive", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data, work_fn=_work, extra_replay_check=lambda: assert_store_operator_access(request=request, actor=actor, store=transfer.destination_store, require_transact=True))[:2]


def resolve_stock_transfer_discrepancy_op(*, request, discrepancy_id: uuid.UUID, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "stock", PermissionAction.UPDATE)], allowed_role_codes=("R-01", "R-13", "R-16"), audit_resource_type="StockTransferDiscrepancy", audit_resource_id=discrepancy_id)
    lookup = StockTransferDiscrepancy.objects.select_related("transfer__destination_store").filter(id=discrepancy_id).first()
    if lookup is None:
        raise NextCareApiError(code="TRANSFER_DISCREPANCY_NOT_FOUND", message="Transfer discrepancy was not found.", status_code=404)
    assert_store_operator_access(request=request, actor=actor, store=lookup.transfer.destination_store, require_transact=True)
    def _work():
        discrepancy = StockTransferDiscrepancy.objects.select_for_update().select_related("transfer__source_batch", "transfer__source_store", "transfer__destination_store", "transfer__inventory_item").get(id=discrepancy_id)
        if discrepancy.status != TransferDiscrepancyStatus.OPEN:
            raise NextCareApiError(code="TRANSFER_DISCREPANCY_RESOLVED", message="This discrepancy is already resolved.", status_code=409)
        trf, now = discrepancy.transfer, timezone.now()
        _lock_store_pair([trf.source_store_id, trf.destination_store_id])
        correlation = getattr(request, "request_id", None) or uuid.uuid4()
        resolution = data["resolution"]
        if resolution == TransferDiscrepancyResolution.RETURN_TO_SOURCE:
            batch = StockBatch.objects.select_for_update().get(id=trf.source_batch_id)
            batch.quantity_on_hand += discrepancy.quantity
            batch.save(update_fields=["quantity_on_hand"])
            _record_batch_movement(batch=batch, store=trf.source_store, item=trf.inventory_item, movement_type=StockMovementType.RETURN_IN, quantity_delta=discrepancy.quantity, actor_user=actor.user, correlation_id=correlation, source_module="FR-INV", counterparty_store=trf.destination_store, reference_type="StockTransferDiscrepancy", reference_id=discrepancy.id, reference_number=trf.transfer_number, reason=data["investigation_reference"], occurred_at=now)
        else:
            source = trf.source_batch
            status = StockBatchStatus.QUARANTINED if resolution == TransferDiscrepancyResolution.QUARANTINE else StockBatchStatus.DISPOSED
            batch = StockBatch.objects.create(inventory_item=trf.inventory_item, store=trf.destination_store, batch_number=source.batch_number, received_at=now, expiry_date=source.expiry_date, unit_cost=source.unit_cost, quantity_on_hand=discrepancy.quantity, reserved_quantity=QTY_ZERO, status=status, vendor_reference=source.vendor_reference, grn_reference=source.grn_reference)
            _record_batch_movement(batch=batch, store=trf.destination_store, counterparty_store=trf.source_store, item=trf.inventory_item, movement_type=StockMovementType.TRANSFER_IN, quantity_delta=discrepancy.quantity, actor_user=actor.user, correlation_id=correlation, source_module="FR-INV", reference_type="StockTransferDiscrepancy", reference_id=discrepancy.id, reference_number=trf.transfer_number, reason="Discrepancy disposition", occurred_at=now)
            if resolution != TransferDiscrepancyResolution.QUARANTINE:
                batch.quantity_on_hand = QTY_ZERO
                batch.disposed_at, batch.disposed_by, batch.disposed_reason = now, actor.user, data["investigation_reference"]
                batch.save(update_fields=["quantity_on_hand", "disposed_at", "disposed_by", "disposed_reason"])
                _record_batch_movement(batch=batch, store=trf.destination_store, item=trf.inventory_item, movement_type=StockMovementType.DISPOSAL if resolution == TransferDiscrepancyResolution.DISPOSAL else StockMovementType.ADJUSTMENT_LOSS, quantity_delta=-discrepancy.quantity, actor_user=actor.user, correlation_id=correlation, source_module="FR-INV", reference_type="StockTransferDiscrepancy", reference_id=discrepancy.id, reference_number=trf.transfer_number, reason=data["investigation_reference"], occurred_at=now)
        discrepancy.status, discrepancy.resolution, discrepancy.investigation_reference, discrepancy.resolved_by, discrepancy.resolved_at = TransferDiscrepancyStatus.RESOLVED, resolution, data["investigation_reference"], actor.user, now
        discrepancy.save(update_fields=["status", "resolution", "investigation_reference", "resolved_by", "resolved_at"])
        accounted = trf.received_quantity + (StockTransferDiscrepancy.objects.filter(transfer=trf).aggregate(total=Sum("quantity"))["total"] or QTY_ZERO)
        if accounted == trf.quantity and not StockTransferDiscrepancy.objects.filter(transfer=trf, status=TransferDiscrepancyStatus.OPEN).exists():
            trf.status = TransferStatus.COMPLETED
            trf.save(update_fields=["status"])
        _record_change(request, action="inventory.transfer.discrepancy_resolved", resource_type="StockTransferDiscrepancy", obj=discrepancy, snapshot={"resolution": resolution, "quantity": str(discrepancy.quantity), "transfer_number": trf.transfer_number})
        from .serializers import StockTransferDiscrepancySerializer
        return 200, StockTransferDiscrepancySerializer(discrepancy).data
    return _execute_serialized_idempotent(scope="inventory.transfer.discrepancy.resolve", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data, work_fn=_work, extra_replay_check=lambda: assert_store_operator_access(request=request, actor=actor, store=lookup.transfer.destination_store, require_transact=True))[:2]


def return_stock_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[
            ("FR-INV", "stock", PermissionAction.REVERSE),
            ("FR-INV", "stock", PermissionAction.CREATE),
        ],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockReturn",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        )
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )

    batch_lookup = (
        StockBatch.objects.select_related("inventory_item", "store")
        .filter(id=data["stock_batch_id"], store=store)
        .first()
    )
    if batch_lookup is None:
        raise NextCareApiError(code="INVENTORY_BATCH_NOT_FOUND", message="Stock batch was not found in store.", status_code=404)

    department = None
    if data.get("department_id"):
        department = Department.objects.filter(id=data["department_id"], is_active=True).first()
        if department is None:
            raise NextCareApiError(code="DEPARTMENT_NOT_FOUND", message="Active department was not found.", status_code=404)

    original_mov = None
    if data.get("original_movement_id"):
        original_mov = StockMovement.objects.filter(
            id=data["original_movement_id"],
            store=store,
            stock_batch=batch_lookup,
            movement_type__in=[StockMovementType.ISSUE, StockMovementType.CONSUMPTION],
        ).first()
        if original_mov is None:
            raise NextCareApiError(
                code="ORIGINAL_MOVEMENT_NOT_FOUND",
                message="Original outbound movement for this batch was not found.",
                status_code=404,
            )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([store.id])
        batch = StockBatch.objects.select_for_update().get(id=batch_lookup.id)
        item = batch.inventory_item
        now = timezone.now()
        today = _today_ist()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        qty = data["quantity"]
        disposition = data.get("disposition", ReturnDisposition.RESTOCK)

        if disposition == ReturnDisposition.RESTOCK:
            if batch.status == StockBatchStatus.EXPIRED or (
                batch.expiry_date is not None and batch.expiry_date < today
            ):
                raise NextCareApiError(
                    code="RETURN_CANNOT_RESTOCK_EXPIRED",
                    message="Expired returned batch must be quarantined or disposed instead of restocked.",
                    status_code=409,
                )
            if batch.status == StockBatchStatus.DISPOSED:
                raise NextCareApiError(
                    code="BATCH_DISPOSED",
                    message="Disposed stock batch cannot be restocked.",
                    status_code=409,
                )

        if original_mov is not None:
            returned_so_far = (
                StockReturn.objects.filter(original_movement=original_mov).aggregate(
                    total=Sum("quantity")
                )["total"]
                or QTY_ZERO
            )
            max_returnable = abs(original_mov.quantity_delta) - returned_so_far
            if qty > max_returnable:
                raise NextCareApiError(
                    code="RETURN_EXCEEDS_ISSUED",
                    message=f"Return quantity {qty} exceeds remaining returnable quantity {max_returnable}.",
                    status_code=409,
                )

        ret_num, _, _ = allocate_sequence_number("INV_RET", default_prefix="INVRET")
        ret_obj = StockReturn.objects.create(
            return_number=ret_num,
            hospital=store.hospital or actor.hospital,
            store=store,
            inventory_item=item,
            stock_batch=batch,
            return_source=data.get("return_source", "department"),
            department=department,
            disposition=disposition,
            quantity=qty,
            unit_cost=batch.unit_cost,
            reference_number=data.get("reference_number", ""),
            reason=data.get("reason", ""),
            original_movement=original_mov,
            returned_by=actor.user,
        )

        # Always record returned stock into batch first so QOH stays exact;
        # if quarantined/disposed, reflect disposition transparently in the ledger!
        movements: list[StockMovement] = []
        batch.quantity_on_hand = batch.quantity_on_hand + qty
        if disposition == ReturnDisposition.QUARANTINE:
            if batch.status == StockBatchStatus.DISPOSED:
                raise NextCareApiError(
                    code="BATCH_DISPOSED", message="Disposed batch cannot be quarantined.", status_code=409
                )
            batch.status = StockBatchStatus.QUARANTINED
            batch.quarantine_reason = ret_obj.reason or "Returned to quarantine"
            batch.quarantined_at = now
            batch.quarantined_by = actor.user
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
            store=store,
            item=item,
            movement_type=StockMovementType.RETURN_IN,
            quantity_delta=qty,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module="FR-INV",
            reference_type="StockReturn",
            reference_id=ret_obj.id,
            reference_number=ret_obj.return_number,
            reason=ret_obj.reason or f"Returned ({disposition})",
            occurred_at=now,
        )
        movements.append(mov_in)

        if disposition == ReturnDisposition.DISPOSE:
            batch.quantity_on_hand = batch.quantity_on_hand - qty
            batch.save(update_fields=["quantity_on_hand"])
            mov_disp = _record_batch_movement(
                batch=batch,
                store=store,
                item=item,
                movement_type=StockMovementType.DISPOSAL,
                quantity_delta=-qty,
                actor_user=actor.user,
                correlation_id=correlation_id,
                source_module="FR-INV",
                reference_type="StockReturn",
                reference_id=ret_obj.id,
                reference_number=ret_obj.return_number,
                reason=ret_obj.reason or "Returned & disposed",
                occurred_at=now,
            )
            movements.append(mov_disp)

        _record_change(
            request,
            action="inventory.stock.returned",
            resource_type="StockReturn",
            obj=ret_obj,
            snapshot={
                "return_number": ret_obj.return_number,
                "disposition": disposition,
                "quantity": str(qty),
                "batch_id": str(batch.id),
            },
        )
        from .serializers import StockMovementSerializer, StockReturnSerializer

        return 201, {
            "return_record": StockReturnSerializer(ret_obj).data,
            "movements": StockMovementSerializer(movements, many=True).data,
        }

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.return.create",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Quarantine, Release, Expiry Sweep & Disposal
# ---------------------------------------------------------------------------


def batch_lifecycle_action_op(
    *, request, batch_id: uuid.UUID, action: str, reason: str = ""
) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "stock", PermissionAction.UPDATE)],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockBatch",
        audit_resource_id=batch_id,
    )
    batch_lookup = (
        StockBatch.objects.select_related("store", "inventory_item")
        .filter(id=batch_id)
        .first()
    )
    if batch_lookup is None:
        raise NextCareApiError(code="INVENTORY_BATCH_NOT_FOUND", message="Stock batch was not found.", status_code=404)
    assert_store_operator_access(
        request=request, actor=actor, store=batch_lookup.store, require_transact=True
    )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([batch_lookup.store_id])
        batch = StockBatch.objects.select_for_update().select_related(
            "store", "inventory_item"
        ).get(id=batch_id)
        now = timezone.now()
        today = _today_ist()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()
        qty_delta = QTY_ZERO

        if action == "quarantine":
            if batch.status == StockBatchStatus.DISPOSED:
                raise NextCareApiError(code="BATCH_DISPOSED", message="Disposed batch cannot be quarantined.", status_code=409)
            if batch.reserved_quantity > QTY_ZERO:
                raise NextCareApiError(
                    code="BATCH_HAS_RESERVATIONS",
                    message="Release active reservations before quarantining this batch.",
                    status_code=409,
                )
            batch.status = StockBatchStatus.QUARANTINED
            batch.quarantine_reason = reason
            batch.quarantined_at = now
            batch.quarantined_by = actor.user
            batch.save(
                update_fields=["status", "quarantine_reason", "quarantined_at", "quarantined_by"]
            )
            mov_type = StockMovementType.QUARANTINE
        elif action == "release_quarantine":
            if batch.status != StockBatchStatus.QUARANTINED:
                raise NextCareApiError(
                    code="BATCH_NOT_QUARANTINED",
                    message="Only quarantined batches can be released.",
                    status_code=409,
                )
            if batch.expiry_date is not None and batch.expiry_date < today:
                batch.status = StockBatchStatus.EXPIRED
                batch.save(update_fields=["status"])
                raise NextCareApiError(
                    code="INVENTORY_BATCH_EXPIRED",
                    message="Expired batch cannot be returned to available status.",
                    status_code=409,
                )
            batch.status = StockBatchStatus.AVAILABLE
            batch.save(update_fields=["status"])
            mov_type = StockMovementType.QUARANTINE_RELEASE
        elif action == "dispose":
            if batch.status not in (
                StockBatchStatus.QUARANTINED,
                StockBatchStatus.EXPIRED,
                StockBatchStatus.BLOCKED,
            ):
                raise NextCareApiError(
                    code="BATCH_MUST_BE_QUARANTINED_OR_EXPIRED",
                    message="Quarantine or mark expired before disposing stock batch.",
                    status_code=409,
                )
            if batch.reserved_quantity > QTY_ZERO:
                raise NextCareApiError(
                    code="BATCH_HAS_RESERVATIONS",
                    message="Release active reservations before disposing this batch.",
                    status_code=409,
                )
            disposed_qty = batch.quantity_on_hand
            qty_delta = -disposed_qty
            batch.quantity_on_hand = QTY_ZERO
            batch.status = StockBatchStatus.DISPOSED
            batch.disposed_reason = reason
            batch.disposed_at = now
            batch.disposed_by = actor.user
            batch.save(
                update_fields=[
                    "quantity_on_hand",
                    "status",
                    "disposed_reason",
                    "disposed_at",
                    "disposed_by",
                ]
            )
            mov_type = StockMovementType.DISPOSAL
        else:
            raise ValidationError({"action": "Unsupported batch lifecycle action."})

        mov = _record_batch_movement(
            batch=batch,
            store=batch.store,
            item=batch.inventory_item,
            movement_type=mov_type,
            quantity_delta=qty_delta,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module="FR-INV",
            reference_type="StockBatch",
            reference_id=batch.id,
            reference_number=batch.batch_number or str(batch.id),
            reason=reason or action,
            occurred_at=now,
        )
        _record_change(
            request,
            action=f"inventory.batch.{action}",
            resource_type="StockBatch",
            obj=batch,
            snapshot={
                "status": batch.status,
                "quantity_on_hand": str(batch.quantity_on_hand),
                "movement_number": mov.movement_number,
            },
        )
        if action == "dispose":
            _emit_outbox_safe_commit(
                event_type="inventory.stock_disposed.v1",
                aggregate_type="StockMovement",
                aggregate_id=mov.id,
                payload={
                    "event_id": str(uuid.uuid4()),
                    "hospital_id": str(batch.store.hospital_id) if batch.store.hospital_id else None,
                    "movement_id": str(mov.id),
                    "movement_number": mov.movement_number,
                    "store_id": str(batch.store_id),
                    "inventory_item_id": str(batch.inventory_item_id),
                    "batch_id": str(batch.id),
                    "quantity_disposed": format(abs(qty_delta), "f"),
                    "total_value_inr": format(abs(mov.total_value), "f"),
                    "reason": reason,
                    "default_gl_policy": {
                        "debit_account": "INVENTORY_LOSS_AND_DISPOSAL",
                        "credit_account": "INVENTORY_STOCK_ASSET",
                    },
                    "occurred_at": now.isoformat(),
                    "correlation_id": str(correlation_id),
                },
                correlation_id=correlation_id,
                occurred_at=now,
            )
        from .serializers import StockBatchSerializer, StockMovementSerializer

        return 200, {
            "batch": StockBatchSerializer(batch).data,
            "movement": StockMovementSerializer(mov).data,
        }

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.batch.{action}:{batch_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data or {},
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=batch_lookup.store, require_transact=True
        ),
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Physical Verification & Dual-Control Stock Adjustments
# ---------------------------------------------------------------------------


def create_physical_verification_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "verification", PermissionAction.CREATE)],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="PhysicalVerificationCount",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        )
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([store.id])
        now = timezone.now()
        ver_num, _, _ = allocate_sequence_number("INV_VER", default_prefix="INVVER")
        ver = PhysicalVerificationCount.objects.create(
            verification_number=ver_num,
            hospital=store.hospital or actor.hospital,
            store=store,
            status=VerificationStatus.SCHEDULED if data.get("verification_type") == "scheduled" else VerificationStatus.IN_PROGRESS,
            counted_by=User.objects.filter(id=data.get("counted_by_id")).first() if data.get("counted_by_id") else actor.user,
            assigned_by=actor.user,
            verification_type=data.get("verification_type", "ad_hoc"),
            scheduled_for=data.get("scheduled_for"),
            baseline_at=now,
            notes=data.get("notes", ""),
        )
        lines_payload = data.get("lines") or []
        seen_batches: set[uuid.UUID] = set()
        for entry in lines_payload:
            bid = entry["stock_batch_id"]
            if bid in seen_batches:
                raise ValidationError({"lines": f"Duplicate stock_batch_id '{bid}' in verification sheet."})
            seen_batches.add(bid)
            batch = (
                StockBatch.objects.select_for_update()
                .filter(id=bid, store=store)
                .first()
            )
            if batch is None:
                raise NextCareApiError(
                    code="INVENTORY_BATCH_NOT_FOUND",
                    message=f"Stock batch '{bid}' was not found in store '{store.store_code}'.",
                    status_code=404,
                )
            counted_qty = entry["counted_quantity"]
            PhysicalVerificationLine.objects.create(
                verification=ver,
                inventory_item=batch.inventory_item,
                stock_batch=batch,
                system_quantity=batch.quantity_on_hand,
                expected_quantity=batch.quantity_on_hand,
                counted_quantity=counted_qty,
                variance_quantity=counted_qty - batch.quantity_on_hand,
                remarks=entry.get("remarks", ""),
            )
        if data.get("submit_immediately"):
            ver.status = VerificationStatus.SUBMITTED
            ver.submitted_at = now
            ver.save(update_fields=["status", "submitted_at", "updated_at"])

        _record_change(
            request,
            action="inventory.verification.created",
            resource_type="PhysicalVerificationCount",
            obj=ver,
            snapshot={
                "verification_number": ver.verification_number,
                "store_code": store.store_code,
                "line_count": len(seen_batches),
                "status": ver.status,
            },
        )
        from .serializers import PhysicalVerificationCountSerializer

        return 201, PhysicalVerificationCountSerializer(ver).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.verification.create",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


def activate_scheduled_verification_op(*, request, verification_id: uuid.UUID) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "verification", PermissionAction.UPDATE)], allowed_role_codes=("R-01", "R-13", "R-16"), audit_resource_type="PhysicalVerificationCount", audit_resource_id=verification_id)
    def _work():
        ver = PhysicalVerificationCount.objects.select_for_update().select_related("store").get(id=verification_id)
        assert_store_operator_access(request=request, actor=actor, store=ver.store, require_transact=True)
        if ver.status != VerificationStatus.SCHEDULED or ver.verification_type != "scheduled":
            raise NextCareApiError(code="VERIFICATION_NOT_SCHEDULED", message="Only a scheduled verification may be activated.", status_code=409)
        if ver.scheduled_for and timezone.now() < ver.scheduled_for:
            raise NextCareApiError(code="VERIFICATION_NOT_DUE", message="The scheduled verification cannot be activated before its scheduled time.", status_code=409)
        ver.status, ver.baseline_at = VerificationStatus.IN_PROGRESS, timezone.now()
        ver.save(update_fields=["status", "baseline_at", "updated_at"])
        _record_change(request, action="inventory.verification.activated", resource_type="PhysicalVerificationCount", obj=ver, snapshot={"scheduled_for": ver.scheduled_for.isoformat() if ver.scheduled_for else None})
        from .serializers import PhysicalVerificationCountSerializer
        return 200, PhysicalVerificationCountSerializer(ver).data
    return _execute_serialized_idempotent(scope="inventory.verification.activate", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data or {}, work_fn=_work)[:2]


def request_verification_recount_op(*, request, verification_id: uuid.UUID, reason: str) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "verification", PermissionAction.APPROVE)], allowed_role_codes=("R-01", "R-02", "R-13", "R-16"), audit_resource_type="PhysicalVerificationCount", audit_resource_id=verification_id)
    def _work():
        ver = PhysicalVerificationCount.objects.select_for_update().select_related("store").get(id=verification_id)
        assert_store_operator_access(request=request, actor=actor, store=ver.store, require_transact=True)
        if ver.counted_by_id == actor.user.id:
            raise PermissionDenied("Assigned counter cannot request their own recount.")
        if ver.status not in (VerificationStatus.SUBMITTED, VerificationStatus.UNDER_REVIEW):
            raise NextCareApiError(code="VERIFICATION_NOT_RECOUNTABLE", message="Only submitted verification sheets can be returned for recount.", status_code=409)
        ver.status, ver.recount_requested_at, ver.recount_reason = VerificationStatus.RECOUNT_REQUIRED, timezone.now(), reason
        ver.save(update_fields=["status", "recount_requested_at", "recount_reason", "updated_at"])
        _record_change(request, action="inventory.verification.recount_requested", resource_type="PhysicalVerificationCount", obj=ver, snapshot={"reason": reason})
        from .serializers import PhysicalVerificationCountSerializer
        return 200, PhysicalVerificationCountSerializer(ver).data
    return _execute_serialized_idempotent(scope="inventory.verification.recount.request", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data or {}, work_fn=_work)[:2]


def submit_physical_verification_op(*, request, verification_id: uuid.UUID, lines: list[dict[str, Any]], recount: bool = False) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "verification", PermissionAction.UPDATE)], allowed_role_codes=("R-01", "R-13", "R-16"), audit_resource_type="PhysicalVerificationCount", audit_resource_id=verification_id)
    def _work():
        ver = PhysicalVerificationCount.objects.select_for_update().select_related("store").get(id=verification_id)
        assert_store_operator_access(request=request, actor=actor, store=ver.store, require_transact=True)
        if ver.counted_by_id != actor.user.id:
            raise PermissionDenied("Only the assigned counter may submit this verification.")
        permitted = VerificationStatus.RECOUNT_REQUIRED if recount else VerificationStatus.IN_PROGRESS
        if ver.status != permitted:
            raise NextCareApiError(code="VERIFICATION_NOT_SUBMITTABLE", message="Verification is not in the required counting state.", status_code=409)
        by_batch = {str(x["stock_batch_id"]): x for x in lines}
        for line in PhysicalVerificationLine.objects.select_for_update().filter(verification=ver):
            if str(line.stock_batch_id) not in by_batch:
                continue
            payload = by_batch[str(line.stock_batch_id)]
            actual = payload["counted_quantity"]
            if recount:
                line.recount_quantity, line.recount_remarks = actual, payload.get("remarks", "")
            else:
                line.counted_quantity, line.remarks = actual, payload.get("remarks", "")
            delta = StockMovement.objects.filter(stock_batch_id=line.stock_batch_id, occurred_at__gt=ver.baseline_at, occurred_at__lte=timezone.now()).aggregate(total=Sum("quantity_delta"))["total"] or QTY_ZERO
            line.intervening_movement_quantity = delta
            line.expected_quantity = line.system_quantity + delta
            line.variance_quantity = actual - line.expected_quantity
            line.save()
        ver.status, ver.submitted_at = VerificationStatus.SUBMITTED, timezone.now()
        ver.save(update_fields=["status", "submitted_at", "updated_at"])
        _record_change(request, action="inventory.verification.recount_submitted" if recount else "inventory.verification.submitted", resource_type="PhysicalVerificationCount", obj=ver, snapshot={"baseline_at": ver.baseline_at.isoformat() if ver.baseline_at else None})
        from .serializers import PhysicalVerificationCountSerializer
        return 200, PhysicalVerificationCountSerializer(ver).data
    return _execute_serialized_idempotent(scope="inventory.verification.recount" if recount else "inventory.verification.submit", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data, work_fn=_work)[:2]


def review_physical_verification_op(*, request, verification_id: uuid.UUID, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(request, required_permissions=[("FR-INV", "verification", PermissionAction.APPROVE)], allowed_role_codes=("R-01", "R-02", "R-13", "R-16"), audit_resource_type="PhysicalVerificationCount", audit_resource_id=verification_id)
    def _work():
        ver = PhysicalVerificationCount.objects.select_for_update().prefetch_related("lines").select_related("store").get(id=verification_id)
        assert_store_operator_access(request=request, actor=actor, store=ver.store, require_transact=True)
        if ver.counted_by_id == actor.user.id:
            raise PermissionDenied("An assigned counter cannot independently review the same verification.")
        if ver.status not in (VerificationStatus.SUBMITTED, VerificationStatus.UNDER_REVIEW):
            raise NextCareApiError(code="VERIFICATION_NOT_REVIEWABLE", message="Verification is not ready for review.", status_code=409)
        now = timezone.now()
        if not data["approve"]:
            ver.status, ver.recount_requested_at, ver.recount_reason = VerificationStatus.RECOUNT_REQUIRED, now, data.get("notes", "")
        else:
            ver.reviewed_by, ver.reviewed_at = actor.user, now
            deltas = [
                (line, (line.recount_quantity if line.recount_quantity is not None else line.counted_quantity) - line.expected_quantity)
                for line in ver.lines.all()
            ]
            non_zero = [(line, delta) for line, delta in deltas if delta]
            pending_exists = StockAdjustmentRequest.objects.filter(
                verification=ver, status=AdjustmentStatus.PENDING_APPROVAL
            ).exists()
            if not non_zero and not pending_exists:
                ver.status, ver.completed_at = VerificationStatus.COMPLETED, now
            else:
                ver.status = VerificationStatus.ADJUSTMENTS_PENDING
                for line, delta in non_zero:
                    if StockAdjustmentRequest.objects.filter(
                        verification=ver,
                        stock_batch_id=line.stock_batch_id,
                        status=AdjustmentStatus.PENDING_APPROVAL,
                    ).exists():
                        continue
                    adj_num, _, _ = allocate_sequence_number("INV_ADJ", default_prefix="INVADJ")
                    adj = StockAdjustmentRequest.objects.create(
                        adjustment_number=adj_num,
                        hospital=ver.store.hospital or actor.hospital,
                        store=ver.store,
                        inventory_item=line.inventory_item,
                        stock_batch=line.stock_batch,
                        verification=ver,
                        adjustment_type=AdjustmentType.GAIN if delta > QTY_ZERO else AdjustmentType.LOSS,
                        quantity_delta=delta,
                        reason=f"{ver.verification_number}: {data.get('notes', '')}"[:255],
                        status=AdjustmentStatus.PENDING_APPROVAL,
                        requested_by=actor.user,
                    )
                    _record_change(request, action="inventory.adjustment.requested", resource_type="StockAdjustmentRequest", obj=adj, snapshot={"verification_id": str(ver.id), "batch_id": str(line.stock_batch_id), "quantity_delta": str(delta)})
        ver.save()
        _record_change(request, action="inventory.verification.reviewed", resource_type="PhysicalVerificationCount", obj=ver, snapshot={"status": ver.status})
        from .serializers import PhysicalVerificationCountSerializer
        return 200, PhysicalVerificationCountSerializer(ver).data
    return _execute_serialized_idempotent(scope="inventory.verification.review", actor=actor, raw_idempotency_key=request.headers.get("Idempotency-Key"), payload=request.data, work_fn=_work)[:2]


def request_stock_adjustment_op(*, request, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "adjustment", PermissionAction.CREATE)],
        allowed_role_codes=("R-01", "R-13", "R-16"),
        audit_resource_type="StockAdjustmentRequest",
    )
    store = Store.objects.filter(id=data["store_id"], is_active=True).first()
    if store is None:
        raise NextCareApiError(code="STORE_NOT_FOUND", message="Active store was not found.", status_code=404)
    if actor.role_code == "R-13":
        assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        )
    assert_store_operator_access(
        request=request, actor=actor, store=store, require_transact=True
    )
    batch = (
        StockBatch.objects.select_related("inventory_item")
        .filter(id=data["stock_batch_id"], store=store)
        .first()
    )
    if batch is None:
        raise NextCareApiError(code="INVENTORY_BATCH_NOT_FOUND", message="Stock batch was not found in store.", status_code=404)

    delta = data["quantity_delta"]
    adj_type = data["adjustment_type"]
    if adj_type == AdjustmentType.GAIN and delta <= QTY_ZERO:
        raise ValidationError({"quantity_delta": "Positive adjustment (gain) requires quantity_delta > 0."})
    if adj_type in (AdjustmentType.LOSS, AdjustmentType.WRITE_OFF) and delta >= QTY_ZERO:
        raise ValidationError({"quantity_delta": "Loss/write-off adjustment requires quantity_delta < 0."})

    verification = None
    if data.get("verification_id"):
        verification = PhysicalVerificationCount.objects.filter(
            id=data["verification_id"], store=store
        ).first()
        if verification is None:
            raise NextCareApiError(code="VERIFICATION_NOT_FOUND", message="Physical verification sheet was not found.", status_code=404)

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        adj_num, _, _ = allocate_sequence_number("INV_ADJ", default_prefix="INVADJ")
        adj = StockAdjustmentRequest.objects.create(
            adjustment_number=adj_num,
            hospital=store.hospital or actor.hospital,
            store=store,
            inventory_item=batch.inventory_item,
            stock_batch=batch,
            verification=verification,
            adjustment_type=adj_type,
            quantity_delta=delta,
            reason=data["reason"],
            status=AdjustmentStatus.PENDING_APPROVAL,
            requested_by=actor.user,
        )
        _record_change(
            request,
            action="inventory.adjustment.requested",
            resource_type="StockAdjustmentRequest",
            obj=adj,
            snapshot={
                "adjustment_number": adj.adjustment_number,
                "adjustment_type": adj_type,
                "quantity_delta": str(delta),
                "batch_id": str(batch.id),
            },
        )
        from .serializers import StockAdjustmentRequestSerializer

        return 201, StockAdjustmentRequestSerializer(adj).data

    status_code, body, _ = _execute_serialized_idempotent(
        scope="inventory.adjustment.request",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data,
        work_fn=_work,
        extra_replay_check=lambda: assert_store_operator_access(
            request=request, actor=actor, store=store, require_transact=True
        ),
    )
    return status_code, body


def decide_stock_adjustment_op(
    *, request, adjustment_id: uuid.UUID, decision: str, decision_notes: str = ""
) -> tuple[int, dict[str, Any]]:
    perm_act = PermissionAction.APPROVE if decision == "approve" else PermissionAction.REJECT
    actor = resolve_inventory_actor(
        request,
        required_permissions=[("FR-INV", "adjustment", perm_act)],
        allowed_role_codes=("R-01", "R-02", "R-13"),
        audit_resource_type="StockAdjustmentRequest",
        audit_resource_id=adjustment_id,
    )
    adj_lookup = (
        StockAdjustmentRequest.objects.select_related("store", "inventory_item", "stock_batch")
        .filter(id=adjustment_id)
        .first()
    )
    if adj_lookup is None:
        raise NextCareApiError(code="ADJUSTMENT_NOT_FOUND", message="Stock adjustment request was not found.", status_code=404)

    assert_store_operator_access(
        request=request,
        actor=actor,
        store=adj_lookup.store,
        require_transact=True,
        require_approve_adjustment=True,
    )
    if adj_lookup.requested_by_id == actor.user.id:
        raise PermissionDenied(
            "Dual-control enforcement: adjustment requester cannot approve or reject their own request."
        )

    raw_key = request.headers.get("Idempotency-Key")

    def _work() -> tuple[int, dict[str, Any]]:
        _lock_store_pair([adj_lookup.store_id])
        adj = (
            StockAdjustmentRequest.objects.select_for_update()
            .select_related("store", "inventory_item")
            .get(id=adjustment_id)
        )
        if adj.requested_by_id == actor.user.id:
            raise PermissionDenied("Dual-control enforcement: requester cannot decide own adjustment.")
        if adj.status != AdjustmentStatus.PENDING_APPROVAL:
            raise NextCareApiError(
                code="ADJUSTMENT_ALREADY_DECIDED",
                message=f"Adjustment '{adj.adjustment_number}' is already in status '{adj.status}'.",
                status_code=409,
            )

        now = timezone.now()
        correlation_id = getattr(request, "request_id", None) or uuid.uuid4()

        if decision == "reject":
            adj.status = AdjustmentStatus.REJECTED
            adj.approved_by = actor.user
            adj.decided_at = now
            adj.decision_notes = decision_notes
            adj.save(update_fields=["status", "approved_by", "decided_at", "decision_notes", "updated_at"])
            if adj.verification_id is not None:
                PhysicalVerificationCount.objects.filter(
                    id=adj.verification_id,
                    status=VerificationStatus.ADJUSTMENTS_PENDING,
                ).update(
                    status=VerificationStatus.RECOUNT_REQUIRED,
                    recount_requested_at=now,
                    recount_reason=(decision_notes or "Adjustment rejected; recount and resubmission required.")[:255],
                )
            _record_change(
                request,
                action="inventory.adjustment.rejected",
                resource_type="StockAdjustmentRequest",
                obj=adj,
                snapshot={"adjustment_number": adj.adjustment_number},
            )
            from .serializers import StockAdjustmentRequestSerializer

            return 200, StockAdjustmentRequestSerializer(adj).data

        batch = StockBatch.objects.select_for_update().get(id=adj.stock_batch_id)
        new_qoh = batch.quantity_on_hand + adj.quantity_delta
        if new_qoh < batch.reserved_quantity:
            raise NextCareApiError(
                code="ADJUSTMENT_BELOW_RESERVED_OR_ZERO",
                message=(
                    f"Adjustment would result in quantity_on_hand={new_qoh}, below "
                    f"reserved_quantity={batch.reserved_quantity}."
                ),
                status_code=409,
            )
        batch.quantity_on_hand = new_qoh
        batch.save(update_fields=["quantity_on_hand"])

        mov_type = (
            StockMovementType.ADJUSTMENT_GAIN
            if adj.quantity_delta > QTY_ZERO
            else StockMovementType.ADJUSTMENT_LOSS
        )
        mov = _record_batch_movement(
            batch=batch,
            store=adj.store,
            item=adj.inventory_item,
            movement_type=mov_type,
            quantity_delta=adj.quantity_delta,
            actor_user=actor.user,
            correlation_id=correlation_id,
            source_module="FR-INV",
            reference_type="StockAdjustmentRequest",
            reference_id=adj.id,
            reference_number=adj.adjustment_number,
            reason=adj.reason,
            occurred_at=now,
        )
        adj.status = AdjustmentStatus.APPROVED
        adj.approved_by = actor.user
        adj.decided_at = now
        adj.decision_notes = decision_notes
        adj.applied_movement = mov
        adj.save(
            update_fields=[
                "status",
                "approved_by",
                "decided_at",
                "decision_notes",
                "applied_movement",
                "updated_at",
            ]
        )
        if adj.verification_id is not None:
            remaining = StockAdjustmentRequest.objects.filter(
                verification_id=adj.verification_id, status=AdjustmentStatus.PENDING_APPROVAL
            ).exclude(id=adj.id).exists()
            if not remaining:
                PhysicalVerificationCount.objects.filter(
                    id=adj.verification_id, status=VerificationStatus.ADJUSTMENTS_PENDING
                ).update(status=VerificationStatus.COMPLETED, completed_at=now)

        _record_change(
            request,
            action="inventory.adjustment.approved",
            resource_type="StockAdjustmentRequest",
            obj=adj,
            snapshot={
                "adjustment_number": adj.adjustment_number,
                "movement_number": mov.movement_number,
                "quantity_delta": str(adj.quantity_delta),
            },
        )
        _emit_outbox_safe_commit(
            event_type="inventory.stock_adjusted.v1",
            aggregate_type="StockAdjustmentRequest",
            aggregate_id=adj.id,
            payload={
                "event_id": str(uuid.uuid4()),
                "adjustment_id": str(adj.id),
                "adjustment_number": adj.adjustment_number,
                "movement_id": str(mov.id),
                "store_id": str(adj.store_id),
                "inventory_item_id": str(adj.inventory_item_id),
                "quantity_delta": format(adj.quantity_delta, "f"),
                "occurred_at": now.isoformat(),
                "correlation_id": str(correlation_id),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        if adj.quantity_delta < QTY_ZERO:
            _maybe_emit_low_stock_alert(
                store=adj.store,
                item=adj.inventory_item,
                actor_user=actor.user,
                correlation_id=correlation_id,
                trigger_movement_number=mov.movement_number,
                occurred_at=now,
            )

        from .serializers import StockAdjustmentRequestSerializer

        return 200, StockAdjustmentRequestSerializer(adj).data

    def _replay_guard() -> None:
        assert_store_operator_access(
            request=request,
            actor=actor,
            store=adj_lookup.store,
            require_transact=True,
            require_approve_adjustment=True,
        )
        if adj_lookup.requested_by_id == actor.user.id:
            raise PermissionDenied("Dual-control enforcement: requester cannot decide own adjustment.")

    status_code, body, _ = _execute_serialized_idempotent(
        scope=f"inventory.adjustment.{decision}:{adjustment_id}",
        actor=actor,
        raw_idempotency_key=raw_key,
        payload=request.data or {},
        work_fn=_work,
        extra_replay_check=_replay_guard,
    )
    return status_code, body


# ---------------------------------------------------------------------------
# Alerts, Stock Valuation & 1:1 Ledger Reconciliation
# ---------------------------------------------------------------------------


def build_inventory_alerts(*, actor: InventoryActorContext, store_id: uuid.UUID | None = None, expiry_window_days: int = 30, category: str | None = None, alert_type: str | None = None) -> dict[str, Any]:
    today = _today_ist()
    horizon = today + timedelta(days=expiry_window_days)

    batch_qs = scope_store_queryset_for_actor(
        StockBatch.objects.select_related("store", "inventory_item").all(),
        actor=actor,
        store_field="store",
    )
    store_qs = scope_store_queryset_for_actor(
        Store.objects.filter(is_active=True),
        actor=actor,
        store_field="",
    )
    if store_id is not None:
        store_obj = Store.objects.filter(id=store_id).first()
        if store_obj is None:
            raise NextCareApiError(code="STORE_NOT_FOUND", message="Store was not found.", status_code=404)
        assert_store_operator_access(actor=actor, store=store_obj)
        batch_qs = batch_qs.filter(store=store_obj)
        store_qs = store_qs.filter(id=store_obj.id)

    if category:
        batch_qs = batch_qs.filter(inventory_item__category=category)

    expired_batches = []
    near_expiry_batches = []
    quarantined_batches = []
    avail_by_store_item: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {}

    for batch in batch_qs:
        key = (batch.store_id, batch.inventory_item_id)
        if batch.status == StockBatchStatus.QUARANTINED:
            quarantined_batches.append(
                {
                    "batch_id": str(batch.id),
                    "store_code": batch.store.store_code,
                    "item_code": batch.inventory_item.item_code,
                    "batch_number": batch.batch_number,
                    "quantity_on_hand": format(batch.quantity_on_hand, "f"),
                    "quarantine_reason": batch.quarantine_reason,
                }
            )
            continue
        if batch.quantity_on_hand <= QTY_ZERO or batch.status in (
            StockBatchStatus.DISPOSED,
            StockBatchStatus.BLOCKED,
        ):
            continue
        if batch.status == StockBatchStatus.EXPIRED or (
            batch.expiry_date is not None and batch.expiry_date < today
        ):
            expired_batches.append(
                {
                    "batch_id": str(batch.id),
                    "store_code": batch.store.store_code,
                    "item_code": batch.inventory_item.item_code,
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                    "quantity_on_hand": format(batch.quantity_on_hand, "f"),
                }
            )
            continue
        if batch.status == StockBatchStatus.AVAILABLE:
            avail_by_store_item[key] = avail_by_store_item.get(key, QTY_ZERO) + batch.available_quantity
            if batch.expiry_date is not None and today <= batch.expiry_date <= horizon:
                near_expiry_batches.append(
                    {
                        "batch_id": str(batch.id),
                        "store_code": batch.store.store_code,
                        "item_code": batch.inventory_item.item_code,
                        "batch_number": batch.batch_number,
                        "expiry_date": batch.expiry_date.isoformat(),
                        "available_quantity": format(batch.available_quantity, "f"),
                    }
                )

    stores_map = {s.id: s for s in store_qs}
    items_map = {it.id: it for it in InventoryItem.objects.filter(is_active=True)}
    low_stock_items = []
    maximum_breaches = []
    seen_pairs = set(avail_by_store_item.keys())
    for (sid, iid) in sorted(seen_pairs, key=lambda x: (str(x[0]), str(x[1]))):
        s_obj = stores_map.get(sid)
        it_obj = items_map.get(iid)
        if s_obj is None or it_obj is None:
            continue
        avail = avail_by_store_item[(sid, iid)]
        if it_obj.reorder_level > QTY_ZERO and avail <= it_obj.reorder_level:
            low_stock_items.append(
                {
                    "store_id": str(s_obj.id),
                    "store_code": s_obj.store_code,
                    "inventory_item_id": str(it_obj.id),
                    "item_code": it_obj.item_code,
                    "item_name": it_obj.item_name,
                    "available_quantity": format(avail, "f"),
                    "reorder_level": format(it_obj.reorder_level, "f"),
                }
            )
        if it_obj.maximum_level is not None and avail > it_obj.maximum_level:
            maximum_breaches.append(
                {
                    "store_id": str(s_obj.id),
                    "store_code": s_obj.store_code,
                    "inventory_item_id": str(it_obj.id),
                    "item_code": it_obj.item_code,
                    "available_quantity": format(avail, "f"),
                    "maximum_level": format(it_obj.maximum_level, "f"),
                }
            )

    return {
        "as_of_date": today.isoformat(),
        "expiry_window_days": expiry_window_days,
        "low_stock_items": low_stock_items,
        "maximum_level_breaches": maximum_breaches,
        "expired_batches": expired_batches,
        "near_expiry_batches": near_expiry_batches,
        "quarantined_batches": quarantined_batches,
    }


def build_stock_valuation(*, actor: InventoryActorContext | None = None, hospital: HospitalProfile | None = None, store_id: uuid.UUID | None = None, category: str | None = None) -> dict[str, Any]:
    if actor is not None:
        batch_qs = scope_store_queryset_for_actor(
            StockBatch.objects.select_related("store", "inventory_item").all(),
            actor=actor,
            store_field="store",
        )
    else:
        batch_qs = StockBatch.objects.select_related("store", "inventory_item").all()
        if hospital is not None:
            batch_qs = batch_qs.filter(store__hospital=hospital)
        else:
            raise PermissionDenied("Hospital scope is required for Inventory valuation.")
    if category:
        batch_qs = batch_qs.filter(inventory_item__category=category)

    if store_id is not None:
        store_obj = Store.objects.filter(id=store_id).first()
        if store_obj is None:
            raise NextCareApiError(code="STORE_NOT_FOUND", message="Store was not found.", status_code=404)
        if actor is not None:
            assert_store_operator_access(actor=actor, store=store_obj)
        batch_qs = batch_qs.filter(store=store_obj)

    total_qoh_val = Decimal("0.00")
    total_res_val = Decimal("0.00")
    total_avail_val = Decimal("0.00")
    by_store: dict[str, dict[str, Any]] = {}
    by_category: dict[str, Decimal] = {}

    for batch in batch_qs:
        qoh_val = _quantize_money(batch.quantity_on_hand * batch.unit_cost)
        res_val = _quantize_money(batch.reserved_quantity * batch.unit_cost)
        avail_val = _quantize_money(batch.available_quantity * batch.unit_cost)
        total_qoh_val += qoh_val
        total_res_val += res_val
        total_avail_val += avail_val

        scode = batch.store.store_code
        if scode not in by_store:
            by_store[scode] = {
                "store_id": str(batch.store_id),
                "store_code": scode,
                "store_name": batch.store.name,
                "total_value_inr": Decimal("0.00"),
                "reserved_value_inr": Decimal("0.00"),
                "available_value_inr": Decimal("0.00"),
            }
        by_store[scode]["total_value_inr"] += qoh_val
        by_store[scode]["reserved_value_inr"] += res_val
        by_store[scode]["available_value_inr"] += avail_val

        cat = batch.inventory_item.category
        by_category[cat] = by_category.get(cat, Decimal("0.00")) + qoh_val

    return {
        "currency": "INR",
        "total_stock_value_inr": format(total_qoh_val, "f"),
        "reserved_stock_value_inr": format(total_res_val, "f"),
        "available_stock_value_inr": format(total_avail_val, "f"),
        "by_store": [
            {
                **row,
                "total_value_inr": format(row["total_value_inr"], "f"),
                "reserved_value_inr": format(row["reserved_value_inr"], "f"),
                "available_value_inr": format(row["available_value_inr"], "f"),
            }
            for row in sorted(by_store.values(), key=lambda r: r["store_code"])
        ],
        "by_category": [
            {"category": k, "total_value_inr": format(v, "f")}
            for k, v in sorted(by_category.items())
        ],
    }


def reconcile_stock_ledger(*, actor: InventoryActorContext, store_id: uuid.UUID | None = None) -> dict[str, Any]:
    batch_qs = scope_store_queryset_for_actor(
        StockBatch.objects.select_related("store", "inventory_item").all(),
        actor=actor,
        store_field="store",
    )
    if store_id is not None:
        store_obj = Store.objects.filter(id=store_id).first()
        if store_obj is None:
            raise NextCareApiError(code="STORE_NOT_FOUND", message="Store was not found.", status_code=404)
        assert_store_operator_access(actor=actor, store=store_obj)
        batch_qs = batch_qs.filter(store=store_obj)

    batches = list(batch_qs.order_by("store__store_code", "inventory_item__item_code", "id"))
    mov_aggs = {
        row["stock_batch_id"]: row
        for row in StockMovement.objects.filter(stock_batch__in=batches)
        .values("stock_batch_id")
        .annotate(
            sum_qty=Sum("quantity_delta"),
            sum_res=Sum("reserved_delta"),
        )
    }

    matched = 0
    mismatched: list[dict[str, Any]] = []
    untracked_legacy: list[dict[str, Any]] = []

    for batch in batches:
        agg = mov_aggs.get(batch.id)
        if agg is None:
            untracked_legacy.append(
                {
                    "batch_id": str(batch.id),
                    "store_code": batch.store.store_code,
                    "item_code": batch.inventory_item.item_code,
                    "quantity_on_hand": format(batch.quantity_on_hand, "f"),
                }
            )
            continue
        ledger_qty = agg["sum_qty"] or QTY_ZERO
        ledger_res = agg["sum_res"] or QTY_ZERO
        if ledger_qty == batch.quantity_on_hand and ledger_res == batch.reserved_quantity:
            matched += 1
        else:
            mismatched.append(
                {
                    "batch_id": str(batch.id),
                    "store_code": batch.store.store_code,
                    "item_code": batch.inventory_item.item_code,
                    "batch_qoh": format(batch.quantity_on_hand, "f"),
                    "ledger_qoh": format(ledger_qty, "f"),
                    "batch_reserved": format(batch.reserved_quantity, "f"),
                    "ledger_reserved": format(ledger_res, "f"),
                }
            )

    return {
        "total_batches": len(batches),
        "matched_batches": matched,
        "mismatched_batches": mismatched,
        "untracked_legacy_batches": untracked_legacy,
        "is_reconciled": (len(mismatched) == 0 and len(untracked_legacy) == 0),
    }


def build_transfer_reconciliation(*, actor: InventoryActorContext, store_id: uuid.UUID | None = None) -> dict[str, Any]:
    qs = StockTransfer.objects.select_related("source_store", "destination_store", "inventory_item").filter(source_store__hospital=actor.hospital, destination_store__hospital=actor.hospital)
    if actor.hospital is None:
        raise PermissionDenied("An active hospital assignment is required for Inventory.")
    if actor.role_code == "R-13":
        assigned = StoreUserAssignment.objects.filter(user=actor.user, is_active=True, revoked_at__isnull=True, can_view=True).values_list("store_id", flat=True)
        qs = qs.filter(Q(source_store_id__in=assigned) | Q(destination_store_id__in=assigned))
    if store_id:
        store = Store.objects.filter(id=store_id).first()
        if store is None:
            raise NextCareApiError(code="STORE_NOT_FOUND", message="Store was not found.", status_code=404)
        assert_store_operator_access(actor=actor, store=store)
        qs = qs.filter(Q(source_store=store) | Q(destination_store=store))
    rows, transit_value, unresolved = [], Decimal("0.00"), Decimal("0.000")
    for transfer in qs:
        discrepancies = transfer.discrepancies.aggregate(open_qty=Sum("quantity", filter=Q(status=TransferDiscrepancyStatus.OPEN)))
        open_qty = discrepancies["open_qty"] or QTY_ZERO
        transit_qty = transfer.quantity - transfer.received_quantity - (transfer.discrepancies.aggregate(total=Sum("quantity"))["total"] or QTY_ZERO)
        transit_value += transit_qty * transfer.unit_cost
        unresolved += open_qty
        rows.append({"transfer_id": str(transfer.id), "transfer_number": transfer.transfer_number, "status": transfer.status, "dispatched_quantity": format(transfer.quantity, "f"), "received_quantity": format(transfer.received_quantity, "f"), "in_transit_quantity": format(transit_qty, "f"), "unresolved_discrepancy_quantity": format(open_qty, "f"), "unit_cost": format(transfer.unit_cost, "f")})
    return {"currency": "INR", "in_transit_value_inr": format(_quantize_money(transit_value), "f"), "unresolved_discrepancy_quantity": format(unresolved, "f"), "transfers": rows}


def inventory_dashboard_movements(*, actor, store_id=None, category=None, period_days=30):
    """Ledger entries in the same inclusive hospital-local calendar days as the trend."""
    today = _today_ist()
    start = datetime.combine(today - timedelta(days=period_days - 1), time.min, tzinfo=IST_ZONE)
    end = datetime.combine(today + timedelta(days=1), time.min, tzinfo=IST_ZONE)
    qs = scope_store_queryset_for_actor(
        StockMovement.objects.select_related("store", "inventory_item"),
        actor=actor, store_field="store",
    ).filter(occurred_at__gte=start, occurred_at__lt=end)
    if store_id:
        qs = qs.filter(store_id=store_id)
    if category:
        qs = qs.filter(inventory_item__category=category)
    return qs.order_by("-occurred_at", "-created_at", "-id")


def build_inventory_overview(*, actor: InventoryActorContext, store_id: uuid.UUID | None, category: str | None, period_days: int, detail: str | None = None, resources: set[str] | None = None) -> dict[str, Any]:
    """Current snapshots use store/category scope. Only ledger activity uses the period."""
    stores = scope_store_queryset_for_actor(Store.objects.all(), actor=actor, store_field="")
    if store_id:
        store = Store.objects.filter(id=store_id).first()
        if store is None:
            raise NextCareApiError(code="STORE_NOT_FOUND", message="Store was not found.", status_code=404)
        assert_store_operator_access(actor=actor, store=store)
        stores = stores.filter(id=store_id)
    batches = scope_store_queryset_for_actor(
        StockBatch.objects.select_related("store", "inventory_item"), actor=actor, store_field="store"
    ).filter(store_id__in=stores.values("id"))
    if category:
        batches = batches.filter(inventory_item__category=category)
    rows = list(batches)
    item_store = {}
    detail_rows = []
    expiry = {"expired": 0, "0_30_days": 0, "31_60_days": 0, "61_90_days": 0}
    today = _today_ist()
    for batch in rows:
        key = (batch.store_id, batch.inventory_item_id)
        available = batch.available_quantity if batch.status == StockBatchStatus.AVAILABLE else QTY_ZERO
        if key not in item_store:
            item_store[key] = [batch.inventory_item, QTY_ZERO]
        item_store[key][1] += available
        if batch.quantity_on_hand > QTY_ZERO and batch.expiry_date:
            days = (batch.expiry_date - today).days
            bucket = "expired" if days < 0 else "0_30_days" if days <= 30 else "31_60_days" if days <= 60 else "61_90_days" if days <= 90 else None
            if detail == f"expiry:{bucket}":
                detail_rows.append({"id": str(batch.id), "batch_number": batch.batch_number, "item_code": batch.inventory_item.item_code, "store_code": batch.store.store_code, "expiry_date": batch.expiry_date.isoformat()})
            if days < 0:
                expiry["expired"] += 1
            elif days <= 30:
                expiry["0_30_days"] += 1
            elif days <= 60:
                expiry["31_60_days"] += 1
            elif days <= 90:
                expiry["61_90_days"] += 1
    health = {"healthy": 0, "low_stock": 0, "out_of_stock": 0, "unclassified": 0}
    for (store_key, item_key), (item, available) in item_store.items():
        if available <= QTY_ZERO:
            state = "out_of_stock"
        elif item.reorder_level is None:
            state = "unclassified"
        elif available <= item.reorder_level:
            state = "low_stock"
        else:
            state = "healthy"
        health[state] += 1
        if detail == f"health:{state}":
            detail_rows.append({"id": f"{store_key}:{item_key}", "item_code": item.item_code, "item_name": item.item_name, "store_id": str(store_key), "available_quantity": format(available, "f"), "status": state})
    if detail == "active_items":
        seen = set()
        for batch in rows:
            if batch.inventory_item.is_active and batch.inventory_item_id not in seen:
                seen.add(batch.inventory_item_id)
                detail_rows.append({"id": str(batch.inventory_item_id), "item_code": batch.inventory_item.item_code, "item_name": batch.inventory_item.item_name})
    if detail == "valuation" or (detail and detail.startswith("category:")):
        for batch in rows:
            if detail.startswith("category:") and batch.inventory_item.category != detail.split(":", 1)[1]:
                continue
            detail_rows.append({"id": str(batch.id), "batch_number": batch.batch_number, "item_code": batch.inventory_item.item_code, "store_code": batch.store.store_code, "quantity_on_hand": format(batch.quantity_on_hand, "f"), "unit_cost": format(batch.unit_cost, "f")})
    valuation = build_stock_valuation(actor=actor, store_id=store_id, category=category) if resources is None or "valuation" in resources else None
    movements = inventory_dashboard_movements(actor=actor, store_id=store_id, category=category, period_days=period_days) if resources is None or "movement" in resources else []
    trend = {}
    for movement in movements:
        day = movement.occurred_at.astimezone(IST_ZONE).date().isoformat()
        trend[day] = trend.get(day, 0) + 1
    day_rows = []
    for offset in range(period_days):
        day = (today - timedelta(days=period_days - 1 - offset)).isoformat()
        day_rows.append({"date": day, "movement_count": trend.get(day, 0)})
    requests = DepartmentIssueRequest.objects.filter(store_id__in=stores.values("id"), status__in=[IssueRequestStatus.SUBMITTED, "approved", IssueRequestStatus.PARTIALLY_ISSUED])
    transfers = StockTransfer.objects.filter(source_store__hospital=actor.hospital, destination_store_id__in=stores.values("id"), status__in=[TransferStatus.DISPATCHED, TransferStatus.PARTIALLY_RECEIVED])
    adjustments = StockAdjustmentRequest.objects.filter(store_id__in=stores.values("id"), status=AdjustmentStatus.PENDING_APPROVAL)
    verifications = PhysicalVerificationCount.objects.filter(store_id__in=stores.values("id"), status__in=[VerificationStatus.SCHEDULED, VerificationStatus.IN_PROGRESS, VerificationStatus.SUBMITTED, VerificationStatus.RECOUNT_REQUIRED, VerificationStatus.UNDER_REVIEW])
    if category:
        requests = requests.filter(inventory_item__category=category)
        transfers = transfers.filter(inventory_item__category=category)
        adjustments = adjustments.filter(inventory_item__category=category)
        verifications = verifications.filter(lines__inventory_item__category=category).distinct()
    if detail and detail.startswith("movement-id:"):
        try:
            movement_id = uuid.UUID(detail.split(":", 1)[1])
        except ValueError as exc:
            raise ValidationError({"detail": "Invalid movement ID."}) from exc
        detail_rows = [{"id": str(m.id), "movement_number": m.movement_number, "movement_type": m.movement_type, "occurred_at": m.occurred_at.isoformat(), "quantity_delta": format(m.quantity_delta, "f")} for m in movements if m.id == movement_id]
    if detail and detail.startswith("movement:"):
        try:
            day = date.fromisoformat(detail.split(":", 1)[1])
        except ValueError as exc:
            raise ValidationError({"detail": "Invalid movement date."}) from exc
        detail_rows = [{"id": str(m.id), "movement_number": m.movement_number, "movement_type": m.movement_type, "occurred_at": m.occurred_at.isoformat()} for m in movements if m.occurred_at.astimezone(IST_ZONE).date() == day]
    if detail:
        queues = {
            "queue:requests": (requests, "request_number"),
            "queue:transfers": (transfers, "transfer_number"),
            "queue:adjustments": (adjustments, "adjustment_number"),
            "queue:verifications": (verifications, "verification_number"),
            "queue:quarantine": (batches.filter(status=StockBatchStatus.QUARANTINED), "batch_number"),
        }
        if detail in queues:
            qs, number = queues[detail]
            detail_rows = [{"id": str(obj.id), "record_number": getattr(obj, number), "status": obj.status} for obj in qs.order_by("id")]
        return {"detail": detail, "rows": detail_rows}
    return {
        "period_from": (today - timedelta(days=period_days - 1)).isoformat(),
        "period_to": today.isoformat(),
        "as_of": timezone.now().isoformat(), "period": f"{period_days}d", "currency": "INR",
        "kpis": {
            "stock_valuation_inr": valuation["total_stock_value_inr"] if valuation else None,
            "active_items": len({b.inventory_item_id for b in rows if b.inventory_item.is_active}),
            "low_stock_items": health["low_stock"], "out_of_stock_items": health["out_of_stock"],
            "expiring_batches": expiry["0_30_days"], "expired_batches": expiry["expired"],
            "incomplete_cost_batches": sum(b.unit_cost is None for b in rows),
        },
        "stock_movement_trend": day_rows if resources is None or "movement" in resources else None,
        "category_valuation": [{"category": r["category"], "value_inr": r["total_value_inr"]} for r in valuation["by_category"]] if valuation else None,
        "store_valuation": valuation["by_store"] if valuation else None,
        "stock_health": health, "expiry_distribution": expiry,
        "action_queue": {
            "pending_stock_requests": requests.count() if resources is None or "issue_request" in resources else None, "transfers_awaiting_receipt": transfers.count() if resources is None or "stock" in resources else None,
            "adjustments_awaiting_approval": adjustments.count() if resources is None or "adjustment" in resources else None, "pending_verifications": verifications.count() if resources is None or "verification" in resources else None,
            "quarantined_batches": batches.filter(status=StockBatchStatus.QUARANTINED).count(),
        },
    }
