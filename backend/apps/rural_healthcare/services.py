import hashlib
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number, allocate_uhid
from apps.appointments.models import Appointment, DoctorProfile, QueueToken
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    compute_request_sha256,
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.notifications.adapters import assert_external_channel_gateway_available
from apps.notifications.models import CommunicationChannel
from apps.opd.models import Encounter, OpdFollowUpPlan, OpdReferral
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientGuardian,
    PatientType,
    PreferredLanguage,
    RegistrationSource,
    SexAtRegistration,
)
from apps.patients.services import (
    enforce_doctor_department_patient_scope,
    find_advisory_duplicates,
    mask_phone,
    register_rural_patient,
)
from apps.prescriptions.models import Prescription, PrescriptionStatus

from .models import (
    AssistedTelemedicineRequest,
    ConcessionCategory,
    ConcessionVerificationStatus,
    DowntimeBatchStatus,
    DowntimeItemStatus,
    DowntimeItemType,
    DowntimeSyncBatch,
    DowntimeSyncItem,
    GovernmentSchemeInfo,
    HealthCamp,
    HealthCampRegistration,
    HealthCampStatus,
    RuralConcessionTag,
    RuralReferralStatus,
    RuralReferralTrack,
    TelemedicineAssistStatus,
)

logger = logging.getLogger("nextcare.rural_healthcare")


@dataclass(frozen=True)
class RuralActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_hospital(request=None, *, required_status: int = 409) -> HospitalProfile:
    grant = getattr(request, "active_grant", None) if request is not None else None
    dept = getattr(getattr(grant, "user_role", None), "department", None)
    if dept is not None and dept.hospital_id is not None and dept.hospital.is_active:
        return dept.hospital
    hospital = (
        HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
    )
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=required_status,
        )
    return hospital


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: RuralActorContext,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
) -> tuple[int, Any, bool]:
    """Serialize same-key concurrent writes via deterministic transaction advisory lock."""
    clean_key = validate_idempotency_key(raw_idempotency_key)
    lock_key = _idempotency_lock_key(scope, actor.user.id, clean_key)

    def _verify_grant_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        return execute_idempotent_operation(
            scope=scope,
            actor_user=actor.user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=_verify_grant_active,
        )


def resolve_rural_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "RuralCamp",
    audit_resource_id: uuid.UUID | None = None,
) -> RuralActorContext:
    user = request.user
    session = getattr(request, "auth", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and session is not None:
        grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
    if grant is None:
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    hospital = resolve_hospital(request)
    role = grant.user_role.role
    role_code = role.code
    is_hospital_scoped = RolePermission.objects.filter(
        role_id=role.id,
        permission__module_code="FR-RUR",
        scope_type=ScopeType.HOSPITAL,
    ).exists()

    authorized = any(
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=target_department_id,
        )
        for mod, res, act in required_permissions
    )
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-RUR",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_rural_permission_or_scope",
        )
        raise PermissionDenied("Required FR-RUR permission or department scope is not granted.")

    if (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-RUR",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason=f"cross_department_rural_access:{target_department_id}",
        )
        raise PermissionDenied("Cross-department rural outreach access is not permitted.")

    return RuralActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _assert_department_scope(
    request,
    actor: RuralActorContext,
    department_id: uuid.UUID | None,
    *,
    resource_type: str,
    resource_id: uuid.UUID,
) -> None:
    if actor.is_hospital_scoped:
        return
    if actor.department_id is None or department_id != actor.department_id:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-RUR",
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=AuditOutcome.DENIED,
            reason="cross_department_rural_resource_denied",
        )
        raise PermissionDenied("Rural outreach resource belongs to another department scope.")


def _constraint_name(exc: IntegrityError) -> str:
    return getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "") or ""


def _is_constraint(exc: IntegrityError, *names: str) -> bool:
    cname = _constraint_name(exc)
    if cname in names:
        return True
    msg = str(exc)
    return any(name in msg for name in names)


def _emit_rur_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _safe_emit_rur_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> None:
    try:
        payload: dict[str, Any] = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "schema_version": 1,
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "version": max(1, int(version)),
            "status": status_value,
            "occurred_at": (occurred_at or timezone.now()).isoformat(),
            "correlation_id": str(correlation_id),
        }
        if department_id is not None:
            payload["department_id"] = str(department_id)
        envelope = validate_realtime_envelope(payload)
        emit_workspace_event("workspace_reception", envelope)
    except (RedisError, Exception):
        logger.warning(
            "FR-RUR realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _try_notify_rur_event(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    created_by,
    role_codes: tuple[str, ...] | None = None,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        role_codes=role_codes,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-RUR",
        department_id=department_id,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _normalized_name(first_name: str, middle_name: str | None, last_name: str | None) -> str:
    return " ".join(
        part.strip().lower()
        for part in (first_name or "", middle_name or "", last_name or "")
        if part and part.strip()
    )


def _canonical_match_candidates(
    *,
    hospital: HospitalProfile,
    first_name: str,
    middle_name: str | None,
    last_name: str | None,
    date_of_birth,
    approximate_age: int | None,
    sex: str | None,
) -> list[Patient]:
    """Match ONLY on canonical person identity fields, NEVER on shared phone number alone."""
    norm = _normalized_name(first_name, middle_name, last_name)
    if not norm:
        return []
    qs = Patient.objects.filter(
        hospital=hospital, normalized_name=norm
    ).exclude(identity_status=IdentityStatus.MERGED)
    if date_of_birth is not None:
        qs = qs.filter(date_of_birth=date_of_birth)
    elif approximate_age is not None:
        qs = qs.filter(age_years_estimate=approximate_age)
    if sex and sex != SexAtRegistration.UNSPECIFIED:
        qs = qs.filter(
            Q(sex_at_registration=sex)
            | Q(sex_at_registration__isnull=True)
            | Q(sex_at_registration=SexAtRegistration.UNSPECIFIED)
        )
    return list(qs.order_by("-registered_at")[:5])


def _resolve_active_rural_patient(
    request,
    hospital: HospitalProfile,
    patient_id,
    *,
    enforce_scope: bool = True,
) -> Patient:
    patient = (
        Patient.objects.select_related("hospital")
        .filter(id=patient_id, hospital=hospital)
        .first()
    )
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient was not found.", status_code=404
        )
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED_CANONICAL_REQUIRED",
            message="Merged patient records cannot be used directly; reference the canonical patient.",
            status_code=409,
        )
    if enforce_scope:
        enforce_doctor_department_patient_scope(request, patient)
    return patient


def _uhid_entry_conflicts(existing: Patient, ep: dict[str, Any]) -> bool:
    """Detect identity mismatches when an offline entry provides UHID alongside demographics."""
    sup_first = str(ep.get("first_name") or "").strip().lower()
    if sup_first and sup_first != (existing.first_name or "").strip().lower():
        return True
    sup_last = str(ep.get("last_name") or "").strip().lower()
    if sup_last and sup_last != (existing.last_name or "").strip().lower():
        return True
    if ep.get("date_of_birth") is not None:
        sup_dob = parse_date(str(ep["date_of_birth"]))
        if sup_dob is None or (
            existing.date_of_birth is not None and sup_dob != existing.date_of_birth
        ):
            return True
    sup_sex = (ep.get("sex") or "").strip().lower()
    return bool(
        sup_sex
        and sup_sex != SexAtRegistration.UNSPECIFIED
        and existing.sex_at_registration not in (None, "", SexAtRegistration.UNSPECIFIED)
        and sup_sex != existing.sex_at_registration
    )


