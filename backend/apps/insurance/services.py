import hashlib
import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.billing.access import hospital_id_for_grant
from apps.billing.models import Invoice, InvoiceStatus
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.emr.models import ClinicalNote
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.insurance.contracts import (
    reconcile_invoice_settlement_balance,
    remaining_invoice_balance,
    settled_invoice_credit,
)
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.models import Admission, InsurancePreauthStatus
from apps.medical_records.models import MedicalRecordIndex
from apps.opd.models import Encounter
from apps.patients.models import IdentityStatus, Patient
from apps.patients.portal_services import resolve_portal_patient_context
from apps.payments.balance import net_patient_collections
from apps.payments.services import record_payment

from .adapters import (
    assert_document_file_available_for_external_attachment,
    payer_response,
)
from .contracts import (
    build_finance_receivable_event_payload,
    sync_ipd_admission_preauth,
)
from .models import (
    ClaimStatus,
    EligibilityStatus,
    EligibilityVerificationMode,
    InsuranceClaim,
    InsuranceClaimDocument,
    InsuranceClaimStatusEvent,
    InsuranceCopayTrace,
    InsuranceEligibilityRecord,
    InsurancePreAuthorization,
    InsuranceSettlement,
    InsurerMaster,
    PatientInsurancePolicy,
    PolicyStatus,
    PreAuthStatus,
    SettlementFinancePostingStatus,
    TpaMaster,
)

logger = logging.getLogger("nextcare.insurance")


@dataclass(frozen=True)
class InsActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool
    portal_patient: Patient | None = None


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
    try:
        hospital_id = hospital_id_for_grant(grant)
    except NextCareApiError as exc:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_UNRESOLVED",
            message="The active hospital scope could not be resolved safely.",
            status_code=required_status,
        ) from exc
    hospital = HospitalProfile.objects.filter(id=hospital_id, is_active=True).first()
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_UNRESOLVED",
            message="The active grant does not resolve to an active hospital.",
            status_code=required_status,
        )
    return hospital


def _constraint_name(exc: IntegrityError) -> str:
    return getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "") or ""


def _is_constraint(exc: IntegrityError, *names: str) -> bool:
    cname = _constraint_name(exc)
    if cname in names:
        return True
    msg = str(exc)
    return any(name in msg for name in names)


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: InsActorContext,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
) -> tuple[int, Any, bool]:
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


def _emit_ins_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at=None,
    event_id: uuid.UUID | None = None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else event_id or uuid.uuid4(),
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


def _safe_emit_ins_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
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
        envelope = validate_realtime_envelope(payload)
        emit_workspace_event("workspace_insurance", envelope)
    except (RedisError, Exception):
        logger.warning(
            "FR-INS realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _try_notify_ins_scoped(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_id: uuid.UUID,
    correlation_id: uuid.UUID,
    created_by: User,
    role_codes: tuple[str, ...],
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
        resource_type="insurance_claim",
        resource_id=resource_id,
        module_code="FR-INS",
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def resolve_ins_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    audit_resource_type: str = "InsuranceClaim",
    audit_resource_id: uuid.UUID | None = None,
) -> InsActorContext:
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
        permission__module_code="FR-INS",
        scope_type=ScopeType.HOSPITAL,
    ).exists()

    authorized = any(
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
        )
        for mod, res, act in required_permissions
    )
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-INS",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_insurance_permission",
        )
        raise PermissionDenied("Required FR-INS permission is not granted.")

    portal_patient = None
    if role_code == "R-14":
        portal_patient, _ = resolve_portal_patient_context(
            request, required_scope="billing", touch_activity=False
        )

    return InsActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
        portal_patient=portal_patient,
    )


def _resolve_active_patient(
    actor: InsActorContext, raw_patient_id: Any
) -> Patient:
    pat_uuid = parse_uuid_or_404(raw_patient_id, "Patient")
    patient = Patient.objects.filter(id=pat_uuid, hospital=actor.hospital).first()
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
    if actor.role_code == "R-14" and (
        actor.portal_patient is None or patient.id != actor.portal_patient.id
    ):
        raise PermissionDenied("Patient portal caller cannot access another patient's insurance record.")
    return patient


def _assert_policy_valid(policy: PatientInsurancePolicy, *, at_date=None) -> None:
    check_date = at_date or timezone.localdate()
    if policy.status != PolicyStatus.ACTIVE:
        raise NextCareApiError(
            code="POLICY_EXPIRED_OR_INACTIVE",
            message=f"Insurance policy '{policy.policy_number}' has status '{policy.status}'.",
            status_code=409,
        )
    if check_date < policy.valid_from or check_date > policy.valid_to:
        raise NextCareApiError(
            code="POLICY_EXPIRED_OR_INACTIVE",
            message=(
                f"Insurance policy '{policy.policy_number}' is valid from "
                f"{policy.valid_from.isoformat()} to {policy.valid_to.isoformat()} only."
            ),
            status_code=409,
        )


def _resolve_optional_admission_and_encounter(
    *,
    patient: Patient,
    admission_id: uuid.UUID | None,
    encounter_id: uuid.UUID | None,
) -> tuple[Admission | None, Encounter | None]:
    adm = None
    if admission_id is not None:
        adm = Admission.objects.filter(
            id=admission_id, hospital=patient.hospital, patient_id=patient.id
        ).first()
        if adm is None:
            raise NextCareApiError(
                code="PATIENT_ADMISSION_MISMATCH",
                message="IPD admission was not found for the selected patient.",
                status_code=400,
            )
    enc = None
    if encounter_id is not None:
        enc = Encounter.objects.filter(
            id=encounter_id, department__hospital=patient.hospital, patient_id=patient.id
        ).first()
        if enc is None:
            raise NextCareApiError(
                code="PATIENT_ENCOUNTER_MISMATCH",
                message="Encounter was not found for the selected patient.",
                status_code=400,
            )
    if adm is not None and enc is not None and adm.encounter_id and adm.encounter_id != enc.id:
        raise NextCareApiError(
            code="ADMISSION_ENCOUNTER_MISMATCH",
            message="Admission encounter does not match the specified encounter.",
            status_code=400,
        )
    return adm, enc


def _append_claim_history(
    *,
    claim: InsuranceClaim,
    from_status: str,
    to_status: str,
    event_type: str,
    actor_user: User,
    notes: str = "",
    occurred_at=None,
    settlement_review=None,
) -> InsuranceClaimStatusEvent:
    creation = {"settlement_review": settlement_review} if settlement_review else {}
    if event_type == "created":
        policy = claim.policy
        creation["coverage"] = {
            "policy_id": str(policy.pk),
            "insurer_id": str(policy.insurer_id),
            "tpa_id": str(policy.tpa_id) if policy.tpa_id else None,
            "valid_from": policy.valid_from.isoformat(),
            "valid_to": policy.valid_to.isoformat(),
            "sum_insured": str(policy.sum_insured),
            "copay_percentage": str(policy.copay_percentage),
            "is_cashless": claim.is_cashless,
        }
    return InsuranceClaimStatusEvent.objects.create(
        claim=claim,
        from_status=from_status,
        to_status=to_status,
        event_type=event_type,
        actor=actor_user,
        notes=(notes or "").strip(),
        occurred_at=occurred_at or timezone.now(),
        snapshot_json={
            **creation,
            "claimed_amount": str(claim.claimed_amount),
            "approved_amount": str(claim.approved_amount),
            "patient_copay_amount": str(claim.patient_copay_amount),
            "copay_collected_amount": str(claim.copay_collected_amount),
            "disallowed_amount": str(claim.disallowed_amount),
            "settled_amount": str(claim.settled_amount),
            "receivable_amount": str(claim.receivable_amount),
        },
    )


def _detailed_claim_qs():
    return InsuranceClaim.objects.select_related(
        "hospital",
        "patient",
        "policy",
        "insurer",
        "tpa",
        "admission",
        "encounter",
        "invoice",
        "preauth",
        "settlement",
    ).prefetch_related("documents", "history_events", "copay_traces")


# ---------------------------------------------------------------------------
# Insurer & TPA Masters
# ---------------------------------------------------------------------------


def list_insurers_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "insurer_master", PermissionAction.VIEW)],
        audit_resource_type="InsurerMaster",
    )
    qs = InsurerMaster.objects.filter(hospital=actor.hospital)
    active_only = (request.query_params.get("is_active") or "").strip().lower()
    if active_only in ("true", "false"):
        qs = qs.filter(is_active=(active_only == "true"))
    return qs.order_by("insurer_code", "id")


