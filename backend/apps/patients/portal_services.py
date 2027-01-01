import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import SystemConfiguration
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import (
    ACTIVE_APPOINTMENT_STATUSES,
    RESCHEDULABLE_APPOINTMENT_STATUSES,
    Appointment,
    AppointmentStatus,
    DoctorProfile,
)
from apps.appointments.services import (
    _assert_bookable_department_and_doctor,
    _assert_bookable_patient_and_department,
    _resolve_schedule_and_slot_window,
    reschedule_appointment,
)
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pdf import format_ist_datetime
from apps.emr.models import NoteStatus
from apps.iam.models import AccountState, IdentityType, PermissionAction, User
from apps.iam.services import (
    PatientEnrollmentError,
    active_grants_for_user,
    has_scoped_permission,
    require_verified_patient_enrollment,
)
from apps.ipd.models import Admission, AdmissionStatus, DischargeSummary
from apps.notifications.services import (
    create_notifications_for_users,
    try_notify_scoped_recipients,
)
from apps.opd.models import Encounter, EncounterStatus, OpdFollowUpPlan
from apps.payments.models import Payment, Refund
from apps.payments.services import request_refund

from .models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientAppointmentRescheduleRequest,
    PatientConsent,
    PatientGuardian,
    PatientPortalActivity,
    PatientPortalDelegation,
    PatientPortalFeedback,
    PortalDelegationStatus,
    PortalDelegationVerificationStatus,
    RescheduleRequestStatus,
)

logger = logging.getLogger("nextcare.patients.portal")

DEFAULT_RESULT_INACTIVITY_DAYS = 15

PORTAL_SELF_EDITABLE_FIELDS = (
    "preferred_language",
    "email",
    "mobile_secondary",
    "address_line_1",
    "address_line_2",
    "village_or_locality",
    "mandal_or_taluk",
    "district",
    "state",
    "pin_code",
)

FR_POR_PENDING_DEPENDENCY_GAPS = (
    "Online Payment Gateway (FR-POR / FR-PAY): no approved payment vendor/gateway adapter is integrated; online payment initiation fails closed with 424 PAYMENT_GATEWAY_UNAVAILABLE.",
    "Telemedicine / Video Consultation & Notification SMS/Email Vendors: owned separately (FR-TEL / COM); portal reminders remain in-app/pull-based.",
)


def parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def get_result_inactivity_days() -> int:
    now = timezone.now()
    cfg = (
        SystemConfiguration.objects.filter(
            config_key="por.released_result_inactivity_days",
            is_active=True,
            effective_from__lte=now,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
        .order_by("-effective_from")
        .first()
    )
    if cfg is not None:
        raw = cfg.config_value
        val = raw.get("days", raw.get("value")) if isinstance(raw, dict) else raw
        try:
            parsed = int(val)
            if parsed >= 1:
                return parsed
        except (TypeError, ValueError):
            pass
    return DEFAULT_RESULT_INACTIVITY_DAYS


def _is_delegation_scope_allowed(
    delegation: PatientPortalDelegation, required_scope: str | None
) -> bool:
    if required_scope == "clinical":
        return bool(delegation.scope_clinical)
    if required_scope == "appointments":
        return bool(delegation.scope_appointments)
    if required_scope == "billing":
        return bool(delegation.scope_billing)
    return True


def resolve_portal_patient_context(
    request,
    *,
    required_scope: str | None = None,
    touch_activity: bool = True,
) -> tuple[Patient, PatientPortalDelegation | None]:
    """Resolve authenticated self Patient OR verified consented dependent via X-Patient-Context/patient_id."""
    user = getattr(request, "user", None)
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or not user.is_active
        or user.account_state != AccountState.ACTIVE
        or user.identity_type != IdentityType.PATIENT
    ):
        raise PermissionDenied("Active patient identity is required.")

    self_patient = Patient.objects.filter(portal_user=user).first()
    ctx_raw = ""
    headers = getattr(request, "headers", None)
    if headers is not None:
        ctx_raw = (headers.get("X-Patient-Context") or "").strip()
    if not ctx_raw and hasattr(request, "query_params"):
        ctx_raw = (request.query_params.get("patient_id") or "").strip()

    now = timezone.now()
    active_delegation: PatientPortalDelegation | None = None

    if ctx_raw:
        ctx_uuid = parse_uuid_or_404(ctx_raw, "Patient")
        if self_patient is not None and ctx_uuid == self_patient.id:
            target = self_patient
        else:
            target = Patient.objects.filter(id=ctx_uuid).first()
            if (
                target is None
                or target.identity_status == IdentityStatus.MERGED
                or target.merged_into_patient_id is not None
            ):
                record_audit_event(
                    request=request,
                    actor_user=user,
                    actor_role_code="R-14",
                    action="fr_por.delegation_access_denied",
                    module_code="FR-POR",
                    resource_type="Patient",
                    resource_id=ctx_uuid,
                    outcome=AuditOutcome.DENIED,
                    reason="target_patient_missing_or_merged",
                )
                raise PermissionDenied("You are not authorized to access this patient record.")

            if self_patient is not None and self_patient.hospital_id != target.hospital_id:
                record_audit_event(
                    request=request,
                    actor_user=user,
                    actor_role_code="R-14",
                    action="fr_por.delegation_access_denied",
                    module_code="FR-POR",
                    resource_type="Patient",
                    resource_id=target.id,
                    outcome=AuditOutcome.DENIED,
                    reason="cross_hospital_delegation_denied",
                )
                raise PermissionDenied(
                    "You are not authorized to access this patient record."
                )

            delegation = (
                PatientPortalDelegation.objects.select_related(
                    "consent_record", "guardian_record", "patient"
                )
                .filter(
                    patient=target,
                    guardian_user=user,
                    status=PortalDelegationStatus.ACTIVE,
                    verification_status=PortalDelegationVerificationStatus.VERIFIED,
                )
                .first()
            )
            deny_reason = None
            if delegation is None:
                deny_reason = "no_active_verified_delegation"
            elif delegation.valid_from > now or (
                delegation.valid_until is not None and delegation.valid_until <= now
            ):
                deny_reason = "delegation_window_expired"
            elif (
                delegation.consent_record is None
                or delegation.consent_record.consent_status != ConsentStatus.GRANTED
                or delegation.consent_record.withdrawn_at is not None
                or (
                    delegation.consent_record.valid_until is not None
                    and delegation.consent_record.valid_until <= now
                )
            ):
                deny_reason = "consent_missing_or_withdrawn"
            elif not _is_delegation_scope_allowed(delegation, required_scope):
                deny_reason = f"delegation_scope_denied:{required_scope}"

            if deny_reason is not None:
                record_audit_event(
                    request=request,
                    actor_user=user,
                    actor_role_code="R-14",
                    action="fr_por.delegation_access_denied",
                    module_code="FR-POR",
                    resource_type="PatientPortalDelegation",
                    resource_id=delegation.id if delegation else target.id,
                    outcome=AuditOutcome.DENIED,
                    reason=deny_reason,
                )
                raise PermissionDenied("Verified consented delegation is required for dependent access.")
            active_delegation = delegation
    else:
        target = self_patient

    if (
        target is None
        or target.identity_status == IdentityStatus.MERGED
        or target.merged_into_patient_id is not None
    ):
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code="R-14",
            action="fr_por.unmapped_patient_denied",
            module_code="FR-POR",
            resource_type="Patient",
            outcome=AuditOutcome.DENIED,
            reason="missing_or_merged_patient_profile",
        )
        raise PermissionDenied("No active patient profile is linked to this account.")

    if target.identity_status != IdentityStatus.VERIFIED:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code="R-14",
            action="fr_por.unverified_patient_denied",
            module_code="FR-POR",
            resource_type="Patient",
            resource_id=target.id,
            outcome=AuditOutcome.DENIED,
            reason="patient_identity_not_verified",
        )
        raise PermissionDenied("Verified patient identity is required for portal record access.")

    if touch_activity:
        days = get_result_inactivity_days()
        cutoff = now - timedelta(days=days)
        activity = PatientPortalActivity.objects.filter(patient=target).first()
        if activity is None:
            PatientPortalActivity.objects.get_or_create(
                patient=target,
                defaults={
                    "user": user,
                    "last_active_at": now,
                    "inactivity_window_days": days,
                },
            )
        elif activity.last_active_at >= cutoff or (
            activity.reactivated_at is not None and activity.reactivated_at >= cutoff
        ):
            activity.last_active_at = now
            activity.user = user
            activity.inactivity_window_days = days
            activity.save(update_fields=["last_active_at", "user", "inactivity_window_days", "updated_at"])

    return target, active_delegation