def create_assisted_rural_patient(
    request, data: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    hospital = resolve_hospital(request)
    camp = None
    if data.get("camp_id") is not None:
        camp = HealthCamp.objects.select_related("department").filter(
            id=data["camp_id"], hospital=hospital
        ).first()
        if camp is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
            )
    scheme_info = None
    if data.get("scheme_info_id") is not None:
        scheme_info = GovernmentSchemeInfo.objects.filter(
            id=data["scheme_info_id"], hospital=hospital, is_active=True
        ).first()
        if scheme_info is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Approved government scheme info was not found.",
                status_code=404,
            )

    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "assisted_patient", PermissionAction.CREATE)],
        target_department_id=camp.department_id if camp else None,
        audit_resource_type="Patient",
    )

    phone = (data.get("phone") or "").strip() or None
    advisory_matches = find_advisory_duplicates(
        hospital=hospital,
        first_name=data["first_name"],
        middle_name=data.get("middle_name"),
        last_name=data.get("last_name"),
        phone=phone,
        date_of_birth=data.get("date_of_birth"),
    )

    payload_for_hash = {
        "first_name": data["first_name"].strip(),
        "last_name": (data.get("last_name") or "").strip(),
        "date_of_birth": data["date_of_birth"].isoformat() if data.get("date_of_birth") else None,
        "approximate_age": data.get("approximate_age"),
        "sex": data.get("sex"),
        "phone": phone,
        "shared_phone_belongs_to": (data.get("shared_phone_belongs_to") or "").strip() or None,
        "village": data["village"].strip(),
        "district": data["district"].strip(),
        "camp_id": str(camp.id) if camp else None,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        uhid = allocate_uhid(at=now)
        patient = Patient(
            hospital=hospital,
            uhid=uhid,
            patient_type=PatientType.REGULAR,
            first_name=data["first_name"].strip(),
            middle_name=(data.get("middle_name") or "").strip() or None,
            last_name=(data.get("last_name") or "").strip() or None,
            date_of_birth=data.get("date_of_birth"),
            age_years_estimate=data.get("approximate_age"),
            sex_at_registration=data.get("sex") or SexAtRegistration.UNSPECIFIED,
            mobile_primary=phone,
            email=None,
            preferred_language=data.get("preferred_language", PreferredLanguage.TE),
            address_line_1=(data.get("address_line") or "").strip() or None,
            village_or_locality=data["village"].strip(),
            mandal_or_taluk=(data.get("mandal") or "").strip() or None,
            district=data["district"].strip(),
            state=(data.get("state") or "Andhra Pradesh").strip(),
            pin_code=(data.get("pin_code") or "").strip() or None,
            identity_status=IdentityStatus.UNVERIFIED,
            registered_at=now,
            registration_source=RegistrationSource.RURAL,
            is_assisted_registration=True,
            shared_phone_belongs_to=(data.get("shared_phone_belongs_to") or "").strip() or None,
            referring_party_name=(data.get("referring_party_name") or "").strip() or None,
            created_by_id=actor.user.id,
            updated_by_id=actor.user.id,
        )
        register_rural_patient(patient)

        guardian_data = data.get("guardian")
        if guardian_data is not None:
            PatientGuardian.objects.create(
                patient=patient,
                guardian_name=guardian_data["full_name"].strip(),
                relationship=(guardian_data.get("relationship") or "").strip() or None,
                mobile=(guardian_data.get("phone") or "").strip() or None,
                is_primary=True,
                is_legal_guardian=bool(guardian_data.get("is_legal_guardian", False)),
            )

        camp_reg_num = None
        if camp is not None:
            reg_num, _, _ = allocate_sequence_number(
                "RURAL_CAMP_REG", default_prefix="CRG", default_padding=6
            )
            camp_reg = HealthCampRegistration.objects.create(
                registration_number=reg_num,
                hospital=hospital,
                camp=camp,
                patient=patient,
                department=camp.department,
                preferred_language=patient.preferred_language,
                is_assisted=True,
                chief_complaint=(data.get("chief_complaint") or "").strip(),
                created_by=actor.user,
            )
            camp_reg_num = camp_reg.registration_number

        concession_tag_num = None
        if data.get("concession_category"):
            tag_num, _, _ = allocate_sequence_number(
                "RURAL_CONCESSION", default_prefix="RCON", default_padding=6
            )
            ver_status = (
                ConcessionVerificationStatus.PENDING_FR_GOV_VERIFICATION
                if scheme_info is not None
                or data["concession_category"] == ConcessionCategory.GOVT_SCHEME_BENEFICIARY
                else ConcessionVerificationStatus.DOCUMENTED_PENDING_BILLING
            )
            tag = RuralConcessionTag.objects.create(
                tag_number=tag_num,
                hospital=hospital,
                patient=patient,
                camp=camp,
                department=camp.department if camp else None,
                scheme_info=scheme_info,
                concession_category=data["concession_category"],
                supporting_reference_number=(
                    data.get("supporting_reference_number") or ""
                ).strip(),
                verification_status=ver_status,
                tagged_by=actor.user,
            )
            concession_tag_num = tag.tag_number

        _emit_rur_outbox(
            event_type="rur.patient.assisted_registered.v1",
            aggregate_type="Patient",
            aggregate_id=patient.id,
            payload={
                "patient_id": str(patient.id),
                "uhid": patient.uhid,
                "village": patient.village_or_locality,
                "district": patient.district,
                "is_assisted_registration": True,
                "camp_registration_number": camp_reg_num,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.patient.assisted_registered",
            module_code="FR-RUR",
            resource_type="Patient",
            resource_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(patient.id),
                "uhid": patient.uhid,
                "village": patient.village_or_locality,
                "camp_registration_number": camp_reg_num,
            },
        )
        body = {
            "patient_id": str(patient.id),
            "uhid": patient.uhid,
            "full_name": patient.full_name,
            "preferred_language": patient.preferred_language,
            "is_assisted_registration": True,
            "shared_phone_belongs_to": patient.shared_phone_belongs_to,
            "village": patient.village_or_locality,
            "mandal": patient.mandal_or_taluk,
            "district": patient.district,
            "state": patient.state,
            "camp_registration_number": camp_reg_num,
            "concession_tag_number": concession_tag_num,
            "advisory_duplicates": advisory_matches,
        }
        return 201, body

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:assisted_patient:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return body, replayed


def list_government_schemes(request):
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "scheme_info", PermissionAction.VIEW)],
        audit_resource_type="GovernmentSchemeInfo",
    )
    qs = GovernmentSchemeInfo.objects.filter(hospital=actor.hospital)
    active_only = (request.query_params.get("is_active") or "").strip().lower()
    if active_only in ("true", "false"):
        qs = qs.filter(is_active=(active_only == "true"))
    return qs.order_by("scheme_code", "id")


def upsert_government_scheme_info(
    request, data: dict[str, Any]
) -> tuple[GovernmentSchemeInfo, bool]:
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "scheme_info", PermissionAction.CONFIGURE)],
        audit_resource_type="GovernmentSchemeInfo",
    )
    payload_for_hash = {
        "scheme_code": data["scheme_code"],
        "name_en": data["name_en"],
        "official_authority": data["official_authority"],
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        obj = (
            GovernmentSchemeInfo.objects.select_for_update()
            .filter(hospital=actor.hospital, scheme_code=data["scheme_code"])
            .first()
        )
        created = False
        if obj is None:
            obj = GovernmentSchemeInfo.objects.create(
                hospital=actor.hospital,
                scheme_code=data["scheme_code"],
                name_en=data["name_en"].strip(),
                name_te=(data.get("name_te") or "").strip(),
                official_authority=data["official_authority"].strip(),
                eligibility_summary_en=data["eligibility_summary_en"].strip(),
                eligibility_summary_te=(data.get("eligibility_summary_te") or "").strip(),
                required_documents=list(data.get("required_documents") or []),
                helpline_number=(data.get("helpline_number") or "").strip(),
                is_active=bool(data.get("is_active", True)),
                approved_by=actor.user,
                approved_at=now,
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.name_en = data["name_en"].strip()
            obj.name_te = (data.get("name_te") or "").strip()
            obj.official_authority = data["official_authority"].strip()
            obj.eligibility_summary_en = data["eligibility_summary_en"].strip()
            obj.eligibility_summary_te = (data.get("eligibility_summary_te") or "").strip()
            obj.required_documents = list(data.get("required_documents") or [])
            obj.helpline_number = (data.get("helpline_number") or "").strip()
            obj.is_active = bool(data.get("is_active", True))
            obj.version += 1
            obj.approved_by = actor.user
            obj.approved_at = now
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.scheme_info.configured",
            module_code="FR-RUR",
            resource_type="GovernmentSchemeInfo",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"scheme_code": obj.scheme_code, "version": obj.version},
        )
        return (201 if created else 200), {"scheme_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:scheme_info:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = GovernmentSchemeInfo.objects.get(id=body["scheme_id"])
    return loaded, replayed or (not body.get("created", False))


def list_health_camps_queryset(request):
    grant = getattr(request, "active_grant", None)
    department_id = getattr(getattr(grant, "user_role", None), "department_id", None)
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "camp", PermissionAction.VIEW)],
        target_department_id=department_id,
        audit_resource_type="HealthCamp",
    )
    qs = HealthCamp.objects.select_related("department", "hospital").filter(
        hospital=actor.hospital
    )
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if district := (request.query_params.get("district") or "").strip():
        qs = qs.filter(district__icontains=district)
    if village := (request.query_params.get("village") or "").strip():
        qs = qs.filter(village_or_locality__icontains=village)
    return qs.order_by("-scheduled_date", "camp_code", "id")


