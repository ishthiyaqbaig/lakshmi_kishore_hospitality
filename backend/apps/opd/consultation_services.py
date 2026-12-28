import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import DoctorProfile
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
from apps.iam.models import AccountState, PermissionAction
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch

from .models import (
    ACTIVE_ADMISSION_REC_STATUSES,
    AdmissionRecommendationStatus,
    CertificateStatus,
    Encounter,
    EncounterStatus,
    FollowUpPlanStatus,
    OpdAdmissionRecommendation,
    OpdFollowUpPlan,
    OpdMedicalCertificate,
    OpdReferral,
    ReferralStatus,
    ReferralType,
)
from .serializers import (
    OpdAdmissionRecommendationSerializer,
    OpdFollowUpPlanSerializer,
    OpdMedicalCertificateSerializer,
    OpdReferralSerializer,
)
from .services import (
    DEFAULT_OPD_READ_PERMISSIONS,
    DEFAULT_OPD_TRANSITION_PERMISSIONS,
    IST_ZONE,
    _parse_encounter_uuid_or_404,
    authorize_doctor_encounter_access,
    resolve_active_r03_doctor_context,
)


@dataclass(frozen=True)
class OpdActionResult:
    status_code: int
    payload: Any


def list_referral_targets(request) -> dict[str, Any]:
    """Return active clinical departments and available doctors for internal referrals."""
    ctx = resolve_active_r03_doctor_context(
        request=request,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        audit_module_code="FR-OPD",
        audit_resource_type="OpdReferral",
    )
    hospital_id = ctx.doctor_profile.department.hospital_id
    depts = list(
        Department.objects.filter(
            hospital_id=hospital_id, is_active=True, is_clinical=True
        )
        .order_by("name")
        .values("id", "code", "name")
    )
    docs = (
        DoctorProfile.objects.filter(
            department__hospital_id=hospital_id,
            department__is_active=True,
            department__is_clinical=True,
            user__is_active=True,
            user__account_state=AccountState.ACTIVE,
        )
        .select_related("user", "department", "specialization")
        .order_by("user__first_name", "user__last_name")
    )
    return {
        "departments": [
            {"id": str(d["id"]), "code": d["code"], "name": d["name"]} for d in depts
        ],
        "doctors": [
            {
                "id": str(doc.id),
                "display_name": doc.display_name,
                "department_id": str(doc.department_id),
                "department_code": doc.department.code,
                "department_name": doc.department.name,
                "specialization_name": doc.specialization.name if doc.specialization_id else None,
            }
            for doc in docs
        ],
    }


def _deny_cross_hospital_target(request, ctx, *, resource_type: str, resource_id) -> None:
    record_audit_event(
        request=request,
        actor_user=ctx.user,
        actor_role_code=ctx.role_code,
        action="auth.permission_denied",
        module_code="FR-OPD",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.DENIED,
        reason="cross_hospital_clinical_target",
    )
    raise PermissionDenied("Cross-hospital OPD clinical actions are not permitted.")


def _get_authorized_encounter_for_action(
    request,
    encounter_id_raw: str,
    *,
    required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
    resource_type: str = "Encounter",
    require_in_progress: bool = False,
    allow_completed: bool = False,
):
    enc_uuid = _parse_encounter_uuid_or_404(encounter_id_raw, "Encounter")
    encounter = (
        Encounter.objects.select_related(
            "patient",
            "patient__hospital",
            "doctor",
            "doctor__user",
            "department",
            "follow_up_plan",
            "follow_up_plan__follow_up_department",
        )
        .filter(id=enc_uuid)
        .first()
    )
    if encounter is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Encounter was not found.",
            status_code=404,
        )
    ctx = authorize_doctor_encounter_access(
        encounter,
        request=request,
        required_permissions=required_permissions,
        audit_module_code="FR-OPD",
        record_denial_audit=True,
    )
    if require_in_progress and encounter.status != EncounterStatus.IN_PROGRESS:
        raise NextCareApiError(
            code="INVALID_ENCOUNTER_STATE",
            message="Consultation must be started (in_progress) before issuing clinical referrals, admission advice, or certificates.",
            status_code=409,
        )
    if not allow_completed and encounter.status == EncounterStatus.COMPLETED:
        raise NextCareApiError(
            code="INVALID_ENCOUNTER_STATE",
            message="Completed encounter cannot be modified.",
            status_code=409,
        )
    return encounter, ctx


def list_encounter_referrals(request, encounter_id_raw: str):
    encounter, _ = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        allow_completed=True,
    )
    return (
        OpdReferral.objects.filter(encounter=encounter)
        .select_related(
            "encounter",
            "patient",
            "referring_doctor",
            "referring_doctor__user",
            "referring_department",
            "target_department",
            "target_doctor",
            "target_doctor__user",
        )
        .order_by("-created_at", "id")
    )