def enforce_portal_result_access_window(
    request,
    *,
    patient: Patient,
    report_released_at: datetime | None = None,
    mark_viewed: bool = False,
) -> datetime | None:
    """Enforce server-side 15-day inactivity expiry on released lab & radiology results.

    Returns an optional lower-bound `min_released_at` for list queries when prior activity
    has not actively viewed/renewed older results within the 15-day window.
    """
    now = timezone.now()
    days = get_result_inactivity_days()
    cutoff = now - timedelta(days=days)
    activity = PatientPortalActivity.objects.filter(patient=patient).first()

    def _deny_expired(reason: str):
        record_audit_event(
            request=request,
            actor_user=getattr(request, "user", None),
            actor_role_code="R-14",
            action="fr_por.result_access_expired",
            module_code="FR-POR",
            resource_type="PatientPortalActivity",
            resource_id=activity.id if activity else patient.id,
            outcome=AuditOutcome.DENIED,
            reason=reason,
        )
        raise NextCareApiError(
            code="PORTAL_RESULT_ACCESS_EXPIRED",
            message=(
                f"Released diagnostic report access has expired after {days} days of "
                "inactivity. Renew portal result access to continue."
            ),
            status_code=403,
        )

    if (
        activity is not None
        and activity.last_active_at < cutoff
        and (activity.reactivated_at is None or activity.reactivated_at < cutoff)
    ):
        _deny_expired("account_inactivity_15_days_exceeded")

    has_active_renewal_or_view = bool(
        activity is not None
        and (
            (activity.reactivated_at is not None and activity.reactivated_at >= cutoff)
            or (
                activity.last_result_viewed_at is not None
                and activity.last_result_viewed_at >= cutoff
                and activity.last_active_at >= cutoff
            )
        )
    )

    if report_released_at is not None and report_released_at < cutoff and not has_active_renewal_or_view:
        _deny_expired("released_report_window_15_days_expired")

    if mark_viewed and report_released_at is not None:
        PatientPortalActivity.objects.update_or_create(
            patient=patient,
            defaults={
                "user": getattr(request, "user", None),
                "last_active_at": now,
                "inactivity_window_days": days,
                "last_result_viewed_at": now,
            },
        )

    return None if has_active_renewal_or_view else cutoff


def is_result_access_expired(patient: Patient) -> bool:
    days = get_result_inactivity_days()
    cutoff = timezone.now() - timedelta(days=days)
    activity = PatientPortalActivity.objects.filter(patient=patient).first()
    if activity is None:
        return False
    if activity.last_active_at >= cutoff:
        return False
    return activity.reactivated_at is None or activity.reactivated_at < cutoff


def renew_portal_result_access(request, *, patient: Patient, confirm_password: str) -> dict[str, Any]:
    user = request.user
    if not user.check_password(confirm_password):
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code="R-14",
            action="fr_por.result_access_renew_denied",
            module_code="FR-POR",
            resource_type="Patient",
            resource_id=patient.id,
            outcome=AuditOutcome.DENIED,
            reason="invalid_password_confirmation",
        )
        raise PermissionDenied("Password confirmation failed; cannot renew result access.")

    now = timezone.now()
    days = get_result_inactivity_days()
    with transaction.atomic():
        act, _ = PatientPortalActivity.objects.update_or_create(
            patient=patient,
            defaults={
                "user": user,
                "last_active_at": now,
                "last_result_viewed_at": now,
                "reactivated_at": now,
                "reactivated_by": user,
                "inactivity_window_days": days,
            },
        )
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code="R-14",
            action="fr_por.result_access.renewed",
            module_code="FR-POR",
            resource_type="PatientPortalActivity",
            resource_id=act.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "window_days": days},
        )
    return {
        "patient_id": str(patient.id),
        "reactivated_at": act.reactivated_at,
        "inactivity_window_days": act.inactivity_window_days,
        "result_access_expired": False,
    }


