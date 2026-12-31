import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from datetime import time as dt_time
from typing import Any
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import F, Prefetch, Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.realtime import RealtimePayloadError, emit_workspace_event
from apps.iam.models import AccountState, PermissionAction, WorkspaceGrant
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.opd.models import Encounter, EncounterStatus
from apps.opd.services import (
    authorize_doctor_encounter_access,
    filter_encounters_for_doctor,
    resolve_active_r03_doctor_context,
)
from apps.patients.models import IdentityStatus

from .models import Medicine, Prescription, PrescriptionItem, PrescriptionStatus
from .serializers import MedicineSerializer, PrescriptionSerializer

logger = logging.getLogger("nextcare.prescriptions")
IST_ZONE = ZoneInfo("Asia/Kolkata")
TRANSIENT_PG_SQLSTATES = frozenset({"40001", "40P01"})
MAX_SERIALIZATION_RETRIES = 3


@dataclass(frozen=True)
class PrescriptionMutationResult:
    status_code: int
    payload: dict[str, Any]


def _pgcode_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def _is_transient_pg_error(exc: BaseException) -> bool:
    return _pgcode_from_exc(exc) in TRANSIENT_PG_SQLSTATES


def _parse_uuid_or_404(raw_id: str, label: str = "Resource") -> uuid.UUID:
    try:
        return uuid.UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{label} was not found.",
            status_code=404,
        ) from exc


def _caller_role_and_grant(request) -> tuple[str, WorkspaceGrant | None]:
    grant = getattr(request, "active_grant", None)
    if grant is None:
        session = getattr(request, "auth", None)
        if session is not None:
            grant = getattr(session, "active_grant", None)
    if grant is None:
        return "", None
    return grant.user_role.role.code, grant


def _record_denial_and_raise(
    *,
    request=None,
    actor_user=None,
    actor_role_code: str = "",
    resource_type: str = "Prescription",
    resource_id=None,
    reason: str,
    message: str,
    record_denial_audit: bool = True,
    denial_sink: dict[str, Any] | None = None,
) -> None:
    payload = {
        "request": request,
        "actor_user": (
            actor_user
            if actor_user is not None and getattr(actor_user, "is_authenticated", False)
            else None
        ),
        "actor_role_code": actor_role_code,
        "action": "auth.permission_denied",
        "module_code": "FR-RX",
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": AuditOutcome.DENIED,
        "reason": reason,
    }
    if denial_sink is not None:
        denial_sink.clear()
        denial_sink.update(payload)
    elif record_denial_audit:
        record_audit_event(**payload)
    raise PermissionDenied(message)


def consistent_prescriptions():
    return Prescription.objects.filter(
        encounter__patient_id=F("patient_id"),
        encounter__department_id=F("department_id"),
        department__hospital_id=F("patient__hospital_id"),
    )


def _prescription_queryset():
    return consistent_prescriptions().select_related(
        "encounter",
        "patient",
        "doctor",
        "doctor__user",
        "department",
        "prescribed_by",
        "finalized_by",
        "cancelled_by",
        "amended_from",
    ).prefetch_related(
        Prefetch(
            "items",
            queryset=PrescriptionItem.objects.select_related("medicine").order_by(
                "line_number"
            ),
        ),
        Prefetch(
            "amendments",
            queryset=Prescription.objects.only(
                "id", "prescription_number", "status", "amended_from_id"
            ).order_by("created_at"),
        ),
    )


def _resolve_active_pharmacist_or_admin_context(
    *,
    request,
    allowed_roles: tuple[str, ...],
    required_permission: tuple[str, str, str],
    audit_resource_type: str = "Prescription",
) -> tuple[str, WorkspaceGrant]:
    user = getattr(request, "user", None)
    role_code, grant = _caller_role_and_grant(request)
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
        or getattr(user, "account_state", None) != AccountState.ACTIVE
        or grant is None
    ):
        _record_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            resource_type=audit_resource_type,
            reason="inactive_or_unauthenticated_actor",
            message="Authenticated active session and grant required.",
        )

    expected_ws_map = {"R-01": "administration", "R-06": "pharmacy"}
    active_grant = (
        active_grants_for_user(user)
        .filter(
            id=grant.id,
            user_role__role__code__in=allowed_roles,
        )
        .first()
    )
    if active_grant is None:
        _record_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            resource_type=audit_resource_type,
            reason="inactive_or_unauthorized_grant",
            message="Active authorized role grant is required.",
        )

    actual_role = active_grant.user_role.role.code
    if active_grant.workspace.slug != expected_ws_map.get(actual_role):
        _record_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=actual_role,
            resource_type=audit_resource_type,
            reason=f"workspace_forbidden:{active_grant.workspace.slug}",
            message="Workspace is not authorized for this operation.",
        )

    mod, res, act = required_permission
    if not has_scoped_permission(
        user,
        active_grant,
        module_code=mod,
        resource_code=res,
        action=act,
        department_id=active_grant.user_role.department_id,
    ):
        _record_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=actual_role,
            resource_type=audit_resource_type,
            reason=f"missing_permission:{mod}:{res}:{act}",
            message="Required prescription permission is not granted.",
        )
    return actual_role, active_grant


def _safe_emit_rx_realtime(
    *,
    event_type: str,
    prescription: Prescription,
    correlation_id: uuid.UUID,
) -> None:
    """Emit zero-PHI post-commit invalidation events without exposing drug/patient details."""
    base_payload = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "resource_type": "prescription",
        "resource_id": str(prescription.id),
        "version": int(prescription.version),
        "occurred_at": timezone.now().isoformat(),
        "correlation_id": str(correlation_id),
        "status": prescription.status,
    }
    group_targets: list[tuple[str, dict[str, Any]]] = [
        (
            "workspace_doctor",
            {
                **base_payload,
                "department_id": str(prescription.department_id),
            },
        )
    ]
    if event_type in ("prescription.finalized", "prescription.cancelled"):
        group_targets.append(("workspace_pharmacy", dict(base_payload)))

    for group_name, payload in group_targets:
        try:
            emit_workspace_event(group_name, payload)
        except RealtimePayloadError:
            raise
        except (OSError, ConnectionError, TimeoutError, RedisError) as exc:
            logger.warning(
                "rx_realtime_emit_failed group=%s event_type=%s err=%s",
                group_name,
                event_type,
                exc.__class__.__name__,
            )