def upsert_insurer(request, data: dict[str, Any]) -> tuple[InsurerMaster, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "insurer_master", PermissionAction.CONFIGURE)],
        audit_resource_type="InsurerMaster",
    )
    payload_for_hash = {
        "insurer_code": data["insurer_code"],
        "name": data["name"].strip(),
        "insurer_type": data["insurer_type"],
        "payer_category": data["payer_category"].strip().upper(),
        "supports_cashless": bool(data.get("supports_cashless", True)),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            InsurerMaster.objects.select_for_update()
            .filter(hospital=actor.hospital, insurer_code=data["insurer_code"])
            .first()
        )
        created = False
        if obj is None:
            obj = InsurerMaster.objects.create(
                hospital=actor.hospital,
                insurer_code=data["insurer_code"],
                name=data["name"].strip(),
                insurer_type=data["insurer_type"],
                payer_category=data["payer_category"].strip().upper(),
                irdai_registration_no=(data.get("irdai_registration_no") or "").strip(),
                supports_cashless=bool(data.get("supports_cashless", True)),
                external_adapter_key=(data.get("external_adapter_key") or "fail_closed").strip(),
                contact_email=(data.get("contact_email") or "").strip(),
                helpline_number=(data.get("helpline_number") or "").strip(),
                is_active=bool(data.get("is_active", True)),
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.name = data["name"].strip()
            obj.insurer_type = data["insurer_type"]
            obj.payer_category = data["payer_category"].strip().upper()
            obj.irdai_registration_no = (data.get("irdai_registration_no") or "").strip()
            obj.supports_cashless = bool(data.get("supports_cashless", True))
            obj.external_adapter_key = (
                data.get("external_adapter_key") or "fail_closed"
            ).strip()
            obj.contact_email = (data.get("contact_email") or "").strip()
            obj.helpline_number = (data.get("helpline_number") or "").strip()
            obj.is_active = bool(data.get("is_active", True))
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.insurer.configured",
            module_code="FR-INS",
            resource_type="InsurerMaster",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"insurer_code": obj.insurer_code, "version": obj.version},
        )
        return (201 if created else 200), {"insurer_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:insurer:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return InsurerMaster.objects.get(id=body["insurer_id"]), (
        replayed or not body.get("created", False)
    )


def list_tpas_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "tpa_master", PermissionAction.VIEW)],
        audit_resource_type="TpaMaster",
    )
    return TpaMaster.objects.select_related("insurer").filter(
        hospital=actor.hospital
    ).order_by("tpa_code", "id")


def upsert_tpa(request, data: dict[str, Any]) -> tuple[TpaMaster, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "tpa_master", PermissionAction.CONFIGURE)],
        audit_resource_type="TpaMaster",
    )
    insurer = None
    if data.get("insurer_id") is not None:
        insurer = InsurerMaster.objects.filter(
            id=data["insurer_id"], hospital=actor.hospital
        ).first()
        if insurer is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Insurer was not found.", status_code=404
            )
    payload_for_hash = {
        "tpa_code": data["tpa_code"],
        "name": data["name"].strip(),
        "insurer_id": str(insurer.id) if insurer else None,
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            TpaMaster.objects.select_for_update()
            .filter(hospital=actor.hospital, tpa_code=data["tpa_code"])
            .first()
        )
        created = False
        if obj is None:
            obj = TpaMaster.objects.create(
                hospital=actor.hospital,
                tpa_code=data["tpa_code"],
                name=data["name"].strip(),
                license_number=(data.get("license_number") or "").strip(),
                insurer=insurer,
                helpline_number=(data.get("helpline_number") or "").strip(),
                is_active=bool(data.get("is_active", True)),
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.name = data["name"].strip()
            obj.license_number = (data.get("license_number") or "").strip()
            obj.insurer = insurer
            obj.helpline_number = (data.get("helpline_number") or "").strip()
            obj.is_active = bool(data.get("is_active", True))
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.tpa.configured",
            module_code="FR-INS",
            resource_type="TpaMaster",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"tpa_code": obj.tpa_code, "version": obj.version},
        )
        return (201 if created else 200), {"tpa_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:tpa:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return TpaMaster.objects.select_related("insurer").get(id=body["tpa_id"]), (
        replayed or not body.get("created", False)
    )


# ---------------------------------------------------------------------------
# Patient Insurance Policies & Validity
# ---------------------------------------------------------------------------


def list_patient_policies_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "policy", PermissionAction.VIEW)],
        audit_resource_type="PatientInsurancePolicy",
    )
    qs = PatientInsurancePolicy.objects.select_related("patient", "insurer", "tpa").filter(
        hospital=actor.hospital
    )
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        pat = _resolve_active_patient(actor, patient_id)
        qs = qs.filter(patient=pat)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    return qs.order_by("-valid_to", "policy_number", "id")


def create_patient_policy(
    request, data: dict[str, Any]
) -> tuple[PatientInsurancePolicy, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "policy", PermissionAction.CREATE)],
        audit_resource_type="PatientInsurancePolicy",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    insurer = InsurerMaster.objects.filter(
        id=data["insurer_id"], hospital=actor.hospital, is_active=True
    ).first()
    if insurer is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Active insurer was not found.", status_code=404
        )
    tpa = None
    if data.get("tpa_id") is not None:
        tpa = TpaMaster.objects.filter(
            id=data["tpa_id"], hospital=actor.hospital, is_active=True
        ).first()
        if tpa is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Active TPA was not found.", status_code=404
            )
    pol_num = data["policy_number"].strip()
    payload_for_hash = {
        "patient_id": str(patient.id),
        "insurer_id": str(insurer.id),
        "policy_number": pol_num,
        "valid_from": data["valid_from"].isoformat(),
        "valid_to": data["valid_to"].isoformat(),
        "sum_insured": str(data["sum_insured"]),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        seq_num, _, _ = allocate_sequence_number(
            "INS_POLICY", default_prefix="POL", default_padding=6
        )
        initial_status = (
            PolicyStatus.EXPIRED
            if data["valid_to"] < timezone.localdate()
            else PolicyStatus.ACTIVE
        )
        try:
            with transaction.atomic():
                obj = PatientInsurancePolicy.objects.create(
                    policy_record_number=seq_num,
                    hospital=actor.hospital,
                    patient=patient,
                    insurer=insurer,
                    tpa=tpa,
                    policy_number=pol_num,
                    member_id=(data.get("member_id") or "").strip(),
                    group_policy_name=(data.get("group_policy_name") or "").strip(),
                    plan_name=(data.get("plan_name") or "").strip(),
                    holder_relationship=data["holder_relationship"],
                    sum_insured=data["sum_insured"],
                    copay_percentage=data["copay_percentage"],
                    valid_from=data["valid_from"],
                    valid_to=data["valid_to"],
                    cashless_eligible=bool(data.get("cashless_eligible", True)),
                    status=initial_status,
                    created_by=actor.user,
                    updated_by=actor.user,
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_ins_hosp_insurer_pol_pat"):
                raise NextCareApiError(
                    code="DUPLICATE_PATIENT_POLICY",
                    message="Patient already has this policy registered for the selected insurer.",
                    status_code=409,
                ) from exc
            raise

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.policy.created",
            module_code="FR-INS",
            resource_type="PatientInsurancePolicy",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"patient_id": str(patient.id), "policy_number": obj.policy_number},
        )
        return 201, {"policy_id": str(obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:policy:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        PatientInsurancePolicy.objects.select_related("patient", "insurer", "tpa").get(
            id=body["policy_id"]
        ),
        replayed,
    )


def update_patient_policy(
    request, policy_id_raw: str, data: dict[str, Any]
) -> PatientInsurancePolicy:
    pid = parse_uuid_or_404(policy_id_raw, "PatientInsurancePolicy")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "policy", PermissionAction.UPDATE)],
        audit_resource_type="PatientInsurancePolicy",
        audit_resource_id=pid,
    )
    pol = PatientInsurancePolicy.objects.filter(id=pid, hospital=actor.hospital).first()
    if pol is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient policy was not found.", status_code=404
        )
    with transaction.atomic():
        locked = PatientInsurancePolicy.objects.select_for_update().get(id=pol.id)
        if "tpa_id" in data:
            if data["tpa_id"] is None:
                locked.tpa = None
            else:
                tpa = TpaMaster.objects.filter(
                    id=data["tpa_id"], hospital=actor.hospital, is_active=True
                ).first()
                if tpa is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND", message="Active TPA was not found.", status_code=404
                    )
                locked.tpa = tpa
        if "sum_insured" in data:
            locked.sum_insured = data["sum_insured"]
        if "copay_percentage" in data:
            locked.copay_percentage = data["copay_percentage"]
        if "valid_to" in data:
            if data["valid_to"] < locked.valid_from:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="valid_to must be on or after valid_from.",
                    status_code=400,
                )
            locked.valid_to = data["valid_to"]
        if "cashless_eligible" in data:
            locked.cashless_eligible = bool(data["cashless_eligible"])
        if "status" in data:
            if data["status"] == PolicyStatus.ACTIVE and locked.valid_to < timezone.localdate():
                raise NextCareApiError(
                    code="POLICY_EXPIRED_OR_INACTIVE",
                    message="Cannot mark an expired insurance policy active without extending valid_to.",
                    status_code=409,
                )
            locked.status = data["status"]
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.policy.updated",
            module_code="FR-INS",
            resource_type="PatientInsurancePolicy",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "version": locked.version},
        )
    return PatientInsurancePolicy.objects.select_related("patient", "insurer", "tpa").get(
        id=locked.id
    )