def staff_reactivate_portal_access(request, patient_id_raw: str) -> dict[str, Any]:
    patient_uuid = parse_uuid_or_404(patient_id_raw, "Patient")
    patient = Patient.objects.filter(id=patient_uuid).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient record was not found.", status_code=404
        )
    now = timezone.now()
    days = get_result_inactivity_days()
    with transaction.atomic():
        act, _ = PatientPortalActivity.objects.update_or_create(
            patient=patient,
            defaults={
                "user": patient.portal_user,
                "last_active_at": now,
                "last_result_viewed_at": now,
                "reactivated_at": now,
                "reactivated_by": request.user,
                "inactivity_window_days": days,
            },
        )
        grant = getattr(request, "active_grant", None)
        role_code = grant.user_role.role.code if grant is not None else ""
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="fr_por.result_access.staff_reactivated",
            module_code="FR-POR",
            resource_type="PatientPortalActivity",
            resource_id=act.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "window_days": days},
        )
    return {
        "patient_id": str(patient.id),
        "reactivated_at": act.reactivated_at,
        "inactivity_window_days": act.inactivity_window_days,
        "result_access_expired": False,
    }


def update_portal_self_profile(
    request, *, patient: Patient, validated_data: dict[str, Any]
) -> Patient:
    with transaction.atomic():
        Patient.objects.select_for_update().order_by().only("id").get(id=patient.id)
        locked = Patient.objects.get(id=patient.id)
        before = {f: getattr(locked, f) for f in PORTAL_SELF_EDITABLE_FIELDS}
        changed = []
        for field in PORTAL_SELF_EDITABLE_FIELDS:
            if field in validated_data:
                setattr(locked, field, validated_data[field])
                changed.append(field)
        locked.updated_by_id = request.user.id
        locked.full_clean()
        locked.save()
        after = {f: getattr(locked, f) for f in PORTAL_SELF_EDITABLE_FIELDS}
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.profile.updated",
            module_code="FR-POR",
            resource_type="Patient",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot={k: before[k] for k in changed},
            after_snapshot={k: after[k] for k in changed},
        )
    return Patient.objects.get(id=patient.id)


def list_portal_dependents_and_delegations(request) -> dict[str, Any]:
    user = request.user
    self_patient = Patient.objects.filter(portal_user=user).first()
    as_guardian = list(
        PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        )
        .filter(guardian_user=user)
        .order_by("-created_at")
    )
    as_grantor = (
        list(
            PatientPortalDelegation.objects.select_related(
                "patient", "guardian_user", "guardian_record", "consent_record"
            )
            .filter(patient=self_patient)
            .order_by("-created_at")
        )
        if self_patient is not None
        else []
    )
    return {
        "as_guardian": as_guardian,
        "as_grantor": as_grantor,
    }


def create_portal_delegation(request, *, validated_data: dict[str, Any]) -> tuple[PatientPortalDelegation, bool]:
    user = request.user
    target_patient = Patient.objects.select_related("hospital").filter(
        id=validated_data["patient_id"]
    ).first()
    if (
        target_patient is None
        or target_patient.identity_status == IdentityStatus.MERGED
        or target_patient.merged_into_patient_id is not None
    ):
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Target patient was not found.", status_code=404
        )

    guardian_user = user
    if validated_data.get("guardian_user_id"):
        guardian_user = User.objects.filter(
            id=validated_data["guardian_user_id"],
            identity_type=IdentityType.PATIENT,
            account_state=AccountState.ACTIVE,
            is_active=True,
        ).first()
        if guardian_user is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Target guardian patient-portal user was not found or inactive.",
                status_code=404,
            )

    if target_patient.portal_user_id == guardian_user.id:
        raise ValidationError(
            {"guardian_user_id": ["Patient cannot delegate portal access to themselves."]}
        )

    is_self_patient_granting = (
        target_patient.portal_user_id is not None and target_patient.portal_user_id == user.id
    )
    if not is_self_patient_granting and guardian_user.id != user.id:
        raise PermissionDenied("Only the patient may nominate another guardian account directly.")

    payload = {
        "patient_id": str(target_patient.id),
        "guardian_user_id": str(guardian_user.id),
        "guardian_record_id": (
            str(validated_data["guardian_record_id"])
            if validated_data.get("guardian_record_id")
            else None
        ),
        "relationship": validated_data["relationship"],
        "scope_clinical": bool(validated_data.get("scope_clinical", True)),
        "scope_appointments": bool(validated_data.get("scope_appointments", True)),
        "scope_billing": bool(validated_data.get("scope_billing", True)),
        "valid_until": (
            validated_data["valid_until"].isoformat()
            if validated_data.get("valid_until")
            else None
        ),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        Patient.objects.select_for_update().order_by().only("id").get(id=target_patient.id)

        guardian_record = None
        if validated_data.get("guardian_record_id"):
            guardian_record = PatientGuardian.objects.filter(
                id=validated_data["guardian_record_id"],
                patient=target_patient,
                is_active=True,
            ).first()
            if guardian_record is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Active PatientGuardian relationship record was not found for target patient.",
                    status_code=404,
                )

        if PatientPortalDelegation.objects.filter(
            patient=target_patient,
            guardian_user=guardian_user,
            status__in=[PortalDelegationStatus.PENDING_CONSENT, PortalDelegationStatus.ACTIVE],
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_PORTAL_DELEGATION",
                message="An active or pending delegation already exists for this patient and guardian.",
                status_code=409,
            )

        consent_record = None
        status_val = PortalDelegationStatus.PENDING_CONSENT
        ver_status = PortalDelegationVerificationStatus.PENDING
        verified_by = None
        verified_at = None
        if is_self_patient_granting:
            consent_record = PatientConsent.objects.create(
                patient=target_patient,
                consent_type="portal_delegation",
                consent_status=ConsentStatus.GRANTED,
                captured_at=now,
                captured_by_id=user.id,
                valid_until=validated_data.get("valid_until"),
            )
            status_val = PortalDelegationStatus.ACTIVE
            ver_status = PortalDelegationVerificationStatus.VERIFIED
            verified_by = user
            verified_at = now

        try:
            with transaction.atomic():
                delegation = PatientPortalDelegation.objects.create(
                    hospital=target_patient.hospital,
                    patient=target_patient,
                    guardian_user=guardian_user,
                    guardian_record=guardian_record,
                    consent_record=consent_record,
                    relationship=validated_data["relationship"],
                    verification_status=ver_status,
                    status=status_val,
                    scope_clinical=bool(validated_data.get("scope_clinical", True)),
                    scope_appointments=bool(validated_data.get("scope_appointments", True)),
                    scope_billing=bool(validated_data.get("scope_billing", True)),
                    valid_from=now,
                    valid_until=validated_data.get("valid_until"),
                    verified_by=verified_by,
                    verified_at=verified_at,
                    created_by=user,
                )
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_PORTAL_DELEGATION",
                message="An active or pending delegation already exists.",
                status_code=409,
            ) from exc

        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code="R-14",
            action="fr_por.delegation.created",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=delegation.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(target_patient.id),
                "guardian_user_id": str(guardian_user.id),
                "status": delegation.status,
                "verification_status": delegation.verification_status,
            },
        )
        return 201, {"delegation_id": str(delegation.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-POR:delegation:create:{target_patient.id}",
        actor_user=user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload,
        work_fn=_work,
    )
    return (
        PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        ).get(id=body["delegation_id"]),
        replayed,
    )