def create_health_camp(request, data: dict[str, Any]) -> tuple[HealthCamp, bool]:
    hospital = resolve_hospital(request)
    dept = Department.objects.filter(
        id=data["department_id"], hospital=hospital, is_active=True
    ).first()
    if dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
        )
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "camp", PermissionAction.CREATE)],
        target_department_id=dept.id,
        audit_resource_type="HealthCamp",
    )
    lead_user = actor.user
    if data.get("lead_user_id") is not None:
        lead_user = User.objects.filter(id=data["lead_user_id"], is_active=True).first()
        if lead_user is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Lead staff user was not found.", status_code=404
            )

    payload_for_hash = {
        "department_id": str(dept.id),
        "title_en": data["title_en"].strip(),
        "village_or_locality": data["village_or_locality"].strip(),
        "district": data["district"].strip(),
        "scheduled_date": data["scheduled_date"].isoformat(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        camp_code, _, _ = allocate_sequence_number(
            "RURAL_CAMP", default_prefix="CAMP", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        camp = HealthCamp.objects.create(
            camp_code=camp_code,
            hospital=hospital,
            department=dept,
            title_en=data["title_en"].strip(),
            title_te=(data.get("title_te") or "").strip(),
            village_or_locality=data["village_or_locality"].strip(),
            mandal_or_taluk=(data.get("mandal_or_taluk") or "").strip(),
            district=data["district"].strip(),
            state=(data.get("state") or "Andhra Pradesh").strip(),
            scheduled_date=data["scheduled_date"],
            lead_user=lead_user,
            status=HealthCampStatus.PLANNED,
            is_downtime_enabled=bool(data.get("is_downtime_enabled", True)),
            notes=(data.get("notes") or "").strip(),
            created_by=actor.user,
            updated_by=actor.user,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.camp.created",
            module_code="FR-RUR",
            resource_type="HealthCamp",
            resource_id=camp.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"camp_code": camp.camp_code, "village": camp.village_or_locality},
        )
        transaction.on_commit(
            lambda cid=camp.id, st=camp.status, did=camp.department_id, crid=corr_id, ts=now: _safe_emit_rur_realtime(
                event_type="rur.camp.updated",
                resource_type="rural_camp",
                resource_id=cid,
                version=1,
                status_value=st,
                department_id=did,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"camp_id": str(camp.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:camp:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = HealthCamp.objects.select_related("department", "hospital").get(
        id=body["camp_id"]
    )
    return loaded, replayed


def update_health_camp(request, camp_id_raw: str, data: dict[str, Any]) -> HealthCamp:
    camp_uuid = parse_uuid_or_404(camp_id_raw, "HealthCamp")
    hospital = resolve_hospital(request)
    camp = HealthCamp.objects.filter(id=camp_uuid, hospital=hospital).first()
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "camp", PermissionAction.UPDATE)],
        target_department_id=camp.department_id if camp is not None else None,
        audit_resource_type="HealthCamp",
        audit_resource_id=camp_uuid,
    )
    if camp is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
        )
    _assert_department_scope(
        request, actor, camp.department_id, resource_type="HealthCamp", resource_id=camp.id
    )
    with transaction.atomic():
        locked = HealthCamp.objects.select_for_update().get(id=camp.id)
        if "status" in data:
            locked.status = data["status"]
        if "notes" in data:
            locked.notes = data["notes"].strip()
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.camp.updated",
            module_code="FR-RUR",
            resource_type="HealthCamp",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"camp_code": locked.camp_code, "status": locked.status},
        )
    return HealthCamp.objects.select_related("department", "hospital").get(id=locked.id)


def enroll_patient_in_camp(
    request, camp_id_raw: str, data: dict[str, Any]
) -> tuple[HealthCampRegistration, bool]:
    camp_uuid = parse_uuid_or_404(camp_id_raw, "HealthCamp")
    hospital = resolve_hospital(request)
    camp = HealthCamp.objects.select_related("department").filter(
        id=camp_uuid, hospital=hospital
    ).first()
    if camp is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
        )
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "camp", PermissionAction.CREATE)],
        target_department_id=camp.department_id,
        audit_resource_type="HealthCampRegistration",
        audit_resource_id=camp.id,
    )
    patient = _resolve_active_rural_patient(request, hospital, data["patient_id"])
    if camp.status == HealthCampStatus.CANCELLED:
        raise NextCareApiError(
            code="CAMP_CANCELLED",
            message="Cannot enroll patients into a cancelled health camp.",
            status_code=409,
        )

    payload_for_hash = {
        "camp_id": str(camp.id),
        "patient_id": str(patient.id),
        "chief_complaint": (data.get("chief_complaint") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        if HealthCampRegistration.objects.filter(camp_id=camp.id, patient_id=patient.id).exists():
            raise NextCareApiError(
                code="DUPLICATE_CAMP_REGISTRATION",
                message="Patient is already enrolled in this health camp.",
                status_code=409,
            )
        reg_num, _, _ = allocate_sequence_number(
            "RURAL_CAMP_REG", default_prefix="CRG", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        try:
            with transaction.atomic():
                reg = HealthCampRegistration.objects.create(
                    registration_number=reg_num,
                    hospital=hospital,
                    camp=camp,
                    patient=patient,
                    department=camp.department,
                    preferred_language=data.get("preferred_language") or patient.preferred_language,
                    is_assisted=bool(data.get("is_assisted", True)),
                    chief_complaint=(data.get("chief_complaint") or "").strip(),
                    created_by=actor.user,
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_rur_camp_patient"):
                raise NextCareApiError(
                    code="DUPLICATE_CAMP_REGISTRATION",
                    message="Patient is already enrolled in this health camp.",
                    status_code=409,
                ) from exc
            raise

        _emit_rur_outbox(
            event_type="rur.camp.enrolled.v1",
            aggregate_type="HealthCampRegistration",
            aggregate_id=reg.id,
            payload={
                "registration_id": str(reg.id),
                "registration_number": reg.registration_number,
                "camp_id": str(camp.id),
                "patient_id": str(patient.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.camp.enrolled",
            module_code="FR-RUR",
            resource_type="HealthCampRegistration",
            resource_id=reg.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(patient.id),
                "camp_code": camp.camp_code,
                "registration_number": reg.registration_number,
            },
        )
        _try_notify_rur_event(
            workspace_slug="reception",
            event_type="rur.camp_registered",
            event_key=f"rur-camp-reg-{reg.id}",
            title=f"Camp Enrollment {reg.registration_number}",
            message=f"Assisted camp enrollment recorded for {camp.camp_code} ({camp.village_or_locality}).",
            resource_type="rural_camp",
            resource_id=camp.id,
            department_id=camp.department_id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-05"),
        )
        return 201, {"registration_id": str(reg.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-RUR:camp:enroll:{camp.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = HealthCampRegistration.objects.select_related("camp", "patient", "department").get(
        id=body["registration_id"]
    )
    return loaded, replayed


def list_rural_referrals_queryset(request):
    grant = getattr(request, "active_grant", None)
    department_id = getattr(getattr(grant, "user_role", None), "department_id", None)
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "referral", PermissionAction.VIEW)],
        target_department_id=department_id,
        audit_resource_type="RuralReferralTrack",
    )
    qs = RuralReferralTrack.objects.select_related(
        "patient", "camp", "department", "target_department"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(
            Q(department_id=actor.department_id)
            | Q(target_department_id=actor.department_id)
        )
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    return qs.order_by("-created_at", "id")


def create_rural_referral(
    request, data: dict[str, Any]
) -> tuple[RuralReferralTrack, bool]:
    hospital = resolve_hospital(request)
    patient = _resolve_active_rural_patient(request, hospital, data["patient_id"])
    target_dept = Department.objects.filter(
        id=data["target_department_id"], hospital=hospital, is_active=True
    ).first()
    if target_dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Target department was not found.", status_code=404
        )
    camp = None
    if data.get("camp_id") is not None:
        camp = HealthCamp.objects.filter(id=data["camp_id"], hospital=hospital).first()
        if camp is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
            )
    src_dept = None
    if data.get("department_id") is not None:
        src_dept = Department.objects.filter(
            id=data["department_id"], hospital=hospital, is_active=True
        ).first()
        if src_dept is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Source department was not found.", status_code=404
            )
    elif camp is not None:
        src_dept = camp.department
    else:
        src_dept = target_dept

    opd_ref = None
    if data.get("opd_referral_id") is not None:
        opd_ref = OpdReferral.objects.filter(
            id=data["opd_referral_id"], patient_id=patient.id
        ).first()
        if opd_ref is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="OPD referral was not found for this patient.",
                status_code=404,
            )

    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "referral", PermissionAction.CREATE)],
        target_department_id=src_dept.id,
        audit_resource_type="RuralReferralTrack",
    )
    payload_for_hash = {
        "patient_id": str(patient.id),
        "camp_id": str(camp.id) if camp else None,
        "target_department_id": str(target_dept.id),
        "referral_reason": data["referral_reason"].strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        trk_num, _, _ = allocate_sequence_number(
            "RURAL_REFERRAL", default_prefix="RREF", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        ref = RuralReferralTrack.objects.create(
            tracking_number=trk_num,
            hospital=hospital,
            patient=patient,
            camp=camp,
            department=src_dept,
            target_department=target_dept,
            opd_referral=opd_ref,
            referral_reason=data["referral_reason"].strip(),
            instructions_en=(data.get("instructions_en") or "").strip(),
            instructions_te=(data.get("instructions_te") or "").strip(),
            preferred_visit_date=data.get("preferred_visit_date"),
            status=RuralReferralStatus.PENDING_ARRIVAL,
            created_by=actor.user,
            updated_by=actor.user,
        )
        _emit_rur_outbox(
            event_type="rur.referral.tracked.v1",
            aggregate_type="RuralReferralTrack",
            aggregate_id=ref.id,
            payload={
                "referral_id": str(ref.id),
                "tracking_number": ref.tracking_number,
                "patient_id": str(patient.id),
                "target_department_id": str(target_dept.id),
                "status": ref.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.referral.created",
            module_code="FR-RUR",
            resource_type="RuralReferralTrack",
            resource_id=ref.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "tracking_number": ref.tracking_number},
        )
        _try_notify_rur_event(
            workspace_slug="reception",
            event_type="rur.referral_created",
            event_key=f"rur-ref-{ref.id}",
            title=f"Rural Referral {ref.tracking_number}",
            message=f"Patient referred to {target_dept.name} for assisted follow-up.",
            resource_type="rural_referral",
            resource_id=ref.id,
            department_id=target_dept.id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-05"),
        )
        return 201, {"referral_id": str(ref.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:referral:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = RuralReferralTrack.objects.select_related(
        "patient", "camp", "department", "target_department"
    ).get(id=body["referral_id"])
    return loaded, replayed


def update_rural_referral(
    request, referral_id_raw: str, data: dict[str, Any]
) -> RuralReferralTrack:
    ref_uuid = parse_uuid_or_404(referral_id_raw, "RuralReferralTrack")
    hospital = resolve_hospital(request)
    ref = RuralReferralTrack.objects.filter(id=ref_uuid, hospital=hospital).first()
    grant = getattr(request, "active_grant", None)
    assigned_department_id = getattr(
        getattr(grant, "user_role", None), "department_id", None
    )
    permission_department_id = (
        assigned_department_id
        if ref is not None
        and assigned_department_id in (ref.department_id, ref.target_department_id)
        else None
    )
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "referral", PermissionAction.UPDATE)],
        target_department_id=permission_department_id,
        audit_resource_type="RuralReferralTrack",
        audit_resource_id=ref_uuid,
    )
    if ref is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Rural referral was not found.", status_code=404
        )
    if not actor.is_hospital_scoped and actor.department_id not in (
        ref.department_id,
        ref.target_department_id,
    ):
        raise PermissionDenied("Cross-department rural referral access is not permitted.")

    appt = None
    if data.get("linked_appointment_id") is not None:
        appt = Appointment.objects.filter(
            id=data["linked_appointment_id"], patient_id=ref.patient_id
        ).first()
        if appt is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Linked appointment was not found for this patient.",
                status_code=404,
            )
    enc = None
    if data.get("linked_encounter_id") is not None:
        enc = Encounter.objects.filter(
            id=data["linked_encounter_id"], patient_id=ref.patient_id
        ).first()
        if enc is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Linked encounter was not found for this patient.",
                status_code=404,
            )

    with transaction.atomic():
        locked = RuralReferralTrack.objects.select_for_update().get(id=ref.id)
        now = timezone.now()
        locked.status = data["status"]
        if appt is not None:
            locked.linked_appointment = appt
        if enc is not None:
            locked.linked_encounter = enc
        if data["status"] in (
            RuralReferralStatus.ARRIVED_CHECKED_IN,
            RuralReferralStatus.COMPLETED,
        ) and locked.arrived_at is None:
            locked.arrived_at = now
        if "outcome_notes" in data:
            locked.outcome_notes = data["outcome_notes"].strip()
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.referral.updated",
            module_code="FR-RUR",
            resource_type="RuralReferralTrack",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(locked.patient_id), "status": locked.status},
        )
    return RuralReferralTrack.objects.select_related(
        "patient", "camp", "department", "target_department"
    ).get(id=locked.id)


