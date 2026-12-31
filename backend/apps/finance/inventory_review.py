"""Read-only FR-INV diagnostics. A delivery receipt is never proof of GL posting."""

from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.utils import timezone

from apps.integration.models import IntegrationOutbox
from apps.inventory.models import StockMovement, StockMovementType

from .models import FinancePostingMapping, FinancialPeriod, FinancialPeriodStatus

EVENTS = {
    "inventory.stock_consumed.v1": ("stock_consumed", StockMovementType.CONSUMPTION),
    "inventory.stock_disposed.v1": ("stock_disposed", StockMovementType.DISPOSAL),
}


def _positive(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError
    amount = Decimal(value)
    if not amount.is_finite() or amount <= 0:
        raise ValueError
    return amount


def inspect_event(event, hospital_id, movements, mapping, periods):
    """Validate source facts without inferring recognition dates or accounting policy."""
    component, kind = EVENTS[event.event_type]
    payload = event.payload
    if (
        event.schema_version != 1
        or event.aggregate_type != "StockMovement"
        or not isinstance(payload, dict)
    ):
        return "UNSUPPORTED_CONTRACT"
    if not all(
        payload.get(k)
        for k in ("hospital_id", "store_id", "total_value_inr", "default_gl_policy")
    ):
        return "INCOMPLETE_SOURCE"
    try:
        if (
            UUID(str(payload["hospital_id"])) != hospital_id
            or UUID(str(payload["event_id"])) != event.event_id
            or UUID(str(payload["correlation_id"])) != event.correlation_id
        ):
            return "SOURCE_MISMATCH"
        store_id = UUID(str(payload["store_id"]))
        consumed = component == "stock_consumed"
        raw = payload["movement_ids"] if consumed else [payload["movement_id"]]
        if not isinstance(raw, list) or not raw:
            return "INVALID_SOURCE"
        ids = [UUID(str(value)) for value in raw]
        amount = _positive(payload["total_value_inr"])
        quantity = _positive(payload["quantity" if consumed else "quantity_disposed"])
    except (KeyError, ValueError, InvalidOperation):
        return "INVALID_SOURCE"
    if ids[0] != event.aggregate_id or len(set(ids)) != len(ids):
        return "SOURCE_MISMATCH"
    rows = [movements.get(key) for key in ids]
    if any(
        not m
        or m.hospital_id != hospital_id
        or m.store_id != store_id
        or m.movement_type != kind
        or m.correlation_id != event.correlation_id
        or m.quantity_delta >= 0
        or m.inventory_item_id != rows[0].inventory_item_id
        for m in rows
    ):
        return "SOURCE_MISMATCH"
    if (
        sum(abs(m.total_value) for m in rows) != amount
        or sum(-m.quantity_delta for m in rows) != quantity
    ):
        return "VALUE_MISMATCH"
    policy = payload["default_gl_policy"]
    keys = (
        ("stock_asset_account", "consumption_expense_account")
        if consumed
        else ("debit_account", "credit_account")
    )
    if not isinstance(policy, dict) or not all(
        isinstance(policy.get(k), str) and policy[k].strip() for k in keys
    ):
        return "INVALID_SYMBOLS"
    if (
        not mapping
        or not mapping.is_active
        or mapping.hospital_id != hospital_id
        or mapping.source_system != "FR-INV"
        or mapping.component != component
        or mapping.debit_account_id == mapping.credit_account_id
        or any(
            a.hospital_id != hospital_id or not a.is_active or not a.is_postable
            for a in (mapping.debit_account, mapping.credit_account)
        )
    ):
        return "FINANCE_CONFIGURATION_REQUIRED"
    # Show coverage on the event date only. Recognition timing belongs to Finance.
    day = timezone.localdate(event.occurred_at)
    if sum(start <= day <= end for start, end in periods) != 1:
        return "EVENT_DATE_PERIOD_UNAVAILABLE"
    return "POLICY_AND_JOURNAL_REVIEW_REQUIRED"


def inventory_review(hospital_id, offset=0, limit=25):
    hospital_id = UUID(str(hospital_id))
    scoped = StockMovement.objects.filter(
        hospital_id=hospital_id, store__hospital_id=hospital_id
    )
    events = list(
        IntegrationOutbox.objects.filter(
            event_type__in=EVENTS,
            aggregate_type="StockMovement",
            aggregate_id__in=scoped.values("pk"),
        ).order_by("-occurred_at", "-pk")[offset : offset + limit + 1]
    )
    movements = scoped.filter(
        correlation_id__in={e.correlation_id for e in events}
    ).in_bulk()
    mappings = {
        m.component: m
        for m in FinancePostingMapping.objects.filter(
            hospital_id=hospital_id,
            source_system="FR-INV",
        ).select_related("debit_account", "credit_account")
    }
    periods = list(
        FinancialPeriod.objects.filter(
            hospital_id=hospital_id,
            status=FinancialPeriodStatus.OPEN,
        ).values_list("starts_on", "ends_on")
    )
    rows = []
    for event in events[:limit]:
        component = EVENTS[event.event_type][0]
        rows.append(
            {
                "event_id": str(event.event_id),
                "component": component,
                "movement_id": str(event.aggregate_id),
                "delivery": event.status,
                "attempts": event.attempt_count,
                "last_error": event.last_error_code,
                "review": inspect_event(
                    event, hospital_id, movements, mappings.get(component), periods
                ),
            }
        )
    return {"rows": rows, "has_more": len(events) > limit}
