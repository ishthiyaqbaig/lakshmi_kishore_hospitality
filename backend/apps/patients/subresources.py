from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditOutcome
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import compute_request_sha256
from apps.iam.models import PermissionAction

from .dependencies import (
    IdempotencyClaim,
    IdempotencyCoordinator,
    SharedRequestIdempotencyCoordinator,
    record_patient_audit,
)
from .models import (
    ConsentStatus,
    IdentifierVerificationSource,
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientEmergencyContact,
    PatientGuardian,
    PatientIdentifier,
)
from .serializers import (
    ConsentOutputSerializer,
    EmergencyContactOutputSerializer,
    GuardianOutputSerializer,
    IdentifierOutputSerializer,
)
from .services import (
    _build_pre_replay_auth_check,
    _parse_patient_uuid,
    _resolve_active_hospital,
    enforce_doctor_department_patient_scope,
    get_patient_detail_or_404,
)


@dataclass(frozen=True)
class SubresourceMutationResult:
    status_code: int
    payload: dict[str, Any]


def _actor_context(request):
    actor_user = getattr(request, "user", None)
    auth_session = getattr(request, "auth", None)
    actor_user_id = getattr(actor_user, "id", None)
    role_code = (
        auth_session.active_grant.user_role.role.code
        if auth_session and getattr(auth_session, "active_grant", None)
        else ""
    )
    return actor_user, actor_user_id, role_code


def _lock_mutable_patient(request, patient_id_raw: str):
    patient_uuid = _parse_patient_uuid(patient_id_raw)
    hospital = _resolve_active_hospital(request)
    patient = (
        Patient.objects.select_for_update()
        .filter(id=patient_uuid, hospital=hospital)
        .first()
    )
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient was not found.",
            status_code=404,
        )
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED_IMMUTABLE",
            message="Merged patient records cannot be modified.",
            status_code=409,
        )
    return patient, *_actor_context(request)