def list_concession_tags_queryset(request):
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "concession_tag", PermissionAction.VIEW)],
        audit_resource_type="RuralConcessionTag",
    )
    qs = RuralConcessionTag.objects.select_related(
        "patient", "camp", "department", "scheme_info"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    return qs.order_by("-created_at", "id")


def create_concession_tag(
    request, data: dict[str, Any]
) -> tuple[RuralConcessionTag, bool]:
    hospital = resolve_hospital(request)
    patient = _resolve_active_rural_patient(request, hospital, data["patient_id"])
    camp = None
    if data.get("camp_id") is not None:
        camp = HealthCamp.objects.filter(id=data["camp_id"], hospital=hospital).first()
        if camp is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
            )
    scheme_info = None
    if data.get("scheme_info_id") is not None:
        scheme_info = GovernmentSchemeInfo.objects.filter(
            id=data["scheme_info_id"], hospital=hospital, is_active=True
        ).first()
        if scheme_info is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Government scheme info was not found.",
                status_code=404,
            )
    dept_id = data.get("department_id") or (camp.department_id if camp else None)
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "concession_tag", PermissionAction.CREATE)],
        target_department_id=dept_id,
        audit_resource_type="RuralConcessionTag",
    )
    payload_for_hash = {
        "patient_id": str(patient.id),
        "camp_id": str(camp.id) if camp else None,
        "scheme_info_id": str(scheme_info.id) if scheme_info else None,
        "concession_category": data["concession_category"],
        "supporting_reference_number": (data.get("supporting_reference_number") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        tag_num, _, _ = allocate_sequence_number(
            "RURAL_CONCESSION", default_prefix="RCON", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        ver_status = (
            ConcessionVerificationStatus.PENDING_FR_GOV_VERIFICATION
            if scheme_info is not None
            or data["concession_category"] == ConcessionCategory.GOVT_SCHEME_BENEFICIARY
            else ConcessionVerificationStatus.DOCUMENTED_PENDING_BILLING
        )
        tag = RuralConcessionTag.objects.create(
            tag_number=tag_num,
            hospital=hospital,
            patient=patient,
            camp=camp,
            department_id=dept_id,
            scheme_info=scheme_info,
            concession_category=data["concession_category"],
            supporting_reference_number=(data.get("supporting_reference_number") or "").strip(),
            verification_status=ver_status,
            notes=(data.get("notes") or "").strip(),
            tagged_by=actor.user,
        )
        _emit_rur_outbox(
            event_type="rur.concession.tagged.v1",
            aggregate_type="RuralConcessionTag",
            aggregate_id=tag.id,
            payload={
                "tag_id": str(tag.id),
                "tag_number": tag.tag_number,
                "patient_id": str(patient.id),
                "concession_category": tag.concession_category,
                "verification_status": tag.verification_status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.concession.tagged",
            module_code="FR-RUR",
            resource_type="RuralConcessionTag",
            resource_id=tag.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "tag_number": tag.tag_number},
        )
        return 201, {"tag_id": str(tag.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:concession:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = RuralConcessionTag.objects.select_related(
        "patient", "camp", "department", "scheme_info"
    ).get(id=body["tag_id"])
    return loaded, replayed


def review_concession_tag(
    request, tag_id_raw: str, data: dict[str, Any]
) -> RuralConcessionTag:
    tag_uuid = parse_uuid_or_404(tag_id_raw, "RuralConcessionTag")
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "concession_tag", PermissionAction.APPROVE)],
        audit_resource_type="RuralConcessionTag",
        audit_resource_id=tag_uuid,
    )
    target_status = data["verification_status"]
    if target_status == ConcessionVerificationStatus.VERIFIED_EXTERNAL_GOV:
        if django_apps.is_installed("apps.government_schemes"):
            from apps.government_schemes.adapters import (
                assert_external_gov_gateway_available,
            )

            assert_external_gov_gateway_available(error_code="FR_GOV_SERVICE_UNAVAILABLE")
        raise NextCareApiError(
            code="FR_GOV_SERVICE_UNAVAILABLE",
            message=(
                "External government scheme verification requires FR-GOV (apps.government_schemes), "
                "which is not yet available."
            ),
            status_code=424,
        )
    tag = RuralConcessionTag.objects.filter(id=tag_uuid, hospital=actor.hospital).first()
    if tag is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Concession tag was not found.", status_code=404
        )
    with transaction.atomic():
        locked = RuralConcessionTag.objects.select_for_update().get(id=tag.id)
        locked.verification_status = target_status
        if "notes" in data:
            locked.notes = data["notes"].strip()
        locked.reviewed_by = actor.user
        locked.reviewed_at = timezone.now()
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.concession.reviewed",
            module_code="FR-RUR",
            resource_type="RuralConcessionTag",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(locked.patient_id), "status": locked.verification_status},
        )
    return RuralConcessionTag.objects.select_related(
        "patient", "camp", "department", "scheme_info"
    ).get(id=locked.id)


