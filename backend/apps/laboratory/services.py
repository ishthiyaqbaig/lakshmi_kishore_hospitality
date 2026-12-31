import uuid
from contextlib import suppress
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import HospitalProfile, SystemConfiguration
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.realtime import emit_workspace_event
from apps.integration.models import IntegrationOutbox, OutboxStatus
from apps.integration.services import schedule_outbox_dispatch
from apps.notifications.services import create_notifications_for_users

from .models import (
    LabAbnormalFlag,
    LabCriticalAcknowledgement,
    LabItemStatus,
    LabOrder,
    LabOrderItem,
    LabOrderPriority,
    LabOrderStatus,
    LabReport,
    LabReportApproval,
    LabReportStatus,
    LabReportVersion,
    LabResult,
    LabResultApproval,
    LabResultRevision,
    LabResultStatus,
    LabSample,
    LabSampleEvent,
    LabSampleStatus,
    LabTest,
    LabTestPackage,
)


class LabWorkflowError(NextCareApiError):
    def __init__(self, code, message, status_code=409, field_errors=None):
        super().__init__(code=code, message=message, status_code=status_code, field_errors=field_errors)


def hospital_id_for_grant(grant):
    department = getattr(grant.user_role, "department", None)
    if department is not None:
        return department.hospital_id
    # NextCare's current approved baseline is a single-hospital deployment.
    active_ids = list(HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True)[:2])
    if len(active_ids) != 1:
        raise LabWorkflowError("HOSPITAL_SCOPE_UNRESOLVED", "The active hospital scope could not be resolved.", 403)
    return active_ids[0]


def _record(request, actor, action, resource_type, resource_id, patient_id=None, before=None, after=None):
    record_audit_event(
        request=request,
        actor_user=actor,
        action=action,
        module_code="FR-LAB",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot=before,
        after_snapshot=after,
    )


def _emit(event_type, resource_type, resource_id, department_id, status, version=1):
    now = timezone.now()
    payload = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "version": version,
        "occurred_at": now.isoformat(),
        "correlation_id": str(uuid.uuid4()),
        "department_id": str(department_id) if department_id else None,
        "status": status,
    }
    if department_id is None:
        payload.pop("department_id")
    try:
        emit_workspace_event("workspace_laboratory", payload)
        if department_id:
            emit_workspace_event(f"department_{department_id}", payload)
    except Exception:
        # The durable REST state is authoritative; Channels invalidation is best-effort.
        return False
    return True


def _make_sample_number():
    return f"SMP-{timezone.now():%y%m%d}-{uuid.uuid4().hex[:10].upper()}"


def _snapshot_result(result):
    return {
        "result_id": str(result.id),
        "sample_id": str(result.sample_id),
        "sample_number": result.sample.sample_number,
        "test_code": result.order_item.test_code_snapshot,
        "test_name": result.order_item.test_name_snapshot,
        "result_value": result.result_value,
        "numeric_value": str(result.numeric_value) if result.numeric_value is not None else None,
        "unit": result.unit,
        "reference_range": result.reference_range_snapshot,
        "abnormal_flag": result.abnormal_flag,
        "is_critical": result.is_critical,
        "result_version": result.result_version,
        "entered_at": result.entered_at.isoformat(),
    }


def _report_snapshot(order):
    patient = order.patient
    patient_name = " ".join(p for p in [patient.first_name, patient.middle_name, patient.last_name] if p)
    items = []
    for item in order.items.select_related("test").prefetch_related("results__sample"):
        for result in item.results.select_related("sample").order_by("sample__sample_number"):
            items.append(_snapshot_result(result))
    return {
        "order_id": str(order.id),
        "order_number": order.order_number,
        "patient_id": str(patient.id),
        "patient_name": patient_name,
        "uhid": patient.uhid,
        "ordered_at": order.ordered_at.isoformat(),
        "priority": order.priority,
        "results": items,
    }


def _ensure_report(order, actor, request=None):
    report, created = LabReport.objects.get_or_create(
        order=order,
        defaults={
            "hospital": order.hospital,
            "report_number": f"LR-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}",
            "created_by": actor,
        },
    )
    if created or not report.versions.exists():
        LabReportVersion.objects.create(
            report=report,
            version=1,
            status=LabReportStatus.DRAFT,
            snapshot=_report_snapshot(order),
            created_by=actor,
        )
        _record(request, actor, "lab.report.generated", "LabReport", report.id, order.patient_id, after={"report_number": report.report_number, "version": 1})
    return report


def _update_order_status(order):
    statuses = list(order.items.values_list("status", flat=True))
    if not statuses:
        return
    if all(s == LabItemStatus.RELEASED for s in statuses):
        next_status = LabOrderStatus.RELEASED
    elif all(s == LabItemStatus.REJECTED for s in statuses):
        next_status = LabOrderStatus.REJECTED
    elif all(s in (LabItemStatus.VERIFIED, LabItemStatus.APPROVED, LabItemStatus.RELEASED) for s in statuses):
        next_status = LabOrderStatus.VERIFIED
    elif any(s in (LabItemStatus.RESULT_ENTERED, LabItemStatus.VERIFIED, LabItemStatus.APPROVED, LabItemStatus.RELEASED) for s in statuses):
        next_status = LabOrderStatus.RESULT_ENTERED
    elif any(s == LabItemStatus.PROCESSING for s in statuses):
        next_status = LabOrderStatus.PROCESSING
    elif any(s == LabItemStatus.COLLECTED for s in statuses):
        next_status = LabOrderStatus.COLLECTED
    else:
        next_status = LabOrderStatus.ORDERED
    if order.status != next_status and order.status != LabOrderStatus.CANCELLED:
        order.status = next_status
        order.save(update_fields=["status", "updated_at"])