def _include_inactive_flag(request) -> bool:
    return str(request.query_params.get("include_inactive", "")).strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _run_idempotent_subresource_post(
    request,
    *,
    scope: str,
    idempotency_key: str,
    fingerprint_payload: dict[str, Any],
    audit_resource_type: str,
    created_status: int,
    fn,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    coordinator = idempotency_coordinator or SharedRequestIdempotencyCoordinator()
    actor_user, actor_user_id, _ = _actor_context(request)
    fingerprint = compute_request_sha256(fingerprint_payload)

    if getattr(coordinator, "uses_shared_idempotency", False):
        claim: IdempotencyClaim = coordinator.acquire_or_replay(
            scope=scope,
            actor_user_id=actor_user_id,
            actor_user=actor_user,
            idempotency_key=idempotency_key,
            request_sha256=fingerprint,
            pre_replay_check=_build_pre_replay_auth_check(
                request,
                actor_user_id=actor_user_id,
                required_permissions=[("FR-PAT", "patient", PermissionAction.UPDATE)],
                allowed_workspaces=("reception",),
                allowed_role_codes=("R-05",),
                audit_resource_type=audit_resource_type,
            ),
        )
    else:
        claim = coordinator.acquire_or_replay(
            scope=scope,
            actor_user_id=actor_user_id,
            idempotency_key=idempotency_key,
            request_sha256=fingerprint,
        )

    if claim.replayed:
        return SubresourceMutationResult(
            status_code=200,
            payload=claim.response_body or {},
        )

    try:
        with transaction.atomic():
            payload = fn()
            coordinator.complete_in_tx(
                claim=claim,
                response_status=created_status,
                response_body=payload,
            )
    except Exception as exc:
        if getattr(coordinator, "uses_shared_idempotency", False):
            err_code = getattr(exc, "code", None) or exc.__class__.__name__
            coordinator.release_on_failure(claim=claim, error_code=str(err_code))
        else:
            coordinator.release_on_failure(claim=claim)
        raise

    return SubresourceMutationResult(status_code=created_status, payload=payload)


def list_patient_guardians(request, patient_id_raw: str) -> list[dict[str, Any]]:
    patient = get_patient_detail_or_404(patient_id_raw, request)
    enforce_doctor_department_patient_scope(request, patient)
    qs = PatientGuardian.objects.filter(patient=patient)
    if not _include_inactive_flag(request):
        qs = qs.filter(is_active=True)
    qs = qs.order_by("-is_active", "-is_primary", "created_at")
    return GuardianOutputSerializer(qs, many=True).data


def create_patient_guardian(
    request,
    *,
    patient_id_raw: str,
    validated_data: dict[str, Any],
    idempotency_key: str,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    def _execute() -> dict[str, Any]:
        patient, actor_user, _, role_code = _lock_mutable_patient(request, patient_id_raw)
        is_primary = bool(validated_data.get("is_primary", True))
        if is_primary:
            PatientGuardian.objects.filter(
                patient=patient, is_active=True, is_primary=True
            ).update(is_primary=False, updated_at=timezone.now())

        guardian = PatientGuardian.objects.create(
            patient=patient,
            guardian_name=validated_data["full_name"],
            relationship=validated_data.get("relationship"),
            mobile=validated_data.get("phone"),
            email=validated_data.get("email"),
            address=validated_data.get("address"),
            is_primary=is_primary,
            is_legal_guardian=validated_data.get("is_legal_guardian", False),
        )
        payload = GuardianOutputSerializer(guardian).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.guardian.created",
            resource_type="PatientGuardian",
            resource_id=guardian.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=payload,
        )
        return payload

    return _run_idempotent_subresource_post(
        request,
        scope="FR-PAT:guardian:create",
        idempotency_key=idempotency_key,
        fingerprint_payload={"patient_id": str(patient_id_raw), **validated_data},
        audit_resource_type="PatientGuardian",
        created_status=201,
        fn=_execute,
        idempotency_coordinator=idempotency_coordinator,
    )


def update_patient_guardian(
    request,
    *,
    patient_id_raw: str,
    guardian_id_raw: str,
    validated_data: dict[str, Any],
) -> dict[str, Any]:
    guardian_uuid = _parse_patient_uuid(guardian_id_raw)
    with transaction.atomic():
        patient, actor_user, _, role_code = _lock_mutable_patient(request, patient_id_raw)
        guardian = (
            PatientGuardian.objects.select_for_update()
            .filter(id=guardian_uuid, patient=patient)
            .first()
        )
        if guardian is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Guardian record was not found.",
                status_code=404,
            )

        effective_is_active = bool(validated_data.get("is_active", guardian.is_active))
        if validated_data.get("is_primary") is True and not effective_is_active:
            raise ValidationError(
                {"is_primary": "An inactive guardian cannot be marked as primary."}
            )

        before_snapshot = GuardianOutputSerializer(guardian).data
        if validated_data.get("is_primary") is True:
            PatientGuardian.objects.filter(
                patient=patient, is_active=True, is_primary=True
            ).exclude(id=guardian.id).update(is_primary=False, updated_at=timezone.now())

        field_map = {
            "full_name": "guardian_name",
            "relationship": "relationship",
            "phone": "mobile",
            "email": "email",
            "address": "address",
            "is_primary": "is_primary",
            "is_legal_guardian": "is_legal_guardian",
            "is_active": "is_active",
        }
        for key, attr in field_map.items():
            if key in validated_data:
                setattr(guardian, attr, validated_data[key])
        if guardian.is_active is False:
            guardian.is_primary = False
        guardian.save()

        after_snapshot = GuardianOutputSerializer(guardian).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.guardian.updated",
            resource_type="PatientGuardian",
            resource_id=guardian.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
        )
    return after_snapshot


def list_patient_emergency_contacts(request, patient_id_raw: str) -> list[dict[str, Any]]:
    patient = get_patient_detail_or_404(patient_id_raw, request)
    enforce_doctor_department_patient_scope(request, patient)
    qs = PatientEmergencyContact.objects.filter(patient=patient)
    if not _include_inactive_flag(request):
        qs = qs.filter(is_active=True)
    qs = qs.order_by("-is_active", "priority_order", "created_at")
    return EmergencyContactOutputSerializer(qs, many=True).data


def create_patient_emergency_contact(
    request,
    *,
    patient_id_raw: str,
    validated_data: dict[str, Any],
    idempotency_key: str,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    def _execute() -> dict[str, Any]:
        patient, actor_user, _, role_code = _lock_mutable_patient(request, patient_id_raw)
        contact = PatientEmergencyContact.objects.create(
            patient=patient,
            contact_name=validated_data["contact_name"],
            relationship=validated_data.get("relationship"),
            phone=validated_data.get("phone"),
            priority_order=validated_data.get("priority_order", 1),
        )
        payload = EmergencyContactOutputSerializer(contact).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.emergency_contact.created",
            resource_type="PatientEmergencyContact",
            resource_id=contact.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=payload,
        )
        return payload

    return _run_idempotent_subresource_post(
        request,
        scope="FR-PAT:emergency_contact:create",
        idempotency_key=idempotency_key,
        fingerprint_payload={"patient_id": str(patient_id_raw), **validated_data},
        audit_resource_type="PatientEmergencyContact",
        created_status=201,
        fn=_execute,
        idempotency_coordinator=idempotency_coordinator,
    )