def list_medicines_queryset(request):
    """Search Medicine master with strict role authorization (doctors see active only)."""
    role_code, _ = _caller_role_and_grant(request)
    if role_code == "R-03":
        resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "medicine", PermissionAction.VIEW),),
            audit_module_code="FR-RX",
            audit_resource_type="Medicine",
        )
        include_inactive = False
    elif role_code in ("R-01", "R-06"):
        _resolve_active_pharmacist_or_admin_context(
            request=request,
            allowed_roles=("R-01", "R-06"),
            required_permission=("FR-RX", "medicine", PermissionAction.VIEW),
            audit_resource_type="Medicine",
        )
        include_inactive = (
            role_code == "R-01"
            and (request.query_params.get("include_inactive") or "").strip().lower()
            == "true"
        )
    else:
        _record_denial_and_raise(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            resource_type="Medicine",
            reason=f"role_forbidden_medicine_search:{role_code}",
            message="Medicine master search is restricted to authorized clinicians, pharmacists, and administrators.",
        )

    qs = Medicine.objects.all()
    if not include_inactive:
        qs = qs.filter(is_active=True)

    search_raw = (request.query_params.get("search") or "").strip()
    if search_raw:
        qs = qs.filter(
            Q(medicine_code__icontains=search_raw)
            | Q(generic_name__icontains=search_raw)
            | Q(brand_name__icontains=search_raw)
            | Q(strength__icontains=search_raw)
        )

    form_raw = (request.query_params.get("dosage_form") or "").strip()
    if form_raw:
        qs = qs.filter(dosage_form=form_raw)

    route_raw = (request.query_params.get("route") or "").strip().lower()
    if route_raw:
        qs = qs.filter(
            Q(default_route__iexact=route_raw)
            | Q(applicable_routes__contains=[route_raw])
        )

    return qs.order_by("generic_name", "medicine_code", "id")


def create_medicine_record(
    request, validated_data: dict[str, Any]
) -> dict[str, Any]:
    """Master-data admin creation of canonical Medicine records (R-01 only)."""
    _resolve_active_pharmacist_or_admin_context(
        request=request,
        allowed_roles=("R-01",),
        required_permission=("FR-RX", "medicine", PermissionAction.CONFIGURE),
        audit_resource_type="Medicine",
    )
    try:
        with transaction.atomic():
            med = Medicine.objects.create(
                medicine_code=validated_data["medicine_code"],
                generic_name=validated_data["generic_name"],
                brand_name=validated_data.get("brand_name", ""),
                strength=validated_data.get("strength", ""),
                dosage_form=validated_data["dosage_form"],
                applicable_routes=validated_data.get("applicable_routes", []),
                default_route=validated_data.get("default_route", ""),
                manufacturer=validated_data.get("manufacturer", ""),
                schedule_category=validated_data.get("schedule_category", ""),
                is_active=validated_data.get("is_active", True),
                created_by=request.user,
                updated_by=request.user,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                actor_role_code="R-01",
                action="medicine.created",
                module_code="FR-RX",
                resource_type="Medicine",
                resource_id=med.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "medicine_code": med.medicine_code,
                    "generic_name": med.generic_name,
                    "is_active": med.is_active,
                },
            )
            return MedicineSerializer(med).data
    except IntegrityError as exc:
        raise NextCareApiError(
            code="DUPLICATE_MEDICINE_CODE",
            message=f"Medicine code '{validated_data['medicine_code']}' already exists.",
            status_code=409,
        ) from exc


def update_medicine_record(
    request, medicine_id_raw: str, validated_data: dict[str, Any]
) -> dict[str, Any]:
    """Master-data admin update of canonical Medicine records (existing Rx snapshots stay frozen)."""
    med_uuid = _parse_uuid_or_404(medicine_id_raw, "Medicine")
    _resolve_active_pharmacist_or_admin_context(
        request=request,
        allowed_roles=("R-01",),
        required_permission=("FR-RX", "medicine", PermissionAction.CONFIGURE),
        audit_resource_type="Medicine",
    )
    with transaction.atomic():
        med = Medicine.objects.select_for_update().filter(id=med_uuid).first()
        if med is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Medicine was not found.",
                status_code=404,
            )
        for field in (
            "generic_name",
            "brand_name",
            "strength",
            "dosage_form",
            "applicable_routes",
            "default_route",
            "manufacturer",
            "schedule_category",
            "is_active",
        ):
            if field in validated_data:
                setattr(med, field, validated_data[field])
        if med.default_route and med.applicable_routes and (
            med.default_route not in med.applicable_routes
        ):
            raise ValidationError(
                {"default_route": ["default_route must be included in applicable_routes."]}
            )
        med.updated_by = request.user
        med.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-01",
            action="medicine.updated",
            module_code="FR-RX",
            resource_type="Medicine",
            resource_id=med.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "medicine_code": med.medicine_code,
                "generic_name": med.generic_name,
                "strength": med.strength,
                "is_active": med.is_active,
            },
        )
        return MedicineSerializer(med).data


def list_doctor_rx_encounters(request) -> list[dict[str, Any]]:
    """Return strictly assigned-doctor Encounters in R-03 department scope for Prescription UI."""
    qs = filter_encounters_for_doctor(
        request=request,
        required_permissions=(("FR-RX", "prescription", PermissionAction.VIEW),),
    ).exclude(patient__identity_status=IdentityStatus.MERGED)

    status_raw = (request.query_params.get("status") or "").strip()
    if status_raw:
        if status_raw not in EncounterStatus.values:
            raise ValidationError(
                {"status": [f"Unsupported encounter status '{status_raw}'."]}
            )
        qs = qs.filter(status=status_raw)

    search_raw = (request.query_params.get("search") or "").strip()
    if search_raw:
        qs = qs.filter(
            Q(encounter_number__icontains=search_raw)
            | Q(patient__uhid__icontains=search_raw)
            | Q(patient__first_name__icontains=search_raw)
            | Q(patient__last_name__icontains=search_raw)
        )

    rows = []
    for enc in qs.order_by("-created_at")[:100]:
        rows.append(
            {
                "encounter_id": enc.id,
                "encounter_number": enc.encounter_number,
                "encounter_status": enc.status,
                "visit_type": enc.visit_type,
                "reason": enc.reason,
                "department_id": enc.department_id,
                "department_code": enc.department.code,
                "department_name": enc.department.name,
                "patient_id": enc.patient_id,
                "patient_uhid": enc.patient.uhid,
                "patient_name": enc.patient.full_name,
                "patient_date_of_birth": enc.patient.date_of_birth,
                "patient_approximate_age": enc.patient.age_years_estimate,
                "patient_sex": enc.patient.sex_at_registration,
                "doctor_id": enc.doctor_id,
                "doctor_name": enc.doctor.user.full_name if enc.doctor_id else None,
                "created_at": enc.created_at,
            }
        )
    return rows