def _maybe_emit_billing_charge(item, milestone):
    now = timezone.now()
    config = SystemConfiguration.objects.filter(
        config_key="lab.billing.trigger",
        effective_from__lte=now,
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now)).order_by("-effective_from", "-version").first()
    if not config or not isinstance(config.config_value, dict) or config.config_value.get("trigger") != milestone:
        return None
    if IntegrationOutbox.objects.filter(
        event_type="billing.charge_requested.v1",
        aggregate_type="LabOrderItem",
        aggregate_id=item.id,
    ).exists():
        return None
    order = item.order
    service_code = item.service_code_snapshot
    if not service_code:
        raise LabWorkflowError("LAB_BILLING_SERVICE_MISSING", "The laboratory test has no configured billing service code.", 422)
    correlation_id = uuid.uuid4()
    event_id = uuid.uuid4()
    payload = {
        "event_id": str(event_id),
        "source_module": "FR-LAB",
        "source_record_id": str(item.id),
        "charge_key": "lab-investigation",
        "patient_id": str(order.patient_id),
        "encounter_id": str(order.encounter_id) if order.encounter_id else None,
        "admission_id": None,
        "service_code": service_code,
        "description": item.test_name_snapshot,
        "quantity": "1",
        "discount_amount": "0.00",
        "performed_at": now.isoformat(),
        "ordered_by_user_id": str(order.ordered_by_id),
        "approved_by_user_id": None,
        "idempotency_key": f"lab-order-{item.id}",
        "correlation_id": str(correlation_id),
    }
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="billing.charge_requested.v1",
        schema_version=1,
        aggregate_type="LabOrderItem",
        aggregate_id=item.id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        status=OutboxStatus.PENDING,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda: schedule_outbox_dispatch(outbox.id))
    return outbox


@transaction.atomic
def create_lab_order(*, hospital_id, actor, patient_id, encounter_id, ordering_department_id, lab_department_id, test_ids, package_ids=None, priority="routine", clinical_notes="", idempotency_key="", request=None):
    from apps.administration.models import Department
    from apps.opd.models import Encounter
    from apps.patients.models import Patient

    if not idempotency_key or len(idempotency_key) > 120:
        raise ValidationError({"Idempotency-Key": "A valid Idempotency-Key is required (1..120 characters)."})
    if priority not in LabOrderPriority.values:
        raise ValidationError({"priority": "Unsupported laboratory order priority."})
    HospitalProfile.objects.select_for_update().get(pk=hospital_id)
    patient = Patient.objects.select_for_update().filter(id=patient_id, hospital_id=hospital_id).first()
    if patient is None or patient.merged_into_patient_id is not None:
        raise LabWorkflowError("PATIENT_NOT_FOUND", "Patient was not found in the active hospital.", 404)
    encounter = None
    if encounter_id:
        encounter = Encounter.objects.select_related("department").filter(id=encounter_id, patient_id=patient.id).first()
        if encounter is None or encounter.department.hospital_id != hospital_id:
            raise LabWorkflowError("ENCOUNTER_NOT_FOUND", "Encounter does not belong to the selected patient and hospital.", 404)
        if encounter.status == "completed":
            raise LabWorkflowError("ENCOUNTER_COMPLETED", "New laboratory orders cannot be placed on a completed encounter.", 409)
    ordering_department = Department.objects.filter(id=ordering_department_id, hospital_id=hospital_id).first()
    lab_department = Department.objects.filter(id=lab_department_id, hospital_id=hospital_id).first()
    if not ordering_department or not lab_department:
        raise LabWorkflowError("DEPARTMENT_NOT_FOUND", "A valid ordering and laboratory department are required.", 404)
    if encounter is not None and encounter.department_id != ordering_department.id:
        raise LabWorkflowError("ENCOUNTER_DEPARTMENT_MISMATCH", "The order must originate from the encounter's department.", 403)
    if encounter is not None and encounter.doctor_id and encounter.doctor.user_id != actor.id:
        raise LabWorkflowError("ENCOUNTER_DOCTOR_MISMATCH", "Only the assigned encounter clinician may place this order.", 403)

    test_set = set(str(x) for x in (test_ids or []))
    for package_id in package_ids or []:
        package = LabTestPackage.objects.filter(id=package_id, hospital_id=hospital_id, is_active=True).prefetch_related("items__test__category").first()
        if package is None:
            raise ValidationError({"package_ids": "One or more packages are unavailable."})
        package_items = list(package.items.select_related("test__category").all())
        if any(not item.test.is_active or not item.test.category.is_active for item in package_items):
            raise LabWorkflowError("PACKAGE_HAS_INACTIVE_TEST", "This package contains an inactive test or category and cannot be ordered.")
        test_set.update(str(item.test_id) for item in package_items)
    if not test_set:
        raise ValidationError({"test_ids": "Select at least one active laboratory test or package."})
    tests = list(LabTest.objects.select_related("service").filter(id__in=test_set, hospital_id=hospital_id, is_active=True, category__is_active=True))
    if len(tests) != len(test_set):
        raise ValidationError({"test_ids": "One or more tests are unavailable or belong to another hospital."})

    existing = LabOrder.objects.filter(hospital_id=hospital_id, idempotency_key=idempotency_key).first()
    if existing:
        if existing.created_by_id != actor.id:
            raise LabWorkflowError("IDEMPOTENCY_PAYLOAD_CONFLICT", "Idempotency-Key is already associated with another actor.", 409)
        existing_tests = set(existing.items.values_list("test_id", flat=True))
        if (
            existing.ordered_by_id != actor.id
            or existing.patient_id != patient.id
            or existing.encounter_id != (encounter.id if encounter else None)
            or existing.ordering_department_id != ordering_department.id
            or existing.lab_department_id != lab_department.id
            or existing.priority != priority
            or existing.clinical_notes != clinical_notes.strip()
            or existing_tests != {t.id for t in tests}
        ):
            raise LabWorkflowError("IDEMPOTENCY_PAYLOAD_CONFLICT", "Idempotency-Key was already used with a different laboratory order.", 409)
        return existing, False

    order = LabOrder.objects.create(
        hospital_id=hospital_id,
        order_number=f"LAB-{timezone.now():%y%m%d}-{uuid.uuid4().hex[:8].upper()}",
        patient=patient,
        encounter=encounter,
        ordered_by=actor,
        ordering_department=ordering_department,
        lab_department=lab_department,
        priority=priority,
        clinical_notes=clinical_notes.strip(),
        idempotency_key=idempotency_key,
        created_by=actor,
    )
    for sequence, test in enumerate(sorted(tests, key=lambda t: t.test_code), start=1):
        item = LabOrderItem.objects.create(
            order=order,
            test=test,
            sequence=sequence,
            test_code_snapshot=test.test_code,
            test_name_snapshot=test.test_name,
            sample_type_snapshot=test.sample_type,
            container_snapshot=test.container_requirement,
            unit_snapshot=test.unit,
            service_code_snapshot=test.service.service_code,
            turnaround_minutes_snapshot=test.turnaround_minutes,
        )
        for _ in range(test.samples_required):
            sample_no = _make_sample_number()
            sample = LabSample.objects.create(
                hospital_id=hospital_id,
                order_item=item,
                sample_number=sample_no,
                barcode=sample_no,
                specimen_type=test.sample_type,
                container_requirement=test.container_requirement,
            )
            LabSampleEvent.objects.create(sample=sample, from_status="", to_status=LabSampleStatus.PENDING_COLLECTION, event_type="created", actor=actor)
    _record(request, actor, "lab.order.created", "LabOrder", order.id, patient.id, after={"order_number": order.order_number, "priority": order.priority})
    _emit("lab.order.created", "lab_order", order.id, lab_department.id, order.status)
    return order, True


