import hashlib
import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_date
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import HospitalProfile, ServiceCatalog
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
from apps.insurance.models import InsuranceClaim, InsurerMaster, InsurerType
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.models import Admission, InsurancePreauthStatus
from apps.medical_records.models import MedicalRecordIndex
from apps.opd.models import Encounter
from apps.patients.models import IdentityStatus, Patient
from apps.patients.portal_services import resolve_portal_patient_context
from apps.payments.balance import collectible, net_patient_collections
from apps.payments.services import record_payment
from apps.rural_healthcare.models import (
    ConcessionVerificationStatus,
    GovernmentSchemeInfo,
    RuralConcessionTag,
)

from .adapters import (
    assert_document_file_available_for_external_attachment,
    assert_external_gov_gateway_available,
)
from .contracts import build_gov_finance_settlement_payload, sync_ipd_admission_preauth
from .models import (
    GovAuthStatus,
    GovBeneficiaryEnrollment,
    GovBeneficiaryVerificationStatus,
    GovClaimDocument,
    GovClaimStatus,
    GovClaimStatusEvent,
    GovPatientContributionTrace,
    GovSchemeAuthorization,
    GovSchemeClaim,
    GovSchemeRuleConfig,
    GovSchemeSettlement,
    GovSettlementFinancePostingStatus,
    GovTreatmentPackage,
)

logger = logging.getLogger("nextcare.government_schemes")


@dataclass(frozen=True)
class GovActorContext:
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
    actor: GovActorContext,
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


def _emit_gov_outbox(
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


def _safe_emit_gov_realtime(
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
            "FR-GOV realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _try_notify_gov_scoped(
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
        resource_type="gov_claim",
        resource_id=resource_id,
        module_code="FR-GOV",
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def resolve_gov_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    audit_resource_type: str = "GovSchemeClaim",
    audit_resource_id: uuid.UUID | None = None,
) -> GovActorContext:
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
        permission__module_code="FR-GOV",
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
            module_code="FR-GOV",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_government_scheme_permission",
        )
        raise PermissionDenied("Required FR-GOV permission is not granted.")

    portal_patient = None
    if role_code == "R-14":
        portal_patient, _ = resolve_portal_patient_context(
            request, required_scope="billing", touch_activity=False
        )

    return GovActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
        portal_patient=portal_patient,
    )


def _resolve_active_patient(actor: GovActorContext, raw_patient_id: Any) -> Patient:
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
        raise PermissionDenied(
            "Patient portal caller cannot access another patient's government scheme record."
        )
    return patient


def _assert_beneficiary_and_scheme_valid(
    *,
    beneficiary: GovBeneficiaryEnrollment,
    rule_config: GovSchemeRuleConfig | None,
    at_date=None,
) -> None:
    check_date = at_date or timezone.localdate()
    if not beneficiary.scheme_info.is_active:
        raise NextCareApiError(
            code="SCHEME_INACTIVE",
            message=f"Government scheme '{beneficiary.scheme_info.scheme_code}' is inactive.",
            status_code=409,
        )
    if rule_config is not None:
        if not rule_config.is_active:
            raise NextCareApiError(
                code="SCHEME_INACTIVE",
                message=f"Government scheme rule '{beneficiary.scheme_info.scheme_code}' is inactive.",
                status_code=409,
            )
        if check_date < rule_config.effective_from or (
            rule_config.effective_to is not None and check_date > rule_config.effective_to
        ):
            raise NextCareApiError(
                code="SCHEME_OUTSIDE_EFFECTIVE_DATES",
                message="Government scheme rules are outside their configured effective window.",
                status_code=409,
            )
    if beneficiary.verification_status == GovBeneficiaryVerificationStatus.REJECTED:
        raise NextCareApiError(
            code="BENEFICIARY_VERIFICATION_REJECTED",
            message=(
                f"Beneficiary record '{beneficiary.beneficiary_record_number}' is rejected "
                "and cannot be used for authorizations or claims."
            ),
            status_code=409,
        )
    if not beneficiary.is_active or check_date < beneficiary.valid_from or check_date > beneficiary.valid_to:
        raise NextCareApiError(
            code="BENEFICIARY_EXPIRED_OR_INACTIVE",
            message=(
                f"Beneficiary record '{beneficiary.beneficiary_record_number}' is inactive or "
                f"outside validity ({beneficiary.valid_from.isoformat()}..{beneficiary.valid_to.isoformat()})."
            ),
            status_code=409,
        )


def _matching_family_beneficiary_ids(beneficiary: GovBeneficiaryEnrollment) -> list[uuid.UUID]:
    """Return all beneficiary enrollment IDs sharing patient, card ID, or family card under this scheme."""
    fam_q = Q(patient_id=beneficiary.patient_id) | Q(
        beneficiary_scheme_id=beneficiary.beneficiary_scheme_id
    )
    if (beneficiary.family_card_number or "").strip():
        fam_q = fam_q | Q(family_card_number=beneficiary.family_card_number.strip())
    return list(
        GovBeneficiaryEnrollment.objects.filter(
            hospital_id=beneficiary.hospital_id,
            scheme_info_id=beneficiary.scheme_info_id,
        )
        .filter(fam_q)
        .values_list("id", flat=True)
    )


def _assert_within_scheme_limits(
    *,
    rule_config: GovSchemeRuleConfig | None,
    beneficiary: GovBeneficiaryEnrollment,
    amount: Decimal,
    enforce_episode_cap: bool = True,
    exclude_auth_id: uuid.UUID | None = None,
    exclude_claim_id: uuid.UUID | None = None,
) -> None:
    if rule_config is None:
        return
    if (
        enforce_episode_cap
        and rule_config.coverage_cap_per_episode > Decimal("0.00")
        and amount > rule_config.coverage_cap_per_episode
    ):
        raise NextCareApiError(
            code="EXCEEDS_SCHEME_EPISODE_CAP",
            message=(
                f"Amount INR {amount} exceeds configured per-episode scheme limit "
                f"INR {rule_config.coverage_cap_per_episode}."
            ),
            status_code=422,
        )
    if rule_config.coverage_cap_per_family_annual > Decimal("0.00"):
        zero = Decimal("0.00")
        ben_ids = _matching_family_beneficiary_ids(beneficiary)
        settled_total = GovBeneficiaryEnrollment.objects.filter(id__in=ben_ids).aggregate(
            total=Coalesce(Sum("annual_utilized_amount"), zero)
        )["total"]
        claims_qs = GovSchemeClaim.objects.filter(
            beneficiary_id__in=ben_ids, status=GovClaimStatus.APPROVED
        )
        if exclude_claim_id is not None:
            claims_qs = claims_qs.exclude(id=exclude_claim_id)
        approved_unsettled_claims = claims_qs.aggregate(
            total=Coalesce(Sum("approved_amount"), zero)
        )["total"]

        auth_qs = GovSchemeAuthorization.objects.filter(
            beneficiary_id__in=ben_ids,
            status__in=(GovAuthStatus.APPROVED, GovAuthStatus.PARTIALLY_APPROVED),
        ).exclude(
            claims__status__in=(GovClaimStatus.APPROVED, GovClaimStatus.SETTLED)
        )
        if exclude_auth_id is not None:
            auth_qs = auth_qs.exclude(id=exclude_auth_id)
        approved_unclaimed_auths = auth_qs.aggregate(
            total=Coalesce(Sum("approved_amount"), zero)
        )["total"]

        total_committed = (
            settled_total + approved_unsettled_claims + approved_unclaimed_auths
        ).quantize(Decimal("0.01"))
        remaining_annual = (
            rule_config.coverage_cap_per_family_annual - total_committed
        ).quantize(Decimal("0.01"))
        if amount > remaining_annual:
            raise NextCareApiError(
                code="EXCEEDS_SCHEME_ANNUAL_CAP",
                message=(
                    f"Amount INR {amount} exceeds remaining annual scheme coverage "
                    f"INR {max(remaining_annual, Decimal('0.00'))}."
                ),
                status_code=422,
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


def _append_gov_claim_history(
    *,
    claim: GovSchemeClaim,
    from_status: str,
    to_status: str,
    event_type: str,
    actor_user: User,
    notes: str = "",
    occurred_at=None,
) -> GovClaimStatusEvent:
    return GovClaimStatusEvent.objects.create(
        claim=claim,
        from_status=from_status,
        to_status=to_status,
        event_type=event_type,
        actor=actor_user,
        notes=(notes or "").strip(),
        occurred_at=occurred_at or timezone.now(),
        snapshot_json={
            "claimed_amount": str(claim.claimed_amount),
            "approved_amount": str(claim.approved_amount),
            "patient_contribution_amount": str(claim.patient_contribution_amount),
            "contribution_collected_amount": str(claim.contribution_collected_amount),
            "disallowed_amount": str(claim.disallowed_amount),
            "settled_amount": str(claim.settled_amount),
            "receivable_amount": str(claim.receivable_amount),
        },
    )


def _detailed_gov_claim_qs():
    return GovSchemeClaim.objects.select_related(
        "hospital",
        "patient",
        "scheme_info",
        "beneficiary",
        "package",
        "admission",
        "encounter",
        "invoice",
        "authorization",
        "settlement",
    ).prefetch_related("documents", "history_events", "contribution_traces")


# ---------------------------------------------------------------------------
# Scheme Masters & Configurable Rules (reusing FR-RUR GovernmentSchemeInfo)
# ---------------------------------------------------------------------------


def list_scheme_rules_queryset(request):
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "scheme_rule", PermissionAction.VIEW)],
        audit_resource_type="GovSchemeRuleConfig",
    )
    qs = GovSchemeRuleConfig.objects.select_related(
        "scheme_info", "linked_insurer"
    ).filter(hospital=actor.hospital)
    active_only = (request.query_params.get("is_active") or "").strip().lower()
    if active_only in ("true", "false"):
        qs = qs.filter(is_active=(active_only == "true"))
    return qs.order_by("scheme_info__scheme_code", "id")