def create_assisted_telemedicine_request(
    request, data: dict[str, Any]
) -> tuple[AssistedTelemedicineRequest, bool]:
    hospital = resolve_hospital(request)
    patient = _resolve_active_rural_patient(request, hospital, data["patient_id"])
    dept = Department.objects.filter(
        id=data["department_id"], hospital=hospital, is_active=True
    ).first()
    if dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
        )
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "telemedicine_assist", PermissionAction.CREATE)],
        target_department_id=dept.id,
        audit_resource_type="AssistedTelemedicineRequest",
    )
    camp = None
    if data.get("camp_id") is not None:
        camp = HealthCamp.objects.filter(id=data["camp_id"], hospital=hospital).first()
        if camp is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
            )
    doc = None
    if data.get("preferred_doctor_id") is not None:
        doc = DoctorProfile.objects.filter(
            id=data["preferred_doctor_id"], department=dept, is_available_for_booking=True
        ).first()
        if doc is None:
            raise NextCareApiError(
                code="DOCTOR_UNAVAILABLE_IN_DEPARTMENT",
                message="Selected doctor is not active/bookable in the requested department.",
                status_code=409,
            )
    consent = PatientConsent.objects.filter(
        id=data["consent_record_id"], patient_id=patient.id
    ).first()
    if consent is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient consent record was not found.",
            status_code=404,
        )
    if consent.consent_status != ConsentStatus.GRANTED or (
        consent.valid_until is not None and consent.valid_until <= timezone.now()
    ):
        raise NextCareApiError(
            code="CONSENT_NOT_GRANTED",
            message="Assisted telemedicine requires valid granted patient consent.",
            status_code=409,
        )

    payload_for_hash = {
        "patient_id": str(patient.id),
        "department_id": str(dept.id),
        "consent_record_id": str(consent.id),
        "clinical_summary": data["clinical_summary"].strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        req_num, _, _ = allocate_sequence_number(
            "RURAL_TELEMED", default_prefix="RTEL", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        tel_req = AssistedTelemedicineRequest.objects.create(
            request_number=req_num,
            hospital=hospital,
            patient=patient,
            camp=camp,
            department=dept,
            preferred_doctor=doc,
            consent_record=consent,
            preferred_language=data.get("preferred_language") or patient.preferred_language,
            clinical_summary=data["clinical_summary"].strip(),
            coordinator_user=actor.user,
            status=TelemedicineAssistStatus.PENDING_FR_TEL_DISPATCH,
        )
        _emit_rur_outbox(
            event_type="rur.telemedicine.assist_requested.v1",
            aggregate_type="AssistedTelemedicineRequest",
            aggregate_id=tel_req.id,
            payload={
                "telemedicine_request_id": str(tel_req.id),
                "request_number": tel_req.request_number,
                "patient_id": str(patient.id),
                "department_id": str(dept.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.telemedicine.assist_requested",
            module_code="FR-RUR",
            resource_type="AssistedTelemedicineRequest",
            resource_id=tel_req.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "request_number": tel_req.request_number},
        )
        return 201, {"telemedicine_request_id": str(tel_req.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:telemedicine_assist:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = AssistedTelemedicineRequest.objects.select_related(
        "patient", "camp", "department", "preferred_doctor", "consent_record"
    ).get(id=body["telemedicine_request_id"])
    return loaded, replayed


def complete_assisted_telemedicine_request(consultation):
    linked = AssistedTelemedicineRequest.objects.select_for_update().filter(
        pk=consultation.rural_request_id, hospital_id=consultation.hospital_id,
        patient_id=consultation.patient_id, status=TelemedicineAssistStatus.DISPATCHED,
    ).first()
    if linked is None:
        raise NextCareApiError(
            code="INVALID_TELEMEDICINE_STATUS",
            message="Assisted request is not dispatched for this patient.", status_code=409,
        )
    linked.status = TelemedicineAssistStatus.COMPLETED
    linked.save(update_fields=["status", "updated_at"])


def dispatch_assisted_telemedicine_fail_closed(request, request_id_raw: str) -> None:
    req_uuid = parse_uuid_or_404(request_id_raw, "AssistedTelemedicineRequest")
    hospital = resolve_hospital(request)
    tel_req = (
        AssistedTelemedicineRequest.objects.select_related("consent_record")
        .filter(id=req_uuid, hospital=hospital)
        .first()
    )
    if tel_req is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Assisted telemedicine request was not found.",
            status_code=404,
        )
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "telemedicine_assist", PermissionAction.CREATE)],
        target_department_id=tel_req.department_id,
        audit_resource_type="AssistedTelemedicineRequest",
        audit_resource_id=req_uuid,
    )
    _assert_department_scope(
        request,
        actor,
        tel_req.department_id,
        resource_type="AssistedTelemedicineRequest",
        resource_id=tel_req.id,
    )
    if tel_req.status != TelemedicineAssistStatus.PENDING_FR_TEL_DISPATCH:
        raise NextCareApiError(
            code="INVALID_TELEMEDICINE_STATUS",
            message="Assisted telemedicine request is not awaiting dispatch.",
            status_code=409,
        )
    consent = tel_req.consent_record
    if (
        consent is None
        or consent.patient_id != tel_req.patient_id
        or consent.consent_status != ConsentStatus.GRANTED
        or (consent.valid_until is not None and consent.valid_until <= timezone.now())
    ):
        raise NextCareApiError(
            code="CONSENT_NOT_GRANTED",
            message="Patient consent was withdrawn or expired before telemedicine dispatch.",
            status_code=409,
        )
    if not django_apps.is_installed("apps.telemedicine"):
        raise NextCareApiError(
            code="FR_TEL_SERVICE_UNAVAILABLE",
            message=(
                "Live telemedicine video session dispatch requires FR-TEL (apps.telemedicine), "
                "which is not yet available."
            ),
            status_code=424,
        )

    from apps.telemedicine.contracts import dispatch_rural_assisted_request

    with transaction.atomic():
        locked = AssistedTelemedicineRequest.objects.select_for_update().get(id=tel_req.id)
        if locked.status != TelemedicineAssistStatus.PENDING_FR_TEL_DISPATCH:
            raise NextCareApiError(
                code="INVALID_TELEMEDICINE_STATUS",
                message="Assisted telemedicine request is not awaiting dispatch.",
                status_code=409,
            )
        consult = dispatch_rural_assisted_request(
            request=request, rural_request=locked, actor=actor
        )
        locked.status = TelemedicineAssistStatus.DISPATCHED
        locked.save(update_fields=["status", "updated_at"])
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.telemedicine.dispatched",
            module_code="FR-RUR",
            resource_type="AssistedTelemedicineRequest",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(locked.patient_id),
                "telemedicine_consultation_id": str(consult.id),
                "consultation_number": consult.consultation_number,
            },
        )
        return consult


def _regional_instruction_lines(patient: Patient, follow_ups: list, referrals: list) -> dict[str, list[str]]:
    en = [
        f"UHID {patient.uhid}: Present this ID at reception or outreach desk on return visits.",
        "No smartphone or email is required; request printed token/prescription slips at counter.",
    ]
    te = [
        f"UHID {patient.uhid}: తదుపరి సందర్శనలో రిసెప్షన్ లేదా క్యాంప్ డెస్క్ వద్ద ఈ గుర్తింపు సంఖ్యను చూపించండి.",
        "స్మార్ట్‌ఫోన్ లేదా ఇమెయిల్ అవసరం లేదు; కౌంటర్ వద్ద ముద్రిత టోకెన్ మరియు మందుల చీటీ తీసుకోండి.",
    ]
    for fup in follow_ups[:2]:
        en.append(
            f"Follow-up visit planned on {fup.follow_up_date.isoformat()}: {fup.instructions or 'Report to OPD'}."
        )
        te.append(
            f"తదుపరి పరీక్ష తేదీ {fup.follow_up_date.isoformat()}: డాక్టర్ సూచనల ప్రకారం OPDకి రండి."
        )
    for ref in referrals[:2]:
        en.append(
            f"Referral {ref.tracking_number} to {ref.target_department.name}: {ref.instructions_en or ref.referral_reason}."
        )
        te.append(
            ref.instructions_te
            or f"రిఫరల్ {ref.tracking_number} ({ref.target_department.name}): సంబంధిత విభాగంలో సంప్రదించండి."
        )
    return {"en": en, "te": te}


def get_patient_regional_instructions(request, patient_id_raw: str) -> dict[str, Any]:
    pat_uuid = parse_uuid_or_404(patient_id_raw, "Patient")
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "assisted_patient", PermissionAction.VIEW)],
        audit_resource_type="Patient",
        audit_resource_id=pat_uuid,
    )
    patient = _resolve_active_rural_patient(request, actor.hospital, pat_uuid)
    follow_ups = list(
        OpdFollowUpPlan.objects.filter(patient_id=patient.id).order_by("-created_at")[:5]
    )
    referrals = list(
        RuralReferralTrack.objects.select_related("target_department")
        .filter(patient_id=patient.id)
        .order_by("-created_at")[:5]
    )
    prescriptions = list(
        Prescription.objects.filter(
            patient_id=patient.id, status=PrescriptionStatus.FINALIZED
        )
        .order_by("-finalized_at")[:5]
        .values("id", "prescription_number", "finalized_at")
    )
    lines = _regional_instruction_lines(patient, follow_ups, referrals)
    return {
        "patient_id": str(patient.id),
        "uhid": patient.uhid,
        "preferred_language": patient.preferred_language,
        "instructions_en": lines["en"],
        "instructions_te": lines["te"],
        "printable_prescriptions": [
            {
                "id": str(rx["id"]),
                "prescription_number": rx["prescription_number"],
                "pdf_url": f"/api/v1/prescriptions/{rx['id']}/pdf/",
            }
            for rx in prescriptions
        ],
        "printable_assist_card_url": f"/api/v1/rural/patients/{patient.id}/assist-card-pdf/",
        "printable_clinical_record_url": f"/api/v1/emr/patients/{patient.id}/clinical-record-pdf/",
    }