# ---------------------------------------------------------------------------
# Eligibility Documentation (Never represents unverified as approved coverage)
# ---------------------------------------------------------------------------


def list_eligibilities_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "eligibility", PermissionAction.VIEW)],
        audit_resource_type="InsuranceEligibilityRecord",
    )
    qs = InsuranceEligibilityRecord.objects.select_related("patient", "policy").filter(
        hospital=actor.hospital
    )
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    return qs.order_by("-checked_at", "id")


def create_eligibility_record(
    request, data: dict[str, Any]
) -> tuple[InsuranceEligibilityRecord, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "eligibility", PermissionAction.CREATE)],
        audit_resource_type="InsuranceEligibilityRecord",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    policy = PatientInsurancePolicy.objects.select_related("insurer").filter(
        id=data["policy_id"], hospital=actor.hospital, patient=patient
    ).first()
    if policy is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient insurance policy was not found for the specified patient.",
            status_code=404,
        )
    if (
        data["verification_mode"] == EligibilityVerificationMode.EXTERNAL_PAYER_API
        or data["eligibility_status"] == EligibilityStatus.VERIFIED_EXTERNAL_PAYER
    ):
        raise NextCareApiError(code="INSURANCE_PAYER_ADAPTER_UNAVAILABLE", status_code=424,
                               message="Record documentation first and use independent external verification.")

    adm, enc = _resolve_optional_admission_and_encounter(
        patient=patient,
        admission_id=data.get("admission_id"),
        encounter_id=data.get("encounter_id"),
    )
    payload_for_hash = {
        "patient_id": str(patient.id),
        "policy_id": str(policy.id),
        "verification_mode": data["verification_mode"],
        "eligibility_status": data["eligibility_status"],
        "admission_id": str(adm.id) if adm else None,
        "encounter_id": str(enc.id) if enc else None,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        elg_num, _, _ = allocate_sequence_number(
            "INS_ELIGIBILITY", default_prefix="ELG", default_padding=6
        )
        obj = InsuranceEligibilityRecord.objects.create(
            eligibility_number=elg_num,
            hospital=actor.hospital,
            patient=patient,
            policy=policy,
            admission=adm,
            encounter=enc,
            verification_mode=data["verification_mode"],
            eligibility_status=data["eligibility_status"],
            is_coverage_approved=False,
            external_reference=(data.get("external_reference") or "").strip(),
            remarks=(data.get("remarks") or "").strip(),
            checked_at=timezone.now(),
            checked_by=actor.user,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.eligibility.documented",
            module_code="FR-INS",
            resource_type="InsuranceEligibilityRecord",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(patient.id),
                "status": obj.eligibility_status,
                "is_coverage_approved": False,
            },
        )
        return 201, {"eligibility_id": str(obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:eligibility:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        InsuranceEligibilityRecord.objects.select_related("patient", "policy").get(
            id=body["eligibility_id"]
        ),
        replayed,
    )


def verify_eligibility_external_fail_closed(request, eligibility_id_raw: str) -> dict:
    eid = parse_uuid_or_404(eligibility_id_raw, "InsuranceEligibilityRecord")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "eligibility", PermissionAction.APPROVE)],
        audit_resource_type="InsuranceEligibilityRecord",
        audit_resource_id=eid,
    )
    elg = (
        InsuranceEligibilityRecord.objects.select_related("policy", "policy__insurer")
        .filter(id=eid, hospital=actor.hospital)
        .first()
    )
    if elg is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Eligibility record was not found.", status_code=404
        )
    _assert_policy_valid(elg.policy)
    result = payer_response(elg.policy.insurer, elg.policy, "eligibility", eid)
    with transaction.atomic():
        current = InsuranceEligibilityRecord.objects.select_for_update().get(id=eid, hospital=actor.hospital)
        if current.policy_id != elg.policy_id or current.patient_id != elg.policy.patient_id:
            raise NextCareApiError(code="ELIGIBILITY_CHANGED", message="Recheck policy identity.", status_code=409)
        verified = result["outcome"] == "eligible"
        status = EligibilityStatus.VERIFIED_EXTERNAL_PAYER if verified else EligibilityStatus.REJECTED
        if current.verification_mode == EligibilityVerificationMode.EXTERNAL_PAYER_API:
            if current.external_reference != result["reference"] or current.eligibility_status != status:
                raise NextCareApiError(code="ELIGIBILITY_CHANGED", message="Create a new check for changed evidence.", status_code=409)
        else:
            current.verification_mode = EligibilityVerificationMode.EXTERNAL_PAYER_API
            current.eligibility_status = status
            current.external_reference = result["reference"]
            current.checked_at = timezone.now()
            current.checked_by = actor.user
            current.save()
            record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
                action="ins.eligibility.verified", module_code="FR-INS", resource_type="InsuranceEligibilityRecord",
                resource_id=eid, outcome=AuditOutcome.SUCCESS, after_snapshot=result)
    return {"verified": verified, **result}


# ---------------------------------------------------------------------------
# Pre-Authorization & Cashless Treatment
# ---------------------------------------------------------------------------


def list_preauths_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "preauth", PermissionAction.VIEW)],
        audit_resource_type="InsurancePreAuthorization",
    )
    qs = InsurancePreAuthorization.objects.select_related(
        "patient", "policy", "insurer", "tpa", "admission", "encounter"
    ).filter(hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    return qs.order_by("-created_at", "id")


def create_preauth(request, data: dict[str, Any]) -> tuple[InsurancePreAuthorization, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "preauth", PermissionAction.CREATE)],
        audit_resource_type="InsurancePreAuthorization",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    policy = PatientInsurancePolicy.objects.select_related("insurer", "tpa").filter(
        id=data["policy_id"], hospital=actor.hospital, patient=patient
    ).first()
    if policy is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient insurance policy was not found for this patient.",
            status_code=404,
        )
    _assert_policy_valid(policy)
    if data["is_cashless_requested"] and (
        not policy.cashless_eligible or not policy.insurer.supports_cashless
    ):
        raise NextCareApiError(
            code="CASHLESS_NOT_SUPPORTED",
            message="Policy or insurer is not eligible for cashless treatment pre-authorization.",
            status_code=409,
        )
    if data["requested_amount"] > policy.sum_insured and policy.sum_insured > Decimal("0.00"):
        raise NextCareApiError(
            code="REQUESTED_EXCEEDS_SUM_INSURED",
            message="Requested pre-authorization exceeds policy sum insured.",
            status_code=422,
        )
    adm, enc = _resolve_optional_admission_and_encounter(
        patient=patient,
        admission_id=data.get("admission_id"),
        encounter_id=data.get("encounter_id"),
    )
    elg = None
    if data.get("eligibility_record_id") is not None:
        elg = InsuranceEligibilityRecord.objects.filter(
            id=data["eligibility_record_id"],
            hospital=actor.hospital,
            patient=patient,
            policy=policy,
        ).first()
        if elg is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Eligibility record was not found for this patient and policy.",
                status_code=404,
            )

    payload_for_hash = {
        "patient_id": str(patient.id),
        "policy_id": str(policy.id),
        "admission_id": str(adm.id) if adm else None,
        "encounter_id": str(enc.id) if enc else None,
        "requested_amount": str(data["requested_amount"]),
        "is_cashless_requested": bool(data["is_cashless_requested"]),
        "clinical_justification": data["clinical_justification"].strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        pa_num, _, _ = allocate_sequence_number(
            "INS_PREAUTH", default_prefix="PAUTH", default_padding=6
        )
        obj = InsurancePreAuthorization.objects.create(
            preauth_number=pa_num,
            hospital=actor.hospital,
            patient=patient,
            policy=policy,
            insurer=policy.insurer,
            tpa=policy.tpa,
            admission=adm,
            encounter=enc,
            eligibility_record=elg,
            is_cashless_requested=bool(data["is_cashless_requested"]),
            requested_amount=data["requested_amount"],
            clinical_justification=data["clinical_justification"].strip(),
            status=PreAuthStatus.DRAFT,
            created_by=actor.user,
            updated_by=actor.user,
        )
        sync_ipd_admission_preauth(
            admission_id=adm.id if adm else None,
            payer_category=policy.insurer.payer_category,
            preauth_reference=obj.preauth_number,
            preauth_status=InsurancePreauthStatus.PENDING,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.preauth.created",
            module_code="FR-INS",
            resource_type="InsurancePreAuthorization",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"preauth_number": obj.preauth_number, "patient_id": str(patient.id)},
        )
        return 201, {"preauth_id": str(obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:preauth:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        InsurancePreAuthorization.objects.select_related(
            "patient", "policy", "insurer", "tpa", "admission", "encounter"
        ).get(id=body["preauth_id"]),
        replayed,
    )


def submit_preauth(request, preauth_id_raw: str) -> InsurancePreAuthorization:
    pid = parse_uuid_or_404(preauth_id_raw, "InsurancePreAuthorization")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "preauth", PermissionAction.UPDATE)],
        audit_resource_type="InsurancePreAuthorization",
        audit_resource_id=pid,
    )
    pa = InsurancePreAuthorization.objects.filter(id=pid, hospital=actor.hospital).first()
    if pa is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Pre-authorization was not found.", status_code=404
        )
    with transaction.atomic():
        locked = InsurancePreAuthorization.objects.select_for_update().get(id=pa.id)
        if locked.status not in (PreAuthStatus.DRAFT, PreAuthStatus.QUERY_RAISED):
            raise NextCareApiError(
                code="INVALID_PREAUTH_STATE",
                message="Only draft or query-raised pre-authorizations can be submitted.",
                status_code=409,
            )
        _assert_policy_valid(locked.policy)
        now = timezone.now()
        locked.status = PreAuthStatus.SUBMITTED
        if locked.submitted_at is None:
            locked.submitted_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        sync_ipd_admission_preauth(
            admission_id=locked.admission_id,
            payer_category=locked.insurer.payer_category,
            preauth_reference=locked.preauth_number,
            preauth_status=InsurancePreauthStatus.PENDING,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.preauth.submitted",
            module_code="FR-INS",
            resource_type="InsurancePreAuthorization",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"preauth_number": locked.preauth_number, "status": locked.status},
        )
    return InsurancePreAuthorization.objects.select_related(
        "patient", "policy", "insurer", "tpa", "admission", "encounter"
    ).get(id=locked.id)