def upsert_scheme_rule(request, data: dict[str, Any]) -> tuple[GovSchemeRuleConfig, bool]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "scheme_rule", PermissionAction.CONFIGURE)],
        audit_resource_type="GovSchemeRuleConfig",
    )
    linked_insurer = None
    if data.get("linked_insurer_id") is not None:
        linked_insurer = InsurerMaster.objects.filter(
            id=data["linked_insurer_id"],
            hospital=actor.hospital,
            insurer_type=InsurerType.GOVT_SCHEME_PARTNER,
            is_active=True,
        ).first()
        if linked_insurer is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Govt-scheme InsurerMaster record was not found.",
                status_code=404,
            )

    payload_for_hash = {
        "scheme_info_id": str(data["scheme_info_id"]) if data.get("scheme_info_id") else None,
        "scheme_code": data.get("scheme_code", ""),
        "scheme_category": data["scheme_category"],
        "payer_category": data["payer_category"].strip().upper(),
        "coverage_cap_per_family_annual": str(data["coverage_cap_per_family_annual"]),
        "coverage_cap_per_episode": str(data["coverage_cap_per_episode"]),
        "effective_from": data["effective_from"].isoformat(),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        if data.get("scheme_info_id") is not None:
            scheme_info = (
                GovernmentSchemeInfo.objects.select_for_update()
                .filter(id=data["scheme_info_id"], hospital=actor.hospital)
                .first()
            )
            if scheme_info is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="FR-RUR GovernmentSchemeInfo was not found.",
                    status_code=404,
                )
        else:
            scheme_code = data["scheme_code"]
            scheme_info = (
                GovernmentSchemeInfo.objects.select_for_update()
                .filter(hospital=actor.hospital, scheme_code=scheme_code)
                .first()
            )
            if scheme_info is None:
                scheme_info = GovernmentSchemeInfo.objects.create(
                    hospital=actor.hospital,
                    scheme_code=scheme_code,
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
            else:
                scheme_info.name_en = data["name_en"].strip() or scheme_info.name_en
                scheme_info.name_te = (data.get("name_te") or scheme_info.name_te).strip()
                scheme_info.official_authority = (
                    data["official_authority"].strip() or scheme_info.official_authority
                )
                scheme_info.eligibility_summary_en = (
                    data["eligibility_summary_en"].strip() or scheme_info.eligibility_summary_en
                )
                if data.get("eligibility_summary_te"):
                    scheme_info.eligibility_summary_te = data["eligibility_summary_te"].strip()
                if data.get("required_documents"):
                    scheme_info.required_documents = list(data["required_documents"])
                if data.get("helpline_number"):
                    scheme_info.helpline_number = data["helpline_number"].strip()
                scheme_info.is_active = bool(data.get("is_active", True))
                scheme_info.version += 1
                scheme_info.updated_by = actor.user
                scheme_info.save()

        rule = (
            GovSchemeRuleConfig.objects.select_for_update()
            .filter(scheme_info=scheme_info)
            .first()
        )
        created = False
        if rule is None:
            rule = GovSchemeRuleConfig.objects.create(
                hospital=actor.hospital,
                scheme_info=scheme_info,
                linked_insurer=linked_insurer,
                scheme_category=data["scheme_category"],
                payer_category=data["payer_category"].strip().upper(),
                coverage_cap_per_family_annual=data["coverage_cap_per_family_annual"],
                coverage_cap_per_episode=data["coverage_cap_per_episode"],
                default_patient_copay_pct=data["default_patient_copay_pct"],
                preauth_required=bool(data.get("preauth_required", True)),
                supports_cashless=bool(data.get("supports_cashless", True)),
                effective_from=data["effective_from"],
                effective_to=data.get("effective_to"),
                rules_metadata=dict(data.get("rules_metadata") or {}),
                is_active=bool(data.get("is_active", True)),
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            rule.linked_insurer = linked_insurer
            rule.scheme_category = data["scheme_category"]
            rule.payer_category = data["payer_category"].strip().upper()
            rule.coverage_cap_per_family_annual = data["coverage_cap_per_family_annual"]
            rule.coverage_cap_per_episode = data["coverage_cap_per_episode"]
            rule.default_patient_copay_pct = data["default_patient_copay_pct"]
            rule.preauth_required = bool(data.get("preauth_required", True))
            rule.supports_cashless = bool(data.get("supports_cashless", True))
            rule.effective_from = data["effective_from"]
            rule.effective_to = data.get("effective_to")
            rule.rules_metadata = dict(data.get("rules_metadata") or {})
            rule.is_active = bool(data.get("is_active", True))
            rule.version += 1
            rule.updated_by = actor.user
            rule.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.scheme_rule.configured",
            module_code="FR-GOV",
            resource_type="GovSchemeRuleConfig",
            resource_id=rule.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"scheme_code": scheme_info.scheme_code, "version": rule.version},
        )
        return (201 if created else 200), {"rule_id": str(rule.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-GOV:scheme_rule:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        GovSchemeRuleConfig.objects.select_related("scheme_info", "linked_insurer").get(
            id=body["rule_id"]
        ),
        replayed or not body.get("created", False),
    )


# ---------------------------------------------------------------------------
# Treatment Packages
# ---------------------------------------------------------------------------


def list_packages_queryset(request):
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "package", PermissionAction.VIEW)],
        audit_resource_type="GovTreatmentPackage",
    )
    qs = GovTreatmentPackage.objects.select_related("scheme_info", "linked_service").filter(
        hospital=actor.hospital
    )
    if scheme_id := (request.query_params.get("scheme_info_id") or "").strip():
        qs = qs.filter(scheme_info_id=parse_uuid_or_404(scheme_id, "GovernmentSchemeInfo"))
    active_only = (request.query_params.get("is_active") or "").strip().lower()
    if active_only in ("true", "false"):
        qs = qs.filter(is_active=(active_only == "true"))
    return qs.order_by("package_code", "id")


def upsert_treatment_package(request, data: dict[str, Any]) -> tuple[GovTreatmentPackage, bool]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "package", PermissionAction.CONFIGURE)],
        audit_resource_type="GovTreatmentPackage",
    )
    scheme_info = GovernmentSchemeInfo.objects.filter(
        id=data["scheme_info_id"], hospital=actor.hospital
    ).first()
    if scheme_info is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme was not found.", status_code=404
        )
    svc = None
    if data.get("linked_service_id") is not None:
        svc = ServiceCatalog.objects.filter(
            id=data["linked_service_id"], department__hospital=actor.hospital, is_active=True
        ).first()
        if svc is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Active ServiceCatalog was not found.", status_code=404
            )
    payload_for_hash = {
        "scheme_info_id": str(scheme_info.id),
        "package_code": data["package_code"],
        "approved_package_rate": str(data["approved_package_rate"]),
        "default_copay_amount": str(data["default_copay_amount"]),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            GovTreatmentPackage.objects.select_for_update()
            .filter(
                hospital=actor.hospital,
                scheme_info=scheme_info,
                package_code=data["package_code"],
            )
            .first()
        )
        created = False
        if obj is None:
            obj = GovTreatmentPackage.objects.create(
                hospital=actor.hospital,
                scheme_info=scheme_info,
                package_code=data["package_code"],
                package_name_en=data["package_name_en"].strip(),
                package_name_te=(data.get("package_name_te") or "").strip(),
                procedure_category=(data.get("procedure_category") or "GENERAL").strip(),
                linked_service=svc,
                approved_package_rate=data["approved_package_rate"],
                default_copay_amount=data["default_copay_amount"],
                expected_los_days=data.get("expected_los_days", 0),
                preauth_mandatory=bool(data.get("preauth_mandatory", True)),
                is_active=bool(data.get("is_active", True)),
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.package_name_en = data["package_name_en"].strip()
            obj.package_name_te = (data.get("package_name_te") or "").strip()
            obj.procedure_category = (data.get("procedure_category") or "GENERAL").strip()
            obj.linked_service = svc
            obj.approved_package_rate = data["approved_package_rate"]
            obj.default_copay_amount = data["default_copay_amount"]
            obj.expected_los_days = data.get("expected_los_days", 0)
            obj.preauth_mandatory = bool(data.get("preauth_mandatory", True))
            obj.is_active = bool(data.get("is_active", True))
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.package.configured",
            module_code="FR-GOV",
            resource_type="GovTreatmentPackage",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"package_code": obj.package_code, "rate": str(obj.approved_package_rate)},
        )
        return (201 if created else 200), {"package_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-GOV:package:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        GovTreatmentPackage.objects.select_related("scheme_info", "linked_service").get(
            id=body["package_id"]
        ),
        replayed or not body.get("created", False),
    )


# ---------------------------------------------------------------------------
# Beneficiary Identification & Eligibility Documentation (fail-closed)
# ---------------------------------------------------------------------------


def list_beneficiaries_queryset(request):
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "beneficiary", PermissionAction.VIEW)],
        audit_resource_type="GovBeneficiaryEnrollment",
    )
    qs = GovBeneficiaryEnrollment.objects.select_related("patient", "scheme_info").filter(
        hospital=actor.hospital
    )
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    if scheme_id := (request.query_params.get("scheme_info_id") or "").strip():
        qs = qs.filter(scheme_info_id=parse_uuid_or_404(scheme_id, "GovernmentSchemeInfo"))
    return qs.order_by("-checked_at", "id")


def create_beneficiary_enrollment(
    request, data: dict[str, Any]
) -> tuple[GovBeneficiaryEnrollment, bool]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "beneficiary", PermissionAction.CREATE)],
        audit_resource_type="GovBeneficiaryEnrollment",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    scheme_info = GovernmentSchemeInfo.objects.filter(
        id=data["scheme_info_id"], hospital=actor.hospital, is_active=True
    ).first()
    if scheme_info is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Active government scheme was not found.",
            status_code=404,
        )
    if data["verification_status"] == GovBeneficiaryVerificationStatus.VERIFIED_EXTERNAL_PORTAL:
        assert_external_gov_gateway_available(scheme_code=scheme_info.scheme_code)

    tag = None
    if data.get("rural_concession_tag_id") is not None:
        tag = RuralConcessionTag.objects.filter(
            id=data["rural_concession_tag_id"],
            hospital=actor.hospital,
            patient=patient,
        ).first()
        if tag is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="FR-RUR concession tag was not found for this patient.",
                status_code=404,
            )
        if tag.verification_status == ConcessionVerificationStatus.REJECTED:
            raise NextCareApiError(
                code="CONCESSION_TAG_REJECTED",
                message="Rejected concession tags cannot be enrolled into a government scheme.",
                status_code=409,
            )
        if tag.scheme_info_id is not None and tag.scheme_info_id != scheme_info.id:
            raise NextCareApiError(
                code="TAG_SCHEME_MISMATCH",
                message="Concession tag references a different government scheme.",
                status_code=400,
            )

    ben_card_id = data["beneficiary_scheme_id"].strip()
    payload_for_hash = {
        "patient_id": str(patient.id),
        "scheme_info_id": str(scheme_info.id),
        "beneficiary_scheme_id": ben_card_id,
        "valid_from": data["valid_from"].isoformat(),
        "valid_to": data["valid_to"].isoformat(),
        "verification_status": data["verification_status"],
    }

    def _work() -> tuple[int, dict[str, Any]]:
        seq_num, _, _ = allocate_sequence_number(
            "GOV_BENEFICIARY", default_prefix="GOVBEN", default_padding=6
        )
        try:
            with transaction.atomic():
                obj = GovBeneficiaryEnrollment.objects.create(
                    beneficiary_record_number=seq_num,
                    hospital=actor.hospital,
                    patient=patient,
                    scheme_info=scheme_info,
                    rural_concession_tag=tag,
                    beneficiary_scheme_id=ben_card_id,
                    family_card_number=(data.get("family_card_number") or "").strip(),
                    household_head_name=(data.get("household_head_name") or "").strip(),
                    beneficiary_category=(data.get("beneficiary_category") or "").strip(),
                    valid_from=data["valid_from"],
                    valid_to=data["valid_to"],
                    verification_status=data["verification_status"],
                    is_eligibility_verified=False,
                    external_reference=(data.get("external_reference") or "").strip(),
                    remarks=(data.get("remarks") or "").strip(),
                    checked_at=timezone.now(),
                    checked_by=actor.user,
                    is_active=data["valid_to"] >= timezone.localdate(),
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_gov_ben_hosp_scheme_card_pat"):
                raise NextCareApiError(
                    code="DUPLICATE_BENEFICIARY_ENROLLMENT",
                    message="Patient already has this government scheme card registered.",
                    status_code=409,
                ) from exc
            raise

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.beneficiary.documented",
            module_code="FR-GOV",
            resource_type="GovBeneficiaryEnrollment",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(patient.id),
                "scheme_code": scheme_info.scheme_code,
                "is_eligibility_verified": False,
            },
        )
        return 201, {"beneficiary_id": str(obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-GOV:beneficiary:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        GovBeneficiaryEnrollment.objects.select_related("patient", "scheme_info").get(
            id=body["beneficiary_id"]
        ),
        replayed,
    )


def review_beneficiary_eligibility(
    request, beneficiary_id_raw: str, data: dict[str, Any]
) -> GovBeneficiaryEnrollment:
    bid = parse_uuid_or_404(beneficiary_id_raw, "GovBeneficiaryEnrollment")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "beneficiary", PermissionAction.APPROVE)],
        audit_resource_type="GovBeneficiaryEnrollment",
        audit_resource_id=bid,
    )
    beneficiary = GovBeneficiaryEnrollment.objects.filter(
        id=bid, hospital=actor.hospital
    ).first()
    if beneficiary is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Government scheme beneficiary was not found.",
            status_code=404,
        )
    with transaction.atomic():
        locked = GovBeneficiaryEnrollment.objects.select_for_update().get(id=bid)
        if locked.verification_status == GovBeneficiaryVerificationStatus.VERIFIED_EXTERNAL_PORTAL:
            raise NextCareApiError(
                code="EXTERNAL_VERIFICATION_IMMUTABLE",
                message="Externally verified status can only be recorded by an approved portal integration.",
                status_code=409,
            )
        if data["verification_status"] == GovBeneficiaryVerificationStatus.REJECTED:
            locked.is_active = False
        elif data["verification_status"] == GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED:
            locked.is_active = locked.valid_to >= timezone.localdate()
        else:
            locked.is_active = locked.valid_to >= timezone.localdate()
        locked.verification_status = data["verification_status"]
        locked.is_eligibility_verified = False
        locked.remarks = data["review_notes"].strip()
        locked.checked_at = timezone.now()
        locked.checked_by = actor.user
        locked.version += 1
        locked.save(
            update_fields=[
                "verification_status",
                "is_eligibility_verified",
                "is_active",
                "remarks",
                "checked_at",
                "checked_by",
                "version",
                "updated_at",
            ]
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.beneficiary.locally_reviewed",
            module_code="FR-GOV",
            resource_type="GovBeneficiaryEnrollment",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "verification_status": locked.verification_status,
                "is_eligibility_verified": False,
                "review_notes": locked.remarks,
                "origin": "local_hospital_review_only",
            },
        )
    return GovBeneficiaryEnrollment.objects.select_related("patient", "scheme_info").get(id=bid)