def generate_regional_token_announcement(request, data: dict[str, Any]) -> dict[str, Any]:
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "assisted_patient", PermissionAction.VIEW)],
        audit_resource_type="QueueToken",
    )
    if data.get("deliver_external_sms"):
        if not django_apps.is_installed("apps.notifications"):
            raise NextCareApiError(
                code="FR_COM_SERVICE_UNAVAILABLE",
                message="Canonical FR-COM notification infrastructure (apps.notifications) is unavailable.",
                status_code=424,
            )
        assert_external_channel_gateway_available(CommunicationChannel.SMS)
    token = None
    if data.get("queue_token_id") is not None:
        token = QueueToken.objects.select_related("department", "patient").filter(
            id=data["queue_token_id"], department__hospital=actor.hospital
        ).first()
        if token is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Queue token was not found.", status_code=404
            )
        _assert_department_scope(
            request,
            actor,
            token.department_id,
            resource_type="QueueToken",
            resource_id=token.id,
        )
    patient = token.patient if token is not None else None
    if patient is None and data.get("patient_id") is not None:
        patient = _resolve_active_rural_patient(request, actor.hospital, data["patient_id"])
    lang = patient.preferred_language if patient else PreferredLanguage.TE
    tok_num = token.token_number if token else "WAIT"
    counter = (token.counter_label if token and token.counter_label else "Reception Counter")
    dept_name = token.department.name if token else "Outpatient Desk"
    return {
        "preferred_language": lang,
        "token_number": tok_num,
        "announcement_en": (
            f"Token {tok_num}, please proceed to {counter} at {dept_name}."
        ),
        "announcement_te": (
            f"టోకెన్ నంబర్ {tok_num}, దయచేసి {dept_name} వద్ద {counter} కు రండి."
        ),
        "zero_phi": True,
    }


def get_rural_assist_card_pdf_data(request, patient_id_raw: str) -> dict[str, Any]:
    pat_uuid = parse_uuid_or_404(patient_id_raw, "Patient")
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "assisted_patient", PermissionAction.VIEW)],
        audit_resource_type="Patient",
        audit_resource_id=pat_uuid,
    )
    patient = _resolve_active_rural_patient(request, actor.hospital, pat_uuid)
    camp_regs = list(
        HealthCampRegistration.objects.select_related("camp")
        .filter(patient_id=patient.id)
        .order_by("-registered_at")[:5]
    )
    referrals = list(
        RuralReferralTrack.objects.select_related("target_department")
        .filter(patient_id=patient.id)
        .order_by("-created_at")[:5]
    )
    concession_tags = list(
        RuralConcessionTag.objects.select_related("scheme_info")
        .filter(patient_id=patient.id)
        .order_by("-created_at")[:5]
    )
    prescriptions = list(
        Prescription.objects.filter(
            patient_id=patient.id, status=PrescriptionStatus.FINALIZED
        )
        .order_by("-finalized_at")[:5]
        .values("id", "prescription_number")
    )
    follow_ups = list(
        OpdFollowUpPlan.objects.filter(patient_id=patient.id).order_by("-created_at")[:3]
    )
    lines = _regional_instruction_lines(patient, follow_ups, referrals)
    address_summary = ", ".join(
        part
        for part in [
            patient.village_or_locality or "",
            patient.mandal_or_taluk or "",
            patient.district or "",
            patient.state or "",
        ]
        if part
    )
    shared_summary = (
        f"{mask_phone(patient.mobile_primary)} ({patient.shared_phone_belongs_to})"
        if patient.shared_phone_belongs_to
        else (mask_phone(patient.mobile_primary) or "None provided")
    )
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="rur.assist_card_pdf.downloaded",
        module_code="FR-RUR",
        resource_type="Patient",
        resource_id=patient.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"patient_id": str(patient.id), "uhid": patient.uhid},
    )
    return {
        "hospital": patient.hospital,
        "patient": patient,
        "patient_name": patient.full_name or patient.uhid,
        "address_summary": address_summary,
        "shared_phone_summary": shared_summary,
        "camp_registrations": camp_regs,
        "referrals": referrals,
        "concession_tags": concession_tags,
        "recent_prescriptions": prescriptions,
        "instructions_en": lines["en"],
        "generated_at": timezone.now(),
    }


def list_downtime_batches_queryset(request):
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "downtime_batch", PermissionAction.VIEW)],
        audit_resource_type="DowntimeSyncBatch",
    )
    qs = DowntimeSyncBatch.objects.prefetch_related("items").filter(
        hospital=actor.hospital
    )
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    return qs.order_by("-created_at", "id")