def update_patient_emergency_contact(
    request,
    *,
    patient_id_raw: str,
    contact_id_raw: str,
    validated_data: dict[str, Any],
) -> dict[str, Any]:
    contact_uuid = _parse_patient_uuid(contact_id_raw)
    with transaction.atomic():
        patient, actor_user, _, role_code = _lock_mutable_patient(request, patient_id_raw)
        contact = (
            PatientEmergencyContact.objects.select_for_update()
            .filter(id=contact_uuid, patient=patient)
            .first()
        )
        if contact is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Emergency contact record was not found.",
                status_code=404,
            )

        before_snapshot = EmergencyContactOutputSerializer(contact).data
        for key in ("contact_name", "relationship", "phone", "priority_order", "is_active"):
            if key in validated_data:
                setattr(contact, key, validated_data[key])
        contact.save()

        after_snapshot = EmergencyContactOutputSerializer(contact).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.emergency_contact.updated",
            resource_type="PatientEmergencyContact",
            resource_id=contact.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
        )
    return after_snapshot


def list_patient_identifiers(request, patient_id_raw: str) -> list[dict[str, Any]]:
    patient = get_patient_detail_or_404(patient_id_raw, request)
    enforce_doctor_department_patient_scope(request, patient)
    qs = PatientIdentifier.objects.filter(patient=patient)
    if not _include_inactive_flag(request):
        qs = qs.filter(is_active=True)
    qs = qs.order_by("-is_active", "-is_verified", "created_at")
    return IdentifierOutputSerializer(qs, many=True).data


def create_patient_identifier(
    request,
    *,
    patient_id_raw: str,
    validated_data: dict[str, Any],
    idempotency_key: str,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    def _execute() -> dict[str, Any]:
        now = timezone.now()
        patient, actor_user, actor_user_id, role_code = _lock_mutable_patient(
            request, patient_id_raw
        )
        is_verified = bool(validated_data.get("is_verified", False))
        try:
            identifier = PatientIdentifier.objects.create(
                patient=patient,
                identifier_type=validated_data["identifier_type"],
                identifier_value=validated_data["identifier_value"],
                issuing_authority=validated_data.get("issuing_authority"),
                is_verified=is_verified,
                verification_source=(
                    IdentifierVerificationSource.MANUAL_STAFF_SIGHTING
                    if is_verified
                    else IdentifierVerificationSource.NONE
                ),
                verified_by_id=actor_user_id if is_verified else None,
                verified_at=now if is_verified else None,
                valid_from=validated_data.get("valid_from"),
                valid_to=validated_data.get("valid_to"),
            )
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_IDENTIFIER",
                message="An active identifier with this type, authority, and value already exists.",
                status_code=409,
            ) from exc

        payload = IdentifierOutputSerializer(identifier).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.identifier.created",
            resource_type="PatientIdentifier",
            resource_id=identifier.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=payload,
        )
        return payload

    return _run_idempotent_subresource_post(
        request,
        scope="FR-PAT:identifier:create",
        idempotency_key=idempotency_key,
        fingerprint_payload={"patient_id": str(patient_id_raw), **validated_data},
        audit_resource_type="PatientIdentifier",
        created_status=201,
        fn=_execute,
        idempotency_coordinator=idempotency_coordinator,
    )


def update_patient_identifier(
    request,
    *,
    patient_id_raw: str,
    identifier_id_raw: str,
    validated_data: dict[str, Any],
) -> dict[str, Any]:
    identifier_uuid = _parse_patient_uuid(identifier_id_raw)
    now = timezone.now()
    with transaction.atomic():
        patient, actor_user, actor_user_id, role_code = _lock_mutable_patient(
            request, patient_id_raw
        )
        identifier = (
            PatientIdentifier.objects.select_for_update()
            .filter(id=identifier_uuid, patient=patient)
            .first()
        )
        if identifier is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Patient identifier record was not found.",
                status_code=404,
            )

        before_snapshot = IdentifierOutputSerializer(identifier).data
        if "issuing_authority" in validated_data:
            identifier.issuing_authority = validated_data["issuing_authority"]
        if "valid_from" in validated_data:
            identifier.valid_from = validated_data["valid_from"]
        if "valid_to" in validated_data:
            identifier.valid_to = validated_data["valid_to"]
        if (
            identifier.valid_from is not None
            and identifier.valid_to is not None
            and identifier.valid_to < identifier.valid_from
        ):
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="valid_to cannot be earlier than valid_from.",
                status_code=400,
            )

        if "is_verified" in validated_data:
            verified = bool(validated_data["is_verified"])
            identifier.is_verified = verified
            identifier.verification_source = (
                IdentifierVerificationSource.MANUAL_STAFF_SIGHTING
                if verified
                else IdentifierVerificationSource.NONE
            )
            identifier.verified_by_id = actor_user_id if verified else None
            identifier.verified_at = now if verified else None
        if "is_active" in validated_data:
            identifier.is_active = bool(validated_data["is_active"])

        try:
            identifier.save()
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_IDENTIFIER",
                message="Another active identifier with this type, authority, and value exists.",
                status_code=409,
            ) from exc

        after_snapshot = IdentifierOutputSerializer(identifier).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.identifier.updated",
            resource_type="PatientIdentifier",
            resource_id=identifier.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
        )
    return after_snapshot