def list_doctor_referrals(request, *, direction: str = "all"):
    ctx = resolve_active_r03_doctor_context(
        request=request,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        audit_module_code="FR-OPD",
        audit_resource_type="OpdReferral",
    )
    qs = OpdReferral.objects.select_related(
        "encounter",
        "patient",
        "referring_doctor",
        "referring_doctor__user",
        "referring_department",
        "target_department",
        "target_doctor",
        "target_doctor__user",
    )
    if direction == "outgoing":
        return qs.filter(referring_doctor=ctx.doctor_profile)
    if direction == "incoming":
        return qs.filter(
            Q(target_doctor=ctx.doctor_profile)
            | Q(target_doctor__isnull=True, target_department_id=ctx.department_id)
        )
    return qs.filter(
        Q(referring_doctor=ctx.doctor_profile)
        | Q(target_doctor=ctx.doctor_profile)
        | Q(target_doctor__isnull=True, target_department_id=ctx.department_id)
    )


def create_opd_referral(
    request,
    encounter_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> OpdActionResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    encounter, ctx = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
        require_in_progress=True,
    )

    ref_type = validated_data["referral_type"]
    target_dept_id = validated_data.get("target_department_id")
    target_doc_id = validated_data.get("target_doctor_id")
    ext_spec = (validated_data.get("external_specialist_name") or "").strip()
    ext_fac = (validated_data.get("external_facility_name") or "").strip()
    reason = validated_data["reason"].strip()
    clinical_summary = (validated_data.get("clinical_summary") or "").strip()
    urgency = validated_data["urgency"]

    # Reject cross-hospital targets before acquiring a lease or entering the
    # mutation transaction so the security-denial audit survives the rejection.
    if ref_type != ReferralType.EXTERNAL:
        if target_doc_id is not None:
            preflight_doctor = DoctorProfile.objects.select_related("department").filter(
                id=target_doc_id
            ).first()
            if (
                preflight_doctor is not None
                and preflight_doctor.department.hospital_id
                != encounter.department.hospital_id
            ):
                _deny_cross_hospital_target(
                    request,
                    ctx,
                    resource_type="OpdReferral",
                    resource_id=preflight_doctor.id,
                )
        elif target_dept_id is not None:
            preflight_department = Department.objects.filter(id=target_dept_id).first()
            if (
                preflight_department is not None
                and preflight_department.hospital_id != encounter.department.hospital_id
            ):
                _deny_cross_hospital_target(
                    request,
                    ctx,
                    resource_type="OpdReferral",
                    resource_id=preflight_department.id,
                )

    req_hash = compute_request_sha256(
        {
            "encounter_id": str(encounter.id),
            "referral_type": ref_type,
            "target_department_id": str(target_dept_id) if target_dept_id else None,
            "target_doctor_id": str(target_doc_id) if target_doc_id else None,
            "external_specialist_name": ext_spec,
            "external_facility_name": ext_fac,
            "urgency": urgency,
            "reason": reason,
            "clinical_summary": clinical_summary,
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-OPD:referral:{encounter.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=req_hash,
    )
    if lease.outcome == "replay":
        return OpdActionResult(status_code=200, payload=lease.cached_body or {})

    try:
        with transaction.atomic():
            locked_enc = Encounter.objects.select_for_update().get(id=encounter.id)
            if locked_enc.status != EncounterStatus.IN_PROGRESS:
                raise NextCareApiError(
                    code="INVALID_ENCOUNTER_STATE",
                    message="Consultation must remain in_progress to issue referrals.",
                    status_code=409,
                )

            target_dept = None
            target_doc = None
            if ref_type == ReferralType.EXTERNAL:
                if not ext_spec and not ext_fac:
                    raise ValidationError(
                        {
                            "external_facility_name": [
                                "Specify external specialist name or external facility for external referrals."
                            ]
                        }
                    )
                target_dept_id = None
                target_doc_id = None
            else:
                if target_doc_id is not None:
                    target_doc = (
                        DoctorProfile.objects.select_related("user", "department")
                        .filter(id=target_doc_id)
                        .first()
                    )
                    if target_doc is None or not target_doc.user.is_active:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Target specialist profile was not found or is inactive.",
                            status_code=404,
                        )
                    if target_doc.department.hospital_id != locked_enc.department.hospital_id:
                        _deny_cross_hospital_target(
                            request,
                            ctx,
                            resource_type="OpdReferral",
                            resource_id=target_doc.id,
                        )
                    if target_doc.id == ctx.doctor_profile.id:
                        raise ValidationError(
                            {"target_doctor_id": ["Cannot refer patient to yourself."]}
                        )
                    if target_dept_id is not None and target_doc.department_id != target_dept_id:
                        raise ValidationError(
                            {
                                "target_doctor_id": [
                                    "Target doctor does not belong to selected target department."
                                ]
                            }
                        )
                    target_dept = target_doc.department
                elif target_dept_id is not None:
                    target_dept = Department.objects.filter(
                        id=target_dept_id, is_active=True, is_clinical=True
                    ).first()
                    if target_dept is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Target clinical department was not found or is inactive.",
                            status_code=404,
                        )
                    if target_dept.hospital_id != locked_enc.department.hospital_id:
                        _deny_cross_hospital_target(
                            request,
                            ctx,
                            resource_type="OpdReferral",
                            resource_id=target_dept.id,
                        )
                else:
                    raise ValidationError(
                        {
                            "target_department_id": [
                                "Target clinical department is required for internal referrals."
                            ]
                        }
                    )

            ref_number, _, _ = allocate_sequence_number(
                "OPD_REFERRAL", default_prefix="REF", default_padding=6
            )
            referral = OpdReferral.objects.create(
                referral_number=ref_number,
                encounter=locked_enc,
                patient=locked_enc.patient,
                referring_doctor=ctx.doctor_profile,
                referring_department=locked_enc.department,
                referral_type=ref_type,
                target_department=target_dept,
                target_doctor=target_doc,
                external_specialist_name=ext_spec,
                external_facility_name=ext_fac,
                urgency=urgency,
                reason=reason,
                clinical_summary=clinical_summary,
                status=ReferralStatus.ACTIVE,
                created_by=ctx.user,
            )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="opd.referral.created",
                module_code="FR-OPD",
                resource_type="OpdReferral",
                resource_id=referral.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "referral_number": referral.referral_number,
                    "encounter_id": str(locked_enc.id),
                    "referral_type": referral.referral_type,
                    "urgency": referral.urgency,
                    "status": referral.status,
                },
            )

            corr_id = getattr(request, "request_id", None) or uuid.uuid4()
            now = timezone.now()
            outbox_id = uuid.uuid4()
            IntegrationOutbox.objects.create(
                event_id=outbox_id,
                event_type="opd.referral.created.v1",
                schema_version=1,
                aggregate_type="OpdReferral",
                aggregate_id=referral.id,
                payload={
                    "event_id": str(outbox_id),
                    "referral_id": str(referral.id),
                    "referral_number": referral.referral_number,
                    "encounter_id": str(locked_enc.id),
                    "patient_id": str(locked_enc.patient_id),
                    "referral_type": referral.referral_type,
                    "target_department_id": str(target_dept.id) if target_dept else None,
                    "target_doctor_id": str(target_doc.id) if target_doc else None,
                    "urgency": referral.urgency,
                },
                occurred_at=now,
                available_at=now,
                correlation_id=corr_id,
            )

            if django_apps.is_installed("apps.notifications") and target_doc is not None:
                from apps.notifications.services import try_notify_users

                try_notify_users(
                    recipient_users=[target_doc.user],
                    event_type="opd.referral",
                    event_key=f"opd-ref-{referral.id}",
                    title=f"Specialist referral {referral.referral_number}",
                    message=f"OPD specialist referral received ({referral.urgency}).",
                    resource_type="opd_referral",
                    resource_id=referral.id,
                    module_code="FR-OPD",
                    workspace_slug="doctor",
                    department_id=target_doc.department_id,
                    priority="high" if urgency in ("urgent", "emergency") else "normal",
                    action_path="/portal/doctor",
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            payload = OpdReferralSerializer(
                OpdReferral.objects.select_related(
                    "encounter",
                    "patient",
                    "referring_doctor",
                    "referring_doctor__user",
                    "referring_department",
                    "target_department",
                    "target_doctor",
                    "target_doctor__user",
                ).get(id=referral.id)
            ).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=payload,
            )
            return OpdActionResult(status_code=201, payload=payload)
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def cancel_opd_referral(
    request, referral_id_raw: str, validated_data: dict[str, Any]
) -> OpdReferral:
    try:
        ref_uuid = uuid.UUID(str(referral_id_raw))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Referral was not found.", status_code=404
        ) from exc

    reason = validated_data["reason"].strip()
    if not reason:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})

    with transaction.atomic():
        referral = (
            OpdReferral.objects.select_for_update(of=("self",))
            .select_related("encounter", "encounter__patient", "encounter__doctor", "encounter__department")
            .filter(id=ref_uuid)
            .first()
        )
        if referral is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Referral was not found.", status_code=404
            )
        ctx = authorize_doctor_encounter_access(
            referral.encounter,
            request=request,
            required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
            audit_module_code="FR-OPD",
            record_denial_audit=True,
        )
        if referral.status != ReferralStatus.ACTIVE:
            raise NextCareApiError(
                code="INVALID_REFERRAL_STATE",
                message=f"Referral in status '{referral.status}' cannot be cancelled.",
                status_code=409,
            )
        referral.status = ReferralStatus.CANCELLED
        referral.cancel_reason = reason
        referral.cancelled_by = ctx.user
        referral.cancelled_at = timezone.now()
        referral.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="opd.referral.cancelled",
            module_code="FR-OPD",
            resource_type="OpdReferral",
            resource_id=referral.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": referral.status, "cancel_reason": reason},
        )
    return OpdReferral.objects.select_related(
        "encounter",
        "patient",
        "referring_doctor",
        "referring_doctor__user",
        "referring_department",
        "target_department",
        "target_doctor",
        "target_doctor__user",
    ).get(id=ref_uuid)