def verify_portal_delegation(
    request, delegation_id_raw: str, *, validated_data: dict[str, Any]
) -> tuple[PatientPortalDelegation, bool]:
    del_uuid = parse_uuid_or_404(delegation_id_raw, "PatientPortalDelegation")
    preview = (
        PatientPortalDelegation.objects.select_related("patient", "guardian_user")
        .filter(id=del_uuid)
        .first()
    )
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Delegation was not found.", status_code=404
        )

    user = request.user
    is_subject_patient = (
        user.identity_type == IdentityType.PATIENT
        and preview.patient.portal_user_id == user.id
    )
    grant = getattr(request, "active_grant", None)
    if grant is None and getattr(request, "auth", None) is not None:
        grant = active_grants_for_user(user).filter(id=request.auth.active_grant_id).first()

    is_staff_approver = bool(
        grant is not None
        and user.identity_type == IdentityType.STAFF
        and has_scoped_permission(
            user,
            grant,
            module_code="FR-POR",
            resource_code="delegation",
            action=PermissionAction.APPROVE,
        )
    )
    if not is_subject_patient and not is_staff_approver:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=grant.user_role.role.code if grant else "R-14",
            action="fr_por.delegation_self_verify_denied",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=preview.id,
            outcome=AuditOutcome.DENIED,
            reason="unauthorized_delegation_verifier",
        )
        raise PermissionDenied(
            "Only the subject patient or authorized hospital staff may verify/approve a delegation."
        )

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        PatientPortalDelegation.objects.select_for_update().order_by().only("id").get(id=del_uuid)
        delegation = PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        ).get(id=del_uuid)
        if delegation.status != PortalDelegationStatus.PENDING_CONSENT:
            raise NextCareApiError(
                code="INVALID_DELEGATION_STATE",
                message=f"Delegation in status '{delegation.status}' cannot be verified.",
                status_code=409,
            )

        decision = validated_data["decision"]
        if decision == "reject":
            delegation.status = PortalDelegationStatus.REVOKED
            delegation.verification_status = PortalDelegationVerificationStatus.REJECTED
            delegation.verified_by = user
            delegation.verified_at = now
            delegation.revoked_by = user
            delegation.revoked_at = now
            delegation.revocation_reason = (
                validated_data.get("reason") or "Verification rejected"
            )[:300]
            delegation.save()
        else:
            g_rec = delegation.guardian_record
            if validated_data.get("guardian_record_id"):
                g_rec = PatientGuardian.objects.filter(
                    id=validated_data["guardian_record_id"],
                    patient=delegation.patient,
                    is_active=True,
                ).first()
                if g_rec is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Active PatientGuardian record was not found for this patient.",
                        status_code=404,
                    )
            if delegation.patient.portal_user_id is None and g_rec is None:
                raise NextCareApiError(
                    code="VERIFIED_GUARDIAN_RELATIONSHIP_REQUIRED",
                    message="Dependent without own portal account requires an active PatientGuardian relationship.",
                    status_code=409,
                )
            consent = PatientConsent.objects.create(
                patient=delegation.patient,
                consent_type="portal_delegation",
                consent_status=ConsentStatus.GRANTED,
                captured_at=now,
                captured_by_id=user.id,
                witness_name=validated_data.get("witness_name") or user.full_name,
                valid_until=delegation.valid_until,
            )
            delegation.guardian_record = g_rec
            delegation.consent_record = consent
            delegation.verification_status = PortalDelegationVerificationStatus.VERIFIED
            delegation.status = PortalDelegationStatus.ACTIVE
            delegation.verified_by = user
            delegation.verified_at = now
            delegation.save()

        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=grant.user_role.role.code if grant else "R-14",
            action=f"fr_por.delegation.{decision}",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=delegation.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": delegation.status, "verification": delegation.verification_status},
        )
        return 200, {"delegation_id": str(delegation.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-POR:delegation:verify:{del_uuid}",
        actor_user=user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"delegation_id": str(del_uuid), **validated_data},
        work_fn=_work,
    )
    return (
        PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        ).get(id=body["delegation_id"]),
        replayed,
    )