def verify_beneficiary_external_fail_closed(request, beneficiary_id_raw: str) -> None:
    bid = parse_uuid_or_404(beneficiary_id_raw, "GovBeneficiaryEnrollment")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "beneficiary", PermissionAction.APPROVE)],
        audit_resource_type="GovBeneficiaryEnrollment",
        audit_resource_id=bid,
    )
    ben = (
        GovBeneficiaryEnrollment.objects.select_related("scheme_info")
        .filter(id=bid, hospital=actor.hospital)
        .first()
    )
    if ben is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Beneficiary record was not found.", status_code=404
        )
    assert_external_gov_gateway_available(scheme_code=ben.scheme_info.scheme_code)


# ---------------------------------------------------------------------------
# Authorizations & Package Blocking (syncs canonical IPD Admission)
# ---------------------------------------------------------------------------


def list_authorizations_queryset(request):
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "authorization", PermissionAction.VIEW)],
        audit_resource_type="GovSchemeAuthorization",
    )
    qs = GovSchemeAuthorization.objects.select_related(
        "patient", "scheme_info", "beneficiary", "package", "admission", "encounter"
    ).filter(hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    return qs.order_by("-created_at", "id")


def create_scheme_authorization(
    request, data: dict[str, Any]
) -> tuple[GovSchemeAuthorization, bool]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "authorization", PermissionAction.CREATE)],
        audit_resource_type="GovSchemeAuthorization",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    beneficiary = (
        GovBeneficiaryEnrollment.objects.select_related("scheme_info")
        .filter(id=data["beneficiary_id"], hospital=actor.hospital, patient=patient)
        .first()
    )
    if beneficiary is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Beneficiary enrollment was not found for this patient.",
            status_code=404,
        )
    rule = GovSchemeRuleConfig.objects.filter(
        hospital=actor.hospital, scheme_info=beneficiary.scheme_info
    ).first()
    _assert_beneficiary_and_scheme_valid(beneficiary=beneficiary, rule_config=rule)

    if data["is_cashless_requested"] and rule is not None and not rule.supports_cashless:
        raise NextCareApiError(
            code="CASHLESS_NOT_SUPPORTED",
            message="Configured government scheme rules do not support cashless authorization.",
            status_code=409,
        )

    pkg = None
    if data.get("package_id") is not None:
        pkg = GovTreatmentPackage.objects.filter(
            id=data["package_id"],
            hospital=actor.hospital,
            scheme_info=beneficiary.scheme_info,
            is_active=True,
        ).first()
        if pkg is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Active treatment package was not found for this scheme.",
                status_code=404,
            )
        if data["requested_amount"] > pkg.approved_package_rate:
            raise NextCareApiError(
                code="EXCEEDS_PACKAGE_RATE",
                message="Requested amount exceeds configured scheme package rate.",
                status_code=422,
            )

    _assert_within_scheme_limits(
        rule_config=rule, beneficiary=beneficiary, amount=data["requested_amount"]
    )
    adm, enc = _resolve_optional_admission_and_encounter(
        patient=patient,
        admission_id=data.get("admission_id"),
        encounter_id=data.get("encounter_id"),
    )

    payload_for_hash = {
        "patient_id": str(patient.id),
        "beneficiary_id": str(beneficiary.id),
        "package_id": str(pkg.id) if pkg else None,
        "admission_id": str(adm.id) if adm else None,
        "requested_amount": str(data["requested_amount"]),
        "clinical_justification": data["clinical_justification"].strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        GovernmentSchemeInfo.objects.select_for_update().get(id=beneficiary.scheme_info_id)
        locked_ben = GovBeneficiaryEnrollment.objects.select_for_update().get(id=beneficiary.id)
        _assert_within_scheme_limits(
            rule_config=rule, beneficiary=locked_ben, amount=data["requested_amount"]
        )
        auth_num, _, _ = allocate_sequence_number(
            "GOV_AUTH", default_prefix="GOVAUTH", default_padding=6
        )
        obj = GovSchemeAuthorization.objects.create(
            authorization_number=auth_num,
            hospital=actor.hospital,
            patient=patient,
            scheme_info=beneficiary.scheme_info,
            beneficiary=beneficiary,
            package=pkg,
            admission=adm,
            encounter=enc,
            is_cashless_requested=bool(data["is_cashless_requested"]),
            requested_amount=data["requested_amount"],
            clinical_justification=data["clinical_justification"].strip(),
            status=GovAuthStatus.DRAFT,
            created_by=actor.user,
            updated_by=actor.user,
        )
        payer_cat = rule.payer_category if rule else "GOVT_SCHEME"
        sync_ipd_admission_preauth(
            admission_id=adm.id if adm else None,
            payer_category=payer_cat,
            preauth_reference=obj.authorization_number,
            preauth_status=InsurancePreauthStatus.PENDING,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.authorization.created",
            module_code="FR-GOV",
            resource_type="GovSchemeAuthorization",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"authorization_number": obj.authorization_number},
        )
        return 201, {"auth_id": str(obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-GOV:authorization:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        GovSchemeAuthorization.objects.select_related(
            "patient", "scheme_info", "beneficiary", "package", "admission", "encounter"
        ).get(id=body["auth_id"]),
        replayed,
    )


def submit_scheme_authorization(request, auth_id_raw: str) -> GovSchemeAuthorization:
    aid = parse_uuid_or_404(auth_id_raw, "GovSchemeAuthorization")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "authorization", PermissionAction.UPDATE)],
        audit_resource_type="GovSchemeAuthorization",
        audit_resource_id=aid,
    )
    auth_obj = GovSchemeAuthorization.objects.filter(id=aid, hospital=actor.hospital).first()
    if auth_obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Scheme authorization was not found.", status_code=404
        )
    with transaction.atomic():
        locked = GovSchemeAuthorization.objects.select_for_update().get(id=auth_obj.id)
        if locked.status not in (GovAuthStatus.DRAFT, GovAuthStatus.QUERY_RAISED):
            raise NextCareApiError(
                code="INVALID_AUTHORIZATION_STATE",
                message="Only draft or query-raised scheme authorizations can be submitted.",
                status_code=409,
            )
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        _assert_beneficiary_and_scheme_valid(beneficiary=locked.beneficiary, rule_config=rule)

        now = timezone.now()
        locked.status = GovAuthStatus.SUBMITTED
        if locked.submitted_at is None:
            locked.submitted_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        sync_ipd_admission_preauth(
            admission_id=locked.admission_id,
            payer_category=rule.payer_category if rule else "GOVT_SCHEME",
            preauth_reference=locked.authorization_number,
            preauth_status=InsurancePreauthStatus.PENDING,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.authorization.submitted",
            module_code="FR-GOV",
            resource_type="GovSchemeAuthorization",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"authorization_number": locked.authorization_number, "status": locked.status},
        )
    return GovSchemeAuthorization.objects.select_related(
        "patient", "scheme_info", "beneficiary", "package", "admission", "encounter"
    ).get(id=locked.id)