def acknowledge_opd_referral(
    request, referral_id_raw: str, validated_data: dict[str, Any]
) -> OpdReferral:
    try:
        ref_uuid = uuid.UUID(str(referral_id_raw))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Referral was not found.", status_code=404
        ) from exc

    ctx = resolve_active_r03_doctor_context(
        request=request,
        required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
        audit_module_code="FR-OPD",
        audit_resource_type="OpdReferral",
    )

    with transaction.atomic():
        referral = OpdReferral.objects.select_for_update().filter(id=ref_uuid).first()
        if referral is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Referral was not found.", status_code=404
            )
        if referral.referral_type == ReferralType.EXTERNAL:
            raise NextCareApiError(
                code="INVALID_REFERRAL_STATE",
                message="External referrals cannot be acknowledged internally.",
                status_code=409,
            )
        authorized = (
            (referral.target_doctor_id is not None and referral.target_doctor_id == ctx.doctor_profile.id)
            or (
                referral.target_doctor_id is None
                and referral.target_department_id == ctx.department_id
            )
        )
        if not authorized:
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="auth.permission_denied",
                module_code="FR-OPD",
                resource_type="OpdReferral",
                resource_id=referral.id,
                outcome=AuditOutcome.DENIED,
                reason="referral_target_mismatch",
            )
            raise PermissionDenied("Only the receiving specialist or target department may acknowledge this referral.")

        next_status = validated_data["status"]
        valid_prev = (
            (ReferralStatus.ACTIVE,)
            if next_status == ReferralStatus.ACCEPTED
            else (ReferralStatus.ACTIVE, ReferralStatus.ACCEPTED)
        )
        if referral.status not in valid_prev:
            raise NextCareApiError(
                code="INVALID_REFERRAL_STATE",
                message=f"Cannot transition referral from '{referral.status}' to '{next_status}'.",
                status_code=409,
            )

        referral.status = next_status
        referral.acknowledged_by = ctx.user
        referral.acknowledged_at = timezone.now()
        referral.acknowledgement_note = (validated_data.get("note") or "").strip()
        referral.save(
            update_fields=[
                "status",
                "acknowledged_by",
                "acknowledged_at",
                "acknowledgement_note",
                "updated_at",
            ]
        )
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action=f"opd.referral.{next_status}",
            module_code="FR-OPD",
            resource_type="OpdReferral",
            resource_id=referral.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": referral.status},
        )
    return OpdReferral.objects.select_related(
        "encounter",
        "patient",
        "referring_doctor",
        "referring_doctor__user",
        "referring_department",
        "target_department",
        "target_doctor",
        "target_doctor__user",
    ).get(id=ref_uuid)