def list_prescriptions_queryset(request):
    """List authorized prescriptions (R-03 assigned doctor own rows; R-06 finalized/cancelled only)."""
    role_code, _ = _caller_role_and_grant(request)

    dept_raw = (request.query_params.get("department_id") or "").strip()
    target_dept_id = (
        _parse_uuid_or_404(dept_raw, "Department") if dept_raw else None
    )
    enc_raw = (request.query_params.get("encounter_id") or "").strip()
    enc_uuid = _parse_uuid_or_404(enc_raw, "Encounter") if enc_raw else None
    pat_raw = (request.query_params.get("patient_id") or "").strip()
    pat_uuid = _parse_uuid_or_404(pat_raw, "Patient") if pat_raw else None

    qs = _prescription_queryset()

    if role_code == "R-03":
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "prescription", PermissionAction.VIEW),),
            target_department_id=target_dept_id,
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        qs = qs.filter(
            doctor_id=doctor_ctx.doctor_profile.id,
            department_id=doctor_ctx.department_id,
        )
        if enc_uuid is not None:
            enc = (
                Encounter.objects.select_related("doctor", "doctor__user", "department")
                .filter(id=enc_uuid)
                .first()
            )
            if enc is not None:
                authorize_doctor_encounter_access(
                    enc,
                    request=request,
                    doctor_ctx=doctor_ctx,
                    required_permissions=(
                        ("FR-RX", "prescription", PermissionAction.VIEW),
                    ),
                    audit_module_code="FR-RX",
                )
            qs = qs.filter(encounter_id=enc_uuid)
    elif role_code == "R-06":
        _, pharmacy_grant = _resolve_active_pharmacist_or_admin_context(
            request=request,
            allowed_roles=("R-06",),
            required_permission=("FR-RX", "prescription", PermissionAction.VIEW),
            audit_resource_type="Prescription",
        )
        pharmacy_department = pharmacy_grant.user_role.department
        if pharmacy_department is None:
            return qs.none()
        qs = qs.filter(
            patient__hospital_id=pharmacy_department.hospital_id,
            department__hospital_id=pharmacy_department.hospital_id,
            encounter__department__hospital_id=pharmacy_department.hospital_id,
            encounter__patient_id=F("patient_id"),
            status__in=[PrescriptionStatus.FINALIZED, PrescriptionStatus.CANCELLED],
        )
        if enc_uuid is not None:
            qs = qs.filter(encounter_id=enc_uuid)
    else:
        _record_denial_and_raise(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            reason=f"role_forbidden:{role_code}",
            message="Prescription records are restricted to authorized prescribers and pharmacists.",
        )

    if pat_uuid is not None:
        qs = qs.filter(patient_id=pat_uuid)

    status_raw = (request.query_params.get("status") or "").strip()
    if status_raw:
        if status_raw not in PrescriptionStatus.values:
            raise ValidationError(
                {"status": [f"Unsupported prescription status '{status_raw}'."]}
            )
        if role_code == "R-06" and status_raw == PrescriptionStatus.DRAFT:
            return qs.none()
        qs = qs.filter(status=status_raw)

    date_raw = (request.query_params.get("date") or "").strip()
    if date_raw:
        parsed_date = parse_date(date_raw)
        if parsed_date is None:
            raise ValidationError({"date": ["date must be YYYY-MM-DD."]})
        start_dt = datetime.combine(parsed_date, dt_time.min, tzinfo=IST_ZONE)
        end_dt = datetime.combine(parsed_date, dt_time.max, tzinfo=IST_ZONE)
        qs = qs.filter(created_at__gte=start_dt, created_at__lte=end_dt)

    search_raw = (request.query_params.get("search") or "").strip()
    if search_raw:
        qs = qs.filter(
            Q(prescription_number__icontains=search_raw)
            | Q(encounter__encounter_number__icontains=search_raw)
            | Q(patient__uhid__icontains=search_raw)
            | Q(patient__first_name__icontains=search_raw)
            | Q(patient__last_name__icontains=search_raw)
        )

    return qs.order_by("-created_at", "id")


def get_authorized_prescription(
    request,
    prescription_id_raw: str,
    *,
    required_doctor_action: str = PermissionAction.VIEW,
    allow_pharmacist_read: bool = True,
) -> Prescription:
    """Fetch Prescription enforcing strict assigned-doctor or pharmacist finalized-read scope."""
    rx_uuid = _parse_uuid_or_404(prescription_id_raw, "Prescription")
    role_code, _ = _caller_role_and_grant(request)

    prescription = _prescription_queryset().filter(id=rx_uuid).first()
    if prescription is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Prescription was not found.",
            status_code=404,
        )

    if role_code == "R-03":
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(
                ("FR-RX", "prescription", required_doctor_action),
            ),
            target_department_id=prescription.department_id,
            target_resource_id=prescription.id,
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        authorize_doctor_encounter_access(
            prescription.encounter,
            request=request,
            doctor_ctx=doctor_ctx,
            required_permissions=(
                ("FR-RX", "prescription", required_doctor_action),
            ),
            audit_module_code="FR-RX",
        )
        if prescription.doctor_id != doctor_ctx.doctor_profile.id:
            _record_denial_and_raise(
                request=request,
                actor_user=request.user,
                actor_role_code="R-03",
                resource_id=prescription.id,
                reason=f"not_assigned_prescriber:{prescription.id}",
                message="Only the prescribing assigned doctor may access this prescription.",
            )
        return prescription

    if allow_pharmacist_read and role_code == "R-06":
        _, pharmacy_grant = _resolve_active_pharmacist_or_admin_context(
            request=request,
            allowed_roles=("R-06",),
            required_permission=("FR-RX", "prescription", PermissionAction.VIEW),
            audit_resource_type="Prescription",
        )
        pharmacy_department = pharmacy_grant.user_role.department
        if (
            pharmacy_department is None
            or prescription.patient.hospital_id != pharmacy_department.hospital_id
            or prescription.department.hospital_id != pharmacy_department.hospital_id
            or prescription.encounter.department.hospital_id != pharmacy_department.hospital_id
            or prescription.encounter.patient_id != prescription.patient_id
        ):
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Prescription was not found.", status_code=404
            )
        if prescription.status not in (
            PrescriptionStatus.FINALIZED,
            PrescriptionStatus.CANCELLED,
        ):
            _record_denial_and_raise(
                request=request,
                actor_user=request.user,
                actor_role_code="R-06",
                resource_id=prescription.id,
                reason="draft_prescription_restricted_pharmacy",
                message="Pharmacists may only view finalized or cancelled prescriptions.",
            )
        return prescription

    _record_denial_and_raise(
        request=request,
        actor_user=request.user,
        actor_role_code=role_code,
        resource_id=prescription.id,
        reason=f"role_forbidden:{role_code}",
        message="Access to prescription records is restricted.",
    )
    raise AssertionError("Unreachable")