def decide_scheme_authorization(
    request, auth_id_raw: str, data: dict[str, Any]
) -> GovSchemeAuthorization:
    aid = parse_uuid_or_404(auth_id_raw, "GovSchemeAuthorization")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "authorization", PermissionAction.APPROVE)],
        audit_resource_type="GovSchemeAuthorization",
        audit_resource_id=aid,
    )
    auth_obj = GovSchemeAuthorization.objects.filter(id=aid, hospital=actor.hospital).first()
    if auth_obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Scheme authorization was not found.", status_code=404
        )
    decision = data["decision"]
    approved_amt = data.get("approved_amount", Decimal("0.00"))
    auth_ref = (data.get("govt_auth_reference") or "").strip()
    notes = (data.get("decision_notes") or "").strip()

    with transaction.atomic():
        GovernmentSchemeInfo.objects.select_for_update().get(id=auth_obj.scheme_info_id)
        locked = GovSchemeAuthorization.objects.select_for_update().get(id=auth_obj.id)
        locked_ben = GovBeneficiaryEnrollment.objects.select_for_update().get(
            id=locked.beneficiary_id
        )
        if locked.status not in (GovAuthStatus.SUBMITTED, GovAuthStatus.QUERY_RAISED):
            raise NextCareApiError(
                code="INVALID_AUTHORIZATION_STATE",
                message="Authorization must be submitted or query-raised before decision.",
                status_code=409,
            )
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        if decision in (GovAuthStatus.APPROVED, GovAuthStatus.PARTIALLY_APPROVED):
            if approved_amt <= Decimal("0.00") or approved_amt > locked.requested_amount:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Approved amount must be > 0 and <= requested amount.",
                    status_code=422,
                )
            if locked.package_id is not None and approved_amt > locked.package.approved_package_rate:
                raise NextCareApiError(
                    code="EXCEEDS_PACKAGE_RATE",
                    message="Approved amount exceeds configured scheme package rate.",
                    status_code=422,
                )
            _assert_within_scheme_limits(
                rule_config=rule,
                beneficiary=locked_ben,
                amount=approved_amt,
                exclude_auth_id=locked.id,
            )
            locked.approved_amount = approved_amt
            locked.govt_auth_reference = auth_ref
        elif decision == GovAuthStatus.REJECTED:
            if len(notes) < 3:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Decision notes are required when rejecting authorization.",
                    status_code=400,
                )
            locked.approved_amount = Decimal("0.00")
        elif decision == GovAuthStatus.CANCELLED:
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

        # This endpoint records a hospital-local review only. Keep the generic IPD
        # insurance preauthorization state pending until an approved external GOV
        # adapter supplies an authoritative response.
        _emit_gov_outbox(
            event_type="gov.authorization.decided.v1",
            aggregate_type="GovSchemeAuthorization",
            aggregate_id=locked.id,
            payload={
                "authorization_id": str(locked.id),
                "authorization_number": locked.authorization_number,
                "patient_id": str(locked.patient_id),
                "scheme_code": locked.scheme_info.scheme_code,
                "status": locked.status,
                "approved_amount": str(locked.approved_amount),
                "decision_origin": "local_hospital_review_only",
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.authorization.decided",
            module_code="FR-GOV",
            resource_type="GovSchemeAuthorization",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "status": locked.status,
                "approved_amount": str(locked.approved_amount),
                "decision_origin": "local_hospital_review_only",
                "external_authorization_confirmed": False,
            },
        )
        transaction.on_commit(
            lambda aid_val=locked.id, ver=locked.version, st=locked.status, crid=corr_id, ts=now: _safe_emit_gov_realtime(
                event_type="gov.authorization.updated",
                resource_type="gov_authorization",
                resource_id=aid_val,
                version=ver,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return GovSchemeAuthorization.objects.select_related(
        "patient", "scheme_info", "beneficiary", "package", "admission", "encounter"
    ).get(id=locked.id)


# ---------------------------------------------------------------------------
# Claims, Documents, Review, Resubmission, Patient Contribution & Settlement
# ---------------------------------------------------------------------------


def list_gov_claims_queryset(request):
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.VIEW)],
        audit_resource_type="GovSchemeClaim",
    )
    qs = _detailed_gov_claim_qs().filter(hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient=_resolve_active_patient(actor, patient_id))
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if scheme_id := (request.query_params.get("scheme_info_id") or "").strip():
        qs = qs.filter(scheme_info_id=parse_uuid_or_404(scheme_id, "GovernmentSchemeInfo"))
    return qs.order_by("-created_at", "id")


def get_gov_claim_detail(request, claim_id_raw: str) -> GovSchemeClaim:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.VIEW)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = _detailed_gov_claim_qs().filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )
    if actor.role_code == "R-14" and (
        actor.portal_patient is None or claim.patient_id != actor.portal_patient.id
    ):
        raise PermissionDenied("Patient portal caller cannot view another patient's scheme claim.")
    return claim


def create_gov_claim(request, data: dict[str, Any]) -> tuple[GovSchemeClaim, bool]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.CREATE)],
        audit_resource_type="GovSchemeClaim",
    )
    patient = _resolve_active_patient(actor, data["patient_id"])
    beneficiary = (
        GovBeneficiaryEnrollment.objects.select_related("scheme_info")
        .filter(id=data["beneficiary_id"], hospital=actor.hospital, patient=patient)
        .first()
    )
    if beneficiary is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Beneficiary enrollment was not found for this patient.",
            status_code=404,
        )
    rule = GovSchemeRuleConfig.objects.filter(
        hospital=actor.hospital, scheme_info=beneficiary.scheme_info
    ).first()
    _assert_beneficiary_and_scheme_valid(beneficiary=beneficiary, rule_config=rule)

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
    if InsuranceClaim.objects.filter(invoice=invoice).exists():
        raise NextCareApiError(
            code="INVOICE_ALREADY_CLAIMED_IN_FR_INS",
            message="This invoice already has an FR-INS insurance claim.",
            status_code=409,
        )
    if data["claimed_amount"] > invoice.net_amount:
        raise NextCareApiError(
            code="CLAIM_EXCEEDS_INVOICE_NET",
            message="Claimed amount cannot exceed invoice net_amount.",
            status_code=422,
        )
    if (
        invoice.admission_id
        and data.get("admission_id")
        and invoice.admission_id != data["admission_id"]
    ):
        raise NextCareApiError(
            code="PATIENT_ADMISSION_MISMATCH",
            message="Submitted admission_id does not match the invoice's admission.",
            status_code=400,
        )
    if (
        invoice.encounter_id
        and data.get("encounter_id")
        and invoice.encounter_id != data["encounter_id"]
    ):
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

    pkg = None
    if data.get("package_id") is not None:
        pkg = GovTreatmentPackage.objects.filter(
            id=data["package_id"],
            hospital=actor.hospital,
            scheme_info=beneficiary.scheme_info,
            is_active=True,
        ).first()
        if pkg is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Active treatment package was not found for this scheme.",
                status_code=404,
            )

    auth_obj = None
    if data.get("authorization_id") is not None:
        auth_obj = GovSchemeAuthorization.objects.filter(
            id=data["authorization_id"],
            hospital=actor.hospital,
            patient=patient,
            beneficiary=beneficiary,
        ).first()
        if auth_obj is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Scheme authorization was not found for this patient and beneficiary.",
                status_code=404,
            )
        if auth_obj.admission_id and adm and auth_obj.admission_id != adm.id:
            raise NextCareApiError(
                code="PATIENT_ADMISSION_MISMATCH",
                message="Authorization admission does not match submitted admission.",
                status_code=400,
            )
        if auth_obj.package_id and pkg and auth_obj.package_id != pkg.id:
            raise NextCareApiError(
                code="PACKAGE_MISMATCH",
                message="Authorization package does not match submitted package.",
                status_code=400,
            )

    payload_for_hash = {
        "patient_id": str(patient.id),
        "beneficiary_id": str(beneficiary.id),
        "invoice_id": str(invoice.id),
        "authorization_id": str(auth_obj.id) if auth_obj else None,
        "claimed_amount": str(data["claimed_amount"]),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        GovernmentSchemeInfo.objects.select_for_update().get(id=beneficiary.scheme_info_id)
        locked_ben = GovBeneficiaryEnrollment.objects.select_for_update().get(id=beneficiary.id)
        locked_inv = Invoice.objects.select_for_update(of=("self",)).get(id=invoice.id)
        if locked_inv.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID):
            raise NextCareApiError(
                code="INVOICE_NOT_ELIGIBLE_FOR_CLAIM",
                message=f"Claims require a finalized invoice (status='{locked_inv.status}').",
                status_code=409,
            )
        if InsuranceClaim.objects.filter(invoice=locked_inv).exists():
            raise NextCareApiError(
                code="INVOICE_ALREADY_CLAIMED_IN_FR_INS",
                message="This invoice already has an FR-INS insurance claim.",
                status_code=409,
            )
        if GovSchemeClaim.objects.filter(invoice=locked_inv).exists():
            raise NextCareApiError(
                code="DUPLICATE_GOV_CLAIM_FOR_INVOICE",
                message="A government scheme claim already exists for this invoice.",
                status_code=409,
            )
        _assert_within_scheme_limits(
            rule_config=rule,
            beneficiary=locked_ben,
            amount=data["claimed_amount"],
            enforce_episode_cap=False,
            exclude_auth_id=auth_obj.id if auth_obj else None,
        )
        clm_num, _, _ = allocate_sequence_number(
            "GOV_CLAIM", default_prefix="GOVCLM", default_padding=6
        )
        now = timezone.now()
        try:
            with transaction.atomic():
                claim = GovSchemeClaim.objects.create(
                    claim_number=clm_num,
                    hospital=actor.hospital,
                    patient=patient,
                    scheme_info=beneficiary.scheme_info,
                    beneficiary=beneficiary,
                    package=pkg,
                    admission=adm,
                    encounter=enc,
                    invoice=invoice,
                    authorization=auth_obj,
                    claimed_amount=data["claimed_amount"],
                    status=GovClaimStatus.DRAFT,
                    created_by=actor.user,
                    updated_by=actor.user,
                )
        except IntegrityError as exc:
            if _is_constraint(exc, "uq_gov_one_claim_per_invoice"):
                raise NextCareApiError(
                    code="DUPLICATE_GOV_CLAIM_FOR_INVOICE",
                    message="A government scheme claim already exists for this invoice.",
                    status_code=409,
                ) from exc
            raise

        _append_gov_claim_history(
            claim=claim,
            from_status="",
            to_status=GovClaimStatus.DRAFT,
            event_type="created",
            actor_user=actor.user,
            notes="Scheme claim draft created",
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.claim.created",
            module_code="FR-GOV",
            resource_type="GovSchemeClaim",
            resource_id=claim.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_number": claim.claim_number, "invoice_id": str(invoice.id)},
        )
        return 201, {"claim_id": str(claim.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-GOV:claim:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return _detailed_gov_claim_qs().get(id=body["claim_id"]), replayed


def attach_gov_claim_document(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[GovClaimDocument, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim_document", PermissionAction.CREATE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    if data.get("external_document_file_id") is not None:
        assert_document_file_available_for_external_attachment()

    claim = GovSchemeClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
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
            "GOV_CLAIM_DOC", default_prefix="GOVDOC", default_padding=6
        )
        doc = GovClaimDocument.objects.create(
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
            action="gov.claim_document.attached",
            module_code="FR-GOV",
            resource_type="GovClaimDocument",
            resource_id=doc.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_id": str(claim.id), "category": doc.document_category},
        )
        return 201, {"doc_id": str(doc.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-GOV:claim_doc:attach:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    # Preserve the original idempotency digest for already-issued keys.
    document = GovClaimDocument.objects.get(
        id=body["doc_id"], claim=claim, hospital=actor.hospital, patient_id=claim.patient_id,
    )
    if replayed and (document.file_name != (data.get("file_name") or "").strip()
                     or document.mime_type != (data.get("mime_type") or "").strip()
                     or document.external_document_file_id != data.get("external_document_file_id")):
        raise NextCareApiError(code="IDEMPOTENCY_CONFLICT", status_code=409,
                               message="This attachment key already identifies different file metadata.")
    return document, replayed


def submit_gov_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> GovSchemeClaim:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.UPDATE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = (
        GovSchemeClaim.objects.select_related("scheme_info")
        .filter(id=cid, hospital=actor.hospital)
        .first()
    )
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )
    if data.get("submit_to_external_portal"):
        assert_external_gov_gateway_available(scheme_code=claim.scheme_info.scheme_code)

    with transaction.atomic():
        locked = GovSchemeClaim.objects.select_for_update().get(id=claim.id)
        if locked.status != GovClaimStatus.DRAFT:
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only draft claims can be submitted.",
                status_code=409,
            )
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        _assert_beneficiary_and_scheme_valid(beneficiary=locked.beneficiary, rule_config=rule)
        if not GovClaimDocument.objects.filter(claim=locked).exists():
            raise NextCareApiError(
                code="CLAIM_DOCUMENTS_REQUIRED",
                message="At least one supporting document is required before submitting a scheme claim.",
                status_code=409,
            )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        prev_status = locked.status
        locked.status = GovClaimStatus.SUBMITTED
        if ref := (data.get("portal_claim_reference") or "").strip():
            locked.portal_claim_reference = ref
        locked.submitted_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_gov_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type="submitted",
            actor_user=actor.user,
            notes=data.get("notes", ""),
            occurred_at=now,
        )
        _emit_gov_outbox(
            event_type="gov.claim.submitted.v1",
            aggregate_type="GovSchemeClaim",
            aggregate_id=locked.id,
            payload={
                "claim_id": str(locked.id),
                "claim_number": locked.claim_number,
                "invoice_id": str(locked.invoice_id),
                "patient_id": str(locked.patient_id),
                "scheme_code": locked.scheme_info.scheme_code,
                "claimed_amount": str(locked.claimed_amount),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.claim.submitted",
            module_code="FR-GOV",
            resource_type="GovSchemeClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"claim_number": locked.claim_number, "status": locked.status},
        )
        _try_notify_gov_scoped(
            workspace_slug="billing",
            event_type="gov.claim_submitted",
            event_key=f"gov-clm-sub-{locked.id}-v{locked.version}",
            title=f"Scheme Claim Submitted {locked.claim_number}",
            message=f"Claim submitted under {locked.scheme_info.scheme_code}.",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-10", "R-11"),
        )
    return _detailed_gov_claim_qs().get(id=locked.id)


def review_gov_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> GovSchemeClaim:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.APPROVE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = GovSchemeClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )
    decision = data["decision"]
    app_amt = data.get("approved_amount", Decimal("0.00"))
    contrib_amt = data.get("patient_contribution_amount", Decimal("0.00"))
    dis_amt = data.get("disallowed_amount", Decimal("0.00"))
    notes = (data.get("reason_or_notes") or "").strip()

    with transaction.atomic():
        GovernmentSchemeInfo.objects.select_for_update().get(id=claim.scheme_info_id)
        locked = GovSchemeClaim.objects.select_for_update().get(id=claim.id)
        locked_ben = GovBeneficiaryEnrollment.objects.select_for_update().get(
            id=locked.beneficiary_id
        )
        if locked.status not in (
            GovClaimStatus.SUBMITTED,
            GovClaimStatus.UNDER_REVIEW,
            GovClaimStatus.QUERY_RAISED,
            GovClaimStatus.RESUBMITTED,
        ):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Claim cannot be reviewed in its current status.",
                status_code=409,
            )
        invoice = Invoice.objects.get(id=locked.invoice_id)
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        if decision == GovClaimStatus.APPROVED:
            if app_amt <= Decimal("0.00") or app_amt > locked.claimed_amount:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Approved claim amount must be > 0 and <= claimed_amount.",
                    status_code=422,
                )
            if locked.package_id is not None and app_amt > locked.package.approved_package_rate:
                raise NextCareApiError(
                    code="EXCEEDS_PACKAGE_RATE",
                    message="Approved claim amount exceeds configured scheme package rate.",
                    status_code=422,
                )
            if app_amt + contrib_amt + dis_amt > invoice.net_amount:
                raise NextCareApiError(
                    code="AMOUNTS_EXCEED_INVOICE_NET",
                    message="Approved + patient contribution + disallowed amounts cannot exceed invoice net_amount.",
                    status_code=422,
                )
            _assert_within_scheme_limits(
                rule_config=rule,
                beneficiary=locked_ben,
                amount=app_amt,
                exclude_auth_id=locked.authorization_id,
                exclude_claim_id=locked.id,
            )
            if locked.authorization_id is not None:
                auth_obj = GovSchemeAuthorization.objects.get(id=locked.authorization_id)
                if auth_obj.status not in (
                    GovAuthStatus.APPROVED,
                    GovAuthStatus.PARTIALLY_APPROVED,
                ):
                    raise NextCareApiError(
                        code="AUTHORIZATION_NOT_APPROVED",
                        message="Linked scheme authorization must be approved first.",
                        status_code=409,
                    )
                if app_amt > auth_obj.approved_amount:
                    raise NextCareApiError(
                        code="EXCEEDS_AUTHORIZATION_LIMIT",
                        message="Approved claim amount exceeds linked scheme authorization limit.",
                        status_code=422,
                    )
            locked.approved_amount = app_amt
            locked.patient_contribution_amount = contrib_amt
            locked.disallowed_amount = dis_amt
            locked.receivable_amount = app_amt
        elif decision == GovClaimStatus.REJECTED:
            if len(notes) < 3:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Rejection reason is mandatory when rejecting a claim.",
                    status_code=400,
                )
            locked.rejection_reason = notes
            locked.approved_amount = Decimal("0.00")
            locked.patient_contribution_amount = Decimal("0.00")
            locked.disallowed_amount = Decimal("0.00")
            locked.receivable_amount = Decimal("0.00")

        if ref := (data.get("portal_claim_reference") or "").strip():
            locked.portal_claim_reference = ref
        locked.status = decision
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_gov_claim_history(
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
            action="gov.claim.reviewed",
            module_code="FR-GOV",
            resource_type="GovSchemeClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "approved_amount": str(locked.approved_amount)},
        )
        transaction.on_commit(
            lambda clm_id=locked.id, ver=locked.version, st=locked.status, crid=corr_id, ts=now: _safe_emit_gov_realtime(
                event_type="gov.claim.updated",
                resource_type="gov_claim",
                resource_id=clm_id,
                version=ver,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return _detailed_gov_claim_qs().get(id=locked.id)


def resubmit_gov_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> GovSchemeClaim:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "claim", PermissionAction.UPDATE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = GovSchemeClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )
    with transaction.atomic():
        locked = GovSchemeClaim.objects.select_for_update().get(id=claim.id)
        if locked.status not in (GovClaimStatus.REJECTED, GovClaimStatus.QUERY_RAISED):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only rejected or query-raised claims can be resubmitted.",
                status_code=409,
            )
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        _assert_beneficiary_and_scheme_valid(beneficiary=locked.beneficiary, rule_config=rule)
        invoice = Invoice.objects.get(id=locked.invoice_id)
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
        locked.status = GovClaimStatus.RESUBMITTED
        locked.resubmission_count += 1
        locked.rejection_reason = ""
        if ref := (data.get("portal_claim_reference") or "").strip():
            locked.portal_claim_reference = ref
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_gov_claim_history(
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
            action="gov.claim.resubmitted",
            module_code="FR-GOV",
            resource_type="GovSchemeClaim",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "status": locked.status,
                "resubmission_count": locked.resubmission_count,
            },
        )
    return _detailed_gov_claim_qs().get(id=locked.id)