def list_encounter_admission_recommendations(request, encounter_id_raw: str):
    encounter, _ = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        allow_completed=True,
    )
    return (
        OpdAdmissionRecommendation.objects.filter(encounter=encounter)
        .select_related(
            "encounter",
            "patient",
            "recommended_by_doctor",
            "recommended_by_doctor__user",
            "originating_department",
            "recommended_department",
        )
        .order_by("-created_at", "id")
    )


def create_admission_recommendation(
    request,
    encounter_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> OpdActionResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    encounter, ctx = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
        require_in_progress=True,
    )

    rec_dept_id = validated_data.get("recommended_department_id") or encounter.department_id
    preflight_department = Department.objects.filter(id=rec_dept_id).first()
    if (
        preflight_department is not None
        and preflight_department.hospital_id != encounter.department.hospital_id
    ):
        _deny_cross_hospital_target(
            request,
            ctx,
            resource_type="OpdAdmissionRecommendation",
            resource_id=preflight_department.id,
        )
    prov_diag = validated_data["provisional_diagnosis"].strip()
    clin_ind = validated_data["clinical_indication"].strip()
    adm_type = validated_data["admission_type"]
    ward_type = validated_data["preferred_ward_type"]
    est_los = validated_data.get("estimated_length_of_stay_days")
    isolation = bool(validated_data.get("isolation_required", False))

    req_hash = compute_request_sha256(
        {
            "encounter_id": str(encounter.id),
            "recommended_department_id": str(rec_dept_id),
            "admission_type": adm_type,
            "preferred_ward_type": ward_type,
            "provisional_diagnosis": prov_diag,
            "clinical_indication": clin_ind,
            "estimated_length_of_stay_days": est_los,
            "isolation_required": isolation,
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-OPD:admission_rec:{encounter.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=req_hash,
    )
    if lease.outcome == "replay":
        return OpdActionResult(status_code=200, payload=lease.cached_body or {})

    try:
        with transaction.atomic():
            locked_enc = Encounter.objects.select_for_update().get(id=encounter.id)
            if locked_enc.status != EncounterStatus.IN_PROGRESS:
                raise NextCareApiError(
                    code="INVALID_ENCOUNTER_STATE",
                    message="Consultation must be in_progress before recommending admission.",
                    status_code=409,
                )
            rec_dept = Department.objects.filter(
                id=rec_dept_id, is_active=True, is_clinical=True
            ).first()
            if rec_dept is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Recommended clinical department was not found or is inactive.",
                    status_code=404,
                )
            if rec_dept.hospital_id != locked_enc.department.hospital_id:
                _deny_cross_hospital_target(
                    request,
                    ctx,
                    resource_type="OpdAdmissionRecommendation",
                    resource_id=rec_dept.id,
                )
            if OpdAdmissionRecommendation.objects.filter(
                encounter=locked_enc, status__in=ACTIVE_ADMISSION_REC_STATUSES
            ).exists():
                raise NextCareApiError(
                    code="DUPLICATE_ACTIVE_ADMISSION_RECOMMENDATION",
                    message="An active admission recommendation already exists for this encounter.",
                    status_code=409,
                )

            rec_number, _, _ = allocate_sequence_number(
                "OPD_ADMISSION_REC", default_prefix="ADMREC", default_padding=6
            )
            try:
                with transaction.atomic():
                    adm_rec = OpdAdmissionRecommendation.objects.create(
                        recommendation_number=rec_number,
                        encounter=locked_enc,
                        patient=locked_enc.patient,
                        recommended_by_doctor=ctx.doctor_profile,
                        originating_department=locked_enc.department,
                        recommended_department=rec_dept,
                        admission_type=adm_type,
                        preferred_ward_type=ward_type,
                        provisional_diagnosis=prov_diag,
                        clinical_indication=clin_ind,
                        estimated_length_of_stay_days=est_los,
                        isolation_required=isolation,
                        status=AdmissionRecommendationStatus.RECOMMENDED,
                        created_by=ctx.user,
                    )
            except IntegrityError as exc:
                if "uq_opd_adm_rec_active_encounter" in str(exc):
                    raise NextCareApiError(
                        code="DUPLICATE_ACTIVE_ADMISSION_RECOMMENDATION",
                        message="An active admission recommendation already exists for this encounter.",
                        status_code=409,
                    ) from exc
                raise

            now = timezone.now()
            corr_id = getattr(request, "request_id", None) or uuid.uuid4()
            outbox_id = uuid.uuid4()
            IntegrationOutbox.objects.create(
                event_id=outbox_id,
                event_type="opd.admission_recommended.v1",
                schema_version=1,
                aggregate_type="OpdAdmissionRecommendation",
                aggregate_id=adm_rec.id,
                payload={
                    "event_id": str(outbox_id),
                    "recommendation_id": str(adm_rec.id),
                    "recommendation_number": adm_rec.recommendation_number,
                    "encounter_id": str(locked_enc.id),
                    "patient_id": str(locked_enc.patient_id),
                    "originating_department_id": str(locked_enc.department_id),
                    "recommended_department_id": str(rec_dept.id),
                    "admission_type": adm_rec.admission_type,
                    "preferred_ward_type": adm_rec.preferred_ward_type,
                    "isolation_required": adm_rec.isolation_required,
                },
                occurred_at=now,
                available_at=now,
                correlation_id=corr_id,
            )
            transaction.on_commit(lambda oid=outbox_id: schedule_outbox_dispatch(oid))

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="opd.admission_recommendation.created",
                module_code="FR-OPD",
                resource_type="OpdAdmissionRecommendation",
                resource_id=adm_rec.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "recommendation_number": adm_rec.recommendation_number,
                    "admission_type": adm_rec.admission_type,
                    "preferred_ward_type": adm_rec.preferred_ward_type,
                    "status": adm_rec.status,
                },
            )

            if django_apps.is_installed("apps.notifications"):
                from apps.notifications.services import try_notify_scoped_recipients

                try_notify_scoped_recipients(
                    workspace_slug="reception",
                    required_permission=("FR-QUE", "queue_token", PermissionAction.VIEW),
                    event_type="opd.admission_recommended",
                    event_key=f"opd-admrec-{adm_rec.id}",
                    title=f"Admission recommendation {adm_rec.recommendation_number}",
                    message=f"OPD inpatient admission recommended ({adm_rec.admission_type}, {adm_rec.preferred_ward_type}).",
                    resource_type="opd_admission_recommendation",
                    resource_id=adm_rec.id,
                    module_code="FR-OPD",
                    priority="high" if adm_type in ("urgent", "emergency") else "normal",
                    action_path="/portal/reception",
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            payload = OpdAdmissionRecommendationSerializer(
                OpdAdmissionRecommendation.objects.select_related(
                    "encounter",
                    "patient",
                    "recommended_by_doctor",
                    "recommended_by_doctor__user",
                    "originating_department",
                    "recommended_department",
                ).get(id=adm_rec.id)
            ).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=payload,
            )
            return OpdActionResult(status_code=201, payload=payload)
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def cancel_admission_recommendation(
    request, recommendation_id_raw: str, validated_data: dict[str, Any]
) -> OpdAdmissionRecommendation:
    try:
        rec_uuid = uuid.UUID(str(recommendation_id_raw))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Admission recommendation was not found.",
            status_code=404,
        ) from exc

    reason = validated_data["reason"].strip()
    if not reason:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})

    with transaction.atomic():
        adm_rec = (
            OpdAdmissionRecommendation.objects.select_for_update(of=("self",))
            .select_related("encounter", "encounter__patient", "encounter__doctor", "encounter__department")
            .filter(id=rec_uuid)
            .first()
        )
        if adm_rec is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Admission recommendation was not found.",
                status_code=404,
            )
        ctx = authorize_doctor_encounter_access(
            adm_rec.encounter,
            request=request,
            required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
            audit_module_code="FR-OPD",
            record_denial_audit=True,
        )
        if adm_rec.status != AdmissionRecommendationStatus.RECOMMENDED:
            raise NextCareApiError(
                code="INVALID_ADMISSION_RECOMMENDATION_STATE",
                message=f"Admission recommendation in status '{adm_rec.status}' cannot be cancelled.",
                status_code=409,
            )
        adm_rec.status = AdmissionRecommendationStatus.CANCELLED
        adm_rec.cancel_reason = reason
        adm_rec.cancelled_by = ctx.user
        adm_rec.cancelled_at = timezone.now()
        adm_rec.save(
            update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at", "updated_at"]
        )
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="opd.admission_recommendation.cancelled",
            module_code="FR-OPD",
            resource_type="OpdAdmissionRecommendation",
            resource_id=adm_rec.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": adm_rec.status, "cancel_reason": reason},
        )

    return OpdAdmissionRecommendation.objects.select_related(
        "encounter",
        "patient",
        "recommended_by_doctor",
        "recommended_by_doctor__user",
        "originating_department",
        "recommended_department",
    ).get(id=rec_uuid)