def _transition_sample(sample, *, to_status, actor, event_type, reason="", request=None, metadata=None):
    if sample.order_item.order.status == LabOrderStatus.CANCELLED:
        raise LabWorkflowError("ORDER_CANCELLED", "Samples for a cancelled laboratory order cannot be processed.")
    allowed = {
        LabSampleStatus.PENDING_COLLECTION: {LabSampleStatus.COLLECTED},
        LabSampleStatus.COLLECTED: {LabSampleStatus.RECEIVED, LabSampleStatus.REJECTED},
        LabSampleStatus.RECEIVED: {LabSampleStatus.ACCEPTED, LabSampleStatus.REJECTED},
        LabSampleStatus.ACCEPTED: {LabSampleStatus.PROCESSING},
        LabSampleStatus.PROCESSING: {LabSampleStatus.COMPLETED},
        LabSampleStatus.REJECTED: set(),
        LabSampleStatus.COMPLETED: set(),
    }
    if to_status not in allowed.get(sample.status, set()):
        raise LabWorkflowError("INVALID_SAMPLE_TRANSITION", f"Cannot transition sample from {sample.status} to {to_status}.")
    before = sample.status
    sample.status = to_status
    now = timezone.now()
    if to_status == LabSampleStatus.COLLECTED:
        sample.collected_at, sample.collected_by = now, actor
    elif to_status == LabSampleStatus.RECEIVED:
        sample.received_at, sample.received_by = now, actor
    elif to_status == LabSampleStatus.ACCEPTED:
        sample.accepted_at, sample.accepted_by = now, actor
    elif to_status == LabSampleStatus.REJECTED:
        if not reason.strip():
            raise ValidationError({"reason": "A rejection reason is required."})
        sample.rejected_at, sample.rejected_by, sample.rejection_reason = now, actor, reason.strip()
    sample.save()
    LabSampleEvent.objects.create(sample=sample, from_status=before, to_status=to_status, event_type=event_type, reason=reason.strip(), actor=actor, metadata=metadata or {})
    _record(request, actor, f"lab.sample.{event_type}", "LabSample", sample.id, sample.order_item.order.patient_id, before={"status": before}, after={"status": to_status, "reason": reason.strip()})
    _emit(f"lab.sample.{event_type}", "lab_sample", sample.id, sample.order_item.order.lab_department_id, to_status)
    item = sample.order_item
    active_samples = item.samples.filter(recollections__isnull=True)
    if to_status == LabSampleStatus.COLLECTED and not active_samples.exclude(
        status__in=[
            LabSampleStatus.COLLECTED,
            LabSampleStatus.RECEIVED,
            LabSampleStatus.ACCEPTED,
            LabSampleStatus.PROCESSING,
            LabSampleStatus.COMPLETED,
        ]
    ).exists():
        item.status = LabItemStatus.COLLECTED
        item.save(update_fields=["status", "updated_at"])
        _update_order_status(item.order)
        _maybe_emit_billing_charge(item, "collected")
    if to_status == LabSampleStatus.REJECTED and not active_samples.exclude(
        status=LabSampleStatus.REJECTED
    ).exists():
        item.status = LabItemStatus.REJECTED
        item.save(update_fields=["status", "updated_at"])
        _update_order_status(item.order)
    if (
        to_status == LabSampleStatus.ACCEPTED
        and not active_samples.exclude(status=LabSampleStatus.ACCEPTED).exists()
    ):
        item.status = LabItemStatus.PROCESSING
        item.save(update_fields=["status", "updated_at"])
        _update_order_status(item.order)
    return sample