def submit_downtime_sync_batch(
    request, data: dict[str, Any]
) -> tuple[DowntimeSyncBatch, bool]:
    hospital = resolve_hospital(request)
    camp = None
    if data.get("camp_id") is not None:
        camp = HealthCamp.objects.select_related("department").filter(
            id=data["camp_id"], hospital=hospital
        ).first()
        if camp is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Health camp was not found.", status_code=404
            )
    dept = None
    if data.get("department_id") is not None:
        dept = Department.objects.filter(
            id=data["department_id"], hospital=hospital, is_active=True
        ).first()
        if dept is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
            )
    elif camp is not None:
        dept = camp.department

    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "downtime_batch", PermissionAction.CREATE)],
        target_department_id=dept.id if dept else None,
        audit_resource_type="DowntimeSyncBatch",
    )
    batch_client_id = data["batch_client_id"].strip()
    entries = data["entries"]
    seen_entry_ids: set[str] = set()
    for entry in entries:
        cid = entry["client_entry_id"].strip()
        if cid in seen_entry_ids:
            raise NextCareApiError(
                code="DUPLICATE_CLIENT_ENTRY_ID",
                message=f"Duplicate client_entry_id '{cid}' inside batch payload.",
                status_code=409,
            )
        seen_entry_ids.add(cid)

    payload_for_hash = {
        "batch_client_id": batch_client_id,
        "camp_id": str(camp.id) if camp else None,
        "department_id": str(dept.id) if dept else None,
        "source_device_label": data["source_device_label"].strip(),
        "captured_offline_at": data["captured_offline_at"].isoformat(),
        "entries": entries,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        if DowntimeSyncBatch.objects.filter(
            hospital=hospital, batch_client_id=batch_client_id
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_BATCH_CLIENT_ID",
                message="A downtime batch with this batch_client_id has already been reconciled.",
                status_code=409,
            )

        batch_num, _, _ = allocate_sequence_number(
            "RURAL_SYNC_BATCH", default_prefix="RSB", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        try:
            with transaction.atomic():
                batch = DowntimeSyncBatch.objects.create(
                    batch_number=batch_num,
                    batch_client_id=batch_client_id,
                    hospital=hospital,
                    camp=camp,
                    department=dept,
                    source_device_label=data["source_device_label"].strip(),
                    captured_offline_at=data["captured_offline_at"],
                    status=DowntimeBatchStatus.RECEIVED,
                    total_items=len(entries),
                    submitted_by=actor.user,
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_rur_sync_batch_client_id"):
                raise NextCareApiError(
                    code="DUPLICATE_BATCH_CLIENT_ID",
                    message="A downtime batch with this batch_client_id has already been reconciled.",
                    status_code=409,
                ) from exc
            raise

        created_new = 0
        reconciled_existing = 0
        conflicts = 0

        for entry in entries:
            c_entry_id = entry["client_entry_id"].strip()
            item_type = entry["item_type"]
            ep = entry["payload"]
            ep_hash = compute_request_sha256(ep)

            if DowntimeSyncItem.objects.filter(
                hospital=hospital, client_entry_id=c_entry_id
            ).exists():
                raise NextCareApiError(
                    code="DUPLICATE_CLIENT_ENTRY_ID",
                    message=f"Offline entry '{c_entry_id}' was already submitted in a prior batch.",
                    status_code=409,
                )

            item_status = DowntimeItemStatus.PENDING
            rec_patient = None
            candidate_ids: list[str] = []
            conflict_reason = ""
            created_reg = None
            created_ref = None

            if item_type == DowntimeItemType.ASSISTED_PATIENT:
                uhid_val = (ep.get("uhid") or "").strip()
                if uhid_val:
                    existing = Patient.objects.filter(hospital=hospital, uhid=uhid_val).first()
                    if existing is None or existing.identity_status == IdentityStatus.MERGED:
                        item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                        if existing is not None:
                            candidate_ids = [str(existing.id)]
                            conflict_reason = f"UHID_MERGED:{uhid_val}"
                        else:
                            conflict_reason = f"UHID_NOT_FOUND:{uhid_val}"
                        conflicts += 1
                    elif _uhid_entry_conflicts(existing, ep):
                        item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                        candidate_ids = [str(existing.id)]
                        conflict_reason = "UHID_IDENTITY_MISMATCH"
                        conflicts += 1
                    else:
                        item_status = DowntimeItemStatus.RECONCILED_EXISTING
                        rec_patient = existing
                        reconciled_existing += 1
                else:
                    dob = parse_date(str(ep["date_of_birth"])) if ep.get("date_of_birth") else None
                    approx_age = ep.get("approximate_age")
                    sex = ep.get("sex") or SexAtRegistration.UNSPECIFIED
                    matches = _canonical_match_candidates(
                        hospital=hospital,
                        first_name=ep.get("first_name", ""),
                        middle_name=ep.get("middle_name"),
                        last_name=ep.get("last_name"),
                        date_of_birth=dob,
                        approximate_age=approx_age,
                        sex=sex,
                    )
                    if matches:
                        item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                        candidate_ids = [str(m.id) for m in matches]
                        conflict_reason = "CANONICAL_IDENTITY_CANDIDATE_MATCH"
                        conflicts += 1
                    else:
                        new_uhid = allocate_uhid(at=now)
                        new_pat = Patient(
                            hospital=hospital,
                            uhid=new_uhid,
                            patient_type=PatientType.REGULAR,
                            first_name=str(ep.get("first_name", "")).strip(),
                            middle_name=(ep.get("middle_name") or "").strip() or None,
                            last_name=(ep.get("last_name") or "").strip() or None,
                            date_of_birth=dob,
                            age_years_estimate=approx_age,
                            sex_at_registration=sex,
                            mobile_primary=(ep.get("phone") or "").strip() or None,
                            email=None,
                            preferred_language=ep.get("preferred_language", PreferredLanguage.TE),
                            village_or_locality=str(ep.get("village", "")).strip() or None,
                            mandal_or_taluk=(ep.get("mandal") or "").strip() or None,
                            district=str(ep.get("district", "")).strip() or None,
                            state=(ep.get("state") or "Andhra Pradesh").strip(),
                            identity_status=IdentityStatus.UNVERIFIED,
                            registered_at=now,
                            registration_source=RegistrationSource.RURAL,
                            is_assisted_registration=True,
                            shared_phone_belongs_to=(ep.get("shared_phone_belongs_to") or "").strip()
                            or None,
                            created_by_id=actor.user.id,
                            updated_by_id=actor.user.id,
                        )
                        register_rural_patient(new_pat)
                        rec_patient = new_pat
                        item_status = DowntimeItemStatus.CREATED_NEW
                        created_new += 1

                        target_camp_id = ep.get("camp_id") or (str(camp.id) if camp else None)
                        if target_camp_id:
                            target_camp = HealthCamp.objects.select_related("department").filter(
                                id=target_camp_id, hospital=hospital
                            ).first()
                            if target_camp is not None:
                                reg_num, _, _ = allocate_sequence_number(
                                    "RURAL_CAMP_REG", default_prefix="CRG", default_padding=6
                                )
                                created_reg = HealthCampRegistration.objects.create(
                                    registration_number=reg_num,
                                    hospital=hospital,
                                    camp=target_camp,
                                    patient=new_pat,
                                    department=target_camp.department,
                                    preferred_language=new_pat.preferred_language,
                                    is_assisted=True,
                                    chief_complaint=str(ep.get("chief_complaint") or "")[:300],
                                    created_via_batch_id=batch.id,
                                    created_by=actor.user,
                                )

            elif item_type == DowntimeItemType.CAMP_REGISTRATION:
                pat = (
                    Patient.objects.filter(id=ep.get("patient_id"), hospital=hospital)
                    .exclude(identity_status=IdentityStatus.MERGED)
                    .first()
                )
                target_camp = HealthCamp.objects.select_related("department").filter(
                    id=ep.get("camp_id") or (camp.id if camp else None), hospital=hospital
                ).first()
                if pat is None or target_camp is None:
                    item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                    conflict_reason = "CAMP_OR_PATIENT_NOT_FOUND"
                    conflicts += 1
                elif ep.get("uhid") and str(ep["uhid"]).strip() != pat.uhid:
                    item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                    candidate_ids = [str(pat.id)]
                    conflict_reason = "UHID_PATIENT_MISMATCH"
                    conflicts += 1
                else:
                    existing_reg = HealthCampRegistration.objects.filter(
                        camp=target_camp, patient=pat
                    ).first()
                    if existing_reg is not None:
                        rec_patient = pat
                        created_reg = existing_reg
                        item_status = DowntimeItemStatus.RECONCILED_EXISTING
                        reconciled_existing += 1
                    else:
                        reg_num, _, _ = allocate_sequence_number(
                            "RURAL_CAMP_REG", default_prefix="CRG", default_padding=6
                        )
                        try:
                            with transaction.atomic():
                                created_reg = HealthCampRegistration.objects.create(
                                    registration_number=reg_num,
                                    hospital=hospital,
                                    camp=target_camp,
                                    patient=pat,
                                    department=target_camp.department,
                                    preferred_language=pat.preferred_language,
                                    is_assisted=True,
                                    chief_complaint=str(ep.get("chief_complaint") or "")[:300],
                                    created_via_batch_id=batch.id,
                                    created_by=actor.user,
                                )
                        except IntegrityError as exc:
                            if _is_constraint(exc, "uq_rur_camp_patient"):
                                raise NextCareApiError(
                                    code="DUPLICATE_CAMP_REGISTRATION",
                                    message="Patient is already enrolled in this health camp.",
                                    status_code=409,
                                ) from exc
                            raise
                        rec_patient = pat
                        item_status = DowntimeItemStatus.CREATED_NEW
                        created_new += 1

            else:
                pat = (
                    Patient.objects.filter(id=ep.get("patient_id"), hospital=hospital)
                    .exclude(identity_status=IdentityStatus.MERGED)
                    .first()
                )
                t_dept = Department.objects.filter(
                    id=ep.get("target_department_id"), hospital=hospital, is_active=True
                ).first()
                if pat is None or t_dept is None:
                    item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                    conflict_reason = "REFERRAL_TARGET_OR_PATIENT_NOT_FOUND"
                    conflicts += 1
                elif ep.get("uhid") and str(ep["uhid"]).strip() != pat.uhid:
                    item_status = DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
                    candidate_ids = [str(pat.id)]
                    conflict_reason = "UHID_PATIENT_MISMATCH"
                    conflicts += 1
                else:
                    trk_num, _, _ = allocate_sequence_number(
                        "RURAL_REFERRAL", default_prefix="RREF", default_padding=6
                    )
                    created_ref = RuralReferralTrack.objects.create(
                        tracking_number=trk_num,
                        hospital=hospital,
                        patient=pat,
                        camp=camp,
                        department=dept or t_dept,
                        target_department=t_dept,
                        referral_reason=str(ep.get("referral_reason") or "Camp offline referral").strip(),
                        instructions_en=str(ep.get("instructions_en") or "").strip(),
                        instructions_te=str(ep.get("instructions_te") or "").strip(),
                        status=RuralReferralStatus.PENDING_ARRIVAL,
                        created_by=actor.user,
                        updated_by=actor.user,
                    )
                    rec_patient = pat
                    item_status = DowntimeItemStatus.CREATED_NEW
                    created_new += 1

            try:
                with transaction.atomic():
                    DowntimeSyncItem.objects.create(
                        hospital=hospital,
                        batch=batch,
                        client_entry_id=c_entry_id,
                        item_type=item_type,
                        payload=ep,
                        payload_sha256=ep_hash,
                        status=item_status,
                        reconciled_patient=rec_patient,
                        candidate_patient_ids=candidate_ids,
                        conflict_reason=conflict_reason,
                        created_camp_registration=created_reg,
                        created_referral=created_ref,
                    )
            except IntegrityError as exc:
                if _is_constraint(exc, "uq_rur_sync_hospital_client_entry"):
                    raise NextCareApiError(
                        code="DUPLICATE_CLIENT_ENTRY_ID",
                        message=f"Offline entry '{c_entry_id}' was already submitted in a prior batch.",
                        status_code=409,
                    ) from exc
                raise

        batch.created_new_count = created_new
        batch.reconciled_existing_count = reconciled_existing
        batch.conflict_count = conflicts
        batch.status = (
            DowntimeBatchStatus.PARTIAL_CONFLICTS
            if conflicts > 0
            else DowntimeBatchStatus.RECONCILED
        )
        batch.save(
            update_fields=[
                "created_new_count",
                "reconciled_existing_count",
                "conflict_count",
                "status",
                "updated_at",
            ]
        )

        _emit_rur_outbox(
            event_type="rur.downtime_batch.reconciled.v1",
            aggregate_type="DowntimeSyncBatch",
            aggregate_id=batch.id,
            payload={
                "batch_id": str(batch.id),
                "batch_number": batch.batch_number,
                "status": batch.status,
                "created_new_count": created_new,
                "reconciled_existing_count": reconciled_existing,
                "conflict_count": conflicts,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.downtime_batch.reconciled",
            module_code="FR-RUR",
            resource_type="DowntimeSyncBatch",
            resource_id=batch.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "batch_number": batch.batch_number,
                "created_new_count": created_new,
                "conflict_count": conflicts,
            },
        )
        if conflicts > 0:
            _try_notify_rur_event(
                workspace_slug="reception",
                event_type="rur.downtime_conflict",
                event_key=f"rur-sync-conflict-{batch.id}",
                title=f"Downtime Sync Conflicts on {batch.batch_number}",
                message=f"{conflicts} offline outreach entries require manual identity reconciliation.",
                resource_type="rural_sync_batch",
                resource_id=batch.id,
                department_id=batch.department_id,
                correlation_id=corr_id,
                created_by=actor.user,
                role_codes=("R-01", "R-05"),
            )
        return 201, {"batch_id": str(batch.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-RUR:downtime_batch:submit",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = DowntimeSyncBatch.objects.prefetch_related("items").get(id=body["batch_id"])
    return loaded, replayed


def reconcile_downtime_item(
    request, item_id_raw: str, data: dict[str, Any]
) -> tuple[DowntimeSyncItem, bool]:
    item_uuid = parse_uuid_or_404(item_id_raw, "DowntimeSyncItem")
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "downtime_batch", PermissionAction.APPROVE)],
        audit_resource_type="DowntimeSyncItem",
        audit_resource_id=item_uuid,
    )
    item = (
        DowntimeSyncItem.objects.select_related("batch")
        .filter(id=item_uuid, hospital=actor.hospital)
        .first()
    )
    if item is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Downtime sync item was not found.", status_code=404
        )
    if item.batch.department_id is not None:
        _assert_department_scope(
            request,
            actor,
            item.batch.department_id,
            resource_type="DowntimeSyncItem",
            resource_id=item.id,
        )

    action = data["action"]
    payload_for_hash = {
        "item_id": str(item.id),
        "action": action,
        "existing_patient_id": (
            str(data["existing_patient_id"]) if data.get("existing_patient_id") else None
        ),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = DowntimeSyncItem.objects.select_for_update().get(id=item.id)
        batch = DowntimeSyncBatch.objects.select_for_update().get(id=locked.batch_id)
        if locked.status != DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED:
            raise NextCareApiError(
                code="INVALID_SYNC_ITEM_STATE",
                message="Only conflict_review_required entries can be reconciled.",
                status_code=409,
            )
        now = timezone.now()
        if action == "link_existing_patient":
            ex_id = data.get("existing_patient_id")
            if not ex_id:
                raise NextCareApiError(
                    code="EXISTING_PATIENT_REQUIRED",
                    message="existing_patient_id is required when linking to an existing patient.",
                    status_code=400,
                )
            existing = Patient.objects.filter(
                id=ex_id, hospital=actor.hospital
            ).exclude(identity_status=IdentityStatus.MERGED).first()
            if existing is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Existing patient was not found or is merged.",
                    status_code=404,
                )
            locked.reconciled_patient = existing
            locked.status = DowntimeItemStatus.MANUALLY_RECONCILED
            batch.reconciled_existing_count += 1
        elif action == "create_distinct_patient":
            ep = locked.payload
            dob = parse_date(str(ep["date_of_birth"])) if ep.get("date_of_birth") else None
            uhid = allocate_uhid(at=now)
            new_pat = Patient(
                hospital=actor.hospital,
                uhid=uhid,
                patient_type=PatientType.REGULAR,
                first_name=str(ep.get("first_name", "")).strip(),
                middle_name=(ep.get("middle_name") or "").strip() or None,
                last_name=(ep.get("last_name") or "").strip() or None,
                date_of_birth=dob,
                age_years_estimate=ep.get("approximate_age"),
                sex_at_registration=ep.get("sex") or SexAtRegistration.UNSPECIFIED,
                mobile_primary=(ep.get("phone") or "").strip() or None,
                email=None,
                preferred_language=ep.get("preferred_language", PreferredLanguage.TE),
                village_or_locality=str(ep.get("village", "")).strip() or None,
                mandal_or_taluk=(ep.get("mandal") or "").strip() or None,
                district=str(ep.get("district", "")).strip() or None,
                state=(ep.get("state") or "Andhra Pradesh").strip(),
                identity_status=IdentityStatus.UNVERIFIED,
                registered_at=now,
                registration_source=RegistrationSource.RURAL,
                is_assisted_registration=True,
                shared_phone_belongs_to=(ep.get("shared_phone_belongs_to") or "").strip() or None,
                created_by_id=actor.user.id,
                updated_by_id=actor.user.id,
            )
            register_rural_patient(new_pat)
            locked.reconciled_patient = new_pat
            locked.status = DowntimeItemStatus.MANUALLY_RECONCILED
            batch.created_new_count += 1
        else:
            locked.status = DowntimeItemStatus.REJECTED_DUPLICATE

        locked.reconciled_by = actor.user
        locked.reconciled_at = now
        locked.save()

        batch.conflict_count = max(0, batch.conflict_count - 1)
        batch.status = (
            DowntimeBatchStatus.PARTIAL_CONFLICTS
            if batch.conflict_count > 0
            else DowntimeBatchStatus.RECONCILED
        )
        batch.save(
            update_fields=[
                "created_new_count",
                "reconciled_existing_count",
                "conflict_count",
                "status",
                "updated_at",
            ]
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rur.downtime_item.reconciled",
            module_code="FR-RUR",
            resource_type="DowntimeSyncItem",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(locked.reconciled_patient_id)
                if locked.reconciled_patient_id
                else None,
                "action": action,
                "status": locked.status,
            },
        )
        return 200, {"item_id": str(locked.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-RUR:downtime_item:reconcile:{item.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return DowntimeSyncItem.objects.get(id=body["item_id"]), replayed


def build_village_wise_report(request) -> list[dict[str, Any]]:
    actor = resolve_rural_actor_context(
        request,
        required_permissions=[("FR-RUR", "report", PermissionAction.VIEW)],
        audit_resource_type="VillageReport",
    )
    qs = Patient.objects.filter(hospital=actor.hospital).exclude(
        identity_status=IdentityStatus.MERGED
    )
    if district := (request.query_params.get("district") or "").strip():
        qs = qs.filter(district__icontains=district)
    if mandal := (request.query_params.get("mandal") or "").strip():
        qs = qs.filter(mandal_or_taluk__icontains=mandal)
    if village := (request.query_params.get("village") or "").strip():
        qs = qs.filter(village_or_locality__icontains=village)

    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    patient_geo: dict[uuid.UUID, tuple[str, str, str, str]] = {}

    for p in qs.only(
        "id",
        "village_or_locality",
        "mandal_or_taluk",
        "district",
        "state",
        "is_assisted_registration",
        "email",
    ):
        v = (p.village_or_locality or "").strip()
        if not v:
            continue
        key = (
            v,
            (p.mandal_or_taluk or "").strip(),
            (p.district or "").strip(),
            (p.state or "").strip(),
        )
        patient_geo[p.id] = key
        row = buckets.setdefault(
            key,
            {
                "village_or_locality": key[0],
                "mandal_or_taluk": key[1],
                "district": key[2],
                "state": key[3],
                "total_patients": 0,
                "assisted_patients": 0,
                "patients_without_email": 0,
                "camp_registrations": 0,
                "active_referrals": 0,
                "completed_referrals": 0,
                "concession_tags": 0,
            },
        )
        row["total_patients"] += 1
        if p.is_assisted_registration:
            row["assisted_patients"] += 1
        if not p.email:
            row["patients_without_email"] += 1

    if patient_geo:
        pat_ids = list(patient_geo.keys())
        for reg in HealthCampRegistration.objects.filter(patient_id__in=pat_ids).only("patient_id"):
            buckets[patient_geo[reg.patient_id]]["camp_registrations"] += 1
        for ref in RuralReferralTrack.objects.filter(patient_id__in=pat_ids).only(
            "patient_id", "status"
        ):
            b = buckets[patient_geo[ref.patient_id]]
            if ref.status == RuralReferralStatus.COMPLETED:
                b["completed_referrals"] += 1
            elif ref.status in (
                RuralReferralStatus.PENDING_ARRIVAL,
                RuralReferralStatus.ARRIVED_CHECKED_IN,
            ):
                b["active_referrals"] += 1
        for tag in RuralConcessionTag.objects.filter(patient_id__in=pat_ids).only("patient_id"):
            buckets[patient_geo[tag.patient_id]]["concession_tags"] += 1

    return sorted(
        buckets.values(),
        key=lambda r: (r["district"].lower(), r["village_or_locality"].lower()),
    )