def list_encounter_certificates(request, encounter_id_raw: str):
    encounter, _ = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        allow_completed=True,
    )
    return (
        OpdMedicalCertificate.objects.filter(encounter=encounter)
        .select_related("encounter", "patient", "doctor", "department")
        .order_by("-issued_at", "id")
    )


def create_medical_certificate(
    request,
    encounter_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> OpdActionResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    encounter, ctx = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
        require_in_progress=True,
    )

    cert_type = validated_data["certificate_type"]
    valid_from = validated_data["valid_from"]
    valid_to = validated_data.get("valid_to")
    rest_days = validated_data.get("rest_days")
    fitness_status = (validated_data.get("fitness_status") or "").strip()
    remarks = validated_data["clinical_remarks"].strip()

    if valid_to is not None and valid_to < valid_from:
        raise ValidationError({"valid_to": ["valid_to must be on or after valid_from."]})
    if rest_days is None and valid_to is not None:
        rest_days = (valid_to - valid_from).days + 1
    elif valid_to is None and rest_days is not None:
        valid_to = valid_from + timedelta(days=rest_days - 1)

    req_hash = compute_request_sha256(
        {
            "encounter_id": str(encounter.id),
            "certificate_type": cert_type,
            "valid_from": valid_from.isoformat(),
            "valid_to": valid_to.isoformat() if valid_to else None,
            "rest_days": rest_days,
            "fitness_status": fitness_status,
            "clinical_remarks": remarks,
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-OPD:certificate:{encounter.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=req_hash,
    )
    if lease.outcome == "replay":
        return OpdActionResult(status_code=200, payload=lease.cached_body or {})

    try:
        with transaction.atomic():
            locked_enc = Encounter.objects.select_for_update().get(id=encounter.id)
            if locked_enc.status != EncounterStatus.IN_PROGRESS:
                raise NextCareApiError(
                    code="INVALID_ENCOUNTER_STATE",
                    message="Consultation must be in_progress to issue medical certificates.",
                    status_code=409,
                )

            cert_number, _, _ = allocate_sequence_number(
                "OPD_CERTIFICATE", default_prefix="CERT", default_padding=6
            )
            cert = OpdMedicalCertificate.objects.create(
                certificate_number=cert_number,
                encounter=locked_enc,
                patient=locked_enc.patient,
                doctor=ctx.doctor_profile,
                department=locked_enc.department,
                certificate_type=cert_type,
                valid_from=valid_from,
                valid_to=valid_to,
                rest_days=rest_days,
                fitness_status=fitness_status,
                clinical_remarks=remarks,
                status=CertificateStatus.ISSUED,
                doctor_name_snapshot=ctx.doctor_profile.display_name,
                doctor_registration_snapshot=ctx.doctor_profile.registration_number or "",
                department_name_snapshot=locked_enc.department.name,
                issued_at=timezone.now(),
                created_by=ctx.user,
            )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="opd.certificate.created",
                module_code="FR-OPD",
                resource_type="OpdMedicalCertificate",
                resource_id=cert.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "certificate_number": cert.certificate_number,
                    "certificate_type": cert.certificate_type,
                    "status": cert.status,
                },
            )
            payload = OpdMedicalCertificateSerializer(
                OpdMedicalCertificate.objects.select_related(
                    "encounter", "patient", "doctor", "department"
                ).get(id=cert.id)
            ).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=payload,
            )
            return OpdActionResult(status_code=201, payload=payload)
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def cancel_medical_certificate(
    request, certificate_id_raw: str, validated_data: dict[str, Any]
) -> OpdMedicalCertificate:
    try:
        cert_uuid = uuid.UUID(str(certificate_id_raw))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Medical certificate was not found.",
            status_code=404,
        ) from exc

    reason = validated_data["reason"].strip()
    if not reason:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})

    with transaction.atomic():
        cert = (
            OpdMedicalCertificate.objects.select_for_update(of=("self",))
            .select_related("encounter", "encounter__patient", "encounter__doctor", "encounter__department")
            .filter(id=cert_uuid)
            .first()
        )
        if cert is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Medical certificate was not found.",
                status_code=404,
            )
        ctx = authorize_doctor_encounter_access(
            cert.encounter,
            request=request,
            required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
            audit_module_code="FR-OPD",
            record_denial_audit=True,
        )
        if cert.status != CertificateStatus.ISSUED:
            raise NextCareApiError(
                code="INVALID_CERTIFICATE_STATE",
                message="Medical certificate is already cancelled.",
                status_code=409,
            )
        cert.status = CertificateStatus.CANCELLED
        cert.cancel_reason = reason
        cert.cancelled_by = ctx.user
        cert.cancelled_at = timezone.now()
        cert.save(update_fields=["status", "cancel_reason", "cancelled_by", "cancelled_at", "updated_at"])
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="opd.certificate.cancelled",
            module_code="FR-OPD",
            resource_type="OpdMedicalCertificate",
            resource_id=cert.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": cert.status, "cancel_reason": reason},
        )
    return OpdMedicalCertificate.objects.select_related(
        "encounter", "patient", "doctor", "department"
    ).get(id=cert_uuid)


