"""FR-POR Patient Portal Section 12/13 backend & integration test suite."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
)
from apps.appointments.models import Appointment, AppointmentStatus, BookingSource
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import Invoice, InvoiceStatus, InvoiceType
from apps.iam.management.commands.seed_demo import V4_PORTALS
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.ipd.models import Admission, AdmissionStatus, DischargeSummary, DischargeType
from apps.laboratory.models import (
    LabOrder,
    LabOrderItem,
    LabReport,
    LabReportStatus,
    LabReportVersion,
    LabTest,
    LabTestCategory,
)
from apps.notifications.models import Notification
from apps.opd.models import (
    CertificateStatus,
    Encounter,
    EncounterStatus,
    OpdFollowUpPlan,
    OpdMedicalCertificate,
)
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientAppointmentRescheduleRequest,
    PatientConsent,
    PatientGuardian,
    PatientPortalActivity,
    PatientPortalDelegation,
    PatientPortalFeedback,
    PatientType,
    PortalDelegationRelationship,
    PortalDelegationStatus,
    PortalDelegationVerificationStatus,
    PortalFeedbackCategory,
    RescheduleRequestStatus,
)
from apps.patients.portal_serializers import (
    PatientPortalConsultationsSerializer,
    PatientPortalDelegationCreateSerializer,
    PatientPortalDelegationRevokeSerializer,
    PatientPortalDelegationSerializer,
    PatientPortalDelegationVerifySerializer,
    PatientPortalDischargeSummarySerializer,
    PatientPortalFeedbackCreateSerializer,
    PatientPortalFeedbackSerializer,
    PatientPortalFollowUpReminderSerializer,
    PatientPortalOnlinePaymentSerializer,
    PatientPortalRefundCreateSerializer,
    PatientPortalRefundSerializer,
    PatientPortalRescheduleDecideSerializer,
    PatientPortalRescheduleRequestSerializer,
    PatientPortalRescheduleSubmitSerializer,
    PatientPortalResultRenewSerializer,
    PatientPortalResultStatusSerializer,
    PatientPortalSelfPatchSerializer,
)
from apps.payments.models import Payment, PaymentMethod, Refund, RefundStatus
from apps.radiology.models import (
    ImagingModality,
    ImagingOrder,
    ImagingOrderStatus,
    ImagingProcedure,
    ImagingReport,
    ImagingReportStatus,
    ImagingReportVersion,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")
PASSWORD = "synthetic-dev-password-only"


def _err_ctx(response) -> str:
    body = getattr(response, "data", None)
    if body is None:
        raw = getattr(response, "content", b"") or b""
        text = raw.decode("utf-8", errors="replace")[:400] if isinstance(raw, (bytes, bytearray)) else str(raw)[:400]
    else:
        text = json.dumps(body, default=str)[:400]
    return f"status={response.status_code} body={text}"


def _data(response):
    body = getattr(response, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(response)
    assert "meta" in body, _err_ctx(response)
    return body["data"]


def _future_ist_window(weekday_iso: int, hour: int, minute: int, *, week_offset: int = 1) -> tuple[datetime, datetime]:
    today = timezone.localdate()
    days_ahead = (weekday_iso - today.isoweekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    target_date = today + timedelta(days=days_ahead + (week_offset - 1) * 7)
    start_at = datetime(target_date.year, target_date.month, target_date.day, hour, minute, tzinfo=IST_ZONE)
    return start_at, start_at + timedelta(minutes=15)


def _grant_perm(role: Role, module_code: str, resource_code: str, action: str, scope_type: str = ScopeType.HOSPITAL):
    perm, _ = Permission.objects.get_or_create(
        module_code=module_code,
        resource_code=resource_code,
        action=action,
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=perm,
        scope_type=scope_type,
    )
    return perm


def _setup_por_env():
    fx = seed_appointment_fixtures()
    hospital = fx["hospital"]
    now = timezone.now()

    r05 = Role.objects.get(code="R-05")
    r14 = Role.objects.get(code="R-14")
    r11, _ = Role.objects.get_or_create(code="R-11", defaults={"name": "Accountant", "is_system_role": True})

    # Ensure FR-POR, FR-APT:approve, and FR-PAY permissions exist for isolated tests.
    for act in (
        PermissionAction.VIEW,
        PermissionAction.CREATE,
        PermissionAction.UPDATE,
        PermissionAction.CANCEL,
    ):
        _grant_perm(r14, "FR-POR", "own_records", act, ScopeType.HOSPITAL)
    _grant_perm(r05, "FR-POR", "delegation", PermissionAction.APPROVE, ScopeType.HOSPITAL)
    _grant_perm(r05, "FR-POR", "portal_access", PermissionAction.APPROVE, ScopeType.HOSPITAL)
    _grant_perm(r05, "FR-APT", "appointment", PermissionAction.APPROVE, ScopeType.HOSPITAL)
    _grant_perm(r11, "FR-PAY", "refund", PermissionAction.VIEW, ScopeType.HOSPITAL)
    _grant_perm(r11, "FR-PAY", "refund", PermissionAction.APPROVE, ScopeType.HOSPITAL)

    ws_pat = Workspace.objects.get(slug="patient")
    fin_portal = next(p for p in V4_PORTALS if p["slug"] == "finance")
    ws_fin, _ = Workspace.objects.get_or_create(
        slug="finance",
        defaults={
            "portal_index": fin_portal["index"],
            "name": fin_portal["name"],
            "audience": fin_portal["audience"],
            "accent_hex": fin_portal["accent"],
            "requires_grant": fin_portal["requires_grant"],
            "is_enabled": True,
        },
    )
    fin_dept, _ = Department.objects.get_or_create(
        code="FIN",
        defaults={"hospital": hospital, "name": "Finance", "is_clinical": False, "allows_appointments": False, "is_active": True},
    )

    patient_1: Patient = fx["patient_1"]
    patient_1.portal_user = fx["pat_user"]
    patient_1.identity_status = IdentityStatus.VERIFIED
    patient_1.mobile_primary = "9848012345"
    patient_1.save()

    patient_2: Patient = fx["patient_2"]
    patient_2.identity_status = IdentityStatus.VERIFIED
    patient_2.mobile_primary = "9848098765"
    patient_2.save()

    admin_actor = User.objects.filter(identity_type=IdentityType.STAFF).first() or fx["rec_user"]

    guardian_user = User.objects.create_user(
        username=f"guard_{uuid.uuid4().hex[:6]}",
        password=PASSWORD,
        first_name="Suresh",
        last_name="Devi",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    guardian_role = UserRole.objects.create(
        user=guardian_user,
        role=r14,
        department=None,
        valid_from=now,
        assigned_by=admin_actor,
        is_active=True,
    )
    guardian_grant = WorkspaceGrant.objects.create(
        user_role=guardian_role,
        workspace=ws_pat,
        valid_from=now,
        approved_by=admin_actor,
    )
    guardian_patient = Patient.objects.create(
        hospital=hospital,
        uhid=f"NC-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient_type=PatientType.REGULAR,
        first_name="Suresh",
        last_name="Devi",
        age_years_estimate=45,
        preferred_language="en",
        identity_status=IdentityStatus.VERIFIED,
        portal_user=guardian_user,
    )

    fin_user = User.objects.create_user(
        username=f"fin_{uuid.uuid4().hex[:6]}",
        password=PASSWORD,
        first_name="Anitha",
        last_name="Finance",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    fin_role = UserRole.objects.create(
        user=fin_user,
        role=r11,
        department=fin_dept,
        valid_from=now,
        assigned_by=admin_actor,
        is_active=True,
    )
    fin_grant = WorkspaceGrant.objects.create(
        user_role=fin_role,
        workspace=ws_fin,
        valid_from=now,
        approved_by=admin_actor,
    )

    def _client_for(user: User, grant: WorkspaceGrant) -> APIClient:
        cli = APIClient()
        _attach_session(cli, user, grant)
        return cli

    return {
        **fx,
        "patient_1": patient_1,
        "patient_2": patient_2,
        "guardian_user": guardian_user,
        "guardian_grant": guardian_grant,
        "guardian_patient": guardian_patient,
        "fin_user": fin_user,
        "fin_grant": fin_grant,
        "client_for": _client_for,
        "pat_client": _client_for(fx["pat_user"], fx["pat_grant"]),
        "guardian_client": _client_for(guardian_user, guardian_grant),
        "rec_client": _client_for(fx["rec_user"], fx["rec_grant"]),
        "fin_client": _client_for(fin_user, fin_grant),
    }


@pytest.mark.django_db
def test_por_models_non_deletable_constraints_serializers_and_self_profile():
    env = _setup_por_env()
    now = timezone.now()

    activity = PatientPortalActivity.objects.create(
        patient=env["patient_1"],
        user=env["pat_user"],
        last_active_at=now,
    )
    with pytest.raises(PermissionError):
        activity.delete()

    delegation = PatientPortalDelegation.objects.create(
        hospital=env["hospital"],
        patient=env["patient_2"],
        guardian_user=env["guardian_user"],
        relationship=PortalDelegationRelationship.PARENT,
        created_by=env["guardian_user"],
    )
    with pytest.raises(PermissionError):
        delegation.delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        PatientPortalDelegation.objects.create(
            hospital=env["hospital"],
            patient=env["patient_1"],
            guardian_user=env["guardian_user"],
            relationship=PortalDelegationRelationship.SPOUSE,
            status=PortalDelegationStatus.ACTIVE,
            verification_status=PortalDelegationVerificationStatus.PENDING,
            created_by=env["pat_user"],
        )

    start_at, end_at = _future_ist_window(1, 9, 0)
    appt = Appointment.objects.create(
        appointment_number=f"APT-{uuid.uuid4().hex[:8].upper()}",
        patient=env["patient_1"],
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        appointment_date=start_at.date(),
        start_at=start_at,
        end_at=end_at,
        status=AppointmentStatus.CONFIRMED,
        booking_source=BookingSource.PORTAL,
        booked_by=env["pat_user"],
    )
    resched = PatientAppointmentRescheduleRequest.objects.create(
        request_number=f"RREQ-{uuid.uuid4().hex[:8].upper()}",
        appointment=appt,
        patient=env["patient_1"],
        requested_doctor=env["doc_profile_1"],
        requested_department=env["opd_dept"],
        requested_start_at=start_at + timedelta(days=1),
        requested_end_at=end_at + timedelta(days=1),
        reason="Need morning slot tomorrow",
        requested_by=env["pat_user"],
    )
    with pytest.raises(PermissionError):
        resched.delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        PatientAppointmentRescheduleRequest.objects.create(
            request_number=f"RREQ-{uuid.uuid4().hex[:8].upper()}",
            appointment=appt,
            patient=env["patient_2"],
            requested_start_at=start_at + timedelta(days=2),
            requested_end_at=start_at + timedelta(days=2),
            reason="Invalid window",
            requested_by=env["pat_user"],
        )

    fb = PatientPortalFeedback.objects.create(
        feedback_number=f"PFBK-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        patient=env["patient_1"],
        rating=5,
        category=PortalFeedbackCategory.CONSULTATION,
        comments="Prompt triage",
        submitted_by=env["pat_user"],
    )
    with pytest.raises(PermissionError):
        fb.delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        PatientPortalFeedback.objects.create(
            feedback_number=f"PFBK-{uuid.uuid4().hex[:8].upper()}",
            hospital=env["hospital"],
            patient=env["patient_1"],
            rating=6,
            category=PortalFeedbackCategory.GENERAL,
            submitted_by=env["pat_user"],
        )

    # Evaluate every FR-POR serializer `.fields`
    for cls in (
        PatientPortalSelfPatchSerializer,
        PatientPortalDelegationCreateSerializer,
        PatientPortalDelegationVerifySerializer,
        PatientPortalDelegationRevokeSerializer,
        PatientPortalDelegationSerializer,
        PatientPortalRescheduleSubmitSerializer,
        PatientPortalRescheduleDecideSerializer,
        PatientPortalRescheduleRequestSerializer,
        PatientPortalRefundCreateSerializer,
        PatientPortalRefundSerializer,
        PatientPortalDischargeSummarySerializer,
        PatientPortalFeedbackCreateSerializer,
        PatientPortalFeedbackSerializer,
        PatientPortalResultRenewSerializer,
        PatientPortalResultStatusSerializer,
        PatientPortalOnlinePaymentSerializer,
        PatientPortalConsultationsSerializer,
        PatientPortalFollowUpReminderSerializer,
    ):
        assert len(cls().fields) > 0

    bad_ser = PatientPortalSelfPatchSerializer(data={"uhid": "HACKED"})
    assert not bad_ser.is_valid()
    ok_ser = PatientPortalSelfPatchSerializer(data={"preferred_language": "te", "pin_code": "500032"})
    assert ok_ser.is_valid(), ok_ser.errors

    pat_client = env["pat_client"]
    me_res = pat_client.get("/api/v1/patient/me/")
    assert me_res.status_code == 200, _err_ctx(me_res)
    me_data = _data(me_res)
    assert "portal_user" not in me_data
    assert me_data["inactivity_window_days"] >= 1
    assert me_data["result_access_expired"] is False

    bad_patch = pat_client.patch("/api/v1/patient/me/", {"uhid": "NC-TAMPER"}, format="json")
    assert bad_patch.status_code == 400, _err_ctx(bad_patch)

    good_patch = pat_client.patch(
        "/api/v1/patient/me/",
        {"preferred_language": "te", "district": "Hyderabad", "pin_code": "500032"},
        format="json",
    )
    assert good_patch.status_code == 200, _err_ctx(good_patch)
    patch_data = _data(good_patch)
    assert patch_data["preferred_language"] == "te"
    assert patch_data["district"] == "Hyderabad"
    assert patch_data["pin_code"] == "500032"
    assert "portal_user" not in patch_data


@pytest.mark.django_db
def test_patient_certificate_pdf_requires_issued_status_for_self_and_guardian():
    env = _setup_por_env()
    now = timezone.now()
    encounter = Encounter.objects.create(
        encounter_number=f"ENC-POR-CERT-{uuid.uuid4().hex[:8].upper()}",
        patient=env["patient_1"],
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )

    def create_certificate(patient: Patient, suffix: str) -> OpdMedicalCertificate:
        return OpdMedicalCertificate.objects.create(
            certificate_number=f"CERT-POR-{suffix}-{uuid.uuid4().hex[:6].upper()}",
            encounter=encounter,
            patient=patient,
            doctor=env["doc_profile_1"],
            department=env["opd_dept"],
            valid_from=timezone.localdate(),
            clinical_remarks="Synthetic certificate for Portal release test.",
            doctor_name_snapshot=env["doc_profile_1"].display_name,
            doctor_registration_snapshot=env["doc_profile_1"].registration_number,
            department_name_snapshot=env["opd_dept"].name,
            issued_at=now,
            created_by=env["doc_user_1"],
        )

    issued_certificate = create_certificate(env["patient_1"], "OWN")
    own_pdf = env["pat_client"].get(
        f"/api/v1/patient/certificates/{issued_certificate.id}/pdf/"
    )
    assert own_pdf.status_code == 200
    assert own_pdf["Content-Type"].startswith("application/pdf")
    assert own_pdf["Cache-Control"] == "private, no-store"
    assert own_pdf.content.startswith(b"%PDF-")

    other_patient_certificate = create_certificate(env["patient_2"], "OTHER")
    cross_patient_pdf = env["pat_client"].get(
        f"/api/v1/patient/certificates/{other_patient_certificate.id}/pdf/"
    )
    assert cross_patient_pdf.status_code == 403

    consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="clinical_records",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    PatientPortalDelegation.objects.create(
        hospital=env["hospital"],
        patient=env["patient_1"],
        guardian_user=env["guardian_user"],
        relationship=PortalDelegationRelationship.PARENT,
        verification_status=PortalDelegationVerificationStatus.VERIFIED,
        status=PortalDelegationStatus.ACTIVE,
        scope_clinical=True,
        scope_appointments=False,
        scope_billing=False,
        consent_record=consent,
        verified_by=env["rec_user"],
        verified_at=now,
        created_by=env["rec_user"],
    )
    guardian_pdf = env["guardian_client"].get(
        f"/api/v1/patient/certificates/{issued_certificate.id}/pdf/",
        HTTP_X_PATIENT_CONTEXT=str(env["patient_1"].id),
    )
    assert guardian_pdf.status_code == 200
    assert guardian_pdf["Content-Type"].startswith("application/pdf")

    issued_certificate.status = CertificateStatus.CANCELLED
    issued_certificate.cancelled_at = timezone.now()
    issued_certificate.cancel_reason = "Synthetic cancellation for release-gate test."
    issued_certificate.save(
        update_fields=["status", "cancelled_at", "cancel_reason", "updated_at"]
    )
    cancelled_pdf = env["pat_client"].get(
        f"/api/v1/patient/certificates/{issued_certificate.id}/pdf/"
    )
    assert cancelled_pdf.status_code == 403
    guardian_cancelled_pdf = env["guardian_client"].get(
        f"/api/v1/patient/certificates/{issued_certificate.id}/pdf/",
        HTTP_X_PATIENT_CONTEXT=str(env["patient_1"].id),
    )
    assert guardian_cancelled_pdf.status_code == 403
    denied = AuditEvent.objects.filter(
        action="fr_por.certificate_pdf_denied",
        outcome=AuditOutcome.DENIED,
        reason="certificate_not_issued",
    )
    assert denied.count() == 2


@pytest.mark.django_db
def test_por_guardian_dependent_delegation_verification_scopes_and_revocation():
    env = _setup_por_env()
    guardian_client = env["guardian_client"]
    rec_client = env["rec_client"]
    pat_client = env["pat_client"]
    dep_patient = env["patient_2"]

    # 1. Guardian creates dependent delegation request with restricted billing scope
    create_res = guardian_client.post(
        "/api/v1/patient/delegations/",
        {
            "patient_id": str(dep_patient.id),
            "relationship": PortalDelegationRelationship.PARENT,
            "scope_clinical": True,
            "scope_appointments": True,
            "scope_billing": False,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"del-req-{uuid.uuid4()}",
    )
    assert create_res.status_code == 201, _err_ctx(create_res)
    create_data = _data(create_res)
    del_id = str(create_data["id"])
    assert create_data["status"] == PortalDelegationStatus.PENDING_CONSENT
    assert create_data["verification_status"] == PortalDelegationVerificationStatus.PENDING

    pending_list = rec_client.get(
        "/api/v1/patients/delegations/", {"patient_id": str(dep_patient.id)}
    )
    assert pending_list.status_code == 200, _err_ctx(pending_list)
    assert [str(item["id"]) for item in _data(pending_list)] == [del_id]
    assert AuditEvent.objects.filter(
        action="fr_por.delegation.pending_list_viewed",
        resource_id=dep_patient.id,
        outcome=AuditOutcome.SUCCESS,
    ).exists()
    assert rec_client.get("/api/v1/patients/delegations/").status_code == 400
    assert guardian_client.get(
        "/api/v1/patients/delegations/", {"patient_id": str(dep_patient.id)}
    ).status_code == 403

    # 2. Guardian cannot self-verify
    self_verify = guardian_client.post(
        f"/api/v1/patient/delegations/{del_id}/verify/",
        {"decision": "approve"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"del-self-{uuid.uuid4()}",
    )
    assert self_verify.status_code == 403, _err_ctx(self_verify)
    assert AuditEvent.objects.filter(
        action="fr_por.delegation_self_verify_denied",
        outcome=AuditOutcome.DENIED,
    ).exists()

    # 3. Dependent without own portal account cannot be verified without active PatientGuardian record
    no_guard_res = rec_client.post(
        f"/api/v1/patients/delegations/{del_id}/verify/",
        {"decision": "approve"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"del-noga-{uuid.uuid4()}",
    )
    assert no_guard_res.status_code == 409, _err_ctx(no_guard_res)
    assert no_guard_res.data["error"]["code"] == "VERIFIED_GUARDIAN_RELATIONSHIP_REQUIRED"

    # 4. Link active PatientGuardian and verify via Receptionist (R-05)
    guardian_rec = PatientGuardian.objects.create(
        patient=dep_patient,
        guardian_name=env["guardian_user"].full_name,
        relationship="parent",
        mobile="9848011220",
        is_primary=True,
        is_legal_guardian=True,
        is_active=True,
    )
    staff_verify = rec_client.post(
        f"/api/v1/patients/delegations/{del_id}/verify/",
        {"decision": "approve", "guardian_record_id": str(guardian_rec.id), "witness_name": "Reception Desk"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"del-ok-{uuid.uuid4()}",
    )
    assert staff_verify.status_code == 200, _err_ctx(staff_verify)
    verify_data = _data(staff_verify)
    assert verify_data["status"] == PortalDelegationStatus.ACTIVE
    assert verify_data["verification_status"] == PortalDelegationVerificationStatus.VERIFIED
    assert verify_data["consent_status"] == ConsentStatus.GRANTED

    # 5. Guardian lists dependents & accesses scoped clinical records via X-Patient-Context
    deps_res = guardian_client.get("/api/v1/patient/dependents/")
    assert deps_res.status_code == 200, _err_ctx(deps_res)
    assert str(dep_patient.id) in [str(item["patient"]) for item in _data(deps_res)]

    dep_consult_res = guardian_client.get(
        "/api/v1/patient/consultations/",
        HTTP_X_PATIENT_CONTEXT=str(dep_patient.id),
    )
    assert dep_consult_res.status_code == 200, _err_ctx(dep_consult_res)
    assert str(_data(dep_consult_res)["patient_id"]) == str(dep_patient.id)

    dep_me_res = guardian_client.get(
        "/api/v1/patient/me/",
        HTTP_X_PATIENT_CONTEXT=str(dep_patient.id),
    )
    assert dep_me_res.status_code == 200, _err_ctx(dep_me_res)
    assert str(_data(dep_me_res)["active_delegation_id"]) == str(del_id)

    # 6. Denied billing scope fails closed with audit event
    dep_refund_res = guardian_client.get(
        "/api/v1/patient/refunds/",
        HTTP_X_PATIENT_CONTEXT=str(dep_patient.id),
    )
    assert dep_refund_res.status_code == 403, _err_ctx(dep_refund_res)
    assert AuditEvent.objects.filter(
        action="fr_por.delegation_access_denied",
        outcome=AuditOutcome.DENIED,
        reason="delegation_scope_denied:billing",
    ).exists()

    # 7. Subject patient nominates guardian directly (immediately active+consented) then revokes
    nom_res = pat_client.post(
        "/api/v1/patient/delegations/",
        {
            "patient_id": str(env["patient_1"].id),
            "guardian_user_id": str(env["guardian_user"].id),
            "relationship": PortalDelegationRelationship.CAREGIVER,
            "scope_clinical": True,
            "scope_appointments": True,
            "scope_billing": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"del-nom-{uuid.uuid4()}",
    )
    assert nom_res.status_code == 201, _err_ctx(nom_res)
    nom_data = _data(nom_res)
    nom_id = str(nom_data["id"])
    assert nom_data["status"] == PortalDelegationStatus.ACTIVE

    revoke_res = pat_client.post(
        f"/api/v1/patient/delegations/{nom_id}/revoke/",
        {"reason": "Caregiver arrangement ended"},
        format="json",
    )
    assert revoke_res.status_code == 200, _err_ctx(revoke_res)
    revoke_data = _data(revoke_res)
    assert revoke_data["status"] == PortalDelegationStatus.REVOKED
    assert revoke_data["consent_status"] == ConsentStatus.WITHDRAWN

    after_revoke = guardian_client.get(
        "/api/v1/patient/consultations/",
        HTTP_X_PATIENT_CONTEXT=str(env["patient_1"].id),
    )
    assert after_revoke.status_code == 403, _err_ctx(after_revoke)


@pytest.mark.django_db
def test_por_delegated_access_denies_cross_hospital_patient_context():
    env = _setup_por_env()
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"POR-XH-{uuid.uuid4().hex[:8]}",
        hospital_name="Synthetic Separate Hospital",
        registration_number="SYNTH-XH-REG",
        state="Andhra Pradesh",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    dependent = Patient.objects.create(
        hospital=other_hospital,
        uhid=f"NC-POR-XH-{uuid.uuid4().hex[:10]}",
        patient_type=PatientType.REGULAR,
        first_name="Synthetic",
        last_name="Dependent",
        age_years_estimate=12,
        identity_status=IdentityStatus.VERIFIED,
    )
    guardian_record = PatientGuardian.objects.create(
        patient=dependent,
        guardian_name=env["guardian_user"].full_name,
        relationship="parent",
        is_legal_guardian=True,
        is_active=True,
    )
    consent = PatientConsent.objects.create(
        patient=dependent,
        consent_type="portal_delegation",
        consent_status=ConsentStatus.GRANTED,
        captured_at=timezone.now(),
        captured_by_id=env["rec_user"].id,
        witness_name="Synthetic authorized staff",
    )
    PatientPortalDelegation.objects.create(
        hospital=other_hospital,
        patient=dependent,
        guardian_user=env["guardian_user"],
        guardian_record=guardian_record,
        consent_record=consent,
        relationship=PortalDelegationRelationship.PARENT,
        verification_status=PortalDelegationVerificationStatus.VERIFIED,
        status=PortalDelegationStatus.ACTIVE,
        scope_clinical=True,
        scope_appointments=True,
        scope_billing=False,
        valid_from=timezone.now() - timedelta(minutes=1),
        verified_by=env["rec_user"],
        verified_at=timezone.now(),
        created_by=env["guardian_user"],
    )

    response = env["guardian_client"].get(
        "/api/v1/patient/consultations/",
        HTTP_X_PATIENT_CONTEXT=str(dependent.id),
    )

    assert response.status_code == 403, _err_ctx(response)
    response_text = json.dumps(response.data, default=str)
    assert dependent.uhid not in response_text
    assert dependent.first_name not in response_text
    assert AuditEvent.objects.filter(
        action="fr_por.delegation_access_denied",
        resource_id=dependent.id,
        outcome=AuditOutcome.DENIED,
        reason="cross_hospital_delegation_denied",
    ).exists()


@pytest.mark.django_db
def test_por_15_day_inactivity_expiry_renewal_and_staff_reactivation():
    env = _setup_por_env()
    now = timezone.now()
    pat = env["patient_1"]
    pat_client = env["pat_client"]
    rec_client = env["rec_client"]

    # Create Lab Department & Radiology Department + Released LabReport & Older Released ImagingReport
    lab_dept, _ = Department.objects.get_or_create(
        code="LAB",
        defaults={"hospital": env["hospital"], "name": "Laboratory", "is_clinical": True, "is_active": True},
    )
    rad_dept, _ = Department.objects.get_or_create(
        code="RAD",
        defaults={"hospital": env["hospital"], "name": "Radiology", "is_clinical": True, "is_active": True},
    )
    enc = Encounter.objects.create(
        encounter_number=f"ENC-{uuid.uuid4().hex[:8].upper()}",
        patient=pat,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        status=EncounterStatus.COMPLETED,
        reason="Diagnostic review",
        started_at=now - timedelta(hours=2),
        completed_at=now - timedelta(hours=1),
        created_by=env["doc_user_1"],
    )

    lab_cat = LabTestCategory.objects.create(
        hospital=env["hospital"], code=f"BIO-{uuid.uuid4().hex[:4]}", name="Biochemistry", created_by=env["doc_user_1"]
    )
    lab_test = LabTest.objects.create(
        hospital=env["hospital"],
        category=lab_cat,
        service=env["svc_gen"],
        test_code=f"GLU-{uuid.uuid4().hex[:4]}",
        test_name="Fasting Blood Glucose",
        sample_type="serum",
        created_by=env["doc_user_1"],
    )
    lab_order = LabOrder.objects.create(
        hospital=env["hospital"],
        order_number=f"LAB-{uuid.uuid4().hex[:8].upper()}",
        patient=pat,
        encounter=enc,
        ordered_by=env["doc_user_1"],
        ordering_department=env["opd_dept"],
        lab_department=lab_dept,
        idempotency_key=f"lab-{uuid.uuid4()}",
        created_by=env["doc_user_1"],
    )
    LabOrderItem.objects.create(
        order=lab_order,
        test=lab_test,
        sequence=1,
        test_code_snapshot=lab_test.test_code,
        test_name_snapshot=lab_test.test_name,
        sample_type_snapshot=lab_test.sample_type,
        service_code_snapshot=env["svc_gen"].service_code,
    )
    lab_report = LabReport.objects.create(
        hospital=env["hospital"],
        order=lab_order,
        report_number=f"LREP-{uuid.uuid4().hex[:8].upper()}",
        status=LabReportStatus.RELEASED,
        current_version=1,
        approved_by=env["doc_user_1"],
        approved_at=now - timedelta(days=2),
        released_by=env["doc_user_1"],
        released_at=now - timedelta(days=2),
        created_by=env["doc_user_1"],
    )
    LabReportVersion.objects.create(
        report=lab_report,
        version=1,
        status=LabReportStatus.RELEASED,
        snapshot={
            "order_number": lab_order.order_number,
            "priority": "routine",
            "patient_name": pat.full_name,
            "uhid": pat.uhid,
            "results": [{"test_name": "Glucose", "sample_number": "SMP1", "result_value": "92", "unit": "mg/dL", "reference_range": "70-99", "abnormal_flag": "normal"}],
        },
        approved_by=env["doc_user_1"],
        approved_at=now - timedelta(days=2),
        released_by=env["doc_user_1"],
        released_at=now - timedelta(days=2),
        created_by=env["doc_user_1"],
    )

    mod = ImagingModality.objects.create(
        hospital=env["hospital"], code=f"XR-{uuid.uuid4().hex[:4]}", name="X-Ray", created_by=env["doc_user_1"]
    )
    proc = ImagingProcedure.objects.create(
        hospital=env["hospital"], modality=mod, service=env["svc_gen"], code=f"CXR-{uuid.uuid4().hex[:4]}", name="Chest PA", created_by=env["doc_user_1"]
    )
    rad_order = ImagingOrder.objects.create(
        hospital=env["hospital"],
        order_number=f"RAD-{uuid.uuid4().hex[:8].upper()}",
        patient=pat,
        encounter=enc,
        procedure=proc,
        ordered_by=env["doc_user_1"],
        ordering_department=env["opd_dept"],
        radiology_department=rad_dept,
        status=ImagingOrderStatus.COMPLETED,
        clinical_indication="Routine screening",
        idempotency_key=f"rad-{uuid.uuid4()}",
        created_by=env["doc_user_1"],
    )
    old_release = now - timedelta(days=20)
    rad_report = ImagingReport.objects.create(
        hospital=env["hospital"],
        order=rad_order,
        report_number=f"RREP-{uuid.uuid4().hex[:8].upper()}",
        status=ImagingReportStatus.RELEASED,
        current_version=1,
        approved_by=env["doc_user_1"],
        approved_at=old_release,
        released_by=env["doc_user_1"],
        released_at=old_release,
        created_by=env["doc_user_1"],
    )
    ImagingReportVersion.objects.create(
        report=rad_report,
        version=1,
        status=ImagingReportStatus.RELEASED,
        findings="Clear lung fields",
        impression="Normal chest radiograph",
        authored_by=env["doc_user_1"],
        approved_by=env["doc_user_1"],
        approved_at=old_release,
        released_at=old_release,
    )

    # Reading either list cannot renew access to an older report in either domain.
    for _ in range(2):
        assert _data(pat_client.get("/api/v1/patient/radiology-reports/")) == []
        assert pat_client.get("/api/v1/patient/lab-reports/").data["meta"]["pagination"]["count"] == 1
    assert not PatientPortalActivity.objects.filter(patient=pat, last_result_viewed_at__isnull=False).exists()

    # 1. Simulate 16-day portal inactivity
    PatientPortalActivity.objects.create(
        patient=pat,
        user=env["pat_user"],
        last_active_at=now - timedelta(days=16),
        last_result_viewed_at=old_release,
    )

    # GET /me/ preserves expired state (does not silently extend expired window)
    me_expired = pat_client.get("/api/v1/patient/me/")
    assert me_expired.status_code == 200, _err_ctx(me_expired)
    assert _data(me_expired)["result_access_expired"] is True

    # Both lab and radiology list + PDF endpoints fail closed with PORTAL_RESULT_ACCESS_EXPIRED
    for url in (
        "/api/v1/patient/lab-reports/",
        f"/api/v1/patient/lab-reports/{lab_report.id}/pdf/",
        "/api/v1/patient/radiology-reports/",
        f"/api/v1/patient/radiology-reports/{rad_report.id}/pdf/",
    ):
        res = pat_client.get(url)
        assert res.status_code == 403, f"Expected 403 for {url}: {_err_ctx(res)}"
        assert res.data["error"]["code"] == "PORTAL_RESULT_ACCESS_EXPIRED", _err_ctx(res)

    # 2. Wrong password cannot renew result access
    bad_renew = pat_client.post(
        "/api/v1/patient/result-access/renew/",
        {"confirm_password": "wrong-password"},
        format="json",
    )
    assert bad_renew.status_code == 403, _err_ctx(bad_renew)

    # 3. Valid password renews portal result access & unlocks reports + PDFs
    ok_renew = pat_client.post(
        "/api/v1/patient/result-access/renew/",
        {"confirm_password": PASSWORD},
        format="json",
    )
    assert ok_renew.status_code == 200, _err_ctx(ok_renew)
    assert _data(ok_renew)["result_access_expired"] is False

    lab_list = pat_client.get("/api/v1/patient/lab-reports/")
    assert lab_list.status_code == 200, _err_ctx(lab_list)
    assert len(_data(lab_list)) == 1
    assert lab_list.data["meta"]["pagination"]["count"] == 1

    lab_pdf = pat_client.get(f"/api/v1/patient/lab-reports/{lab_report.id}/pdf/")
    assert lab_pdf.status_code == 200, _err_ctx(lab_pdf)
    assert lab_pdf.content.startswith(b"%PDF-")
    assert lab_pdf["Cache-Control"] == "private, no-store"

    rad_list = pat_client.get("/api/v1/patient/radiology-reports/")
    assert rad_list.status_code == 200, _err_ctx(rad_list)
    assert len(_data(rad_list)) == 1

    rad_pdf = pat_client.get(f"/api/v1/patient/radiology-reports/{rad_report.id}/pdf/")
    assert rad_pdf.status_code == 200, _err_ctx(rad_pdf)
    assert rad_pdf.content.startswith(b"%PDF-")
    assert rad_pdf["Cache-Control"] == "private, no-store"

    # 4. Expire again and verify Receptionist (R-05) staff reactivation works while patient cannot call it
    PatientPortalActivity.objects.filter(patient=pat).update(
        last_active_at=now - timedelta(days=20),
        reactivated_at=now - timedelta(days=20),
    )
    pat_call_staff = pat_client.post(f"/api/v1/patients/{pat.id}/portal-reactivate/")
    assert pat_call_staff.status_code == 403, _err_ctx(pat_call_staff)

    staff_reactivate = rec_client.post(f"/api/v1/patients/{pat.id}/portal-reactivate/")
    assert staff_reactivate.status_code == 200, _err_ctx(staff_reactivate)
    assert _data(staff_reactivate)["result_access_expired"] is False


@pytest.mark.django_db
def test_por_appointment_reschedule_approval_idempotency_and_notifications():
    env = _setup_por_env()
    pat_client = env["pat_client"]
    rec_client = env["rec_client"]

    mon_start, _ = _future_ist_window(1, 9, 0, week_offset=1)
    tue_start, _ = _future_ist_window(2, 10, 15, week_offset=1)
    tue_alt, _ = _future_ist_window(2, 10, 45, week_offset=1)

    book_res = rec_client.post(
        "/api/v1/appointments/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "start_at": mon_start.isoformat(),
            "visit_type": "new",
            "booking_source": "counter",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"book-1-{uuid.uuid4()}",
    )
    assert book_res.status_code == 201, _err_ctx(book_res)
    appt_id = str(_data(book_res)["id"])

    # Missing Idempotency-Key rejected
    no_key = pat_client.post(
        f"/api/v1/patient/appointments/{appt_id}/reschedule/",
        {"new_start_at": tue_start.isoformat(), "reason": "Travel delay"},
        format="json",
    )
    assert no_key.status_code == 400, _err_ctx(no_key)

    idem_key = f"por-rreq-{uuid.uuid4()}"
    req_payload = {"new_start_at": tue_start.isoformat(), "reason": "Travel delay"}
    sub_res = pat_client.post(
        f"/api/v1/patient/appointments/{appt_id}/reschedule/",
        req_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert sub_res.status_code == 201, _err_ctx(sub_res)
    sub_data = _data(sub_res)
    req_id = str(sub_data["id"])
    assert sub_data["status"] == RescheduleRequestStatus.PENDING

    # Original confirmed appointment slot stays intact until Receptionist approves
    appt_obj = Appointment.objects.get(id=appt_id)
    assert appt_obj.start_at == mon_start
    assert appt_obj.status == AppointmentStatus.CONFIRMED

    # Idempotency replay & payload mismatch
    replay_res = pat_client.post(
        f"/api/v1/patient/appointments/{appt_id}/reschedule/",
        req_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert replay_res.status_code == 200, _err_ctx(replay_res)
    assert str(_data(replay_res)["id"]) == req_id

    mismatch_res = pat_client.post(
        f"/api/v1/patient/appointments/{appt_id}/reschedule/",
        {"new_start_at": tue_alt.isoformat(), "reason": "Changed reason"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert mismatch_res.status_code == 409, _err_ctx(mismatch_res)

    # Patient cannot approve own reschedule request
    pat_decide = pat_client.post(
        f"/api/v1/appointments/reschedule-requests/{req_id}/decide/",
        {"decision": "approve"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pat-dec-{uuid.uuid4()}",
    )
    assert pat_decide.status_code == 403, _err_ctx(pat_decide)

    # Receptionist (R-05) approves -> atomic reschedule + notification emitted (deduplicated on replay)
    approve_key = f"rec-app-{uuid.uuid4()}"
    rec_approve = rec_client.post(
        f"/api/v1/appointments/reschedule-requests/{req_id}/decide/",
        {"decision": "approve", "remarks": "Slot moved for patient"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=approve_key,
    )
    assert rec_approve.status_code == 200, _err_ctx(rec_approve)
    assert _data(rec_approve)["status"] == RescheduleRequestStatus.APPROVED

    appt_obj.refresh_from_db()
    assert appt_obj.start_at == tue_start
    assert (
        Notification.objects.filter(
            recipient_user=env["pat_user"],
            module_code="FR-POR",
            event_type="apt.rescheduled",
            resource_id=req_id,
        ).count()
        == 1
    )
    assert (
        Notification.objects.filter(
            module_code="FR-POR",
            event_type="apt.rescheduled",
            resource_id=req_id,
        )
        .exclude(recipient_user=env["pat_user"])
        .count()
        == 0
    )

    approve_replay = rec_client.post(
        f"/api/v1/appointments/reschedule-requests/{req_id}/decide/",
        {"decision": "approve", "remarks": "Slot moved for patient"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=approve_key,
    )
    assert approve_replay.status_code == 200, _err_ctx(approve_replay)
    assert (
        Notification.objects.filter(
            recipient_user=env["pat_user"],
            module_code="FR-POR",
            event_type="apt.rescheduled",
            resource_id=req_id,
        ).count()
        == 1
    )

    # Patient list shows request and test reject flow leaves second appointment untouched
    list_res = pat_client.get("/api/v1/patient/reschedule-requests/")
    assert list_res.status_code == 200, _err_ctx(list_res)
    assert len(_data(list_res)) == 1
    assert list_res.data["meta"]["pagination"]["count"] == 1

    mon_w2, _ = _future_ist_window(1, 9, 30, week_offset=2)
    tue_w2, _ = _future_ist_window(2, 11, 0, week_offset=2)
    book_2 = rec_client.post(
        "/api/v1/appointments/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "start_at": mon_w2.isoformat(),
            "visit_type": "follow_up",
            "booking_source": "portal",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"book-2-{uuid.uuid4()}",
    )
    assert book_2.status_code == 201, _err_ctx(book_2)
    appt_2_id = str(_data(book_2)["id"])

    sub_2 = pat_client.post(
        f"/api/v1/patient/appointments/{appt_2_id}/reschedule/",
        {"new_start_at": tue_w2.isoformat(), "reason": "Prefer Tuesday"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"por-rreq2-{uuid.uuid4()}",
    )
    assert sub_2.status_code == 201, _err_ctx(sub_2)
    req_2_id = str(_data(sub_2)["id"])

    rec_reject = rec_client.post(
        f"/api/v1/appointments/reschedule-requests/{req_2_id}/decide/",
        {"decision": "reject", "remarks": "Doctor session reserved"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rec-rej-{uuid.uuid4()}",
    )
    assert rec_reject.status_code == 200, _err_ctx(rec_reject)
    assert _data(rec_reject)["status"] == RescheduleRequestStatus.REJECTED

    appt_2_obj = Appointment.objects.get(id=appt_2_id)
    assert appt_2_obj.start_at == mon_w2
    assert (
        Notification.objects.filter(
            recipient_user=env["pat_user"],
            module_code="FR-POR",
            event_type="apt.rejected",
            resource_id=req_2_id,
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_por_consultations_discharge_pdf_reminders_feedback_refunds_and_online_payment():
    env = _setup_por_env()
    now = timezone.now()
    today = timezone.localdate()
    pat = env["patient_1"]
    pat_client = env["pat_client"]
    guardian_client = env["guardian_client"]
    fin_client = env["fin_client"]

    enc = Encounter.objects.create(
        encounter_number=f"ENC-{uuid.uuid4().hex[:8].upper()}",
        patient=pat,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        status=EncounterStatus.COMPLETED,
        reason="Hypertension review",
        follow_up="Review in 7 days",
        started_at=now - timedelta(days=3),
        completed_at=now - timedelta(days=3),
        created_by=env["doc_user_1"],
    )
    OpdFollowUpPlan.objects.create(
        encounter=enc,
        patient=pat,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        follow_up_date=today - timedelta(days=1),
        follow_up_department=env["opd_dept"],
        instructions="BP chart review",
        created_by=env["doc_user_1"],
    )
    adm = Admission.objects.create(
        admission_number=f"IPD-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        patient=pat,
        encounter=enc,
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        provisional_diagnosis="Acute gastritis",
        status=AdmissionStatus.DISCHARGED,
        admitted_at=now - timedelta(days=5),
        discharged_at=now - timedelta(days=3),
        discharged_by=env["doc_user_1"],
        discharge_type=DischargeType.ROUTINE,
        created_by=env["rec_user"],
    )
    dsum = DischargeSummary.objects.create(
        summary_number=f"DSUM-{uuid.uuid4().hex[:8].upper()}",
        admission=adm,
        patient=pat,
        encounter=enc,
        final_diagnosis="Resolved gastritis",
        hospital_course="IV hydration and PPI therapy",
        follow_up_instructions="Review with gastroenterology",
        follow_up_date=today + timedelta(days=5),
        is_finalized=True,
        approved_by=env["doc_user_1"],
        approved_at=now - timedelta(days=3),
        created_by=env["doc_user_1"],
    )

    # 1. Consultations & IPD discharge summary list + PDF + cross-patient guard
    cons_res = pat_client.get("/api/v1/patient/consultations/")
    assert cons_res.status_code == 200, _err_ctx(cons_res)
    cons_data = _data(cons_res)
    assert len(cons_data["opd_consultations"]) >= 1
    assert str(cons_data["ipd_admissions"][0]["discharge_summary_id"]) == str(dsum.id)

    dsum_list = pat_client.get("/api/v1/patient/discharge-summaries/")
    assert dsum_list.status_code == 200, _err_ctx(dsum_list)
    assert str(_data(dsum_list)[0]["id"]) == str(dsum.id)
    assert dsum_list.data["meta"]["pagination"]["count"] >= 1

    dsum_pdf = pat_client.get(f"/api/v1/patient/discharge-summaries/{dsum.id}/pdf/")
    assert dsum_pdf.status_code == 200, _err_ctx(dsum_pdf)
    assert dsum_pdf.content.startswith(b"%PDF-")
    assert dsum_pdf["Cache-Control"] == "private, no-store"

    cross_dsum = guardian_client.get(f"/api/v1/patient/discharge-summaries/{dsum.id}/pdf/")
    assert cross_dsum.status_code == 403, _err_ctx(cross_dsum)

    # 2. Follow-up reminders & feedback
    rem_res = pat_client.get("/api/v1/patient/follow-up-reminders/")
    assert rem_res.status_code == 200, _err_ctx(rem_res)
    sources = [r["source"] for r in _data(rem_res)]
    assert "opd_follow_up" in sources
    assert "ipd_discharge" in sources

    fb_post = pat_client.post(
        "/api/v1/patient/feedback/",
        {
            "encounter_id": str(enc.id),
            "rating": 5,
            "category": PortalFeedbackCategory.CONSULTATION,
            "comments": "Clear explanation of discharge plan",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"fb-{uuid.uuid4()}",
    )
    assert fb_post.status_code == 201, _err_ctx(fb_post)
    fb_id = str(_data(fb_post)["id"])

    fb_get = pat_client.get("/api/v1/patient/feedback/")
    assert fb_get.status_code == 200, _err_ctx(fb_get)
    assert str(_data(fb_get)[0]["id"]) == fb_id
    assert fb_get.data["meta"]["pagination"]["count"] >= 1

    # 3. Refunds (`My Refunds`: patient requests -> REQUESTED; cross-patient 403; over-balance 422; Finance R-11 approves)
    DocumentNumberSequence.objects.get_or_create(
        document_type="REFUND",
        financial_year="2026-27",
        defaults={"prefix": "RFD", "current_value": 1, "padding_length": 6},
    )
    invoice = Invoice.objects.create(
        invoice_number=f"INV-{uuid.uuid4().hex[:8].upper()}",
        patient_id=pat.id,
        encounter_id=enc.id,
        invoice_type=InvoiceType.OPD,
        gross_amount=Decimal("500.00"),
        net_amount=Decimal("500.00"),
        balance_due=Decimal("0.00"),
        status=InvoiceStatus.PAID,
        created_by=env["bil_user"],
        finalized_by=env["bil_user"],
        finalized_at=now,
    )
    payment = Payment.objects.create(
        payment_number=f"PAY-{uuid.uuid4().hex[:8].upper()}",
        receipt_number=f"RCPT-{uuid.uuid4().hex[:8].upper()}",
        invoice=invoice,
        patient_id=pat.id,
        payment_method=PaymentMethod.CASH,
        amount=Decimal("500.00"),
        invoice_net_amount_snapshot=Decimal("500.00"),
        invoice_balance_before=Decimal("500.00"),
        invoice_balance_after=Decimal("0.00"),
        recorded_by=env["bil_user"],
        paid_at=now,
    )

    cross_ref = guardian_client.post(
        "/api/v1/patient/refunds/",
        {"payment_id": str(payment.id), "amount": "100.00", "reason": "Other patient refund attempt"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"xref-{uuid.uuid4()}",
    )
    assert cross_ref.status_code == 403, _err_ctx(cross_ref)

    over_ref = pat_client.post(
        "/api/v1/patient/refunds/",
        {"payment_id": str(payment.id), "amount": "600.00", "reason": "Over balance check"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"oref-{uuid.uuid4()}",
    )
    assert over_ref.status_code == 422, _err_ctx(over_ref)

    ok_ref = pat_client.post(
        "/api/v1/patient/refunds/",
        {"payment_id": str(payment.id), "amount": "200.00", "reason": "Duplicate consultation payment"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-{uuid.uuid4()}",
    )
    assert ok_ref.status_code == 201, _err_ctx(ok_ref)
    ok_ref_data = _data(ok_ref)
    assert ok_ref_data["status"] == RefundStatus.REQUESTED
    refund_id = str(ok_ref_data["id"])

    # Finance (R-11) independently approves without automatic settlement bypass
    fin_app = fin_client.post(
        f"/api/v1/payments/refunds/{refund_id}/approve/",
        {"notes": "Verified duplicate charge"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"fin-app-{uuid.uuid4()}",
    )
    assert fin_app.status_code == 200, _err_ctx(fin_app)
    assert _data(fin_app)["status"] == RefundStatus.APPROVED

    ref_list = pat_client.get("/api/v1/patient/refunds/")
    assert ref_list.status_code == 200, _err_ctx(ref_list)
    assert str(_data(ref_list)[0]["id"]) == str(refund_id)
    assert ref_list.data["meta"]["pagination"]["count"] >= 1

    # 4. Online payment initiation fails closed without approved gateway adapter
    pay_init = pat_client.post(
        "/api/v1/patient/payments/online-initiate/",
        {"invoice_id": str(invoice.id), "amount": "500.00"},
        format="json",
    )
    assert pay_init.status_code == 424, _err_ctx(pay_init)
    assert pay_init.data["error"]["code"] == "PAYMENT_GATEWAY_UNAVAILABLE"


@pytest.mark.django_db(transaction=True)
def test_por_concurrency_reschedule_over_refund_and_seed_demo_idempotency(settings):
    env = _setup_por_env()
    now = timezone.now()
    mon_start, _ = _future_ist_window(1, 9, 0, week_offset=1)
    tue_start, _ = _future_ist_window(2, 10, 0, week_offset=1)

    rec_client = env["rec_client"]
    book_res = rec_client.post(
        "/api/v1/appointments/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "start_at": mon_start.isoformat(),
            "visit_type": "new",
            "booking_source": "portal",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"conc-book-{uuid.uuid4()}",
    )
    assert book_res.status_code == 201, _err_ctx(book_res)
    appt_id = str(_data(book_res)["id"])

    # 1. 4 concurrent patient reschedule submissions -> exactly 1 created (201), 3 rejected (409)
    def _resched_worker(_idx: int) -> int:
        try:
            cli = env["client_for"](env["pat_user"], env["pat_grant"])
            resp = cli.post(
                f"/api/v1/patient/appointments/{appt_id}/reschedule/",
                {"new_start_at": tue_start.isoformat(), "reason": "Concurrent move"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-rreq-{uuid.uuid4()}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        r_statuses = list(pool.map(_resched_worker, range(4)))
    assert r_statuses.count(201) == 1, f"Unexpected reschedule statuses: {r_statuses}"
    assert r_statuses.count(409) == 3, f"Unexpected reschedule statuses: {r_statuses}"
    assert (
        PatientAppointmentRescheduleRequest.objects.filter(
            appointment_id=appt_id, status=RescheduleRequestStatus.PENDING
        ).count()
        == 1
    )

    # 2. 4 concurrent refund requests for 350.00 against 500.00 payment -> exactly 1 succeeds (201)
    invoice = Invoice.objects.create(
        invoice_number=f"INV-{uuid.uuid4().hex[:8].upper()}",
        patient_id=env["patient_1"].id,
        invoice_type=InvoiceType.OPD,
        gross_amount=Decimal("500.00"),
        net_amount=Decimal("500.00"),
        balance_due=Decimal("0.00"),
        status=InvoiceStatus.PAID,
        created_by=env["bil_user"],
        finalized_by=env["bil_user"],
        finalized_at=now,
    )
    payment = Payment.objects.create(
        payment_number=f"PAY-{uuid.uuid4().hex[:8].upper()}",
        receipt_number=f"RCPT-{uuid.uuid4().hex[:8].upper()}",
        invoice=invoice,
        patient_id=env["patient_1"].id,
        payment_method=PaymentMethod.CASH,
        amount=Decimal("500.00"),
        invoice_net_amount_snapshot=Decimal("500.00"),
        invoice_balance_before=Decimal("500.00"),
        invoice_balance_after=Decimal("0.00"),
        recorded_by=env["bil_user"],
        paid_at=now,
    )

    def _refund_worker(_idx: int) -> int:
        try:
            cli = env["client_for"](env["pat_user"], env["pat_grant"])
            resp = cli.post(
                "/api/v1/patient/refunds/",
                {
                    "payment_id": str(payment.id),
                    "amount": "350.00",
                    "reason": "Concurrent refund safety test",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-ref-{uuid.uuid4()}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_statuses = list(pool.map(_refund_worker, range(4)))
    assert f_statuses.count(201) == 1, f"Unexpected refund statuses: {f_statuses}"
    assert all(code in (201, 409, 422) for code in f_statuses), f"Unexpected error: {f_statuses}"
    assert Refund.objects.filter(payment=payment).count() == 1

    # 3. seed_demo idempotency verifies FR-POR & FR-MAT permissions, workspaces, and sequences without duplicates
    settings.DEBUG = True
    call_command("seed_demo")
    ws_count_1 = Workspace.objects.count()
    call_command("seed_demo")
    assert Workspace.objects.count() == ws_count_1 == len(V4_PORTALS)
    assert Workspace.objects.get(slug="finance").portal_index == 16
    assert Workspace.objects.get(slug="insurance").portal_index == 15
    assert Permission.objects.filter(
        module_code="FR-POR", resource_code="delegation", action=PermissionAction.APPROVE
    ).count() == 1
    assert Permission.objects.filter(
        module_code="FR-POR", resource_code="portal_access", action=PermissionAction.APPROVE
    ).count() == 1
    assert Permission.objects.filter(module_code="FR-MAT").count() == 15
    assert DocumentNumberSequence.objects.filter(document_type="RESCHEDULE_REQUEST").exists()
    assert DocumentNumberSequence.objects.filter(document_type="PORTAL_FEEDBACK").exists()
    assert DocumentNumberSequence.objects.filter(document_type="MATERNITY_EPISODE").exists()