@transaction.atomic
def collect_sample(
    sample,
    *,
    actor,
    verified_patient_uhid,
    verified_order_number,
    request=None,
    notes="",
):
    sample = (
        LabSample.objects
        .select_for_update()
        .select_related("order_item__order__patient")
        .get(pk=sample.pk)
    )

    order = sample.order_item.order
    patient = order.patient

    # Verify patient identity before collecting the sample.
    if verified_patient_uhid.strip() != patient.uhid:
        raise LabWorkflowError(
            "PATIENT_UHID_MISMATCH",
            "UHID does not match the registered patient.",
            422,
        )

    # Verify the laboratory order number.
    if verified_order_number.strip() != order.order_number:
        raise LabWorkflowError(
            "ORDER_NUMBER_MISMATCH",
            "Order number does not match the laboratory order.",
            422,
        )

    sample.collection_notes = notes.strip()

    sample.save(update_fields=["collection_notes", "updated_at"])

    return _transition_sample(
        sample,
        to_status=LabSampleStatus.COLLECTED,
        actor=actor,
        event_type="collected",
        request=request,
    )
@transaction.atomic
def receive_sample(sample, *, actor, request=None):
    sample = LabSample.objects.select_for_update().select_related("order_item__order").get(pk=sample.pk)
    return _transition_sample(sample, to_status=LabSampleStatus.RECEIVED, actor=actor, event_type="received", request=request)


@transaction.atomic
def accept_sample(sample, *, actor, request=None):
    sample = LabSample.objects.select_for_update().select_related("order_item__order").get(pk=sample.pk)
    return _transition_sample(
        sample,
        to_status=LabSampleStatus.ACCEPTED,
        actor=actor,
        event_type="accepted",
        request=request,
    )


@transaction.atomic
def reject_sample(sample, *, actor, reason, request=None):
    sample = LabSample.objects.select_for_update().select_related("order_item__order").get(pk=sample.pk)
    return _transition_sample(sample, to_status=LabSampleStatus.REJECTED, actor=actor, event_type="rejected", reason=reason, request=request)


@transaction.atomic
def recollect_sample(sample, *, actor, request=None):
    sample = LabSample.objects.select_for_update().select_related("order_item__order").get(pk=sample.pk)
    if sample.status != LabSampleStatus.REJECTED:
        raise LabWorkflowError("RECOLLECTION_NOT_ALLOWED", "Only rejected samples can be recollected.")
    sample_no = _make_sample_number()
    replacement = LabSample.objects.create(
        hospital_id=sample.hospital_id,
        order_item=sample.order_item,
        sample_number=sample_no,
        barcode=sample_no,
        specimen_type=sample.specimen_type,
        container_requirement=sample.container_requirement,
        recollects_sample=sample,
    )
    LabSampleEvent.objects.create(sample=replacement, from_status="", to_status=LabSampleStatus.PENDING_COLLECTION, event_type="recollection_created", actor=actor, metadata={"recollects_sample_id": str(sample.id)})
    if sample.order_item.status == LabItemStatus.REJECTED:
        sample.order_item.status = LabItemStatus.ORDERED
        sample.order_item.save(update_fields=["status", "updated_at"])
        _update_order_status(sample.order_item.order)
    _record(request, actor, "lab.sample.recollection_created", "LabSample", replacement.id, sample.order_item.order.patient_id, after={"recollects_sample_id": str(sample.id)})
    return replacement


def _validate_result_format(test, result_value, numeric_value):
    if test.result_type == "numeric" and numeric_value is None:
        raise ValidationError({"numeric_value": "This test requires a numeric result."})
    if test.result_type == "text" and numeric_value is not None:
        raise ValidationError({"numeric_value": "Text-format tests do not accept a numeric value."})
    if test.result_type == "qualitative" and result_value not in test.result_options:
        raise ValidationError({"result_value": "Select one of the configured qualitative result options."})


def _critical_flag(test, numeric_value):
    if numeric_value is None or not test.is_critical_capable or not isinstance(test.reference_range, dict):
        return "", False
    config = test.reference_range
    try:
        low = Decimal(str(config["critical_low"])) if config.get("critical_low") is not None else None
        high = Decimal(str(config["critical_high"])) if config.get("critical_high") is not None else None
        normal_low = Decimal(str(config["low"])) if config.get("low") is not None else None
        normal_high = Decimal(str(config["high"])) if config.get("high") is not None else None
    except (InvalidOperation, TypeError, ValueError):
        return "", False
    if low is not None and numeric_value <= low or high is not None and numeric_value >= high:
        return LabAbnormalFlag.CRITICAL, True
    if normal_low is not None and numeric_value < normal_low:
        return "low", False
    if normal_high is not None and numeric_value > normal_high:
        return "high", False
    if normal_low is not None or normal_high is not None:
        return "normal", False
    return "", False