def get_authorized_certificate_for_pdf(
    request, certificate_id_raw: str
) -> OpdMedicalCertificate:
    try:
        cert_uuid = uuid.UUID(str(certificate_id_raw))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Medical certificate was not found.",
            status_code=404,
        ) from exc

    cert = (
        OpdMedicalCertificate.objects.select_related(
            "encounter",
            "encounter__doctor",
            "encounter__department",
            "patient",
            "patient__hospital",
            "doctor",
            "department",
        )
        .filter(id=cert_uuid)
        .first()
    )
    if cert is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Medical certificate was not found.",
            status_code=404,
        )
    ctx = authorize_doctor_encounter_access(
        cert.encounter,
        request=request,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        audit_module_code="FR-OPD",
        record_denial_audit=True,
    )
    record_audit_event(
        request=request,
        actor_user=ctx.user,
        actor_role_code=ctx.role_code,
        action="opd.certificate_pdf.downloaded",
        module_code="FR-OPD",
        resource_type="OpdMedicalCertificate",
        resource_id=cert.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"certificate_number": cert.certificate_number, "status": cert.status},
    )
    return cert


def get_follow_up_plan(request, encounter_id_raw: str) -> dict[str, Any] | None:
    encounter, _ = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        allow_completed=True,
    )
    plan = (
        OpdFollowUpPlan.objects.filter(encounter=encounter)
        .select_related("follow_up_department")
        .first()
    )
    return OpdFollowUpPlanSerializer(plan).data if plan is not None else None


