import uuid
from datetime import date

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.beds.models import BedAllocation
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import Admission, AdmissionChargeRecord
from apps.nursing.models import NursingCareTask

from .access import request_hospital_id
from .services import consume_billing_charge_requested_event


def nursing_binding_valid(spec, completed_at):
    if not isinstance(spec, dict) or spec.get("approved") is not True:
        return False
    if any(not isinstance(spec.get(k), str) or not spec[k].strip() for k in ("approval", "service")):
        return False
    try:
        start, end = date.fromisoformat(spec["from"]), date.fromisoformat(spec["until"])
    except (KeyError, TypeError, ValueError):
        return False
    return start <= timezone.localdate(completed_at) <= end


def nursing_event(hospital, admission, task, spec):
    module, key, performed = "FR-NUR", task.pk, task.completed_at
    identity = uuid.uuid5(uuid.NAMESPACE_URL, f"billing:{hospital}:{module}:{key}")
    payload = {
        "event_id": str(identity), "source_module": module, "source_record_id": str(key),
        "charge_key": "clinical-service", "patient_id": str(admission.patient_id),
        "encounter_id": str(admission.encounter_id), "admission_id": str(admission.pk),
        "service_code": spec.get("service"), "description": spec.get("service"),
        "quantity": spec.get("quantity"), "unit_price": None, "discount_amount": "0.00",
        "tax_code": None, "performed_at": performed.isoformat(),
        "ordered_by_user_id": spec.get("ordered_by_user_id"), "approved_by_user_id": None,
        "idempotency_key": str(identity), "correlation_id": str(identity),
    }
    return payload


def discover(hospital, admission_id=None):
    from .models import BillingChargeRequest

    found = {}
    admissions = Admission.objects.filter(hospital_id=hospital, patient__hospital_id=hospital,
                                          cancelled_at=None)
    if admission_id:
        admissions = admissions.filter(pk=admission_id)
    existing = BillingChargeRequest.objects.filter(hospital_id=hospital, admission_id__isnull=False)
    bed_keys = set(existing.filter(source_module="FR-IPD").values_list("admission_id", "charge_key"))
    for trace in AdmissionChargeRecord.objects.filter(admission__in=admissions, charge_type="bed_daily", is_reversed=False):
        if (trace.admission_id, trace.charge_key) in bed_keys:
            continue
        candidates = BedAllocation.objects.filter(
            admission_id=trace.admission_id, hospital_id=hospital, patient_id=trace.patient_id,
            bed_id=trace.bed_id, allocation_status__in=["released", "transferred_out", "active"],
            allocated_at__date__lte=trace.charge_date,
        ).filter(Q(released_at__isnull=True) | Q(released_at__date__gte=trace.charge_date))
        ids = list(candidates.values_list("pk", flat=True)[:2])
        if len(ids) > 1:
            ids = [key for key in ids if trace.charge_key.endswith(":" + str(key))]
        if len(ids) == 1:
            found["bed/" + str(trace.pk)] = {
                "approved": True, "kind": "bed", "charge_key": trace.charge_key,
                "source_id": str(ids[0]), "admission_id": str(trace.admission_id),
                "service": trace.service_code, "quantity": str(trace.quantity),
            }
    bindings = settings.BILLING_POLICY.get(str(hospital), {}).get("nursing_tasks", {})
    if not isinstance(bindings, dict):
        raise ValidationError("Invalid nursing charge configuration.")
    if bindings:
        billed = existing.filter(source_module="FR-NUR").values("source_record_id")
        tasks = NursingCareTask.objects.filter(admission__in=admissions, status="completed",
            completed_at__lte=timezone.now(), completed_by__isnull=False, title__in=list(bindings)).exclude(pk__in=billed)
        for task in tasks:
            spec = bindings[task.title]
            if nursing_binding_valid(spec, task.completed_at):
                found["nursing/" + str(task.pk)] = {
                    "service": spec.get("service"), "quantity": spec.get("quantity"),
                    "approved": True, "kind": "nursing", "ordered_by_user_id": spec.get("ordered_by_user_id"),
                    "source_id": str(task.pk), "admission_id": str(task.admission_id),
                }
    return found


def missing_episode_charges(invoice, lock):
    from .models import BillingChargeRequest

    if not invoice.admission_id:
        return False
    if lock:
        Admission.objects.select_for_update().get(pk=invoice.admission_id, hospital_id=invoice.hospital_id)
    pending = BillingChargeRequest.objects.filter(
        hospital_id=invoice.hospital_id, patient_id=invoice.patient_id, is_reversed=False,
        status__in=["pending", "on_hold_tariff"],
    ).filter(Q(admission_id=invoice.admission_id) |
             Q(admission_id=None, encounter_id=invoice.encounter_id, encounter_id__isnull=False))
    if pending.exists() or discover(invoice.hospital_id, invoice.admission_id):
        return True
    imported = BillingChargeRequest.objects.filter(hospital_id=invoice.hospital_id,
        admission_id=invoice.admission_id, source_module="FR-IPD").values("charge_key")
    return AdmissionChargeRecord.objects.filter(admission_id=invoice.admission_id, is_reversed=False,
        patient_id=invoice.patient_id).exclude(charge_key__in=imported).exists()