def collect_gov_patient_contribution(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[GovPatientContributionTrace, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "contribution", PermissionAction.CREATE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = GovSchemeClaim.objects.filter(id=cid, hospital=actor.hospital).first()
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )
    payload_for_hash = {
        "claim_id": str(claim.id),
        "amount": str(data["amount"]),
        "payment_method": data["payment_method"],
        "transaction_reference": (data.get("transaction_reference") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = GovSchemeClaim.objects.select_for_update().get(id=claim.id)
        if locked.status not in (GovClaimStatus.APPROVED, GovClaimStatus.SETTLED):
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Patient contribution collection requires an approved or settled scheme claim.",
                status_code=409,
            )
        remaining = (
            locked.patient_contribution_amount - locked.contribution_collected_amount
        ).quantize(Decimal("0.01"))
        if locked.patient_contribution_amount <= Decimal("0.00") or data["amount"] > remaining:
            raise NextCareApiError(
                code="CONTRIBUTION_EXCEEDS_LIABILITY",
                message=(
                    f"Contribution INR {data['amount']} exceeds remaining patient contribution "
                    f"INR {max(remaining, Decimal('0.00'))}."
                ),
                status_code=422,
            )
        invoice = Invoice.objects.select_for_update().get(pk=locked.invoice_id)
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
            notes=(data.get("notes") or f"Scheme contribution for {locked.claim_number}")[:250],
            patient_id=locked.patient_id,
            actor_user=actor.user,
            request=request,
        )
        trace = GovPatientContributionTrace.objects.create(
            hospital=actor.hospital,
            claim=locked,
            payment=payment,
            amount=payment.amount,
            recorded_by=actor.user,
        )
        locked.contribution_collected_amount = (
            locked.contribution_collected_amount + payment.amount
        ).quantize(Decimal("0.01"))
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _append_gov_claim_history(
            claim=locked,
            from_status=locked.status,
            to_status=locked.status,
            event_type="contribution_collected",
            actor_user=actor.user,
            notes=f"Payment {payment.payment_number} INR {payment.amount}",
        )
        return 201, {"trace_id": str(trace.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-GOV:claim:collect_contribution:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return (
        GovPatientContributionTrace.objects.select_related("payment").get(id=body["trace_id"]),
        replayed,
    )


def settle_gov_claim(
    request, claim_id_raw: str, data: dict[str, Any]
) -> tuple[GovSchemeSettlement, bool]:
    cid = parse_uuid_or_404(claim_id_raw, "GovSchemeClaim")
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "settlement", PermissionAction.APPROVE)],
        audit_resource_type="GovSchemeClaim",
        audit_resource_id=cid,
    )
    claim = (
        GovSchemeClaim.objects.select_related("scheme_info", "invoice")
        .filter(id=cid, hospital=actor.hospital)
        .first()
    )
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Government scheme claim was not found.", status_code=404
        )

    if data.get("post_to_finance"):
        from apps.finance.services import assert_settlement_posting_configured

        assert_settlement_posting_configured(
            hospital_id=actor.hospital.id, source_system="FR-GOV",
            components={"settled_amount": data["settled_amount"],
                "tds_or_deduction_amount": data.get("tds_or_deduction_amount", Decimal("0.00")),
                "disallowed_amount": data.get("disallowed_amount", Decimal("0.00"))},
        )

    payload_for_hash = {
        "claim_id": str(claim.id),
        "settled_amount": str(data["settled_amount"]),
        "tds_or_deduction_amount": str(data["tds_or_deduction_amount"]),
        "disallowed_amount": str(data["disallowed_amount"]),
        "treasury_payment_reference": data["treasury_payment_reference"].strip(),
        "settlement_date": data["settlement_date"].isoformat(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        GovernmentSchemeInfo.objects.select_for_update().get(id=claim.scheme_info_id)
        beneficiary = GovBeneficiaryEnrollment.objects.select_for_update().get(
            id=claim.beneficiary_id
        )
        locked = GovSchemeClaim.objects.select_for_update().get(id=claim.id)
        if locked.status != GovClaimStatus.APPROVED:
            raise NextCareApiError(
                code="INVALID_CLAIM_STATE",
                message="Only approved government scheme claims can be settled.",
                status_code=409,
            )
        if GovSchemeSettlement.objects.filter(claim=locked).exists():
            raise NextCareApiError(
                code="DUPLICATE_CLAIM_SETTLEMENT",
                message="This scheme claim has already been settled.",
                status_code=409,
            )
        rule = GovSchemeRuleConfig.objects.filter(
            hospital=actor.hospital, scheme_info=locked.scheme_info
        ).first()
        settled_amt = data["settled_amount"]
        tds_amt = data.get("tds_or_deduction_amount", Decimal("0.00"))
        dis_amt = data.get("disallowed_amount", Decimal("0.00"))

        if settled_amt + tds_amt > locked.approved_amount:
            raise NextCareApiError(
                code="SETTLEMENT_EXCEEDS_APPROVED",
                message="Settled + deduction amounts cannot exceed approved claim amount.",
                status_code=422,
            )
        _assert_within_scheme_limits(
            rule_config=rule,
            beneficiary=beneficiary,
            amount=settled_amt + tds_amt,
            exclude_auth_id=locked.authorization_id,
            exclude_claim_id=locked.id,
        )

        invoice = Invoice.objects.select_for_update(of=("self",)).get(id=locked.invoice_id)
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
                    f"Settled + deduction (INR {settled_amt + tds_amt}) exceeds remaining "
                    f"unpaid invoice balance (INR {max(remaining_balance, Decimal('0.00'))})."
                ),
                status_code=422,
            )

        set_num, _, _ = allocate_sequence_number(
            "GOV_SETTLEMENT", default_prefix="GOVSET", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        evt_id = uuid.uuid4()

        try:
            with transaction.atomic():
                settlement = GovSchemeSettlement.objects.create(
                    settlement_number=set_num,
                    hospital=actor.hospital,
                    claim=locked,
                    invoice=invoice,
                    scheme_info=locked.scheme_info,
                    approved_amount_snapshot=locked.approved_amount,
                    settled_amount=settled_amt,
                    tds_or_deduction_amount=tds_amt,
                    disallowed_amount=dis_amt,
                    patient_contribution_amount=locked.patient_contribution_amount,
                    treasury_payment_reference=data["treasury_payment_reference"].strip(),
                    settlement_date=data["settlement_date"],
                    finance_posting_status=GovSettlementFinancePostingStatus.PENDING_FR_FIN_POSTING,
                    outbox_event_id=evt_id,
                    settled_by=actor.user,
                    notes=(data.get("notes") or "").strip(),
                )
            reconcile_invoice_settlement_balance(invoice=invoice)
        except IntegrityError as exc:
            if _is_constraint(exc, "claim_id", "gov_settlements_claim_id_key"):
                raise NextCareApiError(
                    code="DUPLICATE_CLAIM_SETTLEMENT",
                    message="This scheme claim has already been settled.",
                    status_code=409,
                ) from exc
            raise

        beneficiary.annual_utilized_amount = (
            beneficiary.annual_utilized_amount + settled_amt + tds_amt
        ).quantize(Decimal("0.01"))
        beneficiary.version += 1
        beneficiary.save(update_fields=["annual_utilized_amount", "version", "updated_at"])

        prev_status = locked.status
        locked.settled_amount = settled_amt
        locked.disallowed_amount = (locked.disallowed_amount + dis_amt).quantize(Decimal("0.01"))
        locked.receivable_amount = Decimal("0.00")
        locked.status = GovClaimStatus.SETTLED
        locked.settled_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        sync_ipd_admission_preauth(
            admission_id=locked.admission_id,
            payer_category=rule.payer_category if rule else "GOVT_SCHEME",
            preauth_reference=locked.portal_claim_reference or locked.claim_number,
            preauth_status=InsurancePreauthStatus.SETTLED,
        )
        _append_gov_claim_history(
            claim=locked,
            from_status=prev_status,
            to_status=locked.status,
            event_type="settled",
            actor_user=actor.user,
            notes=f"Settlement {settlement.settlement_number} Ref={settlement.treasury_payment_reference}",
            occurred_at=now,
        )

        fin_payload = build_gov_finance_settlement_payload(
            event_id=evt_id,
            claim=locked,
            settlement=settlement,
            correlation_id=corr_id,
            occurred_at_iso=now.isoformat(),
        )
        _emit_gov_outbox(
            event_type="gov.claim.settled.v1",
            aggregate_type="GovSchemeSettlement",
            aggregate_id=settlement.id,
            payload=fin_payload,
            correlation_id=corr_id,
            occurred_at=now,
            event_id=evt_id,
        )
        _emit_gov_outbox(
            event_type="gov.receivable.recognized.v1",
            aggregate_type="GovSchemeSettlement",
            aggregate_id=settlement.id,
            payload={**fin_payload, "event_id": str(uuid.uuid4())},
            correlation_id=corr_id,
            occurred_at=now,
        )
        _emit_gov_outbox(
            event_type="gov.invoice_reconciliation_requested.v1",
            aggregate_type="GovSchemeSettlement",
            aggregate_id=settlement.id,
            payload={**fin_payload, "event_id": str(uuid.uuid4())},
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="gov.claim.settled",
            module_code="FR-GOV",
            resource_type="GovSchemeSettlement",
            resource_id=settlement.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "claim_number": locked.claim_number,
                "settled_amount": str(settled_amt),
                "invoice_id": str(invoice.id),
            },
        )
        _try_notify_gov_scoped(
            workspace_slug="finance",
            event_type="gov.claim_settled",
            event_key=f"gov-set-{settlement.id}",
            title=f"Scheme Claim Settled {locked.claim_number}",
            message=f"Treasury settlement {settlement.settlement_number} recorded against invoice {invoice.invoice_number}.",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-10", "R-11"),
        )
        transaction.on_commit(
            lambda sid=settlement.id, cid_val=locked.id, clm_ver=locked.version, post_st=settlement.finance_posting_status, crid=corr_id, ts=now: (
                _safe_emit_gov_realtime(
                    event_type="gov.settlement.recorded",
                    resource_type="gov_settlement",
                    resource_id=sid,
                    version=clm_ver,
                    status_value=post_st,
                    correlation_id=crid,
                    occurred_at=ts,
                ),
                _safe_emit_gov_realtime(
                    event_type="gov.claim.updated",
                    resource_type="gov_claim",
                    resource_id=cid_val,
                    version=clm_ver,
                    status_value=GovClaimStatus.SETTLED,
                    correlation_id=crid,
                    occurred_at=ts,
                ),
            )
        )
        return 201, {"settlement_id": str(settlement.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-GOV:claim:settle:{claim.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return GovSchemeSettlement.objects.get(id=body["settlement_id"]), replayed


def reconcile_gov_claim_against_invoice(request, claim_id_raw: str) -> dict[str, Any]:
    from apps.insurance.contracts import report_balances

    claim = get_gov_claim_detail(request, claim_id_raw)
    outstanding = report_balances([claim])[claim.pk]
    invoice = claim.invoice
    zero = Decimal("0.00")

    net_patient_paid = net_patient_collections(invoice)
    contrib_pending = max(
        Decimal("0.00"),
        (claim.patient_contribution_amount - claim.contribution_collected_amount).quantize(
            Decimal("0.01")
        ),
    )
    try:
        settlement = claim.settlement
    except GovSchemeSettlement.DoesNotExist:
        settlement = None
    credited = settled_invoice_credit(invoice_id=invoice.id)
    collectible_amount = collectible(invoice)
    residual_balance = (collectible_amount - net_patient_paid - credited).quantize(Decimal("0.01"))

    if residual_balance < zero or residual_balance != invoice.balance_due:
        rec_status = "balance_mismatch"
    elif claim.status == GovClaimStatus.SETTLED and contrib_pending == Decimal("0.00"):
        rec_status = (
            "reconciled"
            if residual_balance == Decimal("0.00")
            else "shortfall_or_pending_bil_adjustment"
        )
    elif contrib_pending > Decimal("0.00"):
        rec_status = "contribution_pending"
    elif outstanding > Decimal("0.00"):
        rec_status = "scheme_receivable_pending"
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
        "invoice_balance_due": str(invoice.balance_due),
        "net_patient_payments": str(net_patient_paid),
        "patient_contribution_amount": str(claim.patient_contribution_amount),
        "contribution_collected_amount": str(claim.contribution_collected_amount),
        "contribution_outstanding": str(contrib_pending),
        "approved_amount": str(claim.approved_amount),
        "settled_amount": str(claim.settled_amount),
        "tds_or_deduction_amount": (
            str(settlement.tds_or_deduction_amount) if settlement else "0.00"
        ),
        "disallowed_amount": str(claim.disallowed_amount),
        "scheme_receivable_outstanding": str(outstanding),
        "residual_unreconciled_balance": str(residual_balance),
        "reconciliation_status": rec_status,
    }


def list_scheme_utilization_report(request) -> list[dict[str, Any]]:
    actor = resolve_gov_actor_context(
        request,
        required_permissions=[("FR-GOV", "report", PermissionAction.VIEW)],
        audit_resource_type="GovSchemeClaim",
    )
    if actor.role_code == "R-14":
        raise PermissionDenied("Scheme utilization reporting is restricted to staff roles.")

    def date_filter(queryset, field_name: str):
        from_raw = (request.query_params.get("created_from") or "").strip()
        to_raw = (request.query_params.get("created_to") or "").strip()
        if from_raw:
            parsed_from = parse_date(from_raw)
            if parsed_from is None:
                raise NextCareApiError(
                    code="VALIDATION_ERROR", message="created_from must be an ISO date.", status_code=400
                )
            queryset = queryset.filter(**{f"{field_name}__date__gte": parsed_from})
        if to_raw:
            parsed_to = parse_date(to_raw)
            if parsed_to is None:
                raise NextCareApiError(
                    code="VALIDATION_ERROR", message="created_to must be an ISO date.", status_code=400
                )
            queryset = queryset.filter(**{f"{field_name}__date__lte": parsed_to})
        if from_raw and to_raw and parsed_from > parsed_to:
            raise NextCareApiError(
                code="VALIDATION_ERROR", message="created_from must be on or before created_to.", status_code=400
            )
        return queryset

    scheme_id = (request.query_params.get("scheme_info_id") or "").strip()
    rules = GovSchemeRuleConfig.objects.select_related("scheme_info").filter(hospital=actor.hospital)
    if scheme_id:
        parsed_scheme_id = parse_uuid_or_404(scheme_id, "GovernmentSchemeInfo")
        rules = rules.filter(scheme_info_id=parsed_scheme_id)
    claims = GovSchemeClaim.objects.select_related("scheme_info").filter(hospital=actor.hospital)
    beneficiaries = GovBeneficiaryEnrollment.objects.filter(hospital=actor.hospital)
    authorizations = GovSchemeAuthorization.objects.filter(hospital=actor.hospital)
    packages = GovTreatmentPackage.objects.filter(hospital=actor.hospital)
    if scheme_id:
        claims = claims.filter(scheme_info_id=parsed_scheme_id)
        beneficiaries = beneficiaries.filter(scheme_info_id=parsed_scheme_id)
        authorizations = authorizations.filter(scheme_info_id=parsed_scheme_id)
        packages = packages.filter(scheme_info_id=parsed_scheme_id)
    claims = date_filter(claims, "created_at")
    beneficiaries = date_filter(beneficiaries, "created_at")
    authorizations = date_filter(authorizations, "created_at")
    packages = date_filter(packages, "created_at")

    zero = Decimal("0.00")
    rows: dict[uuid.UUID, dict[str, Any]] = {}

    def ensure_row(scheme_info_id, scheme_code, scheme_name_en):
        return rows.setdefault(
            scheme_info_id,
            {
                "scheme_info_id": str(scheme_info_id),
                "scheme_code": scheme_code,
                "scheme_name_en": scheme_name_en,
                "is_active": None,
                "beneficiary_count": 0,
                "beneficiary_status_counts": {},
                "package_count": 0,
                "authorization_count": 0,
                "authorization_status_counts": {},
                "claim_count": 0,
                "claim_status_counts": {},
                "total_claimed_amount": zero,
                "total_approved_amount": zero,
                "total_settled_amount": zero,
                "total_receivable_outstanding": zero,
                "total_patient_contribution_assessed": zero,
                "total_patient_contribution_collected": zero,
            },
        )

    for rule in rules.order_by("scheme_info__scheme_code"):
        scheme = rule.scheme_info
        rows[scheme.id] = {
            "scheme_info_id": str(scheme.id),
            "scheme_code": scheme.scheme_code,
            "scheme_name_en": scheme.name_en,
            "is_active": rule.is_active,
            "beneficiary_count": 0,
            "beneficiary_status_counts": {},
            "package_count": 0,
            "authorization_count": 0,
            "authorization_status_counts": {},
            "claim_count": 0,
            "claim_status_counts": {},
            "total_claimed_amount": zero,
            "total_approved_amount": zero,
            "total_settled_amount": zero,
            "total_receivable_outstanding": zero,
            "total_patient_contribution_assessed": zero,
            "total_patient_contribution_collected": zero,
        }

    for beneficiary in beneficiaries.select_related("scheme_info"):
        row = ensure_row(beneficiary.scheme_info_id, beneficiary.scheme_info.scheme_code, beneficiary.scheme_info.name_en)
        row["beneficiary_count"] += 1
        status = beneficiary.verification_status
        row["beneficiary_status_counts"][status] = row["beneficiary_status_counts"].get(status, 0) + 1

    for package in packages.select_related("scheme_info").only("scheme_info_id", "scheme_info__scheme_code", "scheme_info__name_en"):
        row = ensure_row(package.scheme_info_id, package.scheme_info.scheme_code, package.scheme_info.name_en)
        row["package_count"] += 1

    for authorization in authorizations.select_related("scheme_info"):
        row = ensure_row(authorization.scheme_info_id, authorization.scheme_info.scheme_code, authorization.scheme_info.name_en)
        row["authorization_count"] += 1
        status = authorization.status
        row["authorization_status_counts"][status] = row["authorization_status_counts"].get(status, 0) + 1

    from apps.insurance.contracts import report_balances

    claims = claims.select_related("scheme_info")
    corrected = report_balances(claims)
    for claim in claims:
        row = ensure_row(claim.scheme_info_id, claim.scheme_info.scheme_code, claim.scheme_info.name_en)
        row["claim_count"] += 1
        status = claim.status
        row["claim_status_counts"][status] = row["claim_status_counts"].get(status, 0) + 1
        row["total_claimed_amount"] += claim.claimed_amount
        row["total_approved_amount"] += claim.approved_amount
        row["total_settled_amount"] += claim.settled_amount
        row["total_receivable_outstanding"] += corrected[claim.pk]
        row["total_patient_contribution_assessed"] += claim.patient_contribution_amount
        row["total_patient_contribution_collected"] += claim.contribution_collected_amount

    amount_fields = (
        "total_claimed_amount",
        "total_approved_amount",
        "total_settled_amount",
        "total_receivable_outstanding",
        "total_patient_contribution_assessed",
        "total_patient_contribution_collected",
    )
    result = []
    for row in rows.values():
        row["total_claims"] = row["claim_count"]
        # Retain the previous response key as the assessed contribution amount.
        row["total_patient_contribution"] = row["total_patient_contribution_assessed"]
        for field_name in amount_fields:
            row[field_name] = str(row[field_name].quantize(Decimal("0.01")))
        row["total_patient_contribution"] = str(
            row["total_patient_contribution_assessed"]
        )
        row["settlement_amount_semantics"] = "recorded_settlement_advice_not_bank_receipt"
        row["eligibility_semantics"] = "status_counts_include_local_and_external_states_without_inference"
        result.append(row)
    return sorted(result, key=lambda row: row["scheme_code"])



@transaction.atomic
def transition_scheme_lifecycle(
    request, scheme_id: str, action_name: str, reason: str = ""
) -> GovSchemeRuleConfig:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "scheme_rule", PermissionAction.CONFIGURE)]
    )
    scheme_uuid = parse_uuid_or_404(scheme_id, "GovernmentScheme")
    obj = (
        GovSchemeRuleConfig.objects.select_for_update()
        .select_related("scheme_info")
        .filter(id=scheme_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Scheme configuration not found.", status_code=404
        )
    if action_name not in {"activate", "suspend", "retire"}:
        raise NextCareApiError(
            code="INVALID_LIFECYCLE_ACTION",
            message="Supported scheme lifecycle actions are activate, suspend, and retire.",
            status_code=400,
        )
    meta = dict(obj.rules_metadata or {})
    if meta.get("lifecycle_state") == "retired" and action_name != "activate":
        raise NextCareApiError(
            code="SCHEME_RETIRED",
            message="Retired scheme configuration cannot be suspended.",
            status_code=409,
        )
    before_active = obj.is_active
    obj.is_active = action_name == "activate"
    meta["lifecycle_state"] = (
        "active" if action_name == "activate" else ("suspended" if action_name == "suspend" else "retired")
    )
    if reason:
        meta["lifecycle_reason"] = reason
    obj.rules_metadata = meta
    obj.version = (obj.version or 1) + 1
    obj.updated_by = actor.user
    obj.save(update_fields=["is_active", "rules_metadata", "version", "updated_by", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action=f"gov.scheme.{action_name}",
        module_code="FR-GOV",
        resource_type="GovSchemeRuleConfig",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot={"is_active": before_active},
        after_snapshot={"is_active": obj.is_active, "lifecycle_state": meta["lifecycle_state"], "version": obj.version},
        reason=reason,
    )
    return obj


@transaction.atomic
def update_treatment_package(
    request, package_id: str, data: dict[str, Any]
) -> GovTreatmentPackage:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "package", PermissionAction.CONFIGURE)]
    )
    pkg_uuid = parse_uuid_or_404(package_id, "GovTreatmentPackage")
    obj = (
        GovTreatmentPackage.objects.select_for_update(of=("self",))
        .select_related("scheme_info", "linked_service")
        .filter(id=pkg_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Treatment package not found.", status_code=404
        )
    before = {
        "approved_package_rate": str(obj.approved_package_rate),
        "is_active": obj.is_active,
    }
    for field in (
        "package_name_en",
        "package_name_te",
        "procedure_category",
        "approved_package_rate",
        "default_copay_amount",
        "expected_los_days",
        "preauth_mandatory",
        "is_active",
    ):
        if field in data:
            setattr(obj, field, data[field])
    obj.updated_by = actor.user
    obj.save()
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.package.updated",
        module_code="FR-GOV",
        resource_type="GovTreatmentPackage",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot=before,
        after_snapshot={"approved_package_rate": str(obj.approved_package_rate), "is_active": obj.is_active},
    )
    return obj