def dispatch_preauth(request, preauth_id):
    pid = parse_uuid_or_404(preauth_id, "InsurancePreAuthorization")
    actor = resolve_ins_actor_context(request, required_permissions=[("FR-INS", "preauth", PermissionAction.UPDATE)],
                                      audit_resource_type="InsurancePreAuthorization", audit_resource_id=pid)
    row = InsurancePreAuthorization.objects.filter(hospital=actor.hospital, pk=pid).first()
    if not row or row.status != PreAuthStatus.SUBMITTED or row.policy.patient_id != row.patient_id:
        raise NextCareApiError(code="INVALID_PREAUTH_STATE", message="A submitted request is required.", status_code=409)
    _assert_policy_valid(row.policy)
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"preauth:{row.hospital_id}:{pid}:{row.version}")
    result = payer_response(row.insurer, row.policy, "preauth", key, row.pk)
    with transaction.atomic():
        current = InsurancePreAuthorization.objects.select_for_update().get(pk=pid, hospital=actor.hospital)
        if current.version != row.version or current.status != PreAuthStatus.SUBMITTED:
            raise NextCareApiError(code="PREAUTH_CHANGED", message="Reconcile the changed request.", status_code=409)
        record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
            action="ins.preauth.delivery", module_code="FR-INS", resource_type="InsurancePreAuthorization",
            resource_id=pid, outcome=AuditOutcome.SUCCESS, after_snapshot={**result, "request_id": str(key)})
    return result


def decide_preauth(
    request, preauth_id_raw: str, data: dict[str, Any]
) -> InsurancePreAuthorization:
    pid = parse_uuid_or_404(preauth_id_raw, "InsurancePreAuthorization")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "preauth", PermissionAction.APPROVE)],
        audit_resource_type="InsurancePreAuthorization",
        audit_resource_id=pid,
    )
    pa = InsurancePreAuthorization.objects.filter(id=pid, hospital=actor.hospital).first()
    if pa is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Pre-authorization was not found.", status_code=404
        )
    decision = data["decision"]
    approved_amt = data.get("approved_amount", Decimal("0.00"))
    auth_ref = (data.get("insurer_auth_reference") or "").strip()
    notes = (data.get("decision_notes") or "").strip()

    with transaction.atomic():
        locked = InsurancePreAuthorization.objects.select_for_update().get(id=pa.id)
        if locked.status not in (
            PreAuthStatus.SUBMITTED,
            PreAuthStatus.QUERY_RAISED,
        ):
            raise NextCareApiError(
                code="INVALID_PREAUTH_STATE",
                message="Pre-authorization must be submitted or query-raised before decision.",
                status_code=409,
            )
        if decision in (PreAuthStatus.APPROVED, PreAuthStatus.PARTIALLY_APPROVED):
            if approved_amt <= Decimal("0.00") or approved_amt > locked.requested_amount:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Approved amount must be > 0 and <= requested amount.",
                    status_code=422,
                )
            if (
                locked.policy.sum_insured > Decimal("0.00")
                and approved_amt > locked.policy.sum_insured
            ):
                raise NextCareApiError(
                    code="EXCEEDS_POLICY_SUM_INSURED",
                    message="Approved pre-authorization amount exceeds policy sum insured.",
                    status_code=422,
                )
            if not auth_ref:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Insurer authorization reference is required for pre-auth approval.",
                    status_code=400,
                )
            locked.approved_amount = approved_amt
            locked.insurer_auth_reference = auth_ref
        elif decision == PreAuthStatus.REJECTED:
            if len(notes) < 3:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Decision notes are required when rejecting pre-authorization.",
                    status_code=400,
                )
            locked.approved_amount = Decimal("0.00")
        elif decision == PreAuthStatus.CANCELLED:
            locked.approved_amount = Decimal("0.00")

        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.status = decision
        locked.decision_notes = notes
        locked.decided_by = actor.user
        locked.decided_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        ipd_status = InsurancePreauthStatus.PENDING
        if decision in (PreAuthStatus.APPROVED, PreAuthStatus.PARTIALLY_APPROVED):
            ipd_status = InsurancePreauthStatus.APPROVED
        elif decision in (PreAuthStatus.REJECTED, PreAuthStatus.CANCELLED):
            ipd_status = InsurancePreauthStatus.REJECTED

        sync_ipd_admission_preauth(
            admission_id=locked.admission_id,
            payer_category=locked.insurer.payer_category,
            preauth_reference=locked.insurer_auth_reference or locked.preauth_number,
            preauth_status=ipd_status,
        )
        _emit_ins_outbox(
            event_type="ins.preauth.decided.v1",
            aggregate_type="InsurancePreAuthorization",
            aggregate_id=locked.id,
            payload={
                "preauth_id": str(locked.id),
                "preauth_number": locked.preauth_number,
                "patient_id": str(locked.patient_id),
                "status": locked.status,
                "approved_amount": str(locked.approved_amount),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.preauth.decided",
            module_code="FR-INS",
            resource_type="InsurancePreAuthorization",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "status": locked.status,
                "approved_amount": str(locked.approved_amount),
            },
        )
        transaction.on_commit(
            lambda pid_val=locked.id, ver=locked.version, st=locked.status, crid=corr_id, ts=now: _safe_emit_ins_realtime(
                event_type="ins.preauth.updated",
                resource_type="insurance_preauth",
                resource_id=pid_val,
                version=ver,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return InsurancePreAuthorization.objects.select_related(
        "patient", "policy", "insurer", "tpa", "admission", "encounter"
    ).get(id=locked.id)


# ---------------------------------------------------------------------------
# Claims, Documents, Submission, Review, Resubmission, Co-Pay & Settlement
# ---------------------------------------------------------------------------


def list_claims_queryset(request):
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.VIEW)],
        audit_resource_type="InsuranceClaim",
    )
    qs = _detailed_claim_qs().filter(hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if insurer_id := (request.query_params.get("insurer_id") or "").strip():
        qs = qs.filter(insurer_id=parse_uuid_or_404(insurer_id, "InsurerMaster"))
    return qs.order_by("-created_at", "id")


def get_claim_detail(request, claim_id_raw: str) -> InsuranceClaim:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.VIEW)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = _detailed_claim_qs().filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    if actor.role_code == "R-14" and (
        actor.portal_patient is None or claim.patient_id != actor.portal_patient.id
    ):
        raise PermissionDenied("Patient portal caller cannot view another patient's claim.")
    return claim