class ClinicalSources(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    permission_map = {
        "GET": [("FR-BIL", "charge", PermissionAction.VIEW)],
        "HEAD": [("FR-BIL", "charge", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "charge", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingChargeRequest"

    def sources(self, request):
        hospital = request_hospital_id(request)
        return {**settings.BILLING_CLINICAL_SOURCES.get(str(hospital), {}), **discover(hospital)}

    def get(self, request):
        rows = [{"reference": ref, "service": row.get("service"), "kind": row.get("kind"),
                 "quantity": row.get("quantity"), "source_id": row.get("source_id")}
                for ref, row in self.sources(request).items()
                if isinstance(row, dict) and row.get("approved") is True]
        record_audit_event(
            request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.clinical.sources_viewed", outcome=AuditOutcome.SUCCESS,
            resource_type="HospitalProfile", resource_id=request_hospital_id(request),
        )
        return api_success(rows, request=request)

    @transaction.atomic
    def post(self, request):
        hospital = request_hospital_id(request)
        ref = request.data.get("reference")
        if request.data.get("synchronize") is True:
            sources = discover(hospital)
            results = []
            for name, row in list(sources.items())[:50]:
                try:
                    with transaction.atomic():
                        results.append(self.import_source(request, hospital, name, row).data)
                except ValidationError as exc:
                    results.append({"data": {"accepted": False, "reason": str(exc.detail), "reference": name}})
            return api_success({"processed": results, "remaining": max(0, len(sources) - 50)}, request=request)
        spec = self.sources(request).get(ref) if isinstance(ref, str) else None
        return self.import_source(request, hospital, ref, spec)

    def import_source(self, request, hospital, ref, spec):
        if not isinstance(spec, dict) or spec.get("approved") is not True:
            raise ValidationError("Select an approved clinical charge.")
        try:
            key = uuid.UUID(spec["source_id"])
            admission_id = uuid.UUID(spec["admission_id"])
        except (ValueError, TypeError, AttributeError, KeyError):
            raise ValidationError("Clinical source identifiers are invalid.") from None
        admission = Admission.objects.select_for_update().filter(
            pk=admission_id, hospital_id=hospital, patient__hospital_id=hospital,
            cancelled_at__isnull=True,
        ).first()
        if not admission:
            raise ValidationError("Admission unavailable.")
        if spec.get("kind") == "nursing":
            task = NursingCareTask.objects.select_for_update().filter(
                pk=key, admission=admission, care_plan__admission=admission,
                care_plan__patient_id=admission.patient_id, care_plan__encounter_id=admission.encounter_id,
                status="completed", completed_by__isnull=False,
                completed_at__lte=timezone.now(),
            ).first()
            if not task:
                raise ValidationError("A completed nursing task is required.")
        elif spec.get("kind") == "bed":
            beds = BedAllocation.objects.select_for_update().filter(
                hospital_id=hospital, patient_id=admission.patient_id,
            )
            bed = beds.filter(pk=key, admission_id=admission.pk,
                              allocation_status__in=["released", "transferred_out", "active"]).first()
            end = bed.released_at if bed and bed.released_at else timezone.now()
            if (not bed or not bed.allocated_at or bed.allocated_at >= end or end > timezone.now()
                    or (bed.allocation_status == "active") != (bed.released_at is None)):
                raise ValidationError("A closed occupancy interval is required.")
            from django.db.models import Q

            if beds.exclude(pk=key).exclude(allocation_status__in=["cancelled", "reserved"]).filter(
                Q(released_at__gt=bed.allocated_at) | Q(released_at__isnull=True),
                allocated_at__lt=end,
            ).exists():
                raise ValidationError("Resolve overlapping occupancy before billing.")
            trace = AdmissionChargeRecord.objects.select_for_update().filter(
                is_reversed=False, admission=admission, patient_id=admission.patient_id, bed_id=bed.bed_id,
                charge_type="bed_daily", service_code=spec.get("service"),
                charge_date__gte=timezone.localdate(bed.allocated_at),
                charge_date__lte=timezone.localdate(end),
                charge_key=spec.get("charge_key"),
            ).first()
            if not trace:
                raise ValidationError("Select an existing IPD daily bed charge within this stay.")
            event = IntegrationOutbox.objects.filter(
                event_id=trace.outbox_event_id, aggregate_id=admission.pk,
                event_type="billing.charge_requested.v1",
            ).first()
            if not event or not isinstance(event.payload, dict) or event.payload.get("source_module") != "FR-IPD" or (
                event.payload.get("charge_key") != trace.charge_key
                or event.payload.get("admission_id") != str(admission.pk)
                or event.payload.get("patient_id") != str(admission.patient_id)
                or event.payload.get("service_code") != trace.service_code
            ):
                raise ValidationError("IPD event does not match the occupancy charge.")
            return self.consume(request, event.payload, hospital, ref, key)
        else:
            raise ValidationError("Unsupported clinical source.")
        payload = nursing_event(hospital, admission, task, spec)
        return self.consume(request, payload, hospital, ref, key)

    def consume(self, request, payload, hospital, ref, key):
        result = consume_billing_charge_requested_event(payload)
        charge = result.charge_request
        if result.status == "rejected":
            return api_success({"accepted": False, "reason": result.reason_code}, request=request)
        if not charge or charge.hospital_id != hospital or charge.is_reversed:
            raise ValidationError("The clinical charge could not be reconciled.")
        record_audit_event(request=request, actor_user=request.user, action="billing.clinical.import",
                           module_code="FR-BIL", resource_type="BillingChargeRequest",
                           resource_id=charge.pk, outcome=AuditOutcome.SUCCESS,
                           after_snapshot={"source": str(key), "reference": ref})
        return api_success({"accepted": True, "id": str(charge.pk)}, request=request)


class DailyCharges(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "charge", PermissionAction.CREATE),
                            ("FR-IPD", "charge", PermissionAction.CREATE)]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @transaction.atomic
    def post(self, request, invoice_id):
        from datetime import timedelta

        from django.shortcuts import get_object_or_404
        from rest_framework import serializers

        from apps.ipd.serializers import DailyBedChargeCreateSerializer
        from apps.ipd.services import post_daily_bed_charge

        from .models import Invoice
        from .policy import terms

        hospital = request_hospital_id(request)
        invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=invoice_id, hospital_id=hospital,
                                    status="draft", admission_id__isnull=False)
        admission = get_object_or_404(Admission.objects.select_for_update(), pk=invoice.admission_id,
                                       hospital_id=hospital, patient_id=invoice.patient_id)
        if request.data.get("recover_from"):
            from .occupancy import generate

            first = serializers.DateField().run_validation(request.data["recover_from"])
            last = serializers.DateField().run_validation(request.data.get("through"))
            if first > last or (last-first).days >= 31 or last > timezone.localdate():
                raise ValidationError("Choose at most 31 elapsed days.")
            results = []
            while first <= last:
                try:
                    rows = generate(admission.pk, hospital, first, request.active_grant, request)
                    results.append({"date": str(first), "created": len(rows)})
                except ValidationError as exc:
                    results.append({"date": str(first), "review": str(exc.detail)})
                first += timedelta(days=1)
            return api_success({"days": results}, request=request)
        if request.data.get("day"):
            from .occupancy import generate

            day = serializers.DateField().run_validation(request.data["day"])
            posted = generate(admission.pk, hospital, day, request.active_grant, request)
            return api_success({"posted": posted, "more": False}, request=request)
        allocation = get_object_or_404(BedAllocation.objects.select_for_update(), hospital_id=hospital,
            admission_id=admission.pk, patient_id=invoice.patient_id, pk=admission.active_bed_allocation_id,
            bed_id=admission.current_bed_id, allocated_at__isnull=False, allocation_status="active")
        service = allocation.bed.daily_charge_service
        if not service:
            raise ValidationError("Bed service unavailable.")
        rule = terms(hospital, "daily_beds", service.service_code)
        if not rule or rule.get("basis") != "completed_calendar_day":
            raise ValidationError("Approved completed-day quantity and service required.")
        start = max(serializers.DateField().run_validation(rule.get("from")),
                    timezone.localdate(allocation.allocated_at))
        end = min(serializers.DateField().run_validation(rule.get("until")),
                  timezone.localdate() - timedelta(days=1))
        if timezone.localtime(allocation.allocated_at).time().isoformat() != "00:00:00":
            start = max(start, timezone.localdate(allocation.allocated_at) + timedelta(days=1))
        existing = set(admission.charge_records.filter(charge_type="bed_daily").values_list("charge_date", flat=True))
        posted = []
        while start <= end and len(posted) < 31:
            day = start
            start += timedelta(days=1)
            if day in existing:
                continue
            if BedAllocation.objects.filter(hospital_id=hospital, patient_id=invoice.patient_id,
                    allocated_at__date__lte=day).filter(Q(released_at=None) | Q(released_at__date__gte=day)
                    ).exclude(pk=allocation.pk).exclude(allocation_status__in=["reserved", "cancelled"]).exists():
                raise ValidationError("Review overlapping or transferred occupancy first.")
            form = DailyBedChargeCreateSerializer(data={"charge_date": day.isoformat(),
                "quantity": rule.get("quantity"), "service_code": service.service_code})
            form.is_valid(raise_exception=True)
            post_daily_bed_charge(request, str(admission.pk), form.validated_data,
                raw_idempotency_key=str(uuid.uuid5(uuid.NAMESPACE_URL, f"daily:{hospital}:{admission.pk}:{day}")))
            posted.append(day.isoformat())
        return api_success({"posted": posted, "more": start <= end}, request=request)
