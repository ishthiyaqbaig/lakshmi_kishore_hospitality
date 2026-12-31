"""Materialize only explicitly authorized occupancy units through the IPD charge ledger."""
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.beds.models import BedAllocation
from apps.common.audit import record_audit_event
from apps.iam.models import PermissionAction
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.ipd.models import Admission, AdmissionChargeRecord
from apps.ipd.services import record_inpatient_charge_internal

from .access import hospital_id_for_grant
from .policy import terms


@transaction.atomic
def generate(admission_id, hospital, day, grant, request=None):
    admission = Admission.objects.select_for_update().get(pk=admission_id, hospital_id=hospital,
        patient__hospital_id=hospital, cancelled_at=None)
    actor = grant.user_role.user
    if (not active_grants_for_user(actor).filter(pk=grant.pk, workspace__slug="billing",
            user_role__role__code="R-10").exists() or hospital_id_for_grant(grant) != hospital
            or not all(has_scoped_permission(actor, grant, module_code=module, resource_code="charge",
                action=PermissionAction.CREATE, department_id=admission.department_id) for module in ("FR-BIL", "FR-IPD"))):
        raise PermissionDenied("Current Billing and IPD charge authority required.")
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = start + timedelta(days=1)
    if start >= timezone.now():
        raise ValidationError("Future occupancy cannot be billed.")
    periods = list(BedAllocation.objects.select_for_update().filter(hospital_id=hospital,
        admission_id=admission.pk, patient_id=admission.patient_id, allocated_at__lt=end,
        allocation_status__in=["released", "transferred_out", "active"])
        .filter(Q(released_at__gt=start) | Q(released_at=None)).order_by("allocated_at", "pk"))
    if not periods:
        raise ValidationError("No occupancy on that day.")
    existing = AdmissionChargeRecord.objects.filter(admission=admission, charge_type="bed_daily",
                                                     is_reversed=False, charge_date=day)
    prior = start
    unmatched = list(existing.select_for_update())
    planned = []
    result = []
    for bed in periods:
        left, right = max(start, bed.allocated_at), min(end, bed.released_at or end)
        service = bed.bed.daily_charge_service
        if (not service or not service.is_active or left < prior or right > timezone.now() or right <= left
                or service.department_id is None or service.department.hospital_id != hospital
                or (bed.released_at is None) != (bed.allocation_status == "active")):
            raise ValidationError("Reconcile incomplete or overlapping occupancy and service ownership.")
        prior = right
        if left == start and right == end and len(periods) == 1:
            rule = terms(hospital, "daily_beds", service.service_code)
            if (rule.get("basis") != "completed_calendar_day"
                    or not rule.get("from", "") <= day.isoformat() <= rule.get("until", "")):
                raise ValidationError("Effective daily pricing authority required.")
        else:
            rule = terms(hospital, "occupancy", f"{bed.pk}/{day}")
            if (rule.get("allocation") != str(bed.pk) or rule.get("service") != service.service_code
                    or rule.get("day") != day.isoformat() or rule.get("start") != left.isoformat()
                    or rule.get("end") != right.isoformat() or not rule.get("reason")):
                raise ValidationError(f"Release the exact units for {bed.pk}/{day}, {left.isoformat()} to {right.isoformat()}.")
        if request is None and (rule.get("automatic") is not True or rule.get("grant") != str(grant.pk)):
            raise PermissionDenied("No scheduled charge authority for this interval.")
        quantity = serializers.DecimalField(max_digits=12, decimal_places=3,
            min_value=Decimal("0.001")).run_validation(rule.get("quantity"))
        matching = [item for item in unmatched if item.bed_id == bed.bed_id and item.service_id == service.pk
                    and item.quantity == quantity]
        if matching:
            unmatched.remove(matching[0])
        else:
            planned.append((bed, service, rule, quantity, left, right))
    if unmatched:
        raise ValidationError("Existing bed charges conflict with released occupancy. Review original charges before recovery.")
    for bed, service, rule, quantity, left, right in planned:
        key = f"ipd-bed:{day}" if not result and not existing.exists() else f"ipd-bed:{day}:{bed.pk}"
        from apps.administration.models import Tariff

        payer = (admission.insurance_payer_category or "SELF_PAY").strip() or "SELF_PAY"
        rates = Tariff.objects.filter(service=service, payer_category=payer, is_active=True)
        if "tariff_at" in rule:
            performed = serializers.DateTimeField().run_validation(rule["tariff_at"])
            if not left <= performed < right:
                raise ValidationError("Released tariff timestamp falls outside occupancy.")
            rates = rates.filter(effective_from__lte=performed).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gt=performed))
        else:
            # Without an explicit instant the tariff must be identical throughout occupancy.
            performed = left
            rates = rates.filter(effective_from__lt=right).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gt=left))
        candidates = list(rates.select_for_update()[:2])
        if (len(candidates) != 1 or candidates[0].effective_from > performed
                or ("tariff_at" not in rule and candidates[0].effective_to
                    and candidates[0].effective_to < right)):
            raise ValidationError("Resolve tariff coverage for this occupancy interval before recovery.")
        trace = record_inpatient_charge_internal(admission=admission, charge_type="bed_daily", charge_date=day,
            performed_at=performed,
            charge_key=key, service=service, bed=bed.bed, quantity=quantity, discount_amount=Decimal("0.00"),
            description=service.name, actor_user=actor, correlation_id=uuid.uuid4())
        record_audit_event(request=request, actor_user=actor, action="billing.occupancy.generated",
            module_code="FR-BIL", resource_type="AdmissionChargeRecord", resource_id=trace.pk,
            after_snapshot={"tariff_at": performed.isoformat(), "tariff": str(candidates[0].pk),
                            "approval": rule["approval"], "allocation": str(bed.pk), "quantity": str(quantity),
                            "start": left.isoformat(), "end": right.isoformat(), "automatic": request is None})
        result.append(str(trace.pk))
    return result