def revoke_portal_delegation(
    request, delegation_id_raw: str, *, reason: str
) -> PatientPortalDelegation:
    del_uuid = parse_uuid_or_404(delegation_id_raw, "PatientPortalDelegation")
    preview = (
        PatientPortalDelegation.objects.select_related("patient", "consent_record")
        .filter(id=del_uuid)
        .first()
    )
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Delegation was not found.", status_code=404
        )

    user = request.user
    is_party = (
        preview.guardian_user_id == user.id
        or preview.patient.portal_user_id == user.id
    )
    grant = getattr(request, "active_grant", None)
    if grant is None and getattr(request, "auth", None) is not None:
        grant = active_grants_for_user(user).filter(id=request.auth.active_grant_id).first()
    is_staff = bool(
        grant is not None
        and user.identity_type == IdentityType.STAFF
        and has_scoped_permission(
            user,
            grant,
            module_code="FR-POR",
            resource_code="delegation",
            action=PermissionAction.APPROVE,
        )
    )
    if not is_party and not is_staff:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=grant.user_role.role.code if grant else "R-14",
            action="fr_por.delegation_revoke_denied",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=preview.id,
            outcome=AuditOutcome.DENIED,
            reason="unauthorized_revoker",
        )
        raise PermissionDenied("Not authorized to revoke this portal delegation.")

    now = timezone.now()
    with transaction.atomic():
        PatientPortalDelegation.objects.select_for_update().order_by().only("id").get(id=del_uuid)
        delegation = PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        ).get(id=del_uuid)
        if delegation.status == PortalDelegationStatus.REVOKED:
            return delegation

        delegation.status = PortalDelegationStatus.REVOKED
        delegation.revoked_by = user
        delegation.revoked_at = now
        delegation.revocation_reason = reason.strip()[:300]
        delegation.save()

        if delegation.consent_record_id is not None:
            consent = PatientConsent.objects.select_for_update().get(id=delegation.consent_record_id)
            if consent.consent_status != ConsentStatus.WITHDRAWN:
                consent.consent_status = ConsentStatus.WITHDRAWN
                consent.withdrawn_at = now
                consent.withdrawal_reason = delegation.revocation_reason or "Delegation revoked"
                consent.save(update_fields=["consent_status", "withdrawn_at", "withdrawal_reason"])

        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=grant.user_role.role.code if grant else "R-14",
            action="fr_por.delegation.revoked",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=delegation.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": delegation.status, "consent_withdrawn": True},
        )
    return PatientPortalDelegation.objects.select_related(
        "patient", "guardian_user", "guardian_record", "consent_record"
    ).get(id=del_uuid)