def _validate_encounter_for_rx_write(
    encounter: Encounter,
    *,
    supplied_patient_id=None,
    supplied_department_id=None,
    allow_completed: bool = False,
) -> None:
    if encounter.patient.hospital_id != encounter.department.hospital_id:
        raise NextCareApiError(
            code="CLINICAL_CONTEXT_MISMATCH",
            message="Patient and encounter must belong to the same hospital.",
            status_code=409,
        )
    if encounter.patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_IDENTITY_MERGED",
            message="Cannot prescribe for a merged patient identity.",
            status_code=409,
        )
    if not encounter.department.is_active or not encounter.department.is_clinical:
        raise NextCareApiError(
            code="ENCOUNTER_INVALID_CONTEXT",
            message="Encounter department must be active and clinical.",
            status_code=409,
        )
    if supplied_patient_id is not None and supplied_patient_id != encounter.patient_id:
        raise NextCareApiError(
            code="PATIENT_ENCOUNTER_MISMATCH",
            message="Supplied patient_id does not match canonical Encounter patient.",
            status_code=409,
        )
    if (
        supplied_department_id is not None
        and supplied_department_id != encounter.department_id
    ):
        raise NextCareApiError(
            code="CLINICAL_CONTEXT_MISMATCH",
            message="Supplied department_id does not match canonical Encounter department.",
            status_code=409,
        )
    if not allow_completed and encounter.status == EncounterStatus.COMPLETED:
        raise NextCareApiError(
            code="ENCOUNTER_ALREADY_COMPLETED",
            message="Prescriptions cannot be created, modified, or finalized after consultation completion.",
            status_code=409,
        )


def _format_display_name(generic_name: str, brand_name: str) -> str:
    brand_clean = brand_name.strip()
    if brand_clean:
        return f"{generic_name.strip()} ({brand_clean})"
    return generic_name.strip()


def _format_medicine_display_snapshot(med: Medicine) -> str:
    return _format_display_name(med.generic_name, med.brand_name)


def _serialize_item_hash(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_non_formulary": bool(item.get("is_non_formulary", False)),
        "medicine_id": str(item["medicine_id"]) if item.get("medicine_id") else None,
        "generic_name": item.get("generic_name", ""),
        "brand_name": item.get("brand_name", ""),
        "strength": item.get("strength", ""),
        "dosage_form": item.get("dosage_form", ""),
        "non_formulary_reason": item.get("non_formulary_reason", ""),
        "dose": str(item["dose"]),
        "dose_unit": item["dose_unit"],
        "route": item["route"],
        "frequency": item["frequency"],
        "duration": item["duration"],
        "duration_unit": item["duration_unit"],
        "quantity": str(item["quantity"]) if item.get("quantity") is not None else None,
        "instructions": item.get("instructions", ""),
        "substitution_allowed": bool(item.get("substitution_allowed", False)),
    }


def _create_validated_items(
    *,
    prescription: Prescription,
    items_data: list[dict[str, Any]],
) -> None:
    if not items_data:
        return
    med_ids = sorted(
        {
            str(item["medicine_id"])
            for item in items_data
            if not item.get("is_non_formulary") and item.get("medicine_id") is not None
        }
    )
    medicines_by_id = (
        {
            med.id: med
            for med in Medicine.objects.select_for_update()
            .filter(id__in=med_ids)
            .order_by("id")
        }
        if med_ids
        else {}
    )
    for idx, item in enumerate(items_data, start=1):
        route_val = item["route"].strip()
        if item.get("is_non_formulary"):
            generic_name = (item.get("generic_name") or "").strip()
            brand_name = (item.get("brand_name") or "").strip()
            strength = (item.get("strength") or "").strip()
            dosage_form = (item.get("dosage_form") or "").strip().lower()
            reason = (item.get("non_formulary_reason") or "").strip()
            if (
                item.get("medicine_id") is not None
                or not generic_name
                or not strength
                or not dosage_form
                or len(reason) < 3
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Non-formulary items require generic name, strength, dosage form, and reason without medicine_id.",
                    status_code=400,
                )
            PrescriptionItem.objects.create(
                prescription=prescription,
                line_number=idx,
                medicine=None,
                is_non_formulary=True,
                non_formulary_reason=reason,
                medicine_code_snapshot="NON-FORMULARY",
                medicine_name_snapshot=_format_display_name(generic_name, brand_name),
                generic_name_snapshot=generic_name,
                brand_name_snapshot=brand_name,
                strength_snapshot=strength,
                dosage_form_snapshot=dosage_form,
                dose=item["dose"],
                dose_unit=item["dose_unit"],
                route=route_val,
                frequency=item["frequency"],
                duration=item["duration"],
                duration_unit=item["duration_unit"],
                quantity=item.get("quantity"),
                instructions=item.get("instructions", ""),
                substitution_allowed=bool(item.get("substitution_allowed", False)),
            )
            continue

        med_id = item.get("medicine_id")
        med = medicines_by_id.get(med_id) if med_id is not None else None
        if med is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message=f"Medicine '{med_id}' was not found.",
                status_code=404,
            )
        if not med.is_active:
            raise NextCareApiError(
                code="MEDICINE_INACTIVE",
                message=f"Medicine '{med.medicine_code}' is inactive and cannot be prescribed.",
                status_code=409,
            )
        allowed_routes = {
            r.strip().lower() for r in (med.applicable_routes or []) if r and r.strip()
        }
        if allowed_routes and route_val.lower() not in allowed_routes:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=(
                    f"Route '{route_val}' is invalid for medicine '{med.medicine_code}'. "
                    f"Allowed routes: {', '.join(sorted(allowed_routes))}."
                ),
                status_code=400,
                field_errors={
                    "route": [
                        f"Route '{route_val}' is not approved for '{med.medicine_code}'."
                    ]
                },
            )

        PrescriptionItem.objects.create(
            prescription=prescription,
            line_number=idx,
            medicine=med,
            is_non_formulary=False,
            non_formulary_reason="",
            medicine_code_snapshot=med.medicine_code,
            medicine_name_snapshot=_format_medicine_display_snapshot(med),
            generic_name_snapshot=med.generic_name,
            brand_name_snapshot=med.brand_name,
            strength_snapshot=med.strength,
            dosage_form_snapshot=med.dosage_form,
            dose=item["dose"],
            dose_unit=item["dose_unit"],
            route=route_val,
            frequency=item["frequency"],
            duration=item["duration"],
            duration_unit=item["duration_unit"],
            quantity=item.get("quantity"),
            instructions=item.get("instructions", ""),
            substitution_allowed=bool(item.get("substitution_allowed", False)),
        )