@transaction.atomic
def update_beneficiary_enrollment(
    request, beneficiary_id: str, data: dict[str, Any]
) -> GovBeneficiaryEnrollment:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "beneficiary", PermissionAction.UPDATE)]
    )
    ben_uuid = parse_uuid_or_404(beneficiary_id, "GovBeneficiaryEnrollment")
    obj = (
        GovBeneficiaryEnrollment.objects.select_for_update()
        .select_related("patient", "scheme_info")
        .filter(id=ben_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Beneficiary enrollment not found.", status_code=404
        )
    valid_from = data.get("valid_from", obj.valid_from)
    valid_to = data.get("valid_to", obj.valid_to)
    if valid_to < valid_from:
        raise NextCareApiError(
            code="INVALID_VALIDITY_RANGE",
            message="valid_to must be on or after valid_from.",
            status_code=400,
        )
    before = {
        "family_card_number": obj.family_card_number,
        "valid_from": str(obj.valid_from),
        "valid_to": str(obj.valid_to),
        "is_active": obj.is_active,
    }
    for field in (
        "family_card_number",
        "household_head_name",
        "beneficiary_category",
        "valid_from",
        "valid_to",
        "external_reference",
        "remarks",
        "is_active",
    ):
        if field in data:
            setattr(obj, field, data[field])
    obj.updated_by = actor.user
    obj.save()
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.beneficiary.updated",
        module_code="FR-GOV",
        resource_type="GovBeneficiaryEnrollment",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot=before,
        after_snapshot={
            "family_card_number": obj.family_card_number,
            "valid_from": str(obj.valid_from),
            "valid_to": str(obj.valid_to),
            "is_active": obj.is_active,
        },
    )
    return obj