@transaction.atomic
def enter_result(*, order_item, sample, actor, result_value, numeric_value=None, unit="", processing_notes="", request=None):
    item = LabOrderItem.objects.select_for_update().select_related("order", "test").get(pk=order_item.pk)
    sample = LabSample.objects.select_for_update().get(pk=sample.pk)
    if sample.order_item_id != item.id or sample.status != LabSampleStatus.PROCESSING:
        raise LabWorkflowError("SAMPLE_NOT_READY", "Result entry requires a sample in processing status belonging to this order item.")
    _validate_result_format(item.test, result_value, numeric_value)
    if item.assigned_technician_id and item.assigned_technician_id != actor.id:
        raise LabWorkflowError("PROCESSING_ASSIGNED_TO_OTHER_TECHNICIAN", "Only the assigned technician may enter this result.", 403)
    if item.order.status == LabOrderStatus.CANCELLED:
        raise LabWorkflowError("ORDER_CANCELLED", "Results cannot be entered for a cancelled order.")
    if item.status in (LabItemStatus.VERIFIED, LabItemStatus.APPROVED, LabItemStatus.RELEASED):
        raise LabWorkflowError("RESULT_LOCKED", "Verified or released results cannot be edited.")
    if LabResult.objects.filter(order_item=item, sample=sample).exists():
        raise LabWorkflowError("RESULT_ALREADY_ENTERED", "A result already exists for this sample. Edit the draft result instead.")
    try:
        numeric = Decimal(str(numeric_value)) if numeric_value not in (None, "") else None
    except InvalidOperation as exc:
        raise ValidationError({"numeric_value": "Enter a valid numeric result."}) from exc
    flag, critical = _critical_flag(item.test, numeric)
    result = LabResult.objects.create(
        order_item=item,
        sample=sample,
        result_value=str(result_value).strip(),
        numeric_value=numeric,
        unit=(unit or item.unit_snapshot).strip(),
        reference_range_snapshot=item.test.reference_range,
        abnormal_flag=flag,
        is_critical=critical,
        status=LabResultStatus.SUBMITTED,
        entered_by=actor,
        processing_notes=processing_notes.strip(),
    )
    item.status = LabItemStatus.RESULT_ENTERED
    item.save(update_fields=["status", "updated_at"])
    sample.status = LabSampleStatus.PROCESSING
    sample.save(update_fields=["status", "updated_at"])
    _update_order_status(item.order)
    _record(request, actor, "lab.result.recorded", "LabResult", result.id, item.order.patient_id, after={"status": result.status, "is_critical": result.is_critical})
    _emit("lab.result.recorded", "lab_result", result.id, item.order.lab_department_id, result.status, result.result_version)
    if result.is_critical:
        _notify_critical_result(result)
        _emit("lab.result.critical", "lab_result", result.id, item.order.ordering_department_id, "critical", result.result_version)
    return result


def _notify_critical_result(result):
    order = result.order_item.order
    try:
        create_notifications_for_users(
            recipient_users=[order.ordered_by],
            event_type="lab.result_critical",
            event_key=f"lab-critical-{result.id}-v{result.result_version}",
            title="Critical laboratory result requires review",
            message="A critical laboratory result is ready for authorized clinical review.",
            resource_type="lab_result",
            resource_id=result.id,
            module_code="FR-LAB",
            workspace_slug="doctor",
            department_id=order.ordering_department_id,
            priority="high",
            action_path="/portal/doctor",
        )
    except Exception:
        # Result persistence must not fail because notification transport is unavailable.
        return False
    return True


