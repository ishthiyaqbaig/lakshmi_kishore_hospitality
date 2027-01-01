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
from django.db.models import F, Q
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
    PatientIdentityMerge,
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

    def authorize_enrollment_request(self, **context: Any) -> None: ...

    def authorize_first_visit_verification_review(self, **context: Any) -> None: ...

    def authorize_first_visit_verification_queue(self, **context: Any) -> None: ...

    def validate_first_visit_verification_evidence(self, **context: Any) -> None: ...

    def verify_portal_account_ownership(self, **context: Any) -> bool: ...

    def validate_first_visit_decision_code(self, **context: Any) -> bool: ...

    def authorize_first_visit_clinical_link(self, **context: Any) -> None: ...

    def validate_first_visit_clinical_link(self, **context: Any) -> None: ...


class ApprovedHospitalEnrollmentPolicy:
    """Approved ENR-07A role, scope, decision, and ownership policy.

    Evidence references remain opaque pointers to the hospital's approved
    evidence system. This adapter does not define evidence types or store
    identity-document contents. A non-empty deployment policy version is
    required before the provider can authorize any operation.
    """

    APPROVED_DECISIONS = frozenset(
        {
            "APPROVED",
            "REJECTED_IDENTITY_MISMATCH",
            "REJECTED_ACCOUNT_OWNERSHIP",
            "DUPLICATE_PATIENT",
            "CONFLICTING_PATIENT",
            "GUARDIAN_REVIEW_REQUIRED",
            "MINOR_REVIEW_REQUIRED",
            "EVIDENCE_INSUFFICIENT",
            "POLICY_UNAVAILABLE",
            "HOSPITAL_SCOPE_MISMATCH",
        }
    )
    REJECTION_DECISIONS = APPROVED_DECISIONS - {"APPROVED"}

    @property
    def policy_version(self) -> str:
        return str(getattr(settings, "PATIENT_ENROLLMENT_POLICY_VERSION", "")).strip()

    @staticmethod
    def _authorize(actor, request, hospital_id, *, resource_code, action):
        from apps.iam.models import IdentityType
        from apps.iam.services import active_grants_for_user, has_scoped_permission

        if (
            not actor
            or not getattr(actor, "is_authenticated", False)
            or actor.identity_type != IdentityType.STAFF
            or not actor.is_active
        ):
            raise PermissionDenied("An active authorized hospital verifier is required.")
        request_grant = getattr(request, "active_grant", None)
        if request_grant is None:
            raise PermissionDenied("An active hospital-scoped verifier grant is required.")
        grant = active_grants_for_user(actor).filter(
            id=request_grant.id,
            hospital_id=hospital_id,
            user_role__role__code="R-01",
        ).first()
        if grant is None or not has_scoped_permission(
            actor,
            grant,
            module_code="FR-PAT",
            resource_code=resource_code,
            action=action,
            department_id=None,
        ):
            raise PermissionDenied("The explicit hospital-scoped ENR-07A permission is required.")
        return grant

    def authorize_enrollment_request(self, *, actor, request, patient, hospital_id, **_):
        """Allow only an authorized Receptionist to request enrollment for a same-hospital PAT."""
        from apps.iam.models import IdentityType
        from apps.iam.services import active_grants_for_user, has_scoped_permission

        if not self.policy_version:
            raise EnrollmentPolicyUnavailable("An active enrollment policy version is required.")
        if (
            not actor
            or not getattr(actor, "is_authenticated", False)
            or actor.identity_type != IdentityType.STAFF
            or not actor.is_active
            or patient.hospital_id != hospital_id
        ):
            raise PermissionDenied("An active same-hospital Receptionist is required.")
        request_grant = getattr(request, "active_grant", None)
        grant = (
            active_grants_for_user(actor).filter(
                id=getattr(request_grant, "id", None),
                hospital_id=hospital_id,
                workspace__slug="reception",
                user_role__role__code="R-05",
            ).first()
            if request_grant is not None
            else None
        )
        if grant is None or not has_scoped_permission(
            actor,
            grant,
            module_code="FR-PAT",
            resource_code="patient",
            action="update",
            department_id=None,
        ):
            raise PermissionDenied("Hospital-scoped Reception Patient update permission is required.")

    def authorize_first_visit_verification_queue(self, *, actor, request, hospital_id, **_):
        self._authorize(
            actor,
            request,
            hospital_id,
            resource_code="identity-verification",
            action="view",
        )

    def authorize_first_visit_verification_review(
        self, *, actor, request, request_record, hospital_id, **_
    ):
        if actor.id == request_record.requested_by_id:
            raise PermissionDenied("The requester cannot review their own first-visit request.")
        if request_record.hospital_id != hospital_id:
            raise PermissionDenied("Verification request is outside the authorized hospital.")
        self._authorize(
            actor,
            request,
            hospital_id,
            resource_code="identity-verification",
            action="decide",
        )

    def validate_first_visit_verification_evidence(
        self, *, references, hospital_id, request_record, **_
    ):
        if request_record.hospital_id != hospital_id or not references:
            raise ValidationError({"evidence_references": "Hospital-scoped evidence references are required."})

    def verify_portal_account_ownership(self, *, request_record, portal_user, **_):
        return bool(
            request_record.portal_user_id == portal_user.id
            and request_record.portal_account_owner_confirmed_at is not None
        )

    def validate_first_visit_decision_code(self, *, outcome, decision_code, **_):
        normalized = str(decision_code).strip().upper()
        if normalized not in self.APPROVED_DECISIONS:
            return False
        if outcome == FirstVisitVerificationState.VERIFIED:
            return normalized == "APPROVED"
        if outcome == FirstVisitVerificationState.REJECTED:
            return normalized in self.REJECTION_DECISIONS
        return False

    def authorize_first_visit_clinical_link(
        self, *, actor, request, request_record, hospital_id, **_
    ):
        if (
            request_record.hospital_id != hospital_id
            or request_record.decision_code != "APPROVED"
            or request_record.reviewed_by_id == request_record.requested_by_id
        ):
            raise PermissionDenied("A current approved independent identity decision is required.")
        self._authorize(
            actor,
            request,
            hospital_id,
            resource_code="identity-linkage",
            action="finalize",
        )

    def validate_first_visit_clinical_link(
        self,
        *,
        request_record,
        hospital_id,
        evidence_references,
        decision_policy_version,
        **_,
    ):
        if (
            request_record.hospital_id != hospital_id
            or request_record.decision_code != "APPROVED"
            or request_record.policy_version != self.policy_version
            or decision_policy_version != self.policy_version
            or not evidence_references
        ):
            raise EnrollmentConflict("The approved identity decision or evidence is no longer current.")


