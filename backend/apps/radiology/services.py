import hashlib
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch

from .models import (
    AttachmentStatus,
    ImagingAttachment,
    ImagingOrder,
    ImagingOrderEvent,
    ImagingReport,
    ImagingReportStatus,
    ImagingReportVersion,
)

ALLOWED_RAD_ATTACHMENT_TYPES = {
    "application/pdf": {".pdf"},
    "image/png": {".png"},
    "image/jpeg": {".jpg", ".jpeg"},
    "image/webp": {".webp"},
}
MAX_RAD_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MiB


def _audit(request, actor, action, resource_type, resource_id, after=None, before=None):
    if request is None:
        return
    record_audit_event(
        request=request,
        actor_user=actor,
        action=action,
        module_code="FR-RAD",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot=before,
        after_snapshot=after,
    )


def hospital_id_for_grant(grant):
    hospital = getattr(getattr(grant, "user_role", None), "department", None)
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_REQUIRED",
            message="A hospital-scoped workspace grant is required.",
            status_code=403,
        )
    return hospital.hospital_id


def _number(document_type, prefix):
    number, _, _ = allocate_sequence_number(
        document_type, default_prefix=prefix, default_padding=6
    )
    return number


@transaction.atomic
def create_order(
    *,
    hospital_id,
    patient,
    encounter,
    procedure,
    ordering_department,
    radiology_department,
    actor,
    data,
    request=None,
):
    if getattr(encounter, "status", None) == "completed":
        raise NextCareApiError(
            code="ENCOUNTER_COMPLETED",
            message="New imaging orders cannot be placed on a completed encounter.",
            status_code=409,
        )
    if not getattr(procedure, "is_active", True):
        raise NextCareApiError(
            code="PROCEDURE_INACTIVE",
            message="Selected imaging procedure is inactive.",
            status_code=409,
        )
    indication = (data.get("clinical_indication") or "").strip()
    instructions = (data.get("instructions") or "").strip()
    priority = data["priority"]
    order, created = ImagingOrder.objects.select_for_update().get_or_create(
        hospital_id=hospital_id,
        idempotency_key=data["idempotency_key"],
        defaults={
            "order_number": _number("RAD_ORDER", "RAD"),
            "patient": patient,
            "encounter": encounter,
            "procedure": procedure,
            "ordered_by": actor,
            "ordering_department": ordering_department,
            "radiology_department": radiology_department,
            "priority": priority,
            "clinical_indication": indication,
            "instructions": instructions,
            "created_by": actor,
        },
    )
    if not created:
        if (
            order.patient_id != patient.id
            or order.encounter_id != encounter.id
            or order.procedure_id != procedure.id
            or order.priority != priority
            or order.clinical_indication != indication
            or order.instructions != instructions
        ):
            raise NextCareApiError(
                code="IDEMPOTENCY_CONFLICT",
                message="Idempotency key was used for a different imaging order.",
                status_code=409,
            )
        return order
    order.full_clean()
    order.save()
    ImagingOrderEvent.objects.create(
        order=order, to_status=order.status, reason="order_created", actor=actor
    )
    _audit(request, actor, "rad.order.created", "ImagingOrder", getattr(order, "id", order.pk), after={"order_number": order.order_number})
    return order


def _check_schedule_conflicts(order, scheduled_for):
    if not order.procedure.is_active:
        raise NextCareApiError(
            code="PROCEDURE_INACTIVE",
            message="Cannot schedule an inactive imaging procedure.",
            status_code=409,
        )
    slot_minutes = order.procedure.duration_minutes or 30
    slot_end = scheduled_for + timedelta(minutes=slot_minutes)
    active_orders = (
        ImagingOrder.objects.select_for_update()
        .select_related("procedure")
        .filter(
            hospital_id=order.hospital_id,
            scheduled_for__isnull=False,
            status__in=["scheduled", "prepared", "in_progress"],
        )
        .filter(Q(procedure__modality_id=order.procedure.modality_id) | Q(patient_id=order.patient_id))
        .exclude(pk=order.pk)
    )
    for existing in active_orders:
        existing_start = existing.scheduled_for
        existing_end = existing_start + timedelta(minutes=(existing.procedure.duration_minutes or 30))
        if scheduled_for < existing_end and existing_start < slot_end:
            conflict_target = "patient" if existing.patient_id == order.patient_id else "modality"
            raise NextCareApiError(
                code="RADIOLOGY_SCHEDULE_CONFLICT",
                message=f"Conflicting {conflict_target} imaging booking ({existing.order_number}) overlaps this slot.",
                status_code=409,
            )