def _invoice_for_claim(
    actor: InsActorContext, claim: InsuranceClaim, *, for_update: bool = False
) -> Invoice:
    queryset = Invoice.objects.filter(id=claim.invoice_id, patient_id=claim.patient_id).filter(
        Q(hospital=actor.hospital) | Q(hospital__isnull=True)
    )
    if for_update:
        queryset = queryset.select_for_update()
    invoice = queryset.first()
    if invoice is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Invoice was not found for this hospital and patient.",
            status_code=404,
        )
    return invoice


def create_insurance_claim(request, data: dict[str, Any]) -> tuple[InsuranceClaim, bool]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.CREATE)],
        audit_resource_type="InsuranceClaim",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    policy = PatientInsurancePolicy.objects.select_related("insurer", "tpa").filter(
        id=data["policy_id"], hospital=actor.hospital, patient=patient
    ).first()
    if policy is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient insurance policy was not found for this patient.",
            status_code=404,
        )
    _assert_policy_valid(policy)

    invoice = (
        Invoice.objects.filter(id=data["invoice_id"], patient_id=patient.id)
        .filter(Q(hospital=actor.hospital) | Q(hospital__isnull=True))
        .first()
    )
    if invoice is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Invoice was not found.", status_code=404
        )
    if invoice.patient_id != patient.id:
        raise NextCareApiError(
            code="PATIENT_INVOICE_MISMATCH",
            message="Invoice does not belong to the specified patient.",
            status_code=400,
        )
    if invoice.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID):
        raise NextCareApiError(
            code="INVOICE_NOT_ELIGIBLE_FOR_CLAIM",
            message=f"Claims require a finalized invoice (status='{invoice.status}').",
            status_code=409,
        )
    if data["claimed_amount"] > invoice.net_amount:
        raise NextCareApiError(
            code="CLAIM_EXCEEDS_INVOICE_NET",
            message="Claimed amount cannot exceed invoice net amount.",
            status_code=422,
        )

    if invoice.admission_id and data.get("admission_id") and invoice.admission_id != data["admission_id"]:
        raise NextCareApiError(
            code="PATIENT_ADMISSION_MISMATCH",
            message="Submitted admission_id does not match the invoice's admission.",
            status_code=400,
        )
    if invoice.encounter_id and data.get("encounter_id") and invoice.encounter_id != data["encounter_id"]:
        raise NextCareApiError(
            code="PATIENT_ENCOUNTER_MISMATCH",
            message="Submitted encounter_id does not match the invoice's encounter.",
            status_code=400,
        )
    adm_id = data.get("admission_id") or invoice.admission_id
    enc_id = data.get("encounter_id") or invoice.encounter_id
    adm, enc = _resolve_optional_admission_and_encounter(
        patient=patient, admission_id=adm_id, encounter_id=enc_id
    )
    preauth = None
    if data.get("preauth_id") is not None:
        preauth = InsurancePreAuthorization.objects.filter(
            id=data["preauth_id"], hospital=actor.hospital, patient=patient, policy=policy
        ).first()
        if preauth is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Pre-authorization was not found for this patient and policy.",
                status_code=404,
            )
    if data["is_cashless"] and (not policy.cashless_eligible or not policy.insurer.supports_cashless):
        raise NextCareApiError(
            code="CASHLESS_NOT_SUPPORTED",
            message="Cashless claims require cashless-eligible policy and insurer.",
            status_code=409,
        )

    payload_for_hash = {
        "patient_id": str(patient.id),
        "policy_id": str(policy.id),
        "invoice_id": str(invoice.id),
        "preauth_id": str(preauth.id) if preauth else None,
        "is_cashless": bool(data["is_cashless"]),
        "claimed_amount": str(data["claimed_amount"]),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked_inv = Invoice.objects.select_for_update(of=("self",)).get(id=invoice.id)
        if locked_inv.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID):
            raise NextCareApiError(
                code="INVOICE_NOT_ELIGIBLE_FOR_CLAIM",
                message=f"Claims require a finalized invoice (status='{locked_inv.status}').",
                status_code=409,
            )
        if InsuranceClaim.objects.filter(invoice=locked_inv).exists():
            raise NextCareApiError(
                code="DUPLICATE_CLAIM_FOR_INVOICE",
                message="An insurance claim already exists for this invoice.",
                status_code=409,
            )
        if django_apps.is_installed("apps.government_schemes"):
            gov_claim_model = django_apps.get_model("government_schemes", "GovSchemeClaim")
            if gov_claim_model.objects.filter(invoice=locked_inv).exists():
                raise NextCareApiError(
                    code="INVOICE_ALREADY_CLAIMED_IN_FR_GOV",
                    message="This invoice already has an FR-GOV government scheme claim.",
                    status_code=409,
                )
        clm_num, _, _ = allocate_sequence_number(
            "INS_CLAIM", default_prefix="CLM", default_padding=6
        )
        now = timezone.now()
        try:
            with transaction.atomic():
                claim = InsuranceClaim.objects.create(
                    claim_number=clm_num,
                    hospital=actor.hospital,
                    patient=patient,
                    policy=policy,
                    insurer=policy.insurer,
                    tpa=policy.tpa,
                    admission=adm,
                    encounter=enc,
                    invoice=locked_inv,
                    preauth=preauth,
                    is_cashless=bool(data["is_cashless"]),
                    claimed_amount=data["claimed_amount"],
                    status=ClaimStatus.DRAFT,
                    created_by=actor.user,
                    updated_by=actor.user,
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_ins_one_claim_per_invoice"):
                raise NextCareApiError(
                    code="DUPLICATE_CLAIM_FOR_INVOICE",
                    message="An insurance claim already exists for this invoice.",
                    status_code=409,
                ) from exc
            raise

        _append_claim_history(
            claim=claim,
            from_status="",
            to_status=ClaimStatus.DRAFT,
            event_type="created",
            actor_user=actor.user,
            notes="Claim draft created",
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim.created",
            module_code="FR-INS",
            resource_type="InsuranceClaim",
            resource_id=claim.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_number": claim.claim_number, "invoice_id": str(invoice.id)},
        )
        return 201, {"claim_id": str(claim.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-INS:claim:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return _detailed_claim_qs().get(id=body["claim_id"]), replayed


def attach_claim_document(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[InsuranceClaimDocument, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim_document", PermissionAction.CREATE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    if data.get("external_document_file_id") is not None:
        assert_document_file_available_for_external_attachment()

    claim = InsuranceClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    if data.get("emr_clinical_note_id") is not None:
        note = ClinicalNote.objects.filter(
            id=data["emr_clinical_note_id"],
            encounter__department__hospital=actor.hospital,
            patient_id=claim.patient_id,
        ).first()
        if note is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="EMR ClinicalNote was not found for this claim's patient.",
                status_code=404,
            )
    if data.get("mrd_record_index_id") is not None:
        mrd = MedicalRecordIndex.objects.filter(
            id=data["mrd_record_index_id"],
            hospital=actor.hospital,
            patient_id=claim.patient_id,
        ).first()
        if mrd is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="MRD record index was not found for this claim's patient.",
                status_code=404,
            )

    payload_for_hash = {
        "claim_id": str(claim.id),
        "document_category": data["document_category"],
        "title": data["title"].strip(),
        "emr_clinical_note_id": (
            str(data["emr_clinical_note_id"]) if data.get("emr_clinical_note_id") else None
        ),
        "mrd_record_index_id": (
            str(data["mrd_record_index_id"]) if data.get("mrd_record_index_id") else None
        ),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        doc_num, _, _ = allocate_sequence_number(
            "INS_CLAIM_DOC", default_prefix="CLMDOC", default_padding=6
        )
        doc = InsuranceClaimDocument.objects.create(
            document_number=doc_num,
            hospital=actor.hospital,
            claim=claim,
            patient_id=claim.patient_id,
            document_category=data["document_category"],
            title=data["title"].strip(),
            file_name=(data.get("file_name") or "").strip(),
            mime_type=(data.get("mime_type") or "").strip(),
            emr_clinical_note_id=data.get("emr_clinical_note_id"),
            mrd_record_index_id=data.get("mrd_record_index_id"),
            uploaded_by=actor.user,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim_document.attached",
            module_code="FR-INS",
            resource_type="InsuranceClaimDocument",
            resource_id=doc.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_id": str(claim.id), "category": doc.document_category},
        )
        return 201, {"doc_id": str(doc.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-INS:claim_doc:attach:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    # Preserve the original idempotency digest for already-issued keys.
    document = InsuranceClaimDocument.objects.get(
        id=body["doc_id"], claim=claim, hospital=actor.hospital, patient_id=claim.patient_id,
    )
    if replayed and (document.file_name != (data.get("file_name") or "").strip()
                     or document.mime_type != (data.get("mime_type") or "").strip()
                     or document.external_document_file_id != data.get("external_document_file_id")):
        raise NextCareApiError(code="IDEMPOTENCY_CONFLICT", status_code=409,
                               message="This attachment key already identifies different file metadata.")
    return document, replayed


def submit_insurance_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> InsuranceClaim:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.UPDATE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    with transaction.atomic():
        locked = InsuranceClaim.objects.select_for_update().get(id=claim.id)
        if locked.status != ClaimStatus.DRAFT:
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only draft claims can be submitted.",
                status_code=409,
            )
        _assert_policy_valid(locked.policy)
        if not InsuranceClaimDocument.objects.filter(claim=locked).exists():
            raise NextCareApiError(
                code="CLAIM_DOCUMENTS_REQUIRED",
                message="At least one supporting document is required before submitting an insurance claim.",
                status_code=409,
            )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        prev_status = locked.status
        locked.status = ClaimStatus.SUBMITTED
        if ref := (data.get("payer_claim_reference") or "").strip():
            locked.payer_claim_reference = ref
        locked.submitted_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type="submitted",
            actor_user=actor.user,
            notes=data.get("notes", ""),
            occurred_at=now,
        )
        _emit_ins_outbox(
            event_type="ins.claim.submitted.v1",
            aggregate_type="InsuranceClaim",
            aggregate_id=locked.id,
            payload={
                "claim_id": str(locked.id),
                "claim_number": locked.claim_number,
                "invoice_id": str(locked.invoice_id),
                "patient_id": str(locked.patient_id),
                "claimed_amount": str(locked.claimed_amount),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim.submitted",
            module_code="FR-INS",
            resource_type="InsuranceClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_number": locked.claim_number, "status": locked.status},
        )
        _try_notify_ins_scoped(
            workspace_slug="billing",
            event_type="ins.claim_submitted",
            event_key=f"ins-clm-sub-{locked.id}-v{locked.version}",
            title=f"Insurance Claim Submitted {locked.claim_number}",
            message=f"Claim submitted to {locked.insurer.insurer_code}.",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-10", "R-11"),
        )
    return _detailed_claim_qs().get(id=locked.id)


def review_insurance_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> InsuranceClaim:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.APPROVE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    decision = data["decision"]
    app_amt = data.get("approved_amount", Decimal("0.00"))
    copay_amt = data.get("patient_copay_amount", Decimal("0.00"))
    dis_amt = data.get("disallowed_amount", Decimal("0.00"))
    notes = (data.get("reason_or_notes") or "").strip()

    with transaction.atomic():
        locked = InsuranceClaim.objects.select_for_update().get(id=claim.id)
        if locked.status not in (
            ClaimStatus.SUBMITTED,
            ClaimStatus.UNDER_REVIEW,
            ClaimStatus.QUERY_RAISED,
            ClaimStatus.RESUBMITTED,
        ):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Claim cannot be reviewed in its current status.",
                status_code=409,
            )
        invoice = _invoice_for_claim(actor, locked)
        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        if decision == ClaimStatus.APPROVED:
            if app_amt <= Decimal("0.00") or app_amt > locked.claimed_amount:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Approved claim amount must be > 0 and <= claimed_amount.",
                    status_code=422,
                )
            if (
                locked.policy.sum_insured > Decimal("0.00")
                and app_amt > locked.policy.sum_insured
            ):
                raise NextCareApiError(
                    code="EXCEEDS_POLICY_SUM_INSURED",
                    message="Approved claim amount exceeds policy sum insured.",
                    status_code=422,
                )
            if app_amt + copay_amt + dis_amt > invoice.net_amount:
                raise NextCareApiError(
                    code="AMOUNTS_EXCEED_INVOICE_NET",
                    message="Approved + co-pay + disallowed amounts cannot exceed invoice net_amount.",
                    status_code=422,
                )
            if locked.preauth_id is not None and locked.is_cashless:
                pa = InsurancePreAuthorization.objects.get(id=locked.preauth_id)
                if pa.status not in (
                    PreAuthStatus.APPROVED,
                    PreAuthStatus.PARTIALLY_APPROVED,
                ):
                    raise NextCareApiError(
                        code="PREAUTH_NOT_APPROVED",
                        message="Linked cashless pre-authorization must be approved first.",
                        status_code=409,
                    )
                if app_amt > pa.approved_amount:
                    raise NextCareApiError(
                        code="EXCEEDS_PREAUTH_APPROVED_AMOUNT",
                        message="Approved claim amount exceeds cashless pre-authorization limit.",
                        status_code=422,
                    )
            locked.approved_amount = app_amt
            locked.patient_copay_amount = copay_amt
            locked.disallowed_amount = dis_amt
            locked.receivable_amount = app_amt
        elif decision == ClaimStatus.REJECTED:
            if len(notes) < 3:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Rejection reason is mandatory when rejecting a claim.",
                    status_code=400,
                )
            locked.rejection_reason = notes
            locked.approved_amount = Decimal("0.00")
            locked.patient_copay_amount = Decimal("0.00")
            locked.disallowed_amount = Decimal("0.00")
            locked.receivable_amount = Decimal("0.00")

        if ref := (data.get("payer_claim_reference") or "").strip():
            locked.payer_claim_reference = ref
        locked.status = decision
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type=f"review:{decision}",
            actor_user=actor.user,
            notes=notes,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim.reviewed",
            module_code="FR-INS",
            resource_type="InsuranceClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "approved_amount": str(locked.approved_amount)},
        )
        transaction.on_commit(
            lambda clm_id=locked.id, ver=locked.version, st=locked.status, crid=corr_id, ts=now: _safe_emit_ins_realtime(
                event_type="ins.claim.updated",
                resource_type="insurance_claim",
                resource_id=clm_id,
                version=ver,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return _detailed_claim_qs().get(id=locked.id)


def resubmit_insurance_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> InsuranceClaim:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "claim", PermissionAction.UPDATE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    with transaction.atomic():
        locked = InsuranceClaim.objects.select_for_update().get(id=claim.id)
        if locked.status not in (ClaimStatus.REJECTED, ClaimStatus.QUERY_RAISED):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only rejected or query-raised claims can be resubmitted.",
                status_code=409,
            )
        _assert_policy_valid(locked.policy)
        invoice = _invoice_for_claim(actor, locked)
        if "claimed_amount" in data:
            if data["claimed_amount"] > invoice.net_amount:
                raise NextCareApiError(
                    code="CLAIM_EXCEEDS_INVOICE_NET",
                    message="Resubmitted claimed_amount cannot exceed invoice net_amount.",
                    status_code=422,
                )
            locked.claimed_amount = data["claimed_amount"]
        prev_status = locked.status
        now = timezone.now()
        locked.status = ClaimStatus.RESUBMITTED
        locked.resubmission_count += 1
        locked.rejection_reason = ""
        if ref := (data.get("payer_claim_reference") or "").strip():
            locked.payer_claim_reference = ref
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type="resubmitted",
            actor_user=actor.user,
            notes=data["notes"],
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim.resubmitted",
            module_code="FR-INS",
            resource_type="InsuranceClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "status": locked.status,
                "resubmission_count": locked.resubmission_count,
            },
        )
    return _detailed_claim_qs().get(id=locked.id)