def list_first_visit_verification_queue(*, request, actor, hospital_id: str):
    """Return only pending requests the configured policy authorizes this actor to review."""
    policy = _get_policy()
    _require_methods(
        policy,
        "authorize_first_visit_verification_queue",
        "policy_version",
    )
    if not policy.policy_version:
        raise EnrollmentPolicyUnavailable("An active policy version is required.")
    policy.authorize_first_visit_verification_queue(
        actor=actor,
        request=request,
        hospital_id=hospital_id,
        policy_version=policy.policy_version,
    )
    records = FirstVisitVerificationRequest.objects.filter(
        hospital_id=hospital_id,
        candidate_patient__hospital_id=hospital_id,
        appointment__department__hospital_id=hospital_id,
        appointment__portal_user_id=F("portal_user_id"),
    ).filter(
        Q(state=FirstVisitVerificationState.REQUESTED)
        | Q(state=FirstVisitVerificationState.VERIFIED, linked_at__isnull=True)
    ).select_related("appointment", "candidate_patient", "portal_user").order_by("requested_at")
    return list(records)


def list_my_first_visit_verifications(*, request, actor, hospital_id: str):
    """Return only the authenticated restricted Patient's own first-visit requests."""
    from apps.iam.models import IdentityType
    from apps.iam.services import (
        active_grants_for_user,
        restricted_patient_grant_is_valid,
    )

    grant = getattr(request, "active_grant", None)
    if (
        not actor
        or actor.identity_type != IdentityType.PATIENT
        or grant is None
        or grant.hospital_id != hospital_id
        or not active_grants_for_user(actor).filter(
            id=grant.id, workspace__slug="patient", hospital_id=hospital_id
        ).exists()
        or not restricted_patient_grant_is_valid(grant)
    ):
        raise PermissionDenied("An active restricted Patient account is required.")
    return list(
        FirstVisitVerificationRequest.objects.filter(
            portal_user=actor,
            hospital_id=hospital_id,
            appointment__department__hospital_id=hospital_id,
            appointment__portal_user_id=F("portal_user_id"),
        )
        .select_related("appointment")
        .order_by("-requested_at")
    )