@transaction.atomic
def transition(
    order, *, to_status, actor, reason="", scheduled_for=None, preparation=None, request=None
):
    order = ImagingOrder.objects.select_for_update().get(pk=order.pk)
    allowed = {
        "ordered": {"scheduled", "cancelled"},
        "scheduled": {"scheduled", "prepared", "in_progress", "cancelled"},
        "prepared": {"scheduled", "in_progress", "cancelled"},
        "in_progress": {"completed", "cancelled"},
        "completed": {"reported"},
        "reported": {"approved"},
        "approved": {"released"},
        "released": {"reported"},
    }
    if to_status not in allowed.get(order.status, set()):
        raise NextCareApiError(
            code="INVALID_RADIOLOGY_TRANSITION",
            message=f"Cannot transition {order.status} to {to_status}.",
            status_code=409,
        )
    if to_status == "cancelled" and not reason.strip():
        raise NextCareApiError(
            code="CANCELLATION_REASON_REQUIRED",
            message="A cancellation reason is required.",
            status_code=400,
        )
    if to_status == "scheduled" and scheduled_for is not None:
        _check_schedule_conflicts(order, scheduled_for)
    previous = order.status
    order.status = to_status
    if scheduled_for is not None:
        order.scheduled_for = scheduled_for
    if preparation:
        order.preparation_status, order.preparation_notes = preparation
    if to_status == "completed":
        order.completed_at, order.completed_by = timezone.now(), actor
    if to_status == "cancelled":
        order.cancelled_at, order.cancelled_by, order.cancellation_reason = (
            timezone.now(),
            actor,
            reason.strip(),
        )
    order.save()
    ImagingOrderEvent.objects.create(
        order=order,
        from_status=previous,
        to_status=to_status,
        reason=reason.strip(),
        actor=actor,
    )
    _audit(request, actor, f"rad.order.{to_status}", "ImagingOrder", getattr(order, "id", order.pk), before={"status": previous}, after={"status": to_status, "reason": reason.strip()})
    return order


@transaction.atomic
def create_report(order, actor, draft, request=None):
    if order.status != "completed":
        raise NextCareApiError(
            code="ORDER_NOT_COMPLETED",
            message="A radiology report can only be drafted after procedure completion.",
            status_code=409,
        )
    report, created = ImagingReport.objects.select_for_update().get_or_create(
        hospital=order.hospital,
        order=order,
        defaults={"report_number": _number("RAD_REPORT", "RADR"), "created_by": actor},
    )
    if not created:
        raise NextCareApiError(
            code="REPORT_ALREADY_EXISTS",
            message="A radiology report already exists for this order; update the draft or amend once released.",
            status_code=409,
        )
    ImagingReportVersion.objects.create(
        report=report, version=1, authored_by=actor, **draft
    )
    transition(order, to_status="reported", actor=actor, reason="report_drafted", request=request)
    _audit(request, actor, "rad.report.drafted", "ImagingReport", report.id, after={"report_number": report.report_number, "version": 1})
    return report


@transaction.atomic
def update_draft_report(report, actor, draft, request=None):
    report = ImagingReport.objects.select_for_update().get(pk=report.pk)
    if report.status != ImagingReportStatus.DRAFT:
        raise NextCareApiError(
            code="REPORT_LOCKED",
            message="Only draft radiology reports can be edited directly.",
            status_code=409,
        )
    version = report.versions.select_for_update().get(version=report.current_version)
    if version.status != ImagingReportStatus.DRAFT:
        raise NextCareApiError(
            code="REPORT_LOCKED",
            message="Only draft report versions can be edited directly.",
            status_code=409,
        )
    for field in ("technique", "findings", "impression", "recommendations"):
        if field in draft:
            val = draft[field]
            setattr(version, field, val.strip() if isinstance(val, str) else val)
    version.authored_by = actor
    version.save()
    _audit(request, actor, "rad.report.updated", "ImagingReport", report.id, after={"version": version.version})
    return report


@transaction.atomic
def approve_report(report, actor, request=None):
    report = ImagingReport.objects.select_for_update().get(pk=report.pk)
    version = report.versions.get(version=report.current_version)
    if report.status != ImagingReportStatus.DRAFT:
        raise NextCareApiError(
            code="REPORT_NOT_DRAFT",
            message="Only draft reports may be approved.",
            status_code=409,
        )
    report.status, report.approved_by, report.approved_at = (
        ImagingReportStatus.APPROVED,
        actor,
        timezone.now(),
    )
    report.save()
    version.status, version.approved_by, version.approved_at = (
        ImagingReportStatus.APPROVED,
        actor,
        report.approved_at,
    )
    version.save()
    transition(
        report.order, to_status="approved", actor=actor, reason="report_approved", request=request
    )
    _audit(request, actor, "rad.report.approved", "ImagingReport", report.id, after={"version": version.version})
    return report