def upsert_follow_up_plan(
    request, encounter_id_raw: str, validated_data: dict[str, Any]
) -> OpdFollowUpPlan:
    encounter, ctx = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_TRANSITION_PERMISSIONS,
        allow_completed=False,
    )
    follow_up_date = validated_data["follow_up_date"]
    today_ist = timezone.now().astimezone(IST_ZONE).date()
    if follow_up_date < today_ist:
        raise ValidationError({"follow_up_date": ["Follow-up date cannot be in the past (IST)."]})

    fu_dept_id = validated_data.get("follow_up_department_id") or encounter.department_id
    fu_dept = Department.objects.filter(
        id=fu_dept_id, is_active=True, is_clinical=True
    ).first()
    if fu_dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Follow-up clinical department was not found or is inactive.",
            status_code=404,
        )
    if fu_dept.hospital_id != encounter.department.hospital_id:
        _deny_cross_hospital_target(
            request, ctx, resource_type="OpdFollowUpPlan", resource_id=fu_dept.id
        )
    instructions = validated_data["instructions"].strip()
    warning_signs = (validated_data.get("warning_signs") or "").strip()

    with transaction.atomic():
        locked_enc = Encounter.objects.select_for_update().get(id=encounter.id)
        if locked_enc.status == EncounterStatus.COMPLETED:
            raise NextCareApiError(
                code="INVALID_ENCOUNTER_STATE",
                message="Completed encounter cannot be modified.",
                status_code=409,
            )
        previous_plan = OpdFollowUpPlan.objects.filter(encounter=locked_enc).first()
        preserved_free_text = (locked_enc.follow_up or "").strip()
        if previous_plan:
            previous_summary = (
                f"{previous_plan.follow_up_date.isoformat()} "
                f"({previous_plan.follow_up_department.name}): {previous_plan.instructions}"
            )
            if preserved_free_text.startswith(previous_summary):
                preserved_free_text = preserved_free_text[len(previous_summary):].lstrip("\r\n ")
        plan, created = OpdFollowUpPlan.objects.update_or_create(
            encounter=locked_enc,
            defaults={
                "patient": locked_enc.patient,
                "doctor": ctx.doctor_profile,
                "department": locked_enc.department,
                "follow_up_date": follow_up_date,
                "follow_up_department": fu_dept,
                "instructions": instructions,
                "warning_signs": warning_signs,
                "status": FollowUpPlanStatus.SCHEDULED,
                "created_by": ctx.user,
                "updated_by": ctx.user,
            },
        )
        # Keep Encounter.follow_up readable for longitudinal displays
        summary_line = f"{follow_up_date.isoformat()} ({fu_dept.name}): {instructions}"
        if preserved_free_text:
            separator = "\n\n"
            max_summary_length = max(0, 4000 - len(preserved_free_text) - len(separator))
            if max_summary_length:
                locked_enc.follow_up = f"{summary_line[:max_summary_length]}{separator}{preserved_free_text}"
            else:
                locked_enc.follow_up = preserved_free_text[:4000]
        else:
            locked_enc.follow_up = summary_line[:4000]
        locked_enc.save(update_fields=["follow_up", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="opd.follow_up.created" if created else "opd.follow_up.updated",
            module_code="FR-OPD",
            resource_type="OpdFollowUpPlan",
            resource_id=plan.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "encounter_id": str(locked_enc.id),
                "follow_up_date": follow_up_date.isoformat(),
                "status": plan.status,
            },
        )
    return OpdFollowUpPlan.objects.select_related("follow_up_department").get(id=plan.id)


def get_authorized_encounter_for_summary_pdf(request, encounter_id_raw: str) -> Encounter:
    encounter, ctx = _get_authorized_encounter_for_action(
        request,
        encounter_id_raw,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        allow_completed=True,
    )
    record_audit_event(
        request=request,
        actor_user=ctx.user,
        actor_role_code=ctx.role_code,
        action="opd.consultation_summary_pdf.downloaded",
        module_code="FR-OPD",
        resource_type="Encounter",
        resource_id=encounter.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "encounter_number": encounter.encounter_number,
            "status": encounter.status,
        },
    )
    return encounter