@transaction.atomic
def resubmit_scheme_authorization(
    request, auth_id: str, data: dict[str, Any]
) -> GovSchemeAuthorization:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "authorization", PermissionAction.UPDATE)]
    )
    auth_uuid = parse_uuid_or_404(auth_id, "GovSchemeAuthorization")
    obj = (
        GovSchemeAuthorization.objects.select_for_update(of=("self",))
        .select_related("patient", "scheme_info", "beneficiary", "package")
        .filter(id=auth_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Authorization request not found.", status_code=404
        )
    if obj.status not in {GovAuthStatus.DRAFT, GovAuthStatus.QUERY_RAISED, GovAuthStatus.REJECTED}:
        raise NextCareApiError(
            code="INVALID_AUTHORIZATION_STATE",
            message="Only draft, query_raised, or rejected authorizations can be resubmitted.",
            status_code=409,
        )
    if "package_id" in data:
        pkg_id = data["package_id"]
        if pkg_id is None:
            obj.package = None
        else:
            pkg = GovTreatmentPackage.objects.filter(
                id=pkg_id, hospital=actor.hospital, scheme_info=obj.scheme_info, is_active=True
            ).first()
            if pkg is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Active treatment package not found.", status_code=404
                )
            obj.package = pkg
    if "requested_amount" in data:
        obj.requested_amount = data["requested_amount"]
    obj.clinical_justification = data["clinical_justification"]
    previous_status = obj.status
    obj.status = GovAuthStatus.SUBMITTED
    obj.submitted_at = timezone.now()
    obj.updated_by = actor.user
    obj.save()
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.authorization.resubmitted",
        module_code="FR-GOV",
        resource_type="GovSchemeAuthorization",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot={"status": previous_status},
        after_snapshot={"status": obj.status, "requested_amount": str(obj.requested_amount)},
    )
    return obj