def _apply_result_changes(result, changes):
    test = result.order_item.test
    for field in ("result_value", "numeric_value", "unit", "processing_notes"):
        if field in changes:
            val = changes[field]
            if isinstance(val, str):
                val = val.strip()
            setattr(result, field, val)
    if test.result_type == "numeric" and "result_value" in changes and "numeric_value" not in changes:
        try:
            result.numeric_value = Decimal(str(result.result_value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError({"numeric_value": "This test requires a valid numeric result."}) from exc
    _validate_result_format(test, result.result_value, result.numeric_value)
    if result.numeric_value is not None:
        flag, critical = _critical_flag(test, result.numeric_value)
        result.abnormal_flag = flag
        result.is_critical = critical
    else:
        result.abnormal_flag = ""
        result.is_critical = False


@transaction.atomic
def update_draft_result(result, *, actor, changes, request=None):
    result = LabResult.objects.select_for_update().select_related("order_item__order", "order_item__test").get(pk=result.pk)
    if result.status not in (LabResultStatus.DRAFT, LabResultStatus.SUBMITTED):
        raise LabWorkflowError("RESULT_LOCKED", "Only draft or submitted results can be edited.")
    snapshot = _snapshot_result(result)
    LabResultRevision.objects.create(result=result, revision_number=result.result_version, snapshot=snapshot, changed_by=actor, reason="Draft result updated")
    _apply_result_changes(result, changes)
    result.updated_by = actor
    result.result_version += 1
    result.status = LabResultStatus.SUBMITTED
    result.save()
    _record(request, actor, "lab.result.updated", "LabResult", result.id, result.order_item.order.patient_id, before=snapshot, after=_snapshot_result(result))
    if result.is_critical:
        _notify_critical_result(result)
        _emit("lab.result.critical", "lab_result", result.id, result.order_item.order.lab_department_id, "critical", result.result_version)
    return result


@transaction.atomic
def amend_released_result(result, *, actor, changes, correction_reason, request=None):
    result = LabResult.objects.select_for_update().select_related("order_item__order", "order_item__test").get(pk=result.pk)
    if result.status != LabResultStatus.RELEASED:
        raise LabWorkflowError("RESULT_NOT_RELEASED", "Only a released result can be amended.")
    if not correction_reason.strip():
        raise ValidationError({"correction_reason": "A correction reason is required."})
    report = LabReport.objects.select_for_update().filter(order=result.order_item.order).first()
    if report is None or not report.versions.filter(version=report.current_version, status=LabReportStatus.DRAFT).exists():
        raise LabWorkflowError("CORRECTED_REPORT_REQUIRED", "Create a corrected report version before amending a released result.")
    before = _snapshot_result(result)
    LabResultRevision.objects.create(
        result=result,
        revision_number=result.result_version,
        snapshot=before,
        changed_by=actor,
        reason=correction_reason.strip(),
    )
    _apply_result_changes(result, changes)
    result.status = LabResultStatus.AMENDED
    result.result_version += 1
    result.updated_by = actor
    result.verified_by = None
    result.verified_at = None
    result.save()
    result.order_item.status = LabItemStatus.RESULT_ENTERED
    result.order_item.save(update_fields=["status", "updated_at"])
    _update_order_status(result.order_item.order)
    report.status = LabReportStatus.DRAFT
    report.approved_by = None
    report.approved_at = None
    report.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    _record(request, actor, "lab.result.amended", "LabResult", result.id, result.order_item.order.patient_id, before=before, after={**_snapshot_result(result), "correction_reason": correction_reason.strip()})
    _emit("lab.result.recorded", "lab_result", result.id, result.order_item.order.lab_department_id, result.status, result.result_version)
    if result.is_critical:
        _notify_critical_result(result)
        _emit("lab.result.critical", "lab_result", result.id, result.order_item.order.lab_department_id, "critical", result.result_version)
    return result


@transaction.atomic
def verify_result(result, *, actor, request=None, decision="verified", reason=""):
    result = LabResult.objects.select_for_update().select_related("order_item__order").get(pk=result.pk)
    if result.status not in (LabResultStatus.SUBMITTED, LabResultStatus.AMENDED):
        raise LabWorkflowError("RESULT_NOT_SUBMITTED", "Only submitted or amended results can be verified.")
    if decision not in ("verified", "rejected"):
        raise ValidationError({"decision": "Decision must be verified or rejected."})
    if decision == "rejected" and not reason.strip():
        raise ValidationError({"reason": "A rejection reason is required."})
    LabResultApproval.objects.create(result=result, approver=actor, decision=decision, decision_reason=reason.strip())
    if decision == "rejected":
        result.status = LabResultStatus.DRAFT
        result.updated_by = actor
        result.save(update_fields=["status", "updated_by", "updated_at"])
    else:
        result.status = LabResultStatus.VERIFIED
        result.verified_by = actor
        result.verified_at = timezone.now()
        result.save(update_fields=["status", "verified_by", "verified_at", "updated_at"])
        result.sample.status = LabSampleStatus.COMPLETED
        result.sample.save(update_fields=["status", "updated_at"])
        LabSampleEvent.objects.create(sample=result.sample, from_status=LabSampleStatus.PROCESSING, to_status=LabSampleStatus.COMPLETED, event_type="completed", actor=actor)
        item = result.order_item
        if not item.results.exclude(status__in=[LabResultStatus.VERIFIED, LabResultStatus.APPROVED, LabResultStatus.RELEASED]).exists():
            item.status = LabItemStatus.VERIFIED
        else:
            item.status = LabItemStatus.RESULT_ENTERED
        item.save(update_fields=["status", "updated_at"])
        _update_order_status(item.order)
    _record(request, actor, "lab.result.verified" if decision == "verified" else "lab.result.verification_rejected", "LabResult", result.id, result.order_item.order.patient_id, after={"decision": decision, "reason": reason.strip()})
    _emit("lab.result.verified" if decision == "verified" else "lab.result.recorded", "lab_result", result.id, result.order_item.order.lab_department_id, result.status, result.result_version)
    if decision == "verified" and not result.order_item.results.exclude(status__in=[LabResultStatus.VERIFIED, LabResultStatus.APPROVED, LabResultStatus.RELEASED]).exists():
        _maybe_emit_billing_charge(result.order_item, "verified")
    return result


@transaction.atomic
def approve_result(result, *, actor, request=None):
    result = LabResult.objects.select_for_update().select_related("order_item__order").get(pk=result.pk)
    if result.status != LabResultStatus.VERIFIED:
        raise LabWorkflowError("RESULT_NOT_VERIFIED", "Only verified results can be approved.")
    result.status = LabResultStatus.APPROVED
    result.updated_by = actor
    result.save(update_fields=["status", "updated_by", "updated_at"])
    LabResultApproval.objects.create(result=result, approver=actor, decision="approved", decision_reason="")
    item = result.order_item
    if not item.results.exclude(status__in=[LabResultStatus.APPROVED, LabResultStatus.RELEASED]).exists():
        item.status = LabItemStatus.APPROVED
    else:
        item.status = LabItemStatus.VERIFIED
    item.save(update_fields=["status", "updated_at"])
    _update_order_status(item.order)
    if not item.order.items.exclude(status__in=[LabItemStatus.APPROVED, LabItemStatus.RELEASED]).exists():
        _ensure_report(item.order, actor, request=request)
    _record(request, actor, "lab.result.approved", "LabResult", result.id, item.order.patient_id, after={"result_version": result.result_version})
    _emit("lab.result.approved", "lab_result", result.id, item.order.lab_department_id, result.status, result.result_version)
    return result


@transaction.atomic
def approve_report(report, *, actor, request=None):
    report = LabReport.objects.select_for_update().select_related("order").get(pk=report.pk)
    version = report.versions.select_for_update().filter(version=report.current_version).first()
    if version is None or version.status != LabReportStatus.DRAFT:
        raise LabWorkflowError("REPORT_NOT_DRAFT", "Only a draft report version can be approved.")
    if report.order.items.exclude(status__in=[LabItemStatus.APPROVED, LabItemStatus.RELEASED]).exists():
        raise LabWorkflowError("RESULTS_NOT_APPROVED", "Every result must be separately approved before report approval.")
    version.snapshot = _report_snapshot(report.order)
    version.status = LabReportStatus.APPROVED
    version.approved_by = actor
    version.approved_at = timezone.now()
    version.save()
    LabReportApproval.objects.create(report_version=version, approver=actor, decision=LabReportApproval.Decision.APPROVED)
    report.status = LabReportStatus.APPROVED
    report.approved_by = actor
    report.approved_at = timezone.now()
    report.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    _record(request, actor, "lab.report.approved", "LabReport", report.id, report.order.patient_id, after={"version": version.version})
    return report


@transaction.atomic
def release_report(report, *, actor, request=None):
    report = LabReport.objects.select_for_update().select_related("order").get(pk=report.pk)
    version = report.versions.select_for_update().filter(version=report.current_version).first()
    if version is None or version.status != LabReportStatus.APPROVED:
        raise LabWorkflowError("REPORT_NOT_APPROVED", "Only an approved report version may be released.")
    now = timezone.now()
    version.status = LabReportStatus.RELEASED
    version.released_by = actor
    version.released_at = now
    version.save()
    report.status = LabReportStatus.RELEASED if version.version == 1 else LabReportStatus.CORRECTED
    report.released_by = actor
    report.released_at = now
    report.save(update_fields=["status", "released_by", "released_at", "updated_at"])
    report.order.items.update(status=LabItemStatus.RELEASED)
    for item in report.order.items.select_related("order").all():
        _maybe_emit_billing_charge(item, "released")
    results = LabResult.objects.filter(order_item__order=report.order).select_related("order_item__order")
    for result in results:
        if result.status != LabResultStatus.RELEASED:
            result.status = LabResultStatus.RELEASED
            result.save(update_fields=["status", "updated_at"])
            _emit("lab.result.released", "lab_result", result.id, report.order.lab_department_id, "released", result.result_version)
    _update_order_status(report.order)
    _record(request, actor, "lab.report.released", "LabReport", report.id, report.order.patient_id, after={"version": version.version, "released_at": now.isoformat()})
    with suppress(Exception):
        create_notifications_for_users(
            recipient_users=[report.order.ordered_by],
            event_type="lab.report_released",
            event_key=f"lab-report-{report.id}-v{version.version}",
            title="Laboratory report released",
            message="An approved laboratory report is available in the clinical record.",
            resource_type="lab_report",
            resource_id=report.id,
            module_code="FR-LAB",
            workspace_slug="doctor",
            department_id=report.order.ordering_department_id,
            priority="normal",
            action_path="/portal/doctor",
        )
    from apps.notifications.services import notify_patient_event
    notify_patient_event(patient_id=report.order.patient_id, hospital_id=report.order.patient.hospital_id,
        department_id=report.order.ordering_department_id, event_type="lab.report_released",
        event_key=f"lab-patient-report-{report.id}-v{version.version}", title="Laboratory report available",
        message="An approved laboratory report is available in the patient portal.", resource_type="lab_report",
        resource_id=report.id, module_code="FR-LAB", action_path="/portal/patient", created_by=actor)
    return report


@transaction.atomic
def correct_report(report, *, actor, reason, request=None):
    report = LabReport.objects.select_for_update().select_related("order").get(pk=report.pk)
    if report.status not in (LabReportStatus.RELEASED, LabReportStatus.CORRECTED):
        raise LabWorkflowError("REPORT_NOT_RELEASED", "Only a previously released report can be corrected.")
    if not reason.strip():
        raise ValidationError({"correction_reason": "A correction reason is required."})
    next_version = report.current_version + 1
    version = LabReportVersion.objects.create(
        report=report,
        version=next_version,
        status=LabReportStatus.DRAFT,
        snapshot=_report_snapshot(report.order),
        correction_reason=reason.strip(),
        created_by=actor,
    )
    report.current_version = next_version
    report.status = LabReportStatus.DRAFT
    report.approved_by = None
    report.approved_at = None
    report.save(update_fields=["current_version", "status", "approved_by", "approved_at", "updated_at"])
    _record(request, actor, "lab.report.corrected", "LabReport", report.id, report.order.patient_id, after={"version": next_version, "reason": reason.strip()})
    return version


@transaction.atomic
def acknowledge_critical_result(result, *, actor, note="", request=None):
    result = LabResult.objects.select_for_update().select_related("order_item__order").get(pk=result.pk)
    if not result.is_critical:
        raise LabWorkflowError("RESULT_NOT_CRITICAL", "Only critical results require acknowledgement.", 422)
    acknowledgement, created = LabCriticalAcknowledgement.objects.get_or_create(result=result, acknowledged_by=actor, defaults={"note": note.strip()})
    if created:
        _record(request, actor, "lab.critical.acknowledged", "LabResult", result.id, result.order_item.order.patient_id, after={"acknowledged_at": acknowledgement.acknowledged_at.isoformat()})
    return acknowledgement


def dashboard_summary(*, hospital_id, department_id=None):
    orders = LabOrder.objects.filter(hospital_id=hospital_id)
    samples = LabSample.objects.filter(hospital_id=hospital_id)
    results = LabResult.objects.filter(order_item__order__hospital_id=hospital_id)
    reports = LabReport.objects.filter(hospital_id=hospital_id)
    if department_id:
        orders = orders.filter(lab_department_id=department_id)
        samples = samples.filter(order_item__order__lab_department_id=department_id)
        results = results.filter(order_item__order__lab_department_id=department_id)
        reports = reports.filter(order__lab_department_id=department_id)
    released = reports.filter(status__in=[LabReportStatus.RELEASED, LabReportStatus.CORRECTED], released_at__isnull=False)
    tat_values = []
    for report in released.select_related("order")[:500]:
        if report.released_at and report.order.ordered_at:
            tat_values.append((report.released_at - report.order.ordered_at).total_seconds() / 60)
    return {
        "total_orders": orders.count(),
        "pending_orders": orders.exclude(status__in=[LabOrderStatus.RELEASED, LabOrderStatus.REJECTED, LabOrderStatus.CANCELLED]).count(),
        "samples_awaiting_collection": samples.filter(status=LabSampleStatus.PENDING_COLLECTION).count(),
        "samples_awaiting_processing": samples.filter(status__in=[LabSampleStatus.ACCEPTED, LabSampleStatus.PROCESSING]).count(),
        "samples_rejected": samples.filter(status=LabSampleStatus.REJECTED).count(),
        "results_awaiting_verification": results.filter(status__in=[LabResultStatus.SUBMITTED, LabResultStatus.AMENDED]).count(),
        "results_awaiting_approval": results.filter(status=LabResultStatus.VERIFIED).count(),
        "reports_awaiting_approval": reports.filter(status=LabReportStatus.DRAFT).count(),
        "released_reports": released.count(),
        "critical_results": results.filter(is_critical=True).count(),
        "average_turnaround_minutes": round(sum(tat_values) / len(tat_values), 2) if tat_values else None,
    }


def list_turnaround_summary(*, hospital_id, department_id=None, date_from=None, date_to=None):
    qs = LabReport.objects.filter(hospital_id=hospital_id, released_at__isnull=False).select_related("order")
    if department_id:
        qs = qs.filter(order__lab_department_id=department_id)
    if date_from:
        qs = qs.filter(released_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(released_at__date__lte=date_to)
    rows = []
    for report in qs.order_by("-released_at")[:500]:
        minutes = (report.released_at - report.order.ordered_at).total_seconds() / 60
        rows.append({"report_number": report.report_number, "order_number": report.order.order_number, "released_at": report.released_at, "turnaround_minutes": round(minutes, 2)})
    return rows


@transaction.atomic
def start_sample_processing(sample, *, actor, request=None):
    sample = LabSample.objects.select_for_update().select_related("order_item__order").get(pk=sample.pk)
    updated = _transition_sample(sample, to_status=LabSampleStatus.PROCESSING, actor=actor, event_type="processing_started", request=request)
    item = updated.order_item
    if item.assigned_technician_id and item.assigned_technician_id != actor.id:
        raise LabWorkflowError("PROCESSING_ASSIGNED_TO_OTHER_TECHNICIAN", "This test item is assigned to another laboratory technician.", 403)
    item.status = LabItemStatus.PROCESSING
    item.assigned_technician = actor
    item.processing_started_by = actor
    item.processing_started_at = timezone.now()
    item.save(update_fields=["status", "assigned_technician", "processing_started_by", "processing_started_at", "updated_at"])
    _update_order_status(item.order)
    return updated


@transaction.atomic
def cancel_lab_order(order, *, actor, reason, request=None):
    order = LabOrder.objects.select_for_update().get(pk=order.pk)
    if not reason.strip():
        raise ValidationError({"reason": "A cancellation reason is required."})
    if order.status in (LabOrderStatus.RELEASED, LabOrderStatus.CANCELLED):
        raise LabWorkflowError("ORDER_CANNOT_BE_CANCELLED", "Released or already cancelled orders cannot be cancelled.")
    if order.items.filter(status__in=[LabItemStatus.PROCESSING, LabItemStatus.RESULT_ENTERED, LabItemStatus.VERIFIED, LabItemStatus.APPROVED, LabItemStatus.RELEASED]).exists() or order.items.filter(samples__status__in=[LabSampleStatus.COLLECTED, LabSampleStatus.RECEIVED, LabSampleStatus.ACCEPTED, LabSampleStatus.PROCESSING, LabSampleStatus.COMPLETED]).exists():
        raise LabWorkflowError("ORDER_ALREADY_IN_PROCESS", "An order cannot be cancelled after sample collection or processing has started.")
    before = order.status
    order.status = LabOrderStatus.CANCELLED
    order.cancelled_by = actor
    order.cancelled_at = timezone.now()
    order.cancellation_reason = reason.strip()
    order.save(update_fields=["status", "cancelled_by", "cancelled_at", "cancellation_reason", "updated_at"])
    order.items.update(status=LabItemStatus.CANCELLED)
    _record(request, actor, "lab.order.cancelled", "LabOrder", order.id, order.patient_id, before={"status": before}, after={"status": order.status, "reason": reason.strip()})
    _emit("lab.order.status_changed", "lab_order", order.id, order.lab_department_id, order.status)
    return order