def list_patient_consents(request, patient_id_raw: str) -> list[dict[str, Any]]:
    patient = get_patient_detail_or_404(patient_id_raw, request)
    enforce_doctor_department_patient_scope(request, patient)
    qs = PatientConsent.objects.filter(patient=patient).order_by("-captured_at")
    return ConsentOutputSerializer(qs, many=True).data


def capture_patient_consent(
    request,
    *,
    patient_id_raw: str,
    validated_data: dict[str, Any],
    idempotency_key: str,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    def _execute() -> dict[str, Any]:
        now = timezone.now()
        patient, actor_user, actor_user_id, role_code = _lock_mutable_patient(
            request, patient_id_raw
        )
        if validated_data.get("document_id") is not None:
            raise ValidationError(
                {
                    "document_id": (
                        "Consent document attachments are disabled until authorized DocumentFile integration is available."
                    )
                }
            )
        status_val = validated_data["consent_status"]
        if status_val == ConsentStatus.WITHDRAWN:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="Use the consent withdrawal action to withdraw an existing granted consent.",
                status_code=400,
            )
        consent = PatientConsent.objects.create(
            patient=patient,
            consent_type=validated_data["consent_type"],
            consent_status=status_val,
            captured_at=now,
            captured_by_id=actor_user_id,
            witness_name=validated_data.get("witness_name"),
            valid_until=validated_data.get("valid_until"),
            document_id=None,
        )
        payload = ConsentOutputSerializer(consent).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.consent.captured",
            resource_type="PatientConsent",
            resource_id=consent.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot=payload,
        )
        return payload

    return _run_idempotent_subresource_post(
        request,
        scope="FR-PAT:consent:create",
        idempotency_key=idempotency_key,
        fingerprint_payload={"patient_id": str(patient_id_raw), **validated_data},
        audit_resource_type="PatientConsent",
        created_status=201,
        fn=_execute,
        idempotency_coordinator=idempotency_coordinator,
    )


def withdraw_patient_consent(
    request,
    *,
    patient_id_raw: str,
    consent_id_raw: str,
    validated_data: dict[str, Any],
    idempotency_key: str,
    idempotency_coordinator: IdempotencyCoordinator | None = None,
) -> SubresourceMutationResult:
    def _execute() -> dict[str, Any]:
        consent_uuid = _parse_patient_uuid(consent_id_raw)
        now = timezone.now()
        patient, actor_user, _, role_code = _lock_mutable_patient(request, patient_id_raw)
        consent = (
            PatientConsent.objects.select_for_update()
            .filter(id=consent_uuid, patient=patient)
            .first()
        )
        if consent is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Consent record was not found.",
                status_code=404,
            )
        if consent.consent_status != ConsentStatus.GRANTED:
            raise NextCareApiError(
                code="CONSENT_NOT_WITHDRAWABLE",
                message="Only an active granted consent can be withdrawn.",
                status_code=409,
            )

        before_snapshot = ConsentOutputSerializer(consent).data
        consent.consent_status = ConsentStatus.WITHDRAWN
        consent.withdrawn_at = now
        consent.withdrawal_reason = validated_data["withdrawal_reason"]
        consent.save()

        after_snapshot = ConsentOutputSerializer(consent).data
        record_patient_audit(
            request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="patient.consent.withdrawn",
            resource_type="PatientConsent",
            resource_id=consent.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            reason=validated_data["withdrawal_reason"],
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
        )
        return after_snapshot

    return _run_idempotent_subresource_post(
        request,
        scope="FR-PAT:consent:withdraw",
        idempotency_key=idempotency_key,
        fingerprint_payload={
            "patient_id": str(patient_id_raw),
            "consent_id": str(consent_id_raw),
            **validated_data,
        },
        audit_resource_type="PatientConsent",
        created_status=200,
        fn=_execute,
        idempotency_coordinator=idempotency_coordinator,
    )