def collect_claim_copay(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[InsuranceCopayTrace, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "copay", PermissionAction.CREATE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )
    payload_for_hash = {
        "claim_id": str(claim.id),
        "amount": str(data["amount"]),
        "payment_method": data["payment_method"],
        "transaction_reference": (data.get("transaction_reference") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = InsuranceClaim.objects.select_for_update().get(id=claim.id)
        if locked.status not in (ClaimStatus.APPROVED, ClaimStatus.SETTLED):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Co-payment collection requires an approved or settled insurance claim.",
                status_code=409,
            )
        remaining_copay = (
            locked.patient_copay_amount - locked.copay_collected_amount
        ).quantize(Decimal("0.01"))
        if locked.patient_copay_amount <= Decimal("0.00") or data["amount"] > remaining_copay:
            raise NextCareApiError(
                code="COPAY_EXCEEDS_LIABILITY",
                message=(
                    f"Co-pay collection INR {data['amount']} exceeds remaining patient co-payment "
                    f"liability INR {max(remaining_copay, Decimal('0.00'))}."
                ),
                status_code=422,
            )
        invoice = _invoice_for_claim(actor, locked, for_update=True)
        if data["amount"] > remaining_invoice_balance(invoice=invoice):
            raise NextCareApiError(
                code="PAYMENT_EXCEEDS_INVOICE_BALANCE",
                message="Payment exceeds the balance after settlements and completed refunds.",
                status_code=422,
            )
        payment = record_payment(
            invoice_id=locked.invoice_id,
            amount=data["amount"],
            payment_method=data["payment_method"],
            transaction_reference=data.get("transaction_reference", ""),
            notes=(data.get("notes") or f"Co-payment for {locked.claim_number}")[:250],
            patient_id=locked.patient_id,
            actor_user=actor.user,
            request=request,
        )
        trace = InsuranceCopayTrace.objects.create(
            hospital=actor.hospital,
            claim=locked,
            payment=payment,
            amount=payment.amount,
            recorded_by=actor.user,
        )
        locked.copay_collected_amount = (
            locked.copay_collected_amount + payment.amount
        ).quantize(Decimal("0.01"))
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_claim_history(
            claim=locked,
            from_status=locked.status,
            to_status=locked.status,
            event_type="copay_collected",
            actor_user=actor.user,
            notes=f"Payment {payment.payment_number} INR {payment.amount}",
        )
        return 201, {"trace_id": str(trace.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-INS:claim:collect_copay:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        InsuranceCopayTrace.objects.select_related("payment").get(id=body["trace_id"]),
        replayed,
    )


def settle_insurance_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[InsuranceSettlement, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "settlement", PermissionAction.APPROVE)],
        audit_resource_type="InsuranceClaim",
        audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.select_related("insurer", "invoice").filter(
        id=cid, hospital=actor.hospital
    ).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Insurance claim was not found.", status_code=404
        )

    if data.get("post_to_finance"):
        from apps.finance.services import assert_settlement_posting_configured

        assert_settlement_posting_configured(
            hospital_id=actor.hospital.id, source_system="FR-INS",
            components={"settled_amount": data["settled_amount"],
                "tds_deducted_amount": data.get("tds_deducted_amount", Decimal("0.00")),
                "disallowed_amount": data.get("disallowed_amount", Decimal("0.00"))},
        )

    payload_for_hash = {
        "claim_id": str(claim.id),
        "settled_amount": str(data["settled_amount"]),
        "tds_deducted_amount": str(data["tds_deducted_amount"]),
        "disallowed_amount": str(data["disallowed_amount"]),
        "payment_reference": data["payment_reference"].strip(),
        "settlement_date": data["settlement_date"].isoformat(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = InsuranceClaim.objects.select_for_update().get(id=claim.id)
        if locked.status != ClaimStatus.APPROVED:
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only approved insurance claims can be settled.",
                status_code=409,
            )
        if InsuranceSettlement.objects.filter(claim=locked).exists():
            raise NextCareApiError(
                code="DUPLICATE_CLAIM_SETTLEMENT",
                message="This claim has already been settled.",
                status_code=409,
            )
        settled_amt = data["settled_amount"]
        tds_amt = data.get("tds_deducted_amount", Decimal("0.00"))
        dis_amt = data.get("disallowed_amount", Decimal("0.00"))
        if settled_amt + tds_amt > locked.approved_amount:
            raise NextCareApiError(
                code="SETTLEMENT_EXCEEDS_APPROVED",
                message="Settled + TDS amounts cannot exceed approved claim amount.",
                status_code=422,
            )
        invoice = _invoice_for_claim(actor, locked, for_update=True)
        from apps.insurance.contracts import payer_note_balance

        adjusted = payer_note_balance(invoice, locked)
        if adjusted is None or settled_amt + tds_amt > adjusted:
            raise NextCareApiError(code="PAYER_ADJUSTMENT_REVIEW", status_code=409,
                                   message="Reconcile approved payer notes before settlement.")
        if invoice.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID):
            raise NextCareApiError(
                code="INVOICE_NOT_ELIGIBLE_FOR_SETTLEMENT",
                message=f"Claims cannot be settled against invoice in status '{invoice.status}'.",
                status_code=409,
            )
        remaining_balance = remaining_invoice_balance(invoice=invoice)
        if settled_amt > invoice.net_amount:
            raise NextCareApiError(
                code="SETTLEMENT_EXCEEDS_INVOICE",
                message="Settled amount cannot exceed canonical invoice net_amount.",
                status_code=422,
            )
        if settled_amt + tds_amt > remaining_balance:
            raise NextCareApiError(
                code="SETTLEMENT_EXCEEDS_INVOICE_BALANCE",
                message=(
                    f"Settled + TDS (INR {settled_amt + tds_amt}) exceeds remaining "
                    f"unpaid invoice balance (INR {max(remaining_balance, Decimal('0.00'))})."
                ),
                status_code=422,
            )

        set_num, _, _ = allocate_sequence_number(
            "INS_SETTLEMENT", default_prefix="INSSET", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        evt_id = uuid.uuid4()

        try:
            with transaction.atomic():
                settlement = InsuranceSettlement.objects.create(
                    settlement_number=set_num,
                    hospital=actor.hospital,
                    claim=locked,
                    invoice=invoice,
                    insurer=locked.insurer,
                    approved_amount_snapshot=locked.approved_amount,
                    settled_amount=settled_amt,
                    tds_deducted_amount=tds_amt,
                    disallowed_amount=dis_amt,
                    patient_copay_amount=locked.patient_copay_amount,
                    payment_reference=data["payment_reference"].strip(),
                    settlement_date=data["settlement_date"],
                    finance_posting_status=SettlementFinancePostingStatus.PENDING_FR_FIN_POSTING,
                    outbox_event_id=evt_id,
                    settled_by=actor.user,
                    notes=(data.get("notes") or "").strip(),
                )
            reconcile_invoice_settlement_balance(invoice=invoice)
        except IntegrityError as exc:
            if _is_constraint(exc, "claim_id", "ins_settlements_claim_id_key"):
                raise NextCareApiError(
                    code="DUPLICATE_CLAIM_SETTLEMENT",
                    message="This claim has already been settled.",
                    status_code=409,
                ) from exc
            raise

        prev_status = locked.status
        locked.settled_amount = settled_amt
        locked.disallowed_amount = (locked.disallowed_amount + dis_amt).quantize(Decimal("0.01"))
        locked.receivable_amount = Decimal("0.00")
        locked.status = ClaimStatus.SETTLED
        locked.settled_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        sync_ipd_admission_preauth(
            admission_id=locked.admission_id,
            payer_category=locked.insurer.payer_category,
            preauth_reference=locked.payer_claim_reference or locked.claim_number,
            preauth_status=InsurancePreauthStatus.SETTLED,
        )

        _append_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type="settled",
            settlement_review={"expected": str(adjusted), "withheld": str(tds_amt),
                               "shortfall": str(adjusted - settled_amt - tds_amt)},
            actor_user=actor.user,
            notes=f"Settlement {settlement.settlement_number} Ref={settlement.payment_reference}",
            occurred_at=now,
        )

        fin_payload = build_finance_receivable_event_payload(
            event_id=evt_id,
            claim=locked,
            settlement=settlement,
            correlation_id=corr_id,
            occurred_at_iso=now.isoformat(),
        )
        _emit_ins_outbox(
            event_type="ins.claim.settled.v1",
            aggregate_type="InsuranceSettlement",
            aggregate_id=settlement.id,
            payload=fin_payload,
            correlation_id=corr_id,
            occurred_at=now,
            event_id=evt_id,
        )
        _emit_ins_outbox(
            event_type="ins.receivable.recognized.v1",
            aggregate_type="InsuranceSettlement",
            aggregate_id=settlement.id,
            payload={**fin_payload, "event_id": str(uuid.uuid4())},
            correlation_id=corr_id,
            occurred_at=now,
        )
        _emit_ins_outbox(
            event_type="ins.invoice_reconciliation_requested.v1",
            aggregate_type="InsuranceSettlement",
            aggregate_id=settlement.id,
            payload={**fin_payload, "event_id": str(uuid.uuid4())},
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="ins.claim.settled",
            module_code="FR-INS",
            resource_type="InsuranceSettlement",
            resource_id=settlement.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "claim_number": locked.claim_number,
                "settled_amount": str(settled_amt),
                "invoice_id": str(invoice.id),
            },
        )
        _try_notify_ins_scoped(
            workspace_slug="finance",
            event_type="ins.claim_settled",
            event_key=f"ins-set-{settlement.id}",
            title=f"Insurance Claim Settled {locked.claim_number}",
            message=f"Settlement {settlement.settlement_number} recorded against invoice {invoice.invoice_number}.",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-10", "R-11"),
        )
        transaction.on_commit(
            lambda sid=settlement.id, cid_val=locked.id, clm_ver=locked.version, post_st=settlement.finance_posting_status, crid=corr_id, ts=now: (
                _safe_emit_ins_realtime(
                    event_type="ins.settlement.recorded",
                    resource_type="insurance_settlement",
                    resource_id=sid,
                    version=clm_ver,
                    status_value=post_st,
                    correlation_id=crid,
                    occurred_at=ts,
                ),
                _safe_emit_ins_realtime(
                    event_type="ins.claim.updated",
                    resource_type="insurance_claim",
                    resource_id=cid_val,
                    version=clm_ver,
                    status_value=ClaimStatus.SETTLED,
                    correlation_id=crid,
                    occurred_at=ts,
                ),
            )
        )
        return 201, {"settlement_id": str(settlement.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-INS:claim:settle:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return InsuranceSettlement.objects.get(id=body["settlement_id"]), replayed


def reconcile_claim_against_invoice(request, claim_id_raw: str) -> dict[str, Any]:
    from apps.payments.balance import collectible

    claim = get_claim_detail(request, claim_id_raw)
    invoice = claim.invoice
    zero = Decimal("0.00")

    net_patient_paid = net_patient_collections(invoice)
    copay_pending = max(
        Decimal("0.00"),
        (claim.patient_copay_amount - claim.copay_collected_amount).quantize(Decimal("0.01")),
    )
    try:
        settlement = claim.settlement
    except InsuranceSettlement.DoesNotExist:
        settlement = None
    credited = settled_invoice_credit(invoice_id=invoice.id)
    from .contracts import report_balances

    receivable_outstanding = report_balances([claim])[claim.pk]
    collectible_amount = collectible(invoice)
    residual_balance = (collectible_amount - net_patient_paid - credited).quantize(Decimal("0.01"))
    snapshot = claim.history_events.filter(event_type="settled").first()
    review = snapshot.snapshot_json.get("settlement_review", {}) if snapshot else {}
    dispute = claim.history_events.filter(event_type__startswith="dispute_").last()
    if residual_balance != invoice.balance_due or residual_balance < zero:
        rec_status = "balance_mismatch"
    elif dispute and dispute.event_type != "dispute_closed":
        rec_status = "dispute_open"
    elif claim.status == ClaimStatus.SETTLED and copay_pending == Decimal("0.00"):
        rec_status = (
            "reconciled"
            if residual_balance == Decimal("0.00")
            else "shortfall_or_pending_bil_adjustment"
        )
    elif copay_pending > Decimal("0.00"):
        rec_status = "copay_pending"
    elif receivable_outstanding > Decimal("0.00"):
        rec_status = "insurer_receivable_pending"
    else:
        rec_status = "claim_in_progress"

    return {
        "claim_id": str(claim.id),
        "claim_number": claim.claim_number,
        "claim_status": claim.status,
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.invoice_number,
        "invoice_status": invoice.status,
        "currency": "INR",
        "invoice_net_amount": str(invoice.net_amount),
        "collectible_amount": str(collectible_amount),
        "settlement_shortfall": review.get("shortfall"),
        "dispute_state": dispute.event_type if dispute else None,
        "invoice_balance_due": str(invoice.balance_due),
        "net_patient_payments": str(net_patient_paid),
        "patient_copay_amount": str(claim.patient_copay_amount),
        "copay_collected_amount": str(claim.copay_collected_amount),
        "copay_outstanding": str(copay_pending),
        "approved_amount": str(claim.approved_amount),
        "settled_amount": str(claim.settled_amount),
        "tds_deducted_amount": str(settlement.tds_deducted_amount) if settlement else "0.00",
        "disallowed_amount": str(claim.disallowed_amount),
        "insurer_receivable_outstanding": str(receivable_outstanding),
        "residual_unreconciled_balance": str(residual_balance),
        "reconciliation_status": rec_status,
    }


@transaction.atomic
def record_settlement_dispute(request, claim_id, data):
    """Track documented disputes only. No implicit write-off, credit or payer transfer."""
    cid = parse_uuid_or_404(claim_id, "InsuranceClaim")
    actor = resolve_ins_actor_context(
        request, required_permissions=[("FR-INS", "settlement", PermissionAction.APPROVE)],
        audit_resource_type="InsuranceClaim", audit_resource_id=cid,
    )
    claim = InsuranceClaim.objects.select_for_update().filter(pk=cid, hospital=actor.hospital).first()
    if not claim:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Claim not found.", status_code=404)
    action = data["action"]
    reference = data["reference"]
    previous = claim.history_events.filter(event_type__startswith="dispute_")
    prior = previous.filter(snapshot_json__settlement_review__reference=reference).first()
    event = "dispute_" + action
    if prior:
        if prior.actor_id == actor.user.pk and prior.event_type == event and prior.notes == data["notes"]:
            return {"id": str(prior.pk), "action": action}
        raise NextCareApiError(code="DISPUTE_CONFLICT", message="Reference already used.", status_code=409)
    snapshot = claim.history_events.filter(event_type="settled").first()
    review = snapshot.snapshot_json.get("settlement_review", {}) if snapshot else {}
    if (claim.status != ClaimStatus.SETTLED or not InsuranceSettlement.objects.filter(
            hospital=actor.hospital, claim=claim, invoice_id=claim.invoice_id).exists()
            or (Decimal(review.get("shortfall", "0")) <= 0 and claim.disallowed_amount <= 0)):
        raise NextCareApiError(code="DISPUTE_UNAVAILABLE", message="No documented settlement difference.", status_code=409)
    last = previous.last()
    active = last and last.event_type != "dispute_closed"
    if bool(active) == (action == "opened"):
        raise NextCareApiError(code="DISPUTE_STATE", message="Reload the claim and check dispute status.", status_code=409)
    if action == "closed" and previous.filter(event_type="dispute_opened").last().actor_id == actor.user.pk:
        raise PermissionDenied("Independent dispute review required.")
    row = _append_claim_history(
        claim=claim, from_status=claim.status, to_status=claim.status, event_type=event,
        actor_user=actor.user, notes=data["notes"],
        settlement_review={**review, "reference": reference, "previous": str(last.pk) if last else None},
    )
    record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
        action="ins.claim." + event, module_code="FR-INS", resource_type="InsuranceClaim",
        resource_id=claim.pk, outcome=AuditOutcome.SUCCESS, after_snapshot={"event": str(row.pk)})
    return {"id": str(row.pk), "action": action}


def list_insurer_receivables_report(request) -> list[dict[str, Any]]:
    actor = resolve_ins_actor_context(
        request,
        required_permissions=[("FR-INS", "report", PermissionAction.VIEW)],
        audit_resource_type="InsuranceClaim",
    )
    if actor.role_code == "R-14":
        raise PermissionDenied("Receivables summary is restricted to staff roles.")

    claims = (
        InsuranceClaim.objects.select_related("insurer")
        .filter(hospital=actor.hospital)
        .filter(Q(receivable_amount__gt=Decimal("0.00")) | Q(status=ClaimStatus.SETTLED))
        .order_by("insurer__insurer_code")
    )
    summary: dict[uuid.UUID, dict[str, Any]] = {}
    from .contracts import report_balances

    corrected = report_balances(claims)
    for clm in claims:
        row = summary.setdefault(
            clm.insurer_id,
            {
                "insurer_id": str(clm.insurer_id),
                "insurer_code": clm.insurer.insurer_code,
                "insurer_name": clm.insurer.name,
                "total_claims": 0,
                "total_claimed_amount": Decimal("0.00"),
                "total_approved_amount": Decimal("0.00"),
                "total_settled_amount": Decimal("0.00"),
                "total_receivable_outstanding": Decimal("0.00"),
                "total_disallowed_amount": Decimal("0.00"),
            },
        )
        row["total_claims"] += 1
        row["total_claimed_amount"] += clm.claimed_amount
        row["total_approved_amount"] += clm.approved_amount
        row["total_settled_amount"] += clm.settled_amount
        row["total_receivable_outstanding"] += corrected[clm.pk]
        row["total_disallowed_amount"] += clm.disallowed_amount

    return [
        {
            "insurer_id": r["insurer_id"],
            "insurer_code": r["insurer_code"],
            "insurer_name": r["insurer_name"],
            "total_claims": r["total_claims"],
            "total_claimed_amount": str(r["total_claimed_amount"].quantize(Decimal("0.01"))),
            "total_approved_amount": str(r["total_approved_amount"].quantize(Decimal("0.01"))),
            "total_settled_amount": str(r["total_settled_amount"].quantize(Decimal("0.01"))),
            "total_receivable_outstanding": str(
                r["total_receivable_outstanding"].quantize(Decimal("0.01"))
            ),
            "total_disallowed_amount": str(
                r["total_disallowed_amount"].quantize(Decimal("0.01"))
            ),
        }
        for r in summary.values()
    ]