@transaction.atomic
def release_report(report, actor, request=None):
    report = ImagingReport.objects.select_for_update().get(pk=report.pk)
    if report.status != ImagingReportStatus.APPROVED:
        raise NextCareApiError(
            code="REPORT_NOT_APPROVED",
            message="Only approved reports may be released.",
            status_code=409,
        )
    procedure = report.order.procedure
    service = procedure.service
    if not getattr(service, "service_code", ""):
        raise NextCareApiError(
            code="RAD_BILLING_SERVICE_MISSING",
            message="Imaging procedure has no configured billing service code.",
            status_code=422,
        )
    now = timezone.now()
    report.status, report.released_by, report.released_at = (
        ImagingReportStatus.RELEASED,
        actor,
        now,
    )
    report.save()
    version = report.versions.get(version=report.current_version)
    version.status, version.released_at = ImagingReportStatus.RELEASED, now
    version.save()
    transition(
        report.order, to_status="released", actor=actor, reason="report_released", request=request
    )
    event_id = uuid.uuid4()
    correlation_id = uuid.uuid4()
    outbox, created = IntegrationOutbox.objects.get_or_create(
        aggregate_type="ImagingReport",
        aggregate_id=report.id,
        event_type="billing.charge_requested.v1",
        defaults={
            "event_id": event_id,
            "payload": {
                "event_id": str(event_id),
                "source_module": "FR-RAD",
                "source_record_id": str(report.id),
                "charge_key": "radiology-study",
                "patient_id": str(report.order.patient_id),
                "encounter_id": str(report.order.encounter_id),
                "service_code": service.service_code,
                "description": f"Radiology study: {procedure.name}"[:240],
                "quantity": "1.000",
                "discount_amount": "0.00",
                "tax_code": service.tax_code,
                "performed_at": now.isoformat(),
                "ordered_by_user_id": str(report.order.ordered_by_id),
                "approved_by_user_id": (
                    str(report.approved_by_id) if report.approved_by_id else None
                ),
                "idempotency_key": f"rad-report-{report.id}",
                "correlation_id": str(correlation_id),
            },
            "occurred_at": now,
            "available_at": now,
            "correlation_id": correlation_id,
        },
    )
    if created:
        transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    _audit(request, actor, "rad.report.released", "ImagingReport", report.id, after={"version": version.version})
    return report


@transaction.atomic
def amend_report(report, actor, draft, request=None):
    report = ImagingReport.objects.select_for_update().get(pk=report.pk)
    if report.status != ImagingReportStatus.RELEASED:
        raise NextCareApiError(
            code="REPORT_NOT_RELEASED",
            message="Only a released report can be amended.",
            status_code=409,
        )
    old = report.versions.get(version=report.current_version)
    old.status = ImagingReportStatus.SUPERSEDED
    old.save(update_fields=["status"])
    report.current_version += 1
    report.status = ImagingReportStatus.DRAFT
    report.approved_by = report.approved_at = report.released_by = (
        report.released_at
    ) = None
    report.save()
    ImagingReportVersion.objects.create(
        report=report, version=report.current_version, authored_by=actor, **draft
    )
    tx_extra = {"request": request} if request is not None else {}
    transition(report.order, to_status="reported", actor=actor, reason="report_amended", **tx_extra)
    _audit(request, actor, "rad.report.amended", "ImagingReport", getattr(report, "id", report.pk), after={"version": report.current_version})
    return report


@transaction.atomic
def store_order_attachment(*, order, actor, uploaded_file, report=None, request=None):
    filename = Path(getattr(uploaded_file, "name", "") or "").name
    ext = Path(filename).suffix.lower()
    content_type = (getattr(uploaded_file, "content_type", "") or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_RAD_ATTACHMENT_TYPES or ext not in ALLOWED_RAD_ATTACHMENT_TYPES[content_type]:
        raise NextCareApiError(
            code="UNSUPPORTED_FILE_TYPE",
            message="Only PDF, PNG, JPEG, or WebP imaging attachments are allowed.",
            status_code=415,
        )
    raw_bytes = uploaded_file.read()
    size = len(raw_bytes)
    if size < 1 or size > MAX_RAD_ATTACHMENT_BYTES:
        raise NextCareApiError(
            code="INVALID_FILE_SIZE",
            message="Attachment size must be between 1 byte and 10 MiB.",
            status_code=400,
        )
    if report is not None and report.order_id != order.id:
        raise NextCareApiError(
            code="ATTACHMENT_REPORT_MISMATCH",
            message="Attachment report does not match this imaging order.",
            status_code=422,
        )
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    storage_key = f"radiology/{order.hospital_id}/{order.id}/{uuid.uuid4().hex}{ext}"
    dest = Path(settings.MEDIA_ROOT) / storage_key
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw_bytes)
    attachment = ImagingAttachment.objects.create(
        hospital_id=order.hospital_id,
        order=order,
        report=report,
        storage_key=storage_key,
        original_filename=filename[:255],
        content_type=content_type,
        byte_size=size,
        sha256=sha256,
        status=AttachmentStatus.QUARANTINED,
        uploaded_by=actor,
    )
    _audit(request, actor, "rad.attachment.uploaded", "ImagingAttachment", attachment.id, after={"filename": attachment.original_filename, "sha256": sha256})
    return attachment