def submit_portal_reschedule_request(
    request,
    *,
    patient: Patient | None = None,
    portal_user: User | None = None,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
) -> tuple[PatientAppointmentRescheduleRequest, bool]:
    if (patient is None) == (portal_user is None):
        raise NextCareApiError(
            code="APPOINTMENT_IDENTITY_REQUIRED",
            message="Exactly one authenticated appointment owner is required.",
            status_code=403,
        )
    appt_uuid = parse_uuid_or_404(appointment_id_raw, "Appointment")
    if patient is not None:
        owner_id = patient.id
        preview = Appointment.objects.filter(id=appt_uuid, patient=patient).first()
        hospital_id = patient.hospital_id
    else:
        if portal_user.id != request.user.id:
            raise PermissionDenied("Pre-registration reschedule must use the signed-in account.")
        try:
            enrollment = require_verified_patient_enrollment(portal_user)
        except PatientEnrollmentError as exc:
            raise NextCareApiError(
                code="PATIENT_ENROLLMENT_REQUIRED",
                message="Active verified Patient enrollment is required.",
                status_code=403,
            ) from exc
        owner_id = portal_user.id
        hospital_id = enrollment.hospital_id
        if Patient.objects.filter(portal_user_id=portal_user.id).exists():
            raise NextCareApiError(
                code="CLINICAL_BOOKING_REQUIRED",
                message="Linked patients must use the existing clinical appointment workflow.",
                status_code=403,
            )
        preview = Appointment.objects.filter(
            id=appt_uuid,
            portal_user=portal_user,
            patient__isnull=True,
            department__hospital_id=hospital_id,
        ).first()
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Appointment was not found.", status_code=404
        )
    if patient is not None and preview.patient_id != patient.id:
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.appointment_reschedule_denied",
            module_code="FR-POR",
            resource_type="Appointment",
            resource_id=preview.id,
            outcome=AuditOutcome.DENIED,
            reason="cross_patient_appointment_reschedule",
        )
        raise PermissionDenied("You are not authorized to reschedule this appointment.")
    if portal_user is not None and (
        preview.portal_user_id != portal_user.id
        or preview.patient_id is not None
        or preview.department.hospital_id != hospital_id
    ):
        raise PermissionDenied("You are not authorized to reschedule this appointment.")

    payload = {
        "patient_id": str(patient.id) if patient is not None else None,
        "portal_user_id": str(portal_user.id) if portal_user is not None else None,
        "appointment_id": str(appt_uuid),
        "new_doctor_id": (
            str(validated_data["new_doctor_id"])
            if validated_data.get("new_doctor_id")
            else None
        ),
        "new_department_id": (
            str(validated_data["new_department_id"])
            if validated_data.get("new_department_id")
            else None
        ),
        "new_start_at": validated_data["new_start_at"].isoformat(),
        "new_end_at": (
            validated_data["new_end_at"].isoformat()
            if validated_data.get("new_end_at")
            else None
        ),
        "reason": validated_data["reason"].strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        appt = (
            Appointment.objects.select_for_update(of=("self",))
            .select_related("doctor", "department", "patient", "portal_user")
            .filter(id=appt_uuid)
            .first()
        )
        if appt is None or (
            patient is not None and appt.patient_id != patient.id
        ) or (
            portal_user is not None
            and (appt.portal_user_id != portal_user.id or appt.patient_id is not None)
        ):
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Appointment was not found.", status_code=404
            )
        if appt.department.hospital_id != hospital_id:
            raise PermissionDenied("Cross-hospital rescheduling is not permitted.")
        if appt.status not in RESCHEDULABLE_APPOINTMENT_STATUSES:
            raise NextCareApiError(
                code="APPOINTMENT_INVALID_TRANSITION",
                message=f"Appointment with status '{appt.status}' cannot be rescheduled from Patient Portal.",
                status_code=409,
            )
        if PatientAppointmentRescheduleRequest.objects.filter(
            appointment=appt, status=RescheduleRequestStatus.PENDING
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_PENDING_RESCHEDULE",
                message="A reschedule request is already pending receptionist approval for this appointment.",
                status_code=409,
            )

        target_doctor_id = validated_data.get("new_doctor_id") or appt.doctor_id
        doctor = (
            DoctorProfile.objects.select_for_update(of=("self",))
            .select_related("user", "department")
            .filter(id=target_doctor_id)
            .first()
        )
        if doctor is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Target doctor profile was not found.", status_code=404
            )
        target_dept_id = validated_data.get("new_department_id") or doctor.department_id
        if patient is not None:
            _, target_dept = _assert_bookable_patient_and_department(
                patient_id=patient.id, doctor=doctor, department_id=target_dept_id
            )
        else:
            target_dept = _assert_bookable_department_and_doctor(
                doctor=doctor, department_id=target_dept_id
            )
            if target_dept.hospital_id != hospital_id:
                raise PermissionDenied("Cross-hospital rescheduling is not permitted.")
        new_end = validated_data.get("new_end_at") or (
            validated_data["new_start_at"] + (appt.end_at - appt.start_at)
        )
        _, start_at, end_at, _ = _resolve_schedule_and_slot_window(
            doctor=doctor,
            department=target_dept,
            start_at=validated_data["new_start_at"],
            end_at=new_end,
            booking_source=appt.booking_source,
        )
        if (
            Appointment.objects.filter(
                doctor=doctor,
                status__in=ACTIVE_APPOINTMENT_STATUSES,
                start_at__lt=end_at,
                end_at__gt=start_at,
            )
            .exclude(id=appt.id)
            .exists()
        ):
            raise NextCareApiError(
                code="APPOINTMENT_SLOT_UNAVAILABLE",
                message="Requested reschedule slot is already occupied.",
                status_code=409,
            )

        req_num, _, _ = allocate_sequence_number(
            "RESCHEDULE_REQUEST", default_prefix="RREQ", default_padding=6
        )
        try:
            with transaction.atomic():
                resched_req = PatientAppointmentRescheduleRequest.objects.create(
                    request_number=req_num,
                    appointment=appt,
                    patient=patient,
                    portal_user=portal_user,
                    requested_doctor=doctor,
                    requested_department=target_dept,
                    requested_start_at=start_at,
                    requested_end_at=end_at,
                    reason=validated_data["reason"].strip()[:300],
                    status=RescheduleRequestStatus.PENDING,
                    requested_by=request.user,
                )
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_PENDING_RESCHEDULE",
                message="A reschedule request is already pending receptionist approval.",
                status_code=409,
            ) from exc

        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.appointment.reschedule_requested",
            module_code="FR-POR",
            resource_type="PatientAppointmentRescheduleRequest",
            resource_id=resched_req.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "request_number": resched_req.request_number,
                "appointment_id": str(appt.id),
                "requested_start_at": start_at.isoformat(),
                "status": resched_req.status,
            },
        )
        try_notify_scoped_recipients(
            workspace_slug="reception",
            department_id=target_dept.id,
            role_codes=("R-05",),
            event_type="apt.rescheduled",
            event_key=f"por-resched-req-{resched_req.id}",
            title=f"Reschedule Request {resched_req.request_number}",
            message=f"Patient requested reschedule for {appt.appointment_number}; awaiting Reception approval.",
            resource_type="appointment",
            resource_id=appt.id,
            action_path="/portal/reception",
            correlation_id=getattr(request, "request_id", None),
            created_by=request.user,
        )
        return 201, {"request_id": str(resched_req.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-POR:apt_resched_req:{owner_id}:{appt_uuid}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload,
        work_fn=_work,
    )
    return (
        PatientAppointmentRescheduleRequest.objects.select_related(
            "appointment", "requested_doctor", "requested_doctor__user", "requested_department"
        ).get(id=body["request_id"]),
        replayed,
    )


def decide_appointment_reschedule_request(
    request, request_id_raw: str, *, validated_data: dict[str, Any]
) -> tuple[PatientAppointmentRescheduleRequest, bool]:
    req_uuid = parse_uuid_or_404(request_id_raw, "Reschedule request")
    preview = (
        PatientAppointmentRescheduleRequest.objects.select_related(
            "appointment", "patient", "requested_doctor", "requested_department"
        )
        .filter(id=req_uuid)
        .first()
    )
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Reschedule request was not found.", status_code=404
        )

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        PatientAppointmentRescheduleRequest.objects.select_for_update().order_by().only("id").get(
            id=req_uuid
        )
        resched_req = PatientAppointmentRescheduleRequest.objects.select_related(
            "appointment",
            "patient",
            "patient__portal_user",
            "requested_doctor",
            "requested_department",
            "requested_by",
        ).get(id=req_uuid)
        if resched_req.status != RescheduleRequestStatus.PENDING:
            raise NextCareApiError(
                code="INVALID_RESCHEDULE_REQUEST_STATE",
                message=f"Reschedule request is already '{resched_req.status}'.",
                status_code=409,
            )

        decision = validated_data["decision"]
        remarks = (validated_data.get("remarks") or "").strip()[:300]
        if decision == "approve":
            appt = Appointment.objects.get(id=resched_req.appointment_id)
            reschedule_appointment(
                request,
                str(appt.id),
                {
                    "new_doctor_id": resched_req.requested_doctor_id,
                    "new_department_id": resched_req.requested_department_id,
                    "new_start_at": resched_req.requested_start_at,
                    "new_end_at": resched_req.requested_end_at,
                    "reason": resched_req.reason,
                    "service_code": "",
                },
                raw_idempotency_key=f"rreq-exec-{resched_req.id}",
            )
            resched_req.status = RescheduleRequestStatus.APPROVED
        else:
            resched_req.status = RescheduleRequestStatus.REJECTED

        resched_req.decided_by = request.user
        resched_req.decided_at = now
        resched_req.decision_remarks = remarks
        resched_req.save()

        grant = getattr(request, "active_grant", None)
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=grant.user_role.role.code if grant else "R-05",
            action=f"fr_apt.reschedule_request.{decision}",
            module_code="FR-APT",
            resource_type="PatientAppointmentRescheduleRequest",
            resource_id=resched_req.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": resched_req.status, "appointment_id": str(resched_req.appointment_id)},
        )
        recipients = [
            u
            for u in {
                (
                    resched_req.portal_user_id
                    if resched_req.portal_user_id
                    else resched_req.patient.portal_user_id if resched_req.patient_id else None
                ): (
                    resched_req.portal_user
                    if resched_req.portal_user_id
                    else resched_req.patient.portal_user if resched_req.patient_id else None
                ),
                resched_req.requested_by_id: resched_req.requested_by,
            }.values()
            if u is not None
        ]
        if recipients:
            ev_type = "apt.rescheduled" if decision == "approve" else "apt.rejected"
            title = (
                f"Reschedule Approved ({resched_req.request_number})"
                if decision == "approve"
                else f"Reschedule Rejected ({resched_req.request_number})"
            )
            msg = (
                f"Your reschedule request {resched_req.request_number} was approved."
                if decision == "approve"
                else f"Your reschedule request {resched_req.request_number} was rejected. {remarks}".strip()
            )
            try:
                with transaction.atomic():
                    create_notifications_for_users(
                        recipient_users=recipients,
                        event_type=ev_type,
                        event_key=f"por-resched-decide-{resched_req.id}-{decision}",
                        title=title,
                        message=msg,
                        resource_type="PatientAppointmentRescheduleRequest",
                        resource_id=resched_req.id,
                        module_code="FR-POR",
                        workspace_slug="patient",
                        department_id=resched_req.requested_department_id,
                        action_path="/portal/patient",
                        correlation_id=getattr(request, "request_id", None),
                        created_by=request.user,
                    )
            except Exception as exc:
                logger.warning(
                    "Reschedule decision notification skipped after non-fatal error: %s",
                    exc,
                    exc_info=True,
                )
        return 200, {"request_id": str(resched_req.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-APT:resched_decide:{req_uuid}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"request_id": str(req_uuid), **validated_data},
        work_fn=_work,
    )
    return (
        PatientAppointmentRescheduleRequest.objects.select_related(
            "appointment", "requested_doctor", "requested_doctor__user", "requested_department"
        ).get(id=body["request_id"]),
        replayed,
    )


