from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.db import transaction
from django.db.models import Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.common.audit import record_audit_event

from .models import (
    FinanceTaxConfiguration,
    FinanceTaxDirection,
    FinanceTaxTransaction,
)

ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def resolve_approved_tax_configuration(
    *,
    hospital_id,
    tax_code: str,
    on_date: date | None = None,
) -> FinanceTaxConfiguration:
    """Resolve an active, hospital-approved tax configuration or fail closed."""
    clean_code = (tax_code or "").strip()
    if not clean_code:
        raise ValidationError({"tax_code": "tax_code is required; missing tax config is not treated as zero tax."})
    target_date = on_date or timezone.localdate()
    cfg = (
        FinanceTaxConfiguration.objects.filter(
            hospital_id=hospital_id,
            tax_code=clean_code,
            is_active=True,
            effective_from__lte=target_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_date))
        .order_by("-effective_from")
        .first()
    )
    if cfg is None:
        raise ValidationError(
            {"tax_code": f"No active tax configuration found for '{clean_code}' on {target_date.isoformat()}."}
        )
    if not cfg.is_hospital_approved:
        raise ValidationError(
            {"tax_code": f"Tax configuration '{clean_code}' is pending hospital owner/Finance approval."}
        )
    return cfg


def calculate_tax_amount(
    *,
    hospital_id,
    tax_code: str,
    taxable_amount: Decimal,
    on_date: date | None = None,
) -> dict[str, Any]:
    """Calculate tax using an approved configuration; fails closed when unapproved/missing."""
    if taxable_amount < ZERO:
        raise ValidationError({"taxable_amount": "taxable_amount cannot be negative."})
    cfg = resolve_approved_tax_configuration(
        hospital_id=hospital_id, tax_code=tax_code, on_date=on_date
    )
    tax_amt = _q2((Decimal(taxable_amount) * Decimal(cfg.rate_percent)) / Decimal("100"))
    return {
        "tax_config_id": str(cfg.id),
        "tax_code": cfg.tax_code,
        "tax_category": cfg.tax_category,
        "rate_percent": str(cfg.rate_percent),
        "taxable_amount": str(_q2(taxable_amount)),
        "tax_amount": str(tax_amt),
        "total_with_tax": str(_q2(Decimal(taxable_amount) + tax_amt)),
        "is_hospital_approved": True,
    }


@transaction.atomic
def approve_tax_configuration(
    *,
    hospital_id,
    config_id,
    actor,
    request=None,
) -> FinanceTaxConfiguration:
    cfg = (
        FinanceTaxConfiguration.objects.select_for_update()
        .filter(id=config_id, hospital_id=hospital_id)
        .first()
    )
    if cfg is None:
        raise NotFound("Tax configuration was not found.")
    if cfg.created_by_id and str(cfg.created_by_id) == str(actor.id):
        raise ValidationError({"approver": "Maker-checker separation prevents approving your own tax configuration."})
    if cfg.is_hospital_approved:
        return cfg
    cfg.is_hospital_approved = True
    cfg.approved_by_id = actor.id
    cfg.approved_at = timezone.now()
    cfg.updated_by_id = actor.id
    cfg.save(update_fields=["is_hospital_approved", "approved_by_id", "approved_at", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.tax_config.approved",
        module_code="FR-FIN",
        resource_type="FinanceTaxConfiguration",
        resource_id=cfg.id,
        after_snapshot={"tax_code": cfg.tax_code, "rate_percent": str(cfg.rate_percent)},
    )
    return cfg


def build_statutory_tax_summary(
    *,
    hospital_id,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    out_field = DecimalField(max_digits=18, decimal_places=2)
    tx_qs = FinanceTaxTransaction.objects.filter(
        hospital_id=hospital_id,
        transaction_date__gte=start_date,
        transaction_date__lte=end_date,
    )
    out_agg = tx_qs.filter(direction=FinanceTaxDirection.OUTPUT).aggregate(
        cnt=Count("id"),
        taxable=Coalesce(Sum("taxable_amount"), ZERO, output_field=out_field),
        tax=Coalesce(Sum("tax_amount"), ZERO, output_field=out_field),
    )
    in_agg = tx_qs.filter(direction=FinanceTaxDirection.INPUT).aggregate(
        cnt=Count("id"),
        taxable=Coalesce(Sum("taxable_amount"), ZERO, output_field=out_field),
        tax=Coalesce(Sum("tax_amount"), ZERO, output_field=out_field),
    )
    unapproved_count = FinanceTaxConfiguration.objects.filter(
        hospital_id=hospital_id, is_active=True, is_hospital_approved=False
    ).count()
    output_tax = _q2(out_agg["tax"])
    input_tax = _q2(in_agg["tax"])
    return {
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "output_tax": {
            "count": int(out_agg["cnt"]),
            "taxable_amount_inr": str(_q2(out_agg["taxable"])),
            "tax_amount_inr": str(output_tax),
        },
        "input_tax": {
            "count": int(in_agg["cnt"]),
            "taxable_amount_inr": str(_q2(in_agg["taxable"])),
            "tax_amount_inr": str(input_tax),
        },
        "net_statutory_payable_inr": str(_q2(output_tax - input_tax)),
        "unapproved_active_tax_configs_count": unapproved_count,
        "policy_note": "Only hospital-approved FinanceTaxConfiguration entries may be used for tax calculation.",
    }
