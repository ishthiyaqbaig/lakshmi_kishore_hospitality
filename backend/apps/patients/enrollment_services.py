"""Fail-closed PAT foundations for future Patient Portal enrollment integration.

No identity evidence types or staff roles are defined here. A hospital-approved
policy adapter must be configured before any request or decision is accepted.
This module deliberately does not provision IAM accounts or link portal users.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event

from .models import (
    FirstVisitVerificationRequest,
    FirstVisitVerificationState,
    IdentityStatus,
    Patient,
    PatientIdentityVerificationRequest,
    PatientIdentityVerificationState,
    PatientPortalEnrollmentRequest,
)

IDEMPOTENCY_KEY_RE = re.compile(r"^[\x21-\x7e]{1,120}$")
MAX_EVIDENCE_REFERENCES = 64
MAX_EVIDENCE_REFERENCE_LENGTH = 500


class EnrollmentPolicyUnavailable(ImproperlyConfigured):
    """No hospital-approved PAT enrollment policy adapter is configured."""


class EnrollmentConflict(Exception):
    """An idempotency key, patient state, or enrollment request conflicts."""


class EnrollmentPolicy(Protocol):
    """Contract for an explicitly approved hospital policy adapter.

    Evidence types and verifier grants are deliberately not specified here.
    The adapter must resolve them from approved hospital configuration. No
    implementation is installed while ENR-07A policy approval is pending.
    """

    @property
    def policy_version(self) -> str: ...

    def authorize_first_visit_verification_review(self, **context: Any) -> None: ...

    def validate_first_visit_verification_evidence(self, **context: Any) -> None: ...

    def verify_portal_account_ownership(self, **context: Any) -> bool: ...

    def validate_first_visit_decision_code(self, **context: Any) -> bool: ...


def _get_policy() -> Any:
    if not getattr(settings, "PATIENT_ENROLLMENT_POLICY_APPROVED", False):
        raise EnrollmentPolicyUnavailable(
            "Patient identity verification policy is not formally approved."
        )
    dotted_path = getattr(settings, "PATIENT_ENROLLMENT_POLICY_PROVIDER", None)
    if not dotted_path:
        raise EnrollmentPolicyUnavailable(
            "Patient identity verification and enrollment policy is not configured."
        )
    try:
        policy = import_string(dotted_path)
        return policy() if isinstance(policy, type) else policy
    except Exception as exc:
        raise EnrollmentPolicyUnavailable(
            "Patient enrollment policy adapter could not be loaded."
        ) from exc


def _require_methods(policy: Any, *method_names: str) -> None:
    if any(not callable(getattr(policy, method_name, None)) for method_name in method_names):
        raise EnrollmentPolicyUnavailable("Patient enrollment policy adapter is incomplete.")


def hash_idempotency_key(key: str) -> str:
    if not isinstance(key, str) or not IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise ValidationError({"Idempotency-Key": "Provide 1–120 printable ASCII characters."})
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def request_fingerprint(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_patient_hospital_scope(patient: Any, hospital_id: Any) -> None:
    if patient.hospital_id != hospital_id:
        raise PermissionDenied("Patient is outside the authorized hospital context.")
    if patient.identity_status == IdentityStatus.MERGED or patient.merged_into_patient_id:
        raise EnrollmentConflict("Merged patient records cannot be enrolled.")


def validate_idempotent_retry(
    *,
    existing_patient_id: Any,
    existing_fingerprint: str,
    requested_patient_id: Any,
    requested_fingerprint: str,
) -> None:
    if existing_patient_id != requested_patient_id or existing_fingerprint != requested_fingerprint:
        raise EnrollmentConflict("Idempotency key was already used for a different request.")


def validate_evidence_reference_shape(references: Any) -> list[str]:
    if not isinstance(references, list):
        raise ValidationError({"evidence_references": "Provide a list of opaque references."})
    if len(references) > MAX_EVIDENCE_REFERENCES:
        raise ValidationError(
            {"evidence_references": f"Provide no more than {MAX_EVIDENCE_REFERENCES} references."}
        )

    normalized: list[str] = []
    for reference in references:
        if not isinstance(reference, str) or not reference.strip():
            raise ValidationError(
                {"evidence_references": "Use non-empty opaque reference strings."}
            )
        cleaned = reference.strip()
        if len(cleaned) > MAX_EVIDENCE_REFERENCE_LENGTH:
            raise ValidationError(
                {
                    "evidence_references": (
                        "Each opaque reference must be no more than "
                        f"{MAX_EVIDENCE_REFERENCE_LENGTH} characters."
                    )
                }
            )
        normalized.append(cleaned)
    return normalized


def validate_verification_transition(current_state: str, next_state: str) -> None:
    if current_state != PatientIdentityVerificationState.REQUESTED or next_state not in {
        PatientIdentityVerificationState.VERIFIED,
        PatientIdentityVerificationState.REJECTED,
    }:
        raise EnrollmentConflict("Invalid identity-verification state transition.")


def validate_enrollment_transition(current_state: str, next_state: str) -> None:
    allowed = {
        "requested": {"activation_pending", "denied", "revoked"},
        "activation_pending": {"active", "denied", "revoked"},
        "active": {"revoked"},
        "denied": set(),
        "revoked": set(),
    }
    if next_state not in allowed.get(current_state, set()):
        raise EnrollmentConflict("Invalid patient-enrollment state transition.")


def _reception_grant_hospital_id(grant):
    if grant is None:
        return None
    grant_hospital_id = getattr(grant, "hospital_id", None)
    department = getattr(getattr(grant, "user_role", None), "department", None)
    department_hospital_id = getattr(department, "hospital_id", None)
    if grant_hospital_id and department_hospital_id and grant_hospital_id != department_hospital_id:
        return None
    return grant_hospital_id or department_hospital_id


def request_first_visit_verification(
    request,
    *,
    appointment_id,
    candidate_patient_id,
    actor,
    hospital_id,
    idempotency_key: str,
) -> tuple[FirstVisitVerificationRequest, bool]:
    """Record R-05's first-visit review request without linking identities.

    The appointment, account, candidate and hospital are resolved and rechecked
    under row locks. No demographic/contact matching is used. The request is
    only an intake record; it cannot verify a Patient or link a Portal account.
    """
    from apps.appointments.models import Appointment, AppointmentStatus
    from apps.iam.models import IdentityType, User
    from apps.iam.services import (
        PatientEnrollmentError,
        active_grants_for_user,
        has_scoped_permission,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    key_hash = hash_idempotency_key(idempotency_key)
    request_fingerprint_value = request_fingerprint(
        {
            "appointment_id": str(appointment_id),
            "candidate_patient_id": str(candidate_patient_id),
        }
    )
    try:
        with transaction.atomic():
            appointment = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related("department", "department__hospital", "portal_user")
                .filter(id=appointment_id)
                .first()
            )
            if appointment is None:
                raise EnrollmentConflict("Appointment is not available in this hospital context.")
            if appointment.department.hospital_id != hospital_id:
                raise PermissionDenied("Appointment is outside the authorized hospital context.")
            grant = getattr(request, "active_grant", None)
            reception_hospital_id = _reception_grant_hospital_id(grant)
            if (
                grant is None
                or grant.workspace.slug != "reception"
                or grant.user_role.role.code != "R-05"
                or reception_hospital_id != hospital_id
                or not has_scoped_permission(
                    actor,
                    grant,
                    module_code="FR-APT",
                    resource_code="appointment",
                    action="update",
                    department_id=appointment.department_id,
                )
            ):
                raise PermissionDenied("Reception appointment authorization is required.")
            if (
                appointment.status != AppointmentStatus.CONFIRMED
                or appointment.patient_id is not None
                or appointment.portal_user_id is None
            ):
                raise EnrollmentConflict(
                    "Only an approved pre-registration appointment can enter first-visit verification."
                )

            portal_user = User.objects.select_for_update().filter(id=appointment.portal_user_id).first()
            if portal_user is None or appointment.portal_user_id != portal_user.id:
                raise EnrollmentConflict("The appointment's Patient Portal account is unavailable.")
            if (
                portal_user.identity_type != IdentityType.PATIENT
                or not portal_user.is_active
                or portal_user.account_state != "active"
            ):
                raise EnrollmentConflict("The appointment's Patient Portal account is not eligible.")
            try:
                require_verified_patient_enrollment(portal_user, hospital=appointment.department.hospital)
            except PatientEnrollmentError as exc:
                raise EnrollmentConflict("The appointment's Patient Portal enrollment is not eligible.") from exc
            has_scoped_grant = any(
                g.hospital_id == hospital_id
                and g.access_class == "restricted"
                and restricted_patient_grant_is_valid(g)
                for g in active_grants_for_user(portal_user).filter(
                    workspace__slug="patient", hospital_id=hospital_id
                )
            )
            if not has_scoped_grant:
                raise EnrollmentConflict("An active hospital-scoped restricted Patient grant is required.")

            patient = Patient.objects.select_for_update().filter(id=candidate_patient_id).first()
            if patient is None:
                raise EnrollmentConflict("Selected Patient is not available in this hospital context.")
            validate_patient_hospital_scope(patient, hospital_id)
            if patient.portal_user_id is not None or Patient.objects.filter(portal_user_id=portal_user.id).exists():
                raise EnrollmentConflict("The Patient or Portal account is already linked.")

            existing = FirstVisitVerificationRequest.objects.filter(
                hospital_id=hospital_id, idempotency_key_hash=key_hash
            ).first()
            if existing is not None:
                validate_idempotent_retry(
                    existing_patient_id=existing.candidate_patient_id,
                    existing_fingerprint=existing.request_fingerprint,
                    requested_patient_id=patient.id,
                    requested_fingerprint=request_fingerprint_value,
                )
                if existing.appointment_id != appointment.id or existing.portal_user_id != portal_user.id:
                    raise EnrollmentConflict("Idempotency key was used for a different first-visit request.")
                return existing, False

            record = FirstVisitVerificationRequest.objects.create(
                appointment=appointment,
                portal_user=portal_user,
                candidate_patient=patient,
                hospital_id=hospital_id,
                requested_by=actor,
                idempotency_key_hash=key_hash,
                request_fingerprint=request_fingerprint_value,
            )
            record.full_clean()
            record_audit_event(
                request=request,
                actor_user=actor,
                action="patient.first_visit_verification.requested",
                module_code="FR-PAT",
                resource_type="FirstVisitVerificationRequest",
                resource_id=record.id,
                patient_id=patient.id,
                after_snapshot={
                    "state": record.state,
                    "appointment_id": str(appointment.id),
                    "portal_user_id": str(portal_user.id),
                },
            )
            return record, True
    except IntegrityError as exc:
        _audit_denial(
            request,
            actor,
            action="patient.first_visit_verification.request_denied",
            patient=None,
            reason="duplicate_or_concurrent_request",
        )
        raise EnrollmentConflict("An open first-visit verification request already exists.") from exc
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.first_visit_verification.request_denied",
            patient=None,
            reason=type(exc).__name__,
        )
        raise


def get_first_visit_verification_status(
    request, *, appointment, actor, hospital_id
) -> FirstVisitVerificationRequest | None:
    """Return status for exactly one hospital-scoped appointment and audit the read."""
    from apps.iam.services import has_scoped_permission

    grant = getattr(request, "active_grant", None)
    reception_hospital_id = _reception_grant_hospital_id(grant)
    if (
        appointment.department.hospital_id != hospital_id
        or grant is None
        or reception_hospital_id != hospital_id
        or grant.workspace.slug != "reception"
        or grant.user_role.role.code != "R-05"
        or not has_scoped_permission(
            actor,
            grant,
            module_code="FR-APT",
            resource_code="appointment",
            action="view",
            department_id=appointment.department_id,
        )
    ):
        _audit_denial(
            request,
            actor,
            action="patient.first_visit_verification.status_denied",
            patient=None,
            reason="reception_appointment_scope_required",
        )
        raise PermissionDenied("Reception appointment scope is required.")

    record = (
        FirstVisitVerificationRequest.objects.select_related("candidate_patient")
        .filter(appointment_id=appointment.id, hospital_id=hospital_id)
        .first()
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="patient.first_visit_verification.status_viewed",
        module_code="FR-PAT",
        resource_type="FirstVisitVerificationRequest",
        resource_id=record.id if record else appointment.id,
        patient_id=record.candidate_patient_id if record else None,
        after_snapshot={"found": record is not None},
    )
    return record


def review_first_visit_verification(
    request,
    *,
    verification_id,
    actor,
    hospital_id,
    outcome: str,
    decision_code: str,
    evidence_references: list[str],
    idempotency_key: str,
) -> FirstVisitVerificationRequest:
    """Apply only a policy-authorized, independent identity/ownership review."""
    from apps.appointments.models import Appointment, AppointmentStatus
    from apps.iam.models import AccountState, IdentityType, User
    from apps.iam.services import (
        PatientEnrollmentError,
        active_grants_for_user,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    record = None
    try:
        policy = _get_policy()
        _require_methods(
            policy,
            "authorize_first_visit_verification_review",
            "validate_first_visit_verification_evidence",
            "verify_portal_account_ownership",
            "validate_first_visit_decision_code",
            "policy_version",
        )
        if outcome not in {
            FirstVisitVerificationState.VERIFIED,
            FirstVisitVerificationState.REJECTED,
        }:
            raise ValidationError({"outcome": "Unsupported verification outcome."})
        evidence_references = validate_evidence_reference_shape(evidence_references)
        if not decision_code.strip() or not policy.policy_version:
            raise EnrollmentPolicyUnavailable("Decision code and active policy version are required.")
        key_hash = hash_idempotency_key(idempotency_key)
        fingerprint = request_fingerprint(
            {
                "verification_id": str(verification_id),
                "outcome": outcome,
                "decision_code": decision_code.strip(),
                "evidence_references": evidence_references,
            }
        )
        with transaction.atomic():
            record = (
                FirstVisitVerificationRequest.objects.select_for_update()
                .filter(id=verification_id, hospital_id=hospital_id)
                .first()
            )
            if record is None:
                raise PermissionDenied("Verification request is not available in this hospital context.")
            appointment = (
                Appointment.objects.select_for_update()
                .select_related("department")
                .filter(id=record.appointment_id)
                .first()
            )
            portal_user = User.objects.select_for_update().filter(id=record.portal_user_id).first()
            candidate_patient = Patient.objects.select_for_update().filter(
                id=record.candidate_patient_id
            ).first()
            if appointment is None or portal_user is None or candidate_patient is None:
                raise EnrollmentConflict("First-visit request dependencies are unavailable.")
            if record.requested_by_id == actor.id:
                raise PermissionDenied("The verification initiator cannot approve their own request.")
            if (
                appointment.portal_user_id != record.portal_user_id
                or appointment.patient_id is not None
                or appointment.status != AppointmentStatus.CONFIRMED
                or appointment.department.hospital_id != hospital_id
                or candidate_patient.hospital_id != hospital_id
            ):
                raise EnrollmentConflict("First-visit request scope changed and requires a new review.")
            validate_patient_hospital_scope(candidate_patient, hospital_id)
            if (
                candidate_patient.portal_user_id is not None
                or Patient.objects.filter(portal_user_id=record.portal_user_id).exists()
            ):
                raise EnrollmentConflict("The Patient Portal account or clinical Patient was linked elsewhere.")
            if (
                portal_user.identity_type != IdentityType.PATIENT
                or not portal_user.is_active
                or portal_user.account_state != AccountState.ACTIVE
            ):
                raise EnrollmentConflict("The Patient Portal account is no longer eligible for review.")
            try:
                require_verified_patient_enrollment(portal_user, hospital=appointment.department.hospital)
            except PatientEnrollmentError as exc:
                raise EnrollmentConflict("Patient Portal enrollment is no longer eligible for review.") from exc
            if not any(
                grant.hospital_id == hospital_id
                and grant.access_class == "restricted"
                and restricted_patient_grant_is_valid(grant)
                for grant in active_grants_for_user(portal_user).filter(
                    workspace__slug="patient", hospital_id=hospital_id
                )
            ):
                raise EnrollmentConflict("The hospital-scoped restricted Patient grant is no longer active.")
            policy.authorize_first_visit_verification_review(
                actor=actor,
                request_record=record,
                patient=candidate_patient,
                portal_user=portal_user,
                appointment=appointment,
                hospital_id=hospital_id,
            )
            policy.validate_first_visit_verification_evidence(
                actor=actor,
                request_record=record,
                references=evidence_references,
                hospital_id=hospital_id,
            )
            if not policy.validate_first_visit_decision_code(
                actor=actor, outcome=outcome, decision_code=decision_code
            ):
                raise ValidationError({"decision_code": "Decision code is not allowed by the active policy."})
            if outcome == FirstVisitVerificationState.VERIFIED and not policy.verify_portal_account_ownership(
                actor=actor,
                request_record=record,
                patient=candidate_patient,
                portal_user=portal_user,
                references=evidence_references,
                hospital_id=hospital_id,
            ):
                raise PermissionDenied("Portal account ownership was not established by the approved policy.")

            if record.state != FirstVisitVerificationState.REQUESTED:
                if (
                    record.decision_idempotency_key_hash == key_hash
                    and record.decision_fingerprint == fingerprint
                    and record.reviewed_by_id == actor.id
                ):
                    return record
                raise EnrollmentConflict("First-visit verification was already reviewed.")
            if record.reviewed_by_id is not None:
                raise EnrollmentConflict("A separate verifier has already reviewed this request.")
            record.state = outcome
            record.reviewed_by = actor
            record.reviewed_at = timezone.now()
            record.decision_code = decision_code.strip()
            record.evidence_references = evidence_references
            record.policy_version = str(policy.policy_version)
            record.decision_idempotency_key_hash = key_hash
            record.decision_fingerprint = fingerprint
            record.save(
                update_fields=[
                    "state",
                    "reviewed_by",
                    "reviewed_at",
                    "decision_code",
                    "evidence_references",
                    "policy_version",
                    "decision_idempotency_key_hash",
                    "decision_fingerprint",
                    "updated_at",
                ]
            )
            if outcome == FirstVisitVerificationState.VERIFIED and candidate_patient.identity_status == IdentityStatus.UNVERIFIED:
                candidate_patient.identity_status = IdentityStatus.VERIFIED
                candidate_patient.updated_by_id = actor.id
                candidate_patient.save(update_fields=["identity_status", "updated_by_id", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=actor,
                action=f"patient.first_visit_verification.{outcome}",
                module_code="FR-PAT",
                resource_type="FirstVisitVerificationRequest",
                resource_id=record.id,
                patient_id=candidate_patient.id,
                after_snapshot={
                    "state": outcome,
                    "decision_code": record.decision_code,
                    "policy_version": record.policy_version,
                    "appointment_id": str(appointment.id),
                },
            )
            return record
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.first_visit_verification.review_denied",
            patient=(candidate_patient if record is not None and "candidate_patient" in locals() else None),
            reason=type(exc).__name__,
        )
        raise


def _audit_denial(request, actor, *, action: str, patient: Patient | None, reason: str) -> None:
    record_audit_event(
        request=request,
        actor_user=actor,
        actor_role_code="",
        action=action,
        module_code="FR-PAT",
        resource_type="PatientEnrollment",
        resource_id=getattr(patient, "id", None),
        patient_id=getattr(patient, "id", None),
        outcome=AuditOutcome.DENIED,
        reason=reason,
    )


def request_identity_verification(
    request,
    *,
    patient: Patient,
    actor,
    hospital_id,
    idempotency_key: str,
    evidence_references: list[str],
) -> tuple[PatientIdentityVerificationRequest, bool]:
    """Request verification after the configured policy authorizes the actor.

    Evidence references are opaque identifiers only; the raw evidence must stay
    in the hospital-approved evidence system. Until the adapter is configured,
    this operation audits a denial and writes no verification record.
    """
    try:
        validate_patient_hospital_scope(patient, hospital_id)
        policy = _get_policy()
        _require_methods(
            policy,
            "authorize_verification_request",
            "validate_evidence_references",
            "policy_version",
        )
        evidence_references = validate_evidence_reference_shape(evidence_references)
        policy.authorize_verification_request(actor=actor, patient=patient, hospital_id=hospital_id)
        policy.validate_evidence_references(
            actor=actor, patient=patient, hospital_id=hospital_id, references=evidence_references
        )
        key_hash = hash_idempotency_key(idempotency_key)
        fingerprint = request_fingerprint(
            {"patient_id": str(patient.id), "evidence_references": evidence_references}
        )
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.identity_verification.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise

    try:
        with transaction.atomic():
            locked_patient = Patient.objects.select_for_update().get(id=patient.id)
            validate_patient_hospital_scope(locked_patient, hospital_id)
            existing = PatientIdentityVerificationRequest.objects.filter(
                hospital_id=hospital_id, idempotency_key_hash=key_hash
            ).first()
            if existing:
                validate_idempotent_retry(
                    existing_patient_id=existing.patient_id,
                    existing_fingerprint=existing.request_fingerprint,
                    requested_patient_id=locked_patient.id,
                    requested_fingerprint=fingerprint,
                )
                return existing, False
            if locked_patient.identity_status != IdentityStatus.UNVERIFIED:
                raise EnrollmentConflict("Patient identity is not eligible for a new verification request.")
            pending = PatientIdentityVerificationRequest.objects.filter(
                patient=locked_patient,
                state=PatientIdentityVerificationState.REQUESTED,
            ).exists()
            if pending:
                raise EnrollmentConflict("A verification request is already open for this patient.")
            record = PatientIdentityVerificationRequest.objects.create(
                patient=locked_patient,
                hospital_id=hospital_id,
                requested_by=actor,
                idempotency_key_hash=key_hash,
                request_fingerprint=fingerprint,
                evidence_references=evidence_references,
            )
            record.full_clean()
            record_audit_event(
                request=request,
                actor_user=actor,
                action="patient.identity_verification.requested",
                module_code="FR-PAT",
                resource_type="PatientIdentityVerificationRequest",
                resource_id=record.id,
                patient_id=locked_patient.id,
                after_snapshot={"state": record.state, "policy_version": policy.policy_version},
            )
            return record, True
    except EnrollmentConflict as exc:
        _audit_denial(
            request,
            actor,
            action="patient.identity_verification.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise
    except IntegrityError as exc:
        _audit_denial(
            request,
            actor,
            action="patient.identity_verification.request_denied",
            patient=patient,
            reason="duplicate_or_concurrent_request",
        )
        raise EnrollmentConflict("A verification request already exists for this patient or key.") from exc
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.identity_verification.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise


def decide_identity_verification(
    request,
    *,
    verification_request_id,
    patient_id,
    actor,
    hospital_id,
    outcome: str,
    decision_code: str,
    idempotency_key: str,
) -> PatientIdentityVerificationRequest:
    """Apply an authorized verification decision; no role is presumed here."""
    verification = None
    try:
        policy = _get_policy()
        _require_methods(
            policy,
            "authorize_verification_decision",
            "validate_decision_code",
            "policy_version",
        )
        key_hash = hash_idempotency_key(idempotency_key)
        fingerprint = request_fingerprint(
            {
                "verification_request_id": str(verification_request_id),
                "outcome": outcome,
                "decision_code": decision_code.strip(),
            }
        )
        with transaction.atomic():
            verification = (
                PatientIdentityVerificationRequest.objects.select_for_update()
                .select_related("patient")
                .filter(
                    id=verification_request_id,
                    patient_id=patient_id,
                    hospital_id=hospital_id,
                )
                .first()
            )
            if verification is None:
                raise PermissionDenied("Verification request is not available in this hospital context.")
            policy.authorize_verification_decision(
                actor=actor, patient=verification.patient, verification=verification, hospital_id=hospital_id
            )
            validate_patient_hospital_scope(verification.patient, hospital_id)
            if not decision_code or not policy.validate_decision_code(
                actor=actor, outcome=outcome, decision_code=decision_code
            ):
                raise ValidationError({"decision_code": "Decision code is not allowed by the active policy."})
            if not policy.policy_version:
                raise EnrollmentPolicyUnavailable("Verification policy version is required.")

            if verification.state != PatientIdentityVerificationState.REQUESTED:
                validate_idempotent_retry(
                    existing_patient_id=str(verification.id),
                    existing_fingerprint=verification.decision_fingerprint,
                    requested_patient_id=str(verification_request_id),
                    requested_fingerprint=fingerprint,
                )
                if (
                    verification.decision_idempotency_key_hash != key_hash
                    or verification.decided_by_id != actor.id
                    or verification.state != outcome
                ):
                    raise EnrollmentConflict("Verification decision was already completed differently.")
                return verification

            if verification.patient.identity_status != IdentityStatus.UNVERIFIED:
                raise EnrollmentConflict("Patient identity state changed after verification was requested.")
            validate_verification_transition(verification.state, outcome)

            now = timezone.now()
            verification.state = outcome
            verification.decided_by = actor
            verification.decided_at = now
            verification.decision_code = decision_code.strip()
            verification.policy_version = str(policy.policy_version)
            verification.decision_idempotency_key_hash = key_hash
            verification.decision_fingerprint = fingerprint
            verification.save(
                update_fields=[
                    "state",
                    "decided_by",
                    "decided_at",
                    "decision_code",
                    "policy_version",
                    "decision_idempotency_key_hash",
                    "decision_fingerprint",
                    "updated_at",
                ]
            )
            if outcome == PatientIdentityVerificationState.VERIFIED:
                verification.patient.identity_status = IdentityStatus.VERIFIED
                verification.patient.updated_by_id = actor.id
                verification.patient.save(update_fields=["identity_status", "updated_by_id", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=actor,
                action=f"patient.identity_verification.{outcome}",
                module_code="FR-PAT",
                resource_type="PatientIdentityVerificationRequest",
                resource_id=verification.id,
                patient_id=verification.patient_id,
                after_snapshot={"state": outcome, "decision_code": verification.decision_code, "policy_version": verification.policy_version},
            )
            return verification
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.identity_verification.decision_denied",
            patient=verification.patient if verification is not None else None,
            reason=type(exc).__name__,
        )
        raise


def request_patient_portal_enrollment(
    request, *, patient: Patient, actor, hospital_id, idempotency_key: str
) -> tuple[PatientPortalEnrollmentRequest, bool]:
    """Record an authorized request only; does not create/link an IAM account."""
    try:
        validate_patient_hospital_scope(patient, hospital_id)
        policy = _get_policy()
        _require_methods(policy, "authorize_enrollment_request", "policy_version")
        policy.authorize_enrollment_request(actor=actor, patient=patient, hospital_id=hospital_id)
        validate_patient_hospital_scope(patient, hospital_id)
        key_hash = hash_idempotency_key(idempotency_key)
        fingerprint = request_fingerprint({"patient_id": str(patient.id), "hospital_id": str(hospital_id)})
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.portal_enrollment.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise

    try:
        with transaction.atomic():
            locked_patient = Patient.objects.select_for_update().get(id=patient.id)
            validate_patient_hospital_scope(locked_patient, hospital_id)
            if locked_patient.identity_status != IdentityStatus.VERIFIED or locked_patient.portal_user_id:
                raise EnrollmentConflict("Patient state changed before enrollment could be recorded.")
            existing = PatientPortalEnrollmentRequest.objects.filter(
                hospital_id=hospital_id, idempotency_key_hash=key_hash
            ).first()
            if existing:
                validate_idempotent_retry(
                    existing_patient_id=existing.patient_id,
                    existing_fingerprint=existing.request_fingerprint,
                    requested_patient_id=locked_patient.id,
                    requested_fingerprint=fingerprint,
                )
                return existing, False
            if locked_patient.identity_status != IdentityStatus.VERIFIED:
                raise EnrollmentConflict("Verified patient identity is required for enrollment.")
            if locked_patient.portal_user_id is not None:
                raise EnrollmentConflict("Patient already has a linked Portal account.")
            enrollment = PatientPortalEnrollmentRequest.objects.create(
                patient=locked_patient,
                hospital_id=hospital_id,
                requested_by=actor,
                idempotency_key_hash=key_hash,
                request_fingerprint=fingerprint,
            )
            enrollment.full_clean()
            record_audit_event(
                request=request,
                actor_user=actor,
                action="patient.portal_enrollment.requested",
                module_code="FR-PAT",
                resource_type="PatientPortalEnrollmentRequest",
                resource_id=enrollment.id,
                patient_id=locked_patient.id,
                after_snapshot={"state": enrollment.state, "policy_version": policy.policy_version},
            )
            return enrollment, True
    except EnrollmentConflict as exc:
        _audit_denial(
            request,
            actor,
            action="patient.portal_enrollment.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise
    except IntegrityError as exc:
        _audit_denial(
            request,
            actor,
            action="patient.portal_enrollment.request_denied",
            patient=patient,
            reason="duplicate_or_concurrent_request",
        )
        raise EnrollmentConflict("An active enrollment request already exists for this patient or key.") from exc
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.portal_enrollment.request_denied",
            patient=patient,
            reason=type(exc).__name__,
        )
        raise