def submit_portal_refund_request(
    request, *, patient: Patient, validated_data: dict[str, Any]
) -> tuple[Refund, bool]:
    pay_uuid = validated_data["payment_id"]
    payment = Payment.objects.select_related("invoice").filter(id=pay_uuid).first()
    if payment is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Payment was not found.", status_code=404
        )
    if payment.patient_id != patient.id:
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.refund_request_denied",
            module_code="FR-POR",
            resource_type="Payment",
            resource_id=payment.id,
            outcome=AuditOutcome.DENIED,
            reason="cross_patient_refund_request",
        )
        raise PermissionDenied("You are not authorized to request a refund for this payment.")

    payload = {
        "patient_id": str(patient.id),
        "payment_id": str(pay_uuid),
        "amount": str(validated_data["amount"]),
        "reason": validated_data["reason"].strip(),
        "notes": validated_data.get("notes", "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        refund = request_refund(
            payment_id=pay_uuid,
            amount=validated_data["amount"],
            reason=validated_data["reason"],
            notes=validated_data.get("notes", ""),
            actor_user=request.user,
            request=request,
        )
        return 201, {"refund_id": str(refund.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-POR:refund_req:{patient.id}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload,
        work_fn=_work,
    )
    return (
        Refund.objects.select_related(
            "payment", "invoice", "requested_by", "approved_by", "rejected_by", "completed_by"
        ).get(id=body["refund_id"]),
        replayed,
    )


def submit_portal_feedback(
    request, *, patient: Patient, validated_data: dict[str, Any]
) -> tuple[PatientPortalFeedback, bool]:
    encounter = None
    doctor = None
    if validated_data.get("encounter_id"):
        encounter = Encounter.objects.filter(
            id=validated_data["encounter_id"], patient=patient
        ).first()
        if encounter is None:
            raise PermissionDenied("Encounter does not belong to the authorized patient.")
        doctor = encounter.doctor
    if validated_data.get("doctor_id"):
        doctor = DoctorProfile.objects.filter(id=validated_data["doctor_id"]).first()
        if doctor is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Doctor was not found.", status_code=404
            )

    payload = {
        "patient_id": str(patient.id),
        "encounter_id": str(encounter.id) if encounter else None,
        "doctor_id": str(doctor.id) if doctor else None,
        "rating": validated_data["rating"],
        "category": validated_data["category"],
        "comments": validated_data.get("comments", "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        fb_num, _, _ = allocate_sequence_number(
            "PORTAL_FEEDBACK", default_prefix="PFBK", default_padding=6
        )
        fb = PatientPortalFeedback.objects.create(
            feedback_number=fb_num,
            hospital=patient.hospital,
            patient=patient,
            encounter=encounter,
            doctor=doctor,
            rating=validated_data["rating"],
            category=validated_data["category"],
            comments=validated_data.get("comments", "").strip(),
            submitted_by=request.user,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.feedback.submitted",
            module_code="FR-POR",
            resource_type="PatientPortalFeedback",
            resource_id=fb.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "feedback_number": fb.feedback_number,
                "rating": fb.rating,
                "category": fb.category,
            },
        )
        return 201, {"feedback_id": str(fb.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"FR-POR:feedback:{patient.id}",
        actor_user=request.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload,
        work_fn=_work,
    )
    return (
        PatientPortalFeedback.objects.select_related("encounter", "doctor", "doctor__user").get(
            id=body["feedback_id"]
        ),
        replayed,
    )


def get_portal_consultations(*, patient: Patient) -> dict[str, Any]:
    opd_rows = []
    encounters = (
        Encounter.objects.select_related("department", "doctor", "doctor__user")
        .filter(patient=patient, status=EncounterStatus.COMPLETED)
        .prefetch_related("clinical_diagnoses", "clinical_notes", "prescriptions")
        .order_by("-completed_at", "-created_at")[:50]
    )
    for enc in encounters:
        opd_rows.append(
            {
                "id": str(enc.id),
                "encounter_number": enc.encounter_number,
                "department_name": enc.department.name,
                "doctor_name": enc.doctor.display_name if enc.doctor_id else None,
                "visit_type": enc.visit_type,
                "reason": enc.reason,
                "follow_up": enc.follow_up,
                "completed_at": enc.completed_at,
                "completed_at_ist": format_ist_datetime(enc.completed_at) if enc.completed_at else None,
                "finalized_notes_count": sum(
                    1
                    for n in enc.clinical_notes.all()
                    if n.note_status in (NoteStatus.FINAL, NoteStatus.AMENDED)
                ),
                "finalized_prescriptions_count": sum(
                    1 for rx in enc.prescriptions.all() if rx.status == "finalized"
                ),
            }
        )

    ipd_rows = []
    admissions = (
        Admission.objects.select_related(
            "department", "attending_doctor", "attending_doctor__user", "discharge_summary"
        )
        .filter(patient=patient)
        .exclude(status=AdmissionStatus.CANCELLED)
        .order_by("-admitted_at")[:25]
    )
    for adm in admissions:
        dsum = getattr(adm, "discharge_summary", None)
        ipd_rows.append(
            {
                "id": str(adm.id),
                "admission_number": adm.admission_number,
                "admission_category": adm.admission_category,
                "department_name": adm.department.name,
                "attending_doctor_name": adm.attending_doctor.display_name,
                "status": adm.status,
                "admitted_at": adm.admitted_at,
                "discharged_at": adm.discharged_at,
                "discharge_summary_id": (
                    str(dsum.id)
                    if dsum is not None
                    and dsum.is_finalized
                    and adm.status == AdmissionStatus.DISCHARGED
                    else None
                ),
            }
        )

    return {
        "patient_id": str(patient.id),
        "uhid": patient.uhid,
        "opd_consultations": opd_rows,
        "ipd_admissions": ipd_rows,
    }


def get_portal_follow_up_reminders(*, patient: Patient) -> list[dict[str, Any]]:
    today = timezone.localdate()
    horizon = today + timedelta(days=90)
    reminders: list[dict[str, Any]] = []

    for appt in (
        Appointment.objects.select_related("department", "doctor", "doctor__user")
        .filter(
            patient=patient,
            appointment_date__gte=today,
            appointment_date__lte=horizon,
            status__in=(*ACTIVE_APPOINTMENT_STATUSES, AppointmentStatus.REQUESTED),
        )
        .order_by("appointment_date", "start_at")[:20]
    ):
        reminders.append(
            {
                "source": "appointment",
                "reference_id": str(appt.id),
                "reference_number": appt.appointment_number,
                "due_date": appt.appointment_date.isoformat(),
                "department_name": appt.department.name,
                "doctor_name": appt.doctor.display_name,
                "status": appt.status,
                "instructions": appt.remarks or "Scheduled clinic visit reminder.",
                "overdue": False,
            }
        )

    for plan in (
        OpdFollowUpPlan.objects.select_related("encounter", "follow_up_department")
        .filter(patient=patient, encounter__status=EncounterStatus.COMPLETED)
        .exclude(status="cancelled")
        .order_by("follow_up_date")[:20]
    ):
        reminders.append(
            {
                "source": "opd_follow_up",
                "reference_id": str(plan.id),
                "reference_number": plan.encounter.encounter_number,
                "due_date": plan.follow_up_date.isoformat(),
                "department_name": (
                    plan.follow_up_department.name
                    if plan.follow_up_department_id
                    else plan.encounter.department.name
                ),
                "doctor_name": (
                    plan.encounter.doctor.display_name if plan.encounter.doctor_id else None
                ),
                "status": plan.status,
                "instructions": plan.instructions or "OPD follow-up visit advised.",
                "overdue": plan.follow_up_date < today and plan.status == "scheduled",
            }
        )

    for dsum in (
        DischargeSummary.objects.select_related("admission", "admission__department")
        .filter(
            patient=patient,
            is_finalized=True,
            admission__status=AdmissionStatus.DISCHARGED,
            follow_up_date__isnull=False,
        )
        .order_by("follow_up_date")[:20]
    ):
        reminders.append(
            {
                "source": "ipd_discharge",
                "reference_id": str(dsum.id),
                "reference_number": dsum.summary_number,
                "due_date": dsum.follow_up_date.isoformat(),
                "department_name": dsum.admission.department.name,
                "doctor_name": dsum.admission.attending_doctor.display_name,
                "status": "scheduled",
                "instructions": dsum.follow_up_instructions or "Post-discharge review advised.",
                "overdue": dsum.follow_up_date < today,
            }
        )

    reminders.sort(key=lambda item: item["due_date"])
    return reminders


def list_portal_discharge_summaries(*, patient: Patient):
    return (
        DischargeSummary.objects.select_related(
            "admission", "admission__department", "admission__attending_doctor", "admission__attending_doctor__user"
        )
        .filter(
            patient=patient,
            is_finalized=True,
            admission__status=AdmissionStatus.DISCHARGED,
        )
        .order_by("-approved_at", "-created_at")
    )


def get_authorized_portal_discharge_summary(
    request, *, patient: Patient, summary_id_raw: str
) -> DischargeSummary:
    sum_uuid = parse_uuid_or_404(summary_id_raw, "DischargeSummary")
    summary = (
        DischargeSummary.objects.select_related(
            "admission",
            "admission__hospital",
            "admission__patient",
            "admission__department",
            "admission__attending_doctor",
            "admission__attending_doctor__user",
            "admission__current_bed",
            "admission__current_bed__ward",
        )
        .filter(id=sum_uuid)
        .first()
    )
    if summary is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Discharge summary was not found.", status_code=404
        )
    if (
        summary.patient_id != patient.id
        or not summary.is_finalized
        or summary.admission.status != AdmissionStatus.DISCHARGED
    ):
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code="R-14",
            action="fr_por.ipd_discharge_summary_pdf_denied",
            module_code="FR-POR",
            resource_type="DischargeSummary",
            resource_id=summary.id,
            outcome=AuditOutcome.DENIED,
            reason="cross_patient_or_unfinalized_discharge_summary",
        )
        raise PermissionDenied("Completed discharge summary is not available for this request.")
    return summary


def initiate_portal_online_payment_fail_closed(request, *, patient: Patient) -> None:
    record_audit_event(
        request=request,
        actor_user=request.user,
        actor_role_code="R-14",
        action="fr_por.online_payment.unavailable",
        module_code="FR-POR",
        resource_type="Patient",
        resource_id=patient.id,
        outcome=AuditOutcome.DENIED,
        reason="payment_gateway_unavailable",
    )
    raise NextCareApiError(
        code="PAYMENT_GATEWAY_UNAVAILABLE",
        message="Online payment gateway vendor is not configured; pay at hospital counter or await gateway integration.",
        status_code=424,
    )