def confirm_first_visit_account_ownership(*, request, verification_id, actor, hospital_id):
    """Record the Patient account owner's authenticated self-confirmation.

    This proves control of the already authenticated R-14 Portal account only;
    it does not establish clinical identity or approve a Patient linkage.
    """
    from apps.iam.models import AccountState, IdentityType
    from apps.iam.services import (
        PatientEnrollmentError,
        active_grants_for_user,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    record = None
    try:
        if actor.identity_type != IdentityType.PATIENT or not actor.is_active or actor.account_state != AccountState.ACTIVE:
            raise PermissionDenied("An active Patient Portal account is required.")
        grant = getattr(request, "active_grant", None)
        if (
            grant is None
            or grant.hospital_id != hospital_id
            or not active_grants_for_user(actor).filter(
                id=grant.id, workspace__slug="patient", hospital_id=hospital_id
            ).exists()
            or not restricted_patient_grant_is_valid(grant)
        ):
            raise PermissionDenied("An active restricted Patient grant is required.")
        with transaction.atomic():
            record = (
                FirstVisitVerificationRequest.objects.select_for_update()
                .filter(id=verification_id, portal_user=actor, hospital_id=hospital_id)
                .first()
            )
            if record is None:
                raise PermissionDenied("First-visit request is not available to this account.")
            if record.state != FirstVisitVerificationState.REQUESTED:
                raise EnrollmentConflict("Account ownership must be confirmed before verifier review.")
            try:
                require_verified_patient_enrollment(actor, hospital=record.hospital)
            except PatientEnrollmentError as exc:
                raise EnrollmentConflict("Verified Patient Portal enrollment is required.") from exc
            if record.portal_account_owner_confirmed_at is None:
                record.portal_account_owner_confirmed_at = timezone.now()
                record.save(update_fields=["portal_account_owner_confirmed_at", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=actor,
                    action="patient.first_visit.account_ownership_confirmed",
                    module_code="FR-PAT",
                    resource_type="FirstVisitVerificationRequest",
                    resource_id=record.id,
                    after_snapshot={
                        "hospital_id": str(hospital_id),
                        "appointment_id": str(record.appointment_id),
                        "account_owner_confirmed": True,
                        "clinical_identity_verified": False,
                    },
                )
            return record
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.first_visit.account_ownership_confirmation_denied",
            patient=record.candidate_patient if record else None,
            reason=type(exc).__name__,
        )
        raise


def first_visit_link_eligibility(*, request, actor, record, hospital_id) -> tuple[bool, str]:
    """Return the server-authorized UI gate; final service still rechecks under locks."""
    from apps.appointments.models import AppointmentStatus
    from apps.iam.models import AccountState, IdentityType
    from apps.iam.services import (
        PatientEnrollmentError,
        active_grants_for_user,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    if not getattr(settings, "PATIENT_FINAL_LINKAGE_ENABLED", False):
        return False, "FINAL_LINKAGE_DISABLED"
    try:
        policy = _get_policy()
        transition = _get_patient_grant_transition()
        _require_methods(
            policy,
            "authorize_first_visit_clinical_link",
            "validate_first_visit_clinical_link",
            "verify_portal_account_ownership",
            "policy_version",
        )
        if not getattr(transition, "atomic_with_caller", False):
            return False, "IAM_TRANSITION_UNAVAILABLE"
        patient = record.candidate_patient
        appointment = record.appointment
        portal_user = record.portal_user
        if (
            record.state != FirstVisitVerificationState.VERIFIED
            or record.decision_code != "APPROVED"
            or record.policy_version != policy.policy_version
            or record.reviewed_by_id is None
            or record.reviewed_by_id == record.requested_by_id
            or record.linked_at is not None
            or record.hospital_id != hospital_id
            or patient.hospital_id != hospital_id
            or patient.identity_status != IdentityStatus.VERIFIED
            or patient.merged_into_patient_id is not None
            or patient.portal_user_id is not None
            or Patient.objects.filter(portal_user_id=portal_user.id).exists()
            or appointment.portal_user_id != portal_user.id
            or appointment.patient_id is not None
            or appointment.status != AppointmentStatus.CONFIRMED
            or appointment.department.hospital_id != hospital_id
            or portal_user.identity_type != IdentityType.PATIENT
            or not portal_user.is_active
            or portal_user.account_state != AccountState.ACTIVE
        ):
            return False, "LINKAGE_PRECONDITIONS_NOT_MET"
        if PatientIdentityMerge.objects.filter(merge_status="approved").filter(
            Q(source_patient_id=patient.id) | Q(target_patient_id=patient.id)
        ).exists():
            return False, "PATIENT_MERGE_CONFLICT"
        grant_rows = list(
            active_grants_for_user(portal_user)
            .filter(workspace__slug="patient", hospital_id=hospital_id)
        )
        if len(grant_rows) != 1 or grant_rows[0].access_class != "restricted" or not restricted_patient_grant_is_valid(grant_rows[0]):
            return False, "RESTRICTED_GRANT_UNAVAILABLE"
        try:
            require_verified_patient_enrollment(portal_user, hospital=appointment.department.hospital)
        except PatientEnrollmentError:
            return False, "PATIENT_ENROLLMENT_UNAVAILABLE"
        policy.authorize_first_visit_clinical_link(
            actor=actor,
            request=request,
            request_record=record,
            patient=patient,
            portal_user=portal_user,
            appointment=appointment,
            hospital_id=hospital_id,
            replay=False,
        )
        policy.validate_first_visit_clinical_link(
            actor=actor,
            request_record=record,
            patient=patient,
            portal_user=portal_user,
            appointment=appointment,
            hospital_id=hospital_id,
            evidence_references=record.evidence_references,
            decision_policy_version=record.policy_version,
        )
        if not policy.verify_portal_account_ownership(
            actor=actor,
            request_record=record,
            patient=patient,
            portal_user=portal_user,
            references=record.evidence_references,
            hospital_id=hospital_id,
        ):
            return False, "ACCOUNT_OWNERSHIP_NOT_CONFIRMED"
        return True, ""
    except (EnrollmentPolicyUnavailable, PermissionDenied):
        return False, "FINAL_LINK_POLICY_OR_PERMISSION_REQUIRED"


class PatientGrantTransition(Protocol):
    """IAM-owned adapter contract for an in-transaction restricted grant transition.

    Implementations must use IAM's canonical authorization/grant services and
    the caller's active database transaction. External side effects are not
    permitted because the PAT linkage transaction must roll back atomically.
    """

    atomic_with_caller: bool

    def transition_restricted_patient_to_linked_patient(self, **context: Any) -> None: ...


class CanonicalIamPatientGrantTransition:
    """Thin PAT adapter to the IAM-owned audited grant transition service."""

    atomic_with_caller = True

    def transition_restricted_patient_to_linked_patient(self, **context: Any) -> None:
        from apps.iam.services import (
            transition_restricted_patient_grant_for_verified_link,
        )

        transition_restricted_patient_grant_for_verified_link(
            user=context["user"],
            patient=context["patient"],
            hospital=context["hospital"],
            linking_actor=context["actor"],
            verification_request=context["verification_request"],
            policy_version=context["policy_version"],
            request=context.get("request"),
        )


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


def _get_patient_grant_transition() -> Any:
    dotted_path = getattr(settings, "PATIENT_FINAL_LINKAGE_IAM_TRANSITION_PROVIDER", None)
    if not dotted_path:
        raise EnrollmentPolicyUnavailable(
            "The canonical IAM Patient grant-transition contract is not configured."
        )
    try:
        adapter = import_string(dotted_path)
        adapter = adapter() if isinstance(adapter, type) else adapter
    except Exception as exc:
        raise EnrollmentPolicyUnavailable(
            "The canonical IAM Patient grant-transition adapter could not be loaded."
        ) from exc
    if (
        getattr(adapter, "atomic_with_caller", False) is not True
        or not callable(getattr(adapter, "transition_restricted_patient_to_linked_patient", None))
    ):
        raise EnrollmentPolicyUnavailable(
            "The IAM grant-transition adapter does not implement the required atomic contract."
        )
    return adapter


def _require_methods(policy: Any, *method_names: str) -> None:
    for method_name in method_names:
        value = getattr(policy, method_name, None)
        if method_name == "policy_version":
            if not isinstance(value, str) or not value.strip():
                raise EnrollmentPolicyUnavailable("Patient enrollment policy adapter has no active version.")
        elif not callable(value):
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
        decision_code = str(decision_code).strip().upper()
        if not decision_code or not policy.policy_version:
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
                request=request,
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
            record.decision_code = decision_code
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


def link_verified_first_visit_patient(
    request,
    *,
    verification_id,
    actor,
    hospital_id,
    idempotency_key: str,
) -> FirstVisitVerificationRequest:
    """Atomically link an approved pre-registration account to its verified Patient.

    This is an internal service boundary, not an HTTP endpoint. It is inactive
    unless both the hospital policy and an IAM-owned transactional transition
    adapter are configured. PAT never changes WorkspaceGrant directly.
    """
    from apps.appointments.models import Appointment, AppointmentStatus
    from apps.iam.models import AccountState, IdentityType, User
    from apps.iam.services import (
        PatientEnrollmentError,
        active_grants_for_user,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    record = None
    patient = None
    try:
        if not getattr(settings, "PATIENT_FINAL_LINKAGE_ENABLED", False):
            raise EnrollmentPolicyUnavailable("Final clinical Patient linkage is disabled by policy.")
        policy = _get_policy()
        transition = _get_patient_grant_transition()
        _require_methods(
            policy,
            "authorize_first_visit_clinical_link",
            "validate_first_visit_clinical_link",
            "verify_portal_account_ownership",
            "policy_version",
        )
        if not policy.policy_version:
            raise EnrollmentPolicyUnavailable("An active identity policy version is required.")
        key_hash = hash_idempotency_key(idempotency_key)
        fingerprint = request_fingerprint(
            {"verification_id": str(verification_id), "hospital_id": str(hospital_id)}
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
                .select_related("department", "doctor")
                .filter(id=record.appointment_id)
                .first()
            )
            portal_user = User.objects.select_for_update().filter(id=record.portal_user_id).first()
            patient = Patient.objects.select_for_update().filter(id=record.candidate_patient_id).first()
            if appointment is None or portal_user is None or patient is None:
                raise EnrollmentConflict("First-visit linkage dependencies are unavailable.")

            # Exact replay is allowed only after revalidating current policy and
            # the recorded actor/key/fingerprint; it never repeats the IAM call.
            if record.linked_at is not None:
                if (
                    record.linked_by_id == actor.id
                    and record.linkage_idempotency_key_hash == key_hash
                    and record.linkage_fingerprint == fingerprint
                    and record.linkage_policy_version == str(policy.policy_version)
                    and patient.portal_user_id == portal_user.id
                    and appointment.patient_id == patient.id
                    and appointment.portal_user_id == portal_user.id
                ):
                    policy.authorize_first_visit_clinical_link(
                        actor=actor, request=request, request_record=record, patient=patient,
                        portal_user=portal_user, appointment=appointment,
                        hospital_id=hospital_id, replay=True,
                    )
                    policy.validate_first_visit_clinical_link(
                        actor=actor,
                        request_record=record,
                        patient=patient,
                        portal_user=portal_user,
                        appointment=appointment,
                        hospital_id=hospital_id,
                        evidence_references=record.evidence_references,
                        decision_policy_version=record.policy_version,
                    )
                    if not policy.verify_portal_account_ownership(
                        actor=actor,
                        request_record=record,
                        patient=patient,
                        portal_user=portal_user,
                        references=record.evidence_references,
                        hospital_id=hospital_id,
                    ):
                        raise PermissionDenied("Patient Portal account ownership is not established by approved evidence.")
                    return record
                raise EnrollmentConflict("Clinical linkage was already completed with different parameters.")

            if record.state != FirstVisitVerificationState.VERIFIED:
                raise EnrollmentConflict("A current approved identity decision is required before linkage.")
            if record.policy_version != str(policy.policy_version):
                raise EnrollmentConflict("The identity decision uses a stale policy version and requires review.")
            if (
                record.reviewed_by_id is None
                or record.reviewed_by_id == record.requested_by_id
                or appointment.portal_user_id != record.portal_user_id
                or appointment.patient_id is not None
                or appointment.status != AppointmentStatus.CONFIRMED
                or appointment.department.hospital_id != hospital_id
                or patient.hospital_id != hospital_id
            ):
                raise EnrollmentConflict("First-visit identity, account, or appointment scope is no longer eligible.")
            validate_patient_hospital_scope(patient, hospital_id)
            if patient.identity_status != IdentityStatus.VERIFIED:
                raise EnrollmentConflict("The clinical Patient identity is not verified.")
            unresolved_merge = PatientIdentityMerge.objects.select_for_update().filter(
                merge_status="approved",
            ).filter(
                Q(source_patient_id=patient.id) | Q(target_patient_id=patient.id)
            ).exists()
            if unresolved_merge:
                raise EnrollmentConflict("An unresolved Patient identity merge blocks final linkage.")
            if patient.portal_user_id is not None or Patient.objects.filter(portal_user_id=portal_user.id).exists():
                raise EnrollmentConflict("The Patient or Patient Portal account is linked elsewhere.")
            if (
                portal_user.identity_type != IdentityType.PATIENT
                or not portal_user.is_active
                or portal_user.account_state != AccountState.ACTIVE
            ):
                raise EnrollmentConflict("The Patient Portal account is no longer eligible for linkage.")
            try:
                require_verified_patient_enrollment(portal_user, hospital=appointment.department.hospital)
            except PatientEnrollmentError as exc:
                raise EnrollmentConflict("Verified Patient Portal enrollment is required for linkage.") from exc

            grant_rows = list(
                active_grants_for_user(portal_user)
                .select_related(None)
                .select_for_update(of=("self",))
                .filter(workspace__slug="patient", hospital_id=hospital_id)
            )
            if len(grant_rows) != 1 or grant_rows[0].access_class != "restricted" or not restricted_patient_grant_is_valid(grant_rows[0]):
                raise EnrollmentConflict("One active hospital-scoped restricted Patient grant is required.")

            policy.authorize_first_visit_clinical_link(
                actor=actor,
                request=request,
                request_record=record,
                patient=patient,
                portal_user=portal_user,
                appointment=appointment,
                hospital_id=hospital_id,
                replay=False,
            )
            policy.validate_first_visit_clinical_link(
                actor=actor,
                request_record=record,
                patient=patient,
                portal_user=portal_user,
                appointment=appointment,
                hospital_id=hospital_id,
                evidence_references=record.evidence_references,
                decision_policy_version=record.policy_version,
            )
            if not policy.verify_portal_account_ownership(
                actor=actor,
                request_record=record,
                patient=patient,
                portal_user=portal_user,
                references=record.evidence_references,
                hospital_id=hospital_id,
            ):
                raise PermissionDenied("Patient Portal account ownership is not established by approved evidence.")

            # Patient and appointment rows, the IAM adapter and linkage audit
            # all participate in this transaction. Any adapter error rolls back.
            # Let the IAM-owned service validate/transition the still-valid
            # restricted grant first. The surrounding transaction makes the
            # subsequent PAT/appointment writes atomic with that transition.
            transition.transition_restricted_patient_to_linked_patient(
                actor=actor,
                user=portal_user,
                patient=patient,
                hospital=appointment.department.hospital,
                restricted_grant=grant_rows[0],
                request=request,
                verification_request=record,
                policy_version=str(policy.policy_version),
            )
            patient.portal_user = portal_user
            patient.updated_by_id = actor.id
            patient.save(update_fields=["portal_user", "updated_by_id"])
            appointment.patient = patient
            appointment.save(update_fields=["patient"])

            record.linked_by = actor
            record.linked_at = timezone.now()
            record.linkage_policy_version = str(policy.policy_version)
            record.linkage_idempotency_key_hash = key_hash
            record.linkage_fingerprint = fingerprint
            record.save(
                update_fields=[
                    "linked_by", "linked_at", "linkage_policy_version",
                    "linkage_idempotency_key_hash", "linkage_fingerprint", "updated_at",
                ]
            )
            record_audit_event(
                request=request,
                actor_user=actor,
                action="patient.first_visit_clinical_link.completed",
                module_code="FR-PAT",
                resource_type="FirstVisitVerificationRequest",
                resource_id=record.id,
                patient_id=patient.id,
                after_snapshot={
                    "hospital_id": str(hospital_id),
                    "appointment_id": str(appointment.id),
                    "portal_user_id": str(portal_user.id),
                    "policy_version": str(policy.policy_version),
                    "iam_transition": "completed",
                },
            )
            return record
    except Exception as exc:
        _audit_denial(
            request,
            actor,
            action="patient.first_visit_clinical_link.denied",
            patient=patient,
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
        policy.authorize_enrollment_request(
            actor=actor,
            request=request,
            patient=patient,
            hospital_id=hospital_id,
        )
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


def get_patient_portal_enrollment_status(*, patient: Patient):
    """Return the latest request row for a canonical Patient without IAM data."""
    validate_patient_hospital_scope(patient, patient.hospital_id)
    return (
        PatientPortalEnrollmentRequest.objects.filter(
            patient_id=patient.id,
            hospital_id=patient.hospital_id,
        )
        .order_by("-requested_at", "-id")
        .only("id", "state", "requested_at")
        .first()
    )