def create_prescription(
    request,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> PrescriptionMutationResult:
    """Create a draft Prescription linked strictly to caller's assigned active Encounter."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    encounter_id = validated_data["encounter_id"]
    supplied_patient_id = validated_data.get("patient_id")
    supplied_dept_id = validated_data.get("department_id")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "prescription", PermissionAction.CREATE),),
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        enc_preview = (
            Encounter.objects.select_related("department", "doctor", "doctor__user")
            .filter(id=encounter_id)
            .first()
        )
        if enc_preview is not None:
            authorize_doctor_encounter_access(
                enc_preview,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=(
                    ("FR-RX", "prescription", PermissionAction.CREATE),
                ),
                audit_module_code="FR-RX",
            )

    _pre_check()

    hash_payload = {
        "encounter_id": str(encounter_id),
        "patient_id": str(supplied_patient_id) if supplied_patient_id else None,
        "department_id": str(supplied_dept_id) if supplied_dept_id else None,
        "clinical_instructions": validated_data.get("clinical_instructions", ""),
        "valid_until": (
            validated_data["valid_until"].isoformat()
            if validated_data.get("valid_until")
            else None
        ),
        "items": [
            _serialize_item_hash(i)
            for i in validated_data.get("items", [])
        ],
    }
    lease = acquire_idempotency_lease(
        scope="FR-RX:create_prescription",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return PrescriptionMutationResult(status_code=200, payload=lease.cached_body or {})

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .filter(id=encounter_id)
                        .first()
                    )
                    if encounter is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Encounter was not found.",
                            status_code=404,
                        )
                    doctor_ctx = resolve_active_r03_doctor_context(
                        request=request,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CREATE),
                        ),
                        target_department_id=encounter.department_id,
                        target_resource_id=encounter.id,
                        audit_module_code="FR-RX",
                        audit_resource_type="Prescription",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        doctor_ctx=doctor_ctx,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CREATE),
                        ),
                        audit_module_code="FR-RX",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    _validate_encounter_for_rx_write(
                        encounter,
                        supplied_patient_id=supplied_patient_id,
                        supplied_department_id=supplied_dept_id,
                    )

                    rx_number, _, _ = allocate_sequence_number(
                        "PRESCRIPTION", default_prefix="RX", default_padding=6
                    )
                    prescription = Prescription.objects.create(
                        prescription_number=rx_number,
                        encounter=encounter,
                        patient=encounter.patient,
                        doctor=doctor_ctx.doctor_profile,
                        department=encounter.department,
                        prescribed_by=doctor_ctx.user,
                        prescriber_name_snapshot=doctor_ctx.user.full_name,
                        prescriber_registration_number_snapshot=(
                            doctor_ctx.doctor_profile.registration_number or ""
                        ),
                        department_name_snapshot=encounter.department.name,
                        status=PrescriptionStatus.DRAFT,
                        clinical_instructions=validated_data.get(
                            "clinical_instructions", ""
                        ),
                        valid_until=validated_data.get("valid_until"),
                    )
                    _create_validated_items(
                        prescription=prescription,
                        items_data=validated_data.get("items", []),
                    )
                    prescription = _prescription_queryset().get(id=prescription.id)
                    body = PrescriptionSerializer(prescription).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code="R-03",
                        action="prescription.created",
                        module_code="FR-RX",
                        resource_type="Prescription",
                        resource_id=prescription.id,
                        outcome=AuditOutcome.SUCCESS,
                        after_snapshot={
                            "prescription_number": prescription.prescription_number,
                            "encounter_id": str(prescription.encounter_id),
                            "patient_id": str(prescription.patient_id),
                            "status": prescription.status,
                            "item_count": len(body["items"]),
                        },
                    )
                    transaction.on_commit(
                        lambda p=prescription, c=corr_id: _safe_emit_rx_realtime(
                            event_type="prescription.created",
                            prescription=p,
                            correlation_id=c,
                        )
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=201,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit creating prescription.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return PrescriptionMutationResult(status_code=201, payload=payload)


def update_prescription(
    request,
    prescription_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> PrescriptionMutationResult:
    """Update draft prescription instructions/items using exact UPDATE authorization."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rx_uuid = _parse_uuid_or_404(prescription_id_raw, "Prescription")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "prescription", PermissionAction.UPDATE),),
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        preview = (
            Prescription.objects.select_related("encounter", "encounter__doctor__user", "department")
            .filter(id=rx_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=(
                    ("FR-RX", "prescription", PermissionAction.UPDATE),
                ),
                audit_module_code="FR-RX",
            )

    _pre_check()

    hash_payload = {
        "prescription_id": str(rx_uuid),
        "clinical_instructions": validated_data.get("clinical_instructions"),
        "valid_until": (
            validated_data["valid_until"].isoformat()
            if validated_data.get("valid_until")
            else None
        ),
        "has_valid_until": "valid_until" in validated_data,
        "has_items": "items" in validated_data,
        "items": [
            _serialize_item_hash(i)
            for i in validated_data.get("items", [])
        ]
        if "items" in validated_data
        else None,
        "expected_version": validated_data.get("expected_version"),
    }
    lease = acquire_idempotency_lease(
        scope=f"FR-RX:update_prescription:{rx_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return PrescriptionMutationResult(status_code=200, payload=lease.cached_body or {})

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    rx_head = (
                        Prescription.objects.filter(id=rx_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if rx_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Prescription was not found.",
                            status_code=404,
                        )
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .get(id=rx_head["encounter_id"])
                    )
                    prescription = (
                        _prescription_queryset()
                        .select_for_update(of=("self",))
                        .get(id=rx_uuid)
                    )
                    doctor_ctx = resolve_active_r03_doctor_context(
                        request=request,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.UPDATE),
                        ),
                        target_department_id=prescription.department_id,
                        target_resource_id=prescription.id,
                        audit_module_code="FR-RX",
                        audit_resource_type="Prescription",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        doctor_ctx=doctor_ctx,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.UPDATE),
                        ),
                        audit_module_code="FR-RX",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    if prescription.status != PrescriptionStatus.DRAFT:
                        raise NextCareApiError(
                            code="PRESCRIPTION_IMMUTABLE",
                            message="Only draft prescriptions may be edited.",
                            status_code=409,
                            details={"current_status": prescription.status},
                        )
                    _validate_encounter_for_rx_write(encounter)

                    expected_version = validated_data.get("expected_version")
                    if (
                        expected_version is not None
                        and prescription.version != expected_version
                    ):
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Prescription was modified concurrently.",
                            status_code=409,
                        )

                    if "clinical_instructions" in validated_data:
                        prescription.clinical_instructions = validated_data[
                            "clinical_instructions"
                        ]
                    if "valid_until" in validated_data:
                        prescription.valid_until = validated_data["valid_until"]
                    if "items" in validated_data:
                        PrescriptionItem.objects.get_queryset().delete_for_draft_edit(
                            prescription
                        )
                        _create_validated_items(
                            prescription=prescription,
                            items_data=validated_data["items"],
                        )

                    prescription.version += 1
                    prescription.save()
                    prescription = _prescription_queryset().get(id=prescription.id)
                    body = PrescriptionSerializer(prescription).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code="R-03",
                        action="prescription.updated",
                        module_code="FR-RX",
                        resource_type="Prescription",
                        resource_id=prescription.id,
                        outcome=AuditOutcome.SUCCESS,
                        after_snapshot={
                            "prescription_number": prescription.prescription_number,
                            "status": prescription.status,
                            "version": prescription.version,
                            "item_count": len(body["items"]),
                        },
                    )
                    transaction.on_commit(
                        lambda p=prescription, c=corr_id: _safe_emit_rx_realtime(
                            event_type="prescription.updated",
                            prescription=p,
                            correlation_id=c,
                        )
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=200,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit updating prescription.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return PrescriptionMutationResult(status_code=200, payload=payload)


def finalize_prescription(
    request,
    prescription_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> PrescriptionMutationResult:
    """Atomically finalize a draft Prescription under strict R-03 APPROVE authorization."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rx_uuid = _parse_uuid_or_404(prescription_id_raw, "Prescription")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "prescription", PermissionAction.APPROVE),),
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        preview = (
            Prescription.objects.select_related("encounter", "encounter__doctor__user", "department")
            .filter(id=rx_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=(
                    ("FR-RX", "prescription", PermissionAction.APPROVE),
                ),
                audit_module_code="FR-RX",
            )

    _pre_check()

    lease = acquire_idempotency_lease(
        scope=f"FR-RX:finalize_prescription:{rx_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "prescription_id": str(rx_uuid),
                "expected_version": validated_data.get("expected_version"),
                "non_formulary_reviewed": bool(
                    validated_data.get("non_formulary_reviewed", False)
                ),
            }
        ),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return PrescriptionMutationResult(status_code=200, payload=lease.cached_body or {})

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    rx_head = (
                        Prescription.objects.filter(id=rx_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if rx_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Prescription was not found.",
                            status_code=404,
                        )
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .get(id=rx_head["encounter_id"])
                    )
                    prescription = (
                        _prescription_queryset()
                        .select_for_update(of=("self",))
                        .get(id=rx_uuid)
                    )
                    doctor_ctx = resolve_active_r03_doctor_context(
                        request=request,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.APPROVE),
                        ),
                        target_department_id=prescription.department_id,
                        target_resource_id=prescription.id,
                        audit_module_code="FR-RX",
                        audit_resource_type="Prescription",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        doctor_ctx=doctor_ctx,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.APPROVE),
                        ),
                        audit_module_code="FR-RX",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )

                    if prescription.status != PrescriptionStatus.DRAFT:
                        raise NextCareApiError(
                            code="INVALID_PRESCRIPTION_TRANSITION",
                            message=f"Only draft prescriptions can be finalized (current status '{prescription.status}').",
                            status_code=409,
                            details={"current_status": prescription.status},
                        )

                    _validate_encounter_for_rx_write(encounter)

                    expected_version = validated_data.get("expected_version")
                    if (
                        expected_version is not None
                        and prescription.version != expected_version
                    ):
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Prescription was modified concurrently.",
                            status_code=409,
                        )

                    items = list(prescription.items.select_related("medicine").order_by("line_number"))
                    if not items:
                        raise NextCareApiError(
                            code="VALIDATION_ERROR",
                            message="At least one prescribed medicine item is required before finalizing.",
                            status_code=400,
                            field_errors={
                                "items": ["Add at least one medicine item before finalizing."]
                            },
                        )
                    if not (prescription.clinical_instructions or "").strip():
                        raise NextCareApiError(
                            code="VALIDATION_ERROR",
                            message="General clinical instructions are required before finalizing.",
                            status_code=400,
                            field_errors={
                                "clinical_instructions": [
                                    "General clinical instructions are required before finalizing."
                                ]
                            },
                        )

                    has_non_formulary = any(item.is_non_formulary for item in items)
                    nf_reviewed = bool(
                        validated_data.get("non_formulary_reviewed", False)
                    )
                    if has_non_formulary and not nf_reviewed:
                        raise NextCareApiError(
                            code="VALIDATION_ERROR",
                            message=(
                                "Clinician safety and allergy review confirmation is required "
                                "before finalizing prescriptions with non-formulary medicines."
                            ),
                            status_code=400,
                            field_errors={
                                "non_formulary_reviewed": [
                                    "Confirm limited automated checks notice and clinician safety review before finalizing."
                                ]
                            },
                        )

                    med_ids = sorted(
                        {
                            str(item.medicine_id)
                            for item in items
                            if not item.is_non_formulary and item.medicine_id is not None
                        }
                    )
                    meds_locked = (
                        {
                            m.id: m
                            for m in Medicine.objects.select_for_update()
                            .filter(id__in=med_ids)
                            .order_by("id")
                        }
                        if med_ids
                        else {}
                    )
                    for item in items:
                        if item.is_non_formulary:
                            if (
                                item.medicine_id is not None
                                or not (item.generic_name_snapshot or "").strip()
                                or len((item.non_formulary_reason or "").strip()) < 3
                            ):
                                raise NextCareApiError(
                                    code="VALIDATION_ERROR",
                                    message="Non-formulary item snapshot and clinical reason are incomplete.",
                                    status_code=400,
                                )
                            continue
                        med = meds_locked.get(item.medicine_id)
                        if med is None or not med.is_active:
                            raise NextCareApiError(
                                code="MEDICINE_INACTIVE",
                                message=f"Medicine '{item.medicine_code_snapshot}' is no longer active.",
                                status_code=409,
                            )

                    now = timezone.now()
                    prescription.status = PrescriptionStatus.FINALIZED
                    prescription.finalized_by = doctor_ctx.user
                    prescription.finalized_at = now
                    prescription.non_formulary_review_confirmed = bool(
                        has_non_formulary and nf_reviewed
                    )
                    prescription.prescriber_name_snapshot = doctor_ctx.user.full_name
                    prescription.prescriber_registration_number_snapshot = (
                        doctor_ctx.doctor_profile.registration_number or ""
                    )
                    prescription.department_name_snapshot = encounter.department.name
                    prescription.version += 1
                    prescription.save()

                    prescription = _prescription_queryset().get(id=prescription.id)
                    body = PrescriptionSerializer(prescription).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code="R-03",
                        action="prescription.finalized",
                        module_code="FR-RX",
                        resource_type="Prescription",
                        resource_id=prescription.id,
                        outcome=AuditOutcome.SUCCESS,
                        before_snapshot={"status": PrescriptionStatus.DRAFT},
                        after_snapshot={
                            "prescription_number": prescription.prescription_number,
                            "encounter_id": str(prescription.encounter_id),
                            "patient_id": str(prescription.patient_id),
                            "status": prescription.status,
                            "version": prescription.version,
                            "item_count": len(items),
                            "has_non_formulary": has_non_formulary,
                            "non_formulary_review_confirmed": prescription.non_formulary_review_confirmed,
                        },
                    )
                    transaction.on_commit(
                        lambda p=prescription, c=corr_id: _safe_emit_rx_realtime(
                            event_type="prescription.finalized",
                            prescription=p,
                            correlation_id=c,
                        )
                    )
                    if django_apps.is_installed("apps.notifications"):
                        from apps.notifications.services import (
                            try_notify_scoped_recipients,
                        )

                        try_notify_scoped_recipients(
                            workspace_slug="pharmacy",
                            hospital_id=prescription.department.hospital_id,
                            required_permission=(
                                "FR-RX",
                                "prescription",
                                PermissionAction.VIEW,
                            ),
                            event_type="rx.finalized",
                            event_key=f"rx-fin-{prescription.id}",
                            title=f"Prescription {prescription.prescription_number} finalized",
                            message="A finalized outpatient prescription is ready for pharmacy view and print.",
                            resource_type="prescription",
                            resource_id=prescription.id,
                            module_code="FR-RX",
                            action_path="/portal/pharmacy",
                            correlation_id=corr_id,
                            created_by=doctor_ctx.user,
                        )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=200,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit finalizing prescription.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return PrescriptionMutationResult(status_code=200, payload=payload)


def cancel_prescription(
    request,
    prescription_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> PrescriptionMutationResult:
    """Controlled cancellation preserving original prescription and prescribed item snapshots."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rx_uuid = _parse_uuid_or_404(prescription_id_raw, "Prescription")
    reason = validated_data["cancellation_reason"].strip()

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(("FR-RX", "prescription", PermissionAction.CANCEL),),
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        preview = (
            Prescription.objects.select_related("encounter", "encounter__doctor__user", "department")
            .filter(id=rx_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=(
                    ("FR-RX", "prescription", PermissionAction.CANCEL),
                ),
                audit_module_code="FR-RX",
            )

    _pre_check()

    lease = acquire_idempotency_lease(
        scope=f"FR-RX:cancel_prescription:{rx_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "prescription_id": str(rx_uuid),
                "cancellation_reason": reason,
                "expected_version": validated_data.get("expected_version"),
            }
        ),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return PrescriptionMutationResult(status_code=200, payload=lease.cached_body or {})

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    rx_head = (
                        Prescription.objects.filter(id=rx_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if rx_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Prescription was not found.",
                            status_code=404,
                        )
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .get(id=rx_head["encounter_id"])
                    )
                    prescription = (
                        _prescription_queryset()
                        .select_for_update(of=("self",))
                        .get(id=rx_uuid)
                    )
                    doctor_ctx = resolve_active_r03_doctor_context(
                        request=request,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CANCEL),
                        ),
                        target_department_id=prescription.department_id,
                        target_resource_id=prescription.id,
                        audit_module_code="FR-RX",
                        audit_resource_type="Prescription",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        doctor_ctx=doctor_ctx,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CANCEL),
                        ),
                        audit_module_code="FR-RX",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )

                    if prescription.status == PrescriptionStatus.CANCELLED:
                        raise NextCareApiError(
                            code="INVALID_PRESCRIPTION_TRANSITION",
                            message="Prescription is already cancelled.",
                            status_code=409,
                        )

                    _validate_encounter_for_rx_write(encounter, allow_completed=True)

                    expected_version = validated_data.get("expected_version")
                    if (
                        expected_version is not None
                        and prescription.version != expected_version
                    ):
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Prescription was modified concurrently.",
                            status_code=409,
                        )

                    before_status = prescription.status
                    now = timezone.now()
                    prescription.status = PrescriptionStatus.CANCELLED
                    prescription.cancelled_by = doctor_ctx.user
                    prescription.cancelled_at = now
                    prescription.cancellation_reason = reason
                    prescription.version += 1
                    prescription.save()

                    prescription = _prescription_queryset().get(id=prescription.id)
                    body = PrescriptionSerializer(prescription).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code="R-03",
                        action="prescription.cancelled",
                        module_code="FR-RX",
                        resource_type="Prescription",
                        resource_id=prescription.id,
                        outcome=AuditOutcome.SUCCESS,
                        before_snapshot={"status": before_status},
                        after_snapshot={
                            "prescription_number": prescription.prescription_number,
                            "status": prescription.status,
                            "version": prescription.version,
                        },
                        reason=reason,
                    )
                    transaction.on_commit(
                        lambda p=prescription, c=corr_id: _safe_emit_rx_realtime(
                            event_type="prescription.cancelled",
                            prescription=p,
                            correlation_id=c,
                        )
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=200,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit cancelling prescription.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return PrescriptionMutationResult(status_code=200, payload=payload)


def amend_prescription(
    request,
    prescription_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> PrescriptionMutationResult:
    """Atomically supersede a finalized prescription with a linked draft preserving snapshots & lineage."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rx_uuid = _parse_uuid_or_404(prescription_id_raw, "Prescription")
    reason = validated_data["amendment_reason"].strip()

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=(
                ("FR-RX", "prescription", PermissionAction.CREATE),
                ("FR-RX", "prescription", PermissionAction.CANCEL),
            ),
            audit_module_code="FR-RX",
            audit_resource_type="Prescription",
        )
        preview = (
            Prescription.objects.select_related(
                "encounter", "encounter__doctor__user", "department"
            )
            .filter(id=rx_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=(
                    ("FR-RX", "prescription", PermissionAction.CREATE),
                    ("FR-RX", "prescription", PermissionAction.CANCEL),
                ),
                audit_module_code="FR-RX",
            )

    _pre_check()

    lease = acquire_idempotency_lease(
        scope=f"FR-RX:amend_prescription:{rx_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "prescription_id": str(rx_uuid),
                "amendment_reason": reason,
                "expected_version": validated_data.get("expected_version"),
            }
        ),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return PrescriptionMutationResult(status_code=200, payload=lease.cached_body or {})

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    rx_head = (
                        Prescription.objects.filter(id=rx_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if rx_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Prescription was not found.",
                            status_code=404,
                        )
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .get(id=rx_head["encounter_id"])
                    )
                    original = (
                        _prescription_queryset()
                        .select_for_update(of=("self",))
                        .get(id=rx_uuid)
                    )
                    doctor_ctx = resolve_active_r03_doctor_context(
                        request=request,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CREATE),
                            ("FR-RX", "prescription", PermissionAction.CANCEL),
                        ),
                        target_department_id=original.department_id,
                        target_resource_id=original.id,
                        audit_module_code="FR-RX",
                        audit_resource_type="Prescription",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        doctor_ctx=doctor_ctx,
                        required_permissions=(
                            ("FR-RX", "prescription", PermissionAction.CREATE),
                            ("FR-RX", "prescription", PermissionAction.CANCEL),
                        ),
                        audit_module_code="FR-RX",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    if original.doctor_id != doctor_ctx.doctor_profile.id:
                        _record_denial_and_raise(
                            request=request,
                            actor_user=request.user,
                            actor_role_code="R-03",
                            resource_id=original.id,
                            reason=f"not_assigned_prescriber:{original.id}",
                            message="Only the prescribing assigned doctor may amend this prescription.",
                            denial_sink=denial_sink,
                        )
                    _validate_encounter_for_rx_write(encounter)

                    if original.status != PrescriptionStatus.FINALIZED:
                        raise NextCareApiError(
                            code="INVALID_PRESCRIPTION_TRANSITION",
                            message=f"Only finalized prescriptions can be amended (current status '{original.status}').",
                            status_code=409,
                            details={"current_status": original.status},
                        )
                    if Prescription.objects.filter(amended_from=original).exists():
                        raise NextCareApiError(
                            code="PRESCRIPTION_ALREADY_AMENDED",
                            message="This prescription has already been amended.",
                            status_code=409,
                        )
                    expected_version = validated_data.get("expected_version")
                    if (
                        expected_version is not None
                        and original.version != expected_version
                    ):
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Prescription was modified concurrently.",
                            status_code=409,
                        )

                    now = timezone.now()
                    replacement_number, _, _ = allocate_sequence_number(
                        "PRESCRIPTION", default_prefix="RX", default_padding=6
                    )
                    replacement = Prescription.objects.create(
                        prescription_number=replacement_number,
                        encounter=encounter,
                        patient=encounter.patient,
                        doctor=doctor_ctx.doctor_profile,
                        department=encounter.department,
                        prescribed_by=doctor_ctx.user,
                        prescriber_name_snapshot=doctor_ctx.user.full_name,
                        prescriber_registration_number_snapshot=(
                            doctor_ctx.doctor_profile.registration_number or ""
                        ),
                        department_name_snapshot=encounter.department.name,
                        status=PrescriptionStatus.DRAFT,
                        clinical_instructions=original.clinical_instructions,
                        valid_until=original.valid_until,
                        non_formulary_review_confirmed=False,
                        amended_from=original,
                        amendment_reason=reason,
                        version=1,
                    )
                    for src_item in original.items.all().order_by("line_number"):
                        PrescriptionItem.objects.create(
                            prescription=replacement,
                            line_number=src_item.line_number,
                            medicine=src_item.medicine,
                            is_non_formulary=src_item.is_non_formulary,
                            non_formulary_reason=src_item.non_formulary_reason,
                            medicine_code_snapshot=src_item.medicine_code_snapshot,
                            medicine_name_snapshot=src_item.medicine_name_snapshot,
                            generic_name_snapshot=src_item.generic_name_snapshot,
                            brand_name_snapshot=src_item.brand_name_snapshot,
                            strength_snapshot=src_item.strength_snapshot,
                            dosage_form_snapshot=src_item.dosage_form_snapshot,
                            dose=src_item.dose,
                            dose_unit=src_item.dose_unit,
                            route=src_item.route,
                            frequency=src_item.frequency,
                            duration=src_item.duration,
                            duration_unit=src_item.duration_unit,
                            quantity=src_item.quantity,
                            instructions=src_item.instructions,
                            substitution_allowed=src_item.substitution_allowed,
                        )

                    original.status = PrescriptionStatus.CANCELLED
                    original.cancelled_by = doctor_ctx.user
                    original.cancelled_at = now
                    original.cancellation_reason = (
                        f"Amended to {replacement_number}: {reason}"[:1000]
                    )
                    original.version += 1
                    original.save()

                    replacement = _prescription_queryset().get(id=replacement.id)
                    body = PrescriptionSerializer(replacement).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code="R-03",
                        action="prescription.amended",
                        module_code="FR-RX",
                        resource_type="Prescription",
                        resource_id=original.id,
                        outcome=AuditOutcome.SUCCESS,
                        before_snapshot={
                            "prescription_number": original.prescription_number,
                            "status": PrescriptionStatus.FINALIZED,
                            "version": original.version - 1,
                        },
                        after_snapshot={
                            "original_id": str(original.id),
                            "original_status": original.status,
                            "replacement_id": str(replacement.id),
                            "replacement_number": replacement.prescription_number,
                            "replacement_status": replacement.status,
                        },
                        reason=reason,
                    )
                    transaction.on_commit(
                        lambda p=original, c=corr_id: _safe_emit_rx_realtime(
                            event_type="prescription.cancelled",
                            prescription=p,
                            correlation_id=c,
                        )
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=201,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit amending prescription.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return PrescriptionMutationResult(status_code=201, payload=payload)