def record_external_request_failure(
    request, *, beneficiary_id: str, error_code: str, error_message: str
) -> None:
    """Persist an auditable external portal attempt log even when gateway fails closed (GOV-023)."""
    from .models import (
        GovExternalRequestLog,
        GovExternalRequestStatus,
        GovExternalRequestType,
    )

    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "beneficiary", PermissionAction.APPROVE)]
    )
    ben_uuid = parse_uuid_or_404(beneficiary_id, "GovBeneficiaryEnrollment")
    ben = (
        GovBeneficiaryEnrollment.objects.select_related("patient")
        .filter(id=ben_uuid, hospital=actor.hospital)
        .first()
    )
    if ben is None:
        return
    existing = GovExternalRequestLog.objects.filter(
        hospital=actor.hospital,
        beneficiary=ben,
        request_type=GovExternalRequestType.ELIGIBILITY_VERIFY,
        status=GovExternalRequestStatus.FAILED_UNAVAILABLE,
    ).first()
    if existing:
        existing.attempt_count += 1
        existing.last_error_code = error_code
        existing.last_error_message = error_message
        existing.updated_by = actor.user
        existing.save(update_fields=["attempt_count", "last_error_code", "last_error_message", "updated_by", "last_attempted_at", "updated_at"])
        log_id = existing.id
    else:
        created = GovExternalRequestLog.objects.create(
            hospital=actor.hospital,
            patient=ben.patient,
            beneficiary=ben,
            request_type=GovExternalRequestType.ELIGIBILITY_VERIFY,
            external_reference_id=ben.external_reference,
            status=GovExternalRequestStatus.FAILED_UNAVAILABLE,
            attempt_count=1,
            last_error_code=error_code,
            last_error_message=error_message,
            requested_by=actor.user,
            created_by=actor.user,
            updated_by=actor.user,
        )
        log_id = created.id
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.external_request.failed_unavailable",
        module_code="FR-GOV",
        resource_type="GovExternalRequestLog",
        resource_id=log_id,
        outcome=AuditOutcome.FAILURE,
        reason=error_code,
    )


def list_external_requests_queryset(request):
    from .models import GovExternalRequestLog

    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "beneficiary", PermissionAction.VIEW)]
    )
    qs = GovExternalRequestLog.objects.select_related("patient", "beneficiary", "authorization").filter(
        hospital=actor.hospital
    )
    status_val = (request.query_params.get("status") or "").strip()
    if status_val:
        qs = qs.filter(status=status_val)
    return qs


@transaction.atomic
def reconcile_external_request_log(request, log_id: str, data: dict[str, Any]):
    from .models import GovExternalRequestLog, GovExternalRequestStatus

    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "beneficiary", PermissionAction.APPROVE)]
    )
    log_uuid = parse_uuid_or_404(log_id, "GovExternalRequestLog")
    obj = (
        GovExternalRequestLog.objects.select_for_update()
        .filter(id=log_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="External request log not found.", status_code=404
        )
    if data.get("external_reference_id"):
        obj.external_reference_id = data["external_reference_id"]
    obj.reconciliation_notes = data["reconciliation_notes"]
    obj.status = GovExternalRequestStatus.RECONCILED
    obj.reconciled_at = timezone.now()
    obj.updated_by = actor.user
    obj.save()
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.external_request.reconciled",
        module_code="FR-GOV",
        resource_type="GovExternalRequestLog",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"status": obj.status, "external_reference_id": obj.external_reference_id},
    )
    return obj


def list_gov_financial_transactions(request) -> list[dict[str, Any]]:
    """Return hospital-scoped scheme financial transaction & settlement tracking rows (GOV-025)."""
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "claim", PermissionAction.VIEW)]
    )
    qs = GovSchemeClaim.objects.select_related(
        "patient", "scheme_info", "invoice", "settlement"
    ).filter(hospital=actor.hospital)
    scheme_id = (request.query_params.get("scheme_info_id") or "").strip()
    if scheme_id:
        qs = qs.filter(scheme_info_id=parse_uuid_or_404(scheme_id, "GovernmentSchemeInfo"))
    status_val = (request.query_params.get("status") or "").strip()
    if status_val:
        qs = qs.filter(status=status_val)

    rows = []
    from apps.insurance.contracts import report_balances

    page = qs.order_by("-created_at")[:200]
    corrected = report_balances(page)
    for clm in page:
        settlement = getattr(clm, "settlement", None)
        fin_status = (
            settlement.finance_posting_status
            if settlement is not None
            else GovSettlementFinancePostingStatus.PENDING_FR_FIN_POSTING
        )
        exception_note = ""
        if settlement is not None and fin_status == GovSettlementFinancePostingStatus.PENDING_FR_FIN_POSTING:
            exception_note = "Finance GL posting pending approved FR-FIN mapping."
        elif corrected[clm.pk] > Decimal("0.00"):
            exception_note = "Unsettled scheme receivable outstanding."
        rows.append(
            {
                "claim_id": str(clm.id),
                "claim_number": clm.claim_number,
                "scheme_code": clm.scheme_info.scheme_code,
                "patient_uhid": clm.patient.uhid,
                "invoice_number": clm.invoice.invoice_number,
                "claim_status": clm.status,
                "claimed_amount": str(clm.claimed_amount),
                "approved_amount": str(clm.approved_amount),
                "patient_contribution_assessed": str(clm.patient_contribution_amount),
                "patient_contribution_collected": str(clm.contribution_collected_amount),
                "settled_amount": str(clm.settled_amount),
                "outstanding_receivable": str(corrected[clm.pk]),
                "settlement_reference": settlement.treasury_payment_reference if settlement else "",
                "settlement_date": str(settlement.settlement_date) if settlement else None,
                "finance_posting_status": fin_status,
                "reconciliation_exception": exception_note,
            }
        )
    return rows



def record_package_version_snapshot(
    package: GovTreatmentPackage, *, actor: User, reason: str = ""
) -> None:
    """Persist an immutable version snapshot whenever a package is created/updated/transitioned."""
    from .models import GovTreatmentPackageVersion

    GovTreatmentPackageVersion.objects.create(
        package=package,
        hospital=package.hospital,
        version_number=package.version,
        approved_package_rate=package.approved_package_rate,
        default_copay_amount=package.default_copay_amount,
        effective_from=package.effective_from,
        effective_to=package.effective_to,
        is_active=package.is_active,
        change_reason=reason,
        snapshot_json={
            "package_code": package.package_code,
            "package_name_en": package.package_name_en,
            "procedure_category": package.procedure_category,
            "approved_package_rate": str(package.approved_package_rate),
            "default_copay_amount": str(package.default_copay_amount),
            "effective_from": str(package.effective_from) if package.effective_from else None,
            "effective_to": str(package.effective_to) if package.effective_to else None,
            "is_active": package.is_active,
        },
        changed_by=actor,
        created_by=actor,
        updated_by=actor,
    )


@transaction.atomic
def transition_package_lifecycle(
    request, package_id: str, action_name: str, reason: str = ""
) -> GovTreatmentPackage:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "package", PermissionAction.CONFIGURE)]
    )
    if action_name not in {"activate", "retire"}:
        raise NextCareApiError(
            code="INVALID_PACKAGE_ACTION",
            message="Supported package actions are activate and retire.",
            status_code=400,
        )
    pkg_uuid = parse_uuid_or_404(package_id, "GovTreatmentPackage")
    obj = (
        GovTreatmentPackage.objects.select_for_update()
        .select_related("scheme_info", "linked_service")
        .filter(id=pkg_uuid, hospital=actor.hospital)
        .first()
    )
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Treatment package not found.", status_code=404
        )
    before_active = obj.is_active
    obj.is_active = action_name == "activate"
    obj.version = (obj.version or 1) + 1
    obj.updated_by = actor.user
    obj.save(update_fields=["is_active", "version", "updated_by", "updated_at"])
    record_package_version_snapshot(obj, actor=actor.user, reason=reason or f"package.{action_name}")
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action=f"gov.package.{action_name}",
        module_code="FR-GOV",
        resource_type="GovTreatmentPackage",
        resource_id=obj.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot={"is_active": before_active},
        after_snapshot={"is_active": obj.is_active, "version": obj.version},
        reason=reason,
    )
    return obj


@transaction.atomic
def verify_gov_claim_document(
    request, claim_id: str, doc_id: str, data: dict[str, Any]
) -> GovClaimDocument:
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "claim_document", PermissionAction.APPROVE)]
    )
    claim_uuid = parse_uuid_or_404(claim_id, "GovSchemeClaim")
    doc_uuid = parse_uuid_or_404(doc_id, "GovClaimDocument")
    doc = (
        GovClaimDocument.objects.select_for_update()
        .filter(id=doc_uuid, claim_id=claim_uuid, hospital=actor.hospital)
        .first()
    )
    if doc is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Claim document not found.", status_code=404
        )
    before_status = doc.verification_status
    doc.verification_status = data["verification_status"]
    doc.verification_notes = data.get("verification_notes", "")
    doc.verified_by = actor.user
    doc.verified_at = timezone.now()
    doc.updated_by = actor.user
    doc.save(
        update_fields=[
            "verification_status",
            "verification_notes",
            "verified_by",
            "verified_at",
            "updated_by",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.claim_document.verified",
        module_code="FR-GOV",
        resource_type="GovClaimDocument",
        resource_id=doc.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot={"verification_status": before_status},
        after_snapshot={"verification_status": doc.verification_status},
        reason=doc.verification_notes,
    )
    return doc


@transaction.atomic
def reverse_gov_claim_settlement(
    request, claim_id: str, reversal_reason: str
) -> GovSchemeSettlement:
    """Auditable reversal of a scheme settlement advice without silent overwrite (GOV-012)."""
    actor = resolve_gov_actor_context(
        request, required_permissions=[("FR-GOV", "settlement", PermissionAction.APPROVE)]
    )
    claim_uuid = parse_uuid_or_404(claim_id, "GovSchemeClaim")
    claim = (
        GovSchemeClaim.objects.select_for_update()
        .select_related("settlement")
        .filter(id=claim_uuid, hospital=actor.hospital)
        .first()
    )
    if claim is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Scheme claim not found.", status_code=404
        )
    settlement = getattr(claim, "settlement", None)
    if settlement is None:
        raise NextCareApiError(
            code="SETTLEMENT_NOT_FOUND", message="No settlement record exists on this claim.", status_code=404
        )
    if settlement.is_reversed:
        raise NextCareApiError(
            code="SETTLEMENT_ALREADY_REVERSED", message="Settlement has already been reversed.", status_code=409
        )
    before = {
        "settled_amount": str(claim.settled_amount),
        "receivable_amount": str(claim.receivable_amount),
        "status": claim.status,
    }
    settlement.is_reversed = True
    settlement.reversal_reason = reversal_reason
    settlement.reversed_by = actor.user
    settlement.reversed_at = timezone.now()
    settlement.updated_by = actor.user
    settlement.save(
        update_fields=["is_reversed", "reversal_reason", "reversed_by", "reversed_at", "updated_by", "updated_at"]
    )
    previous_status = claim.status
    claim.settled_amount = Decimal("0.00")
    claim.disallowed_amount = Decimal("0.00")
    claim.receivable_amount = max(Decimal("0.00"), claim.approved_amount - claim.patient_contribution_amount)
    claim.status = GovClaimStatus.APPROVED
    claim.settled_at = None
    claim.version = (claim.version or 1) + 1
    claim.updated_by = actor.user
    claim.save()
    GovClaimStatusEvent.objects.create(
        claim=claim,
        from_status=previous_status,
        to_status=claim.status,
        event_type="settlement_reversed",
        actor=actor.user,
        notes=reversal_reason,
        snapshot_json=before,
        occurred_at=timezone.now(),
        created_by=actor.user,
        updated_by=actor.user,
    )
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="gov.settlement.reversed",
        module_code="FR-GOV",
        resource_type="GovSchemeSettlement",
        resource_id=settlement.id,
        outcome=AuditOutcome.SUCCESS,
        before_snapshot=before,
        after_snapshot={"is_reversed": True, "claim_status": claim.status},
        reason=reversal_reason,
    )
    return settlement
