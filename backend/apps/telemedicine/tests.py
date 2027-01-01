from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import DocumentNumberSequence, ServiceCatalog, Tariff
from apps.appointments.models import Appointment, AppointmentStatus
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.services import (
    configure_outpatient_payer_selection,
    consume_billing_charge_requested_event,
)
from apps.emr.models import ClinicalNote, NoteStatus
from apps.iam.constants import V4_PORTALS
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
from apps.integration.models import IntegrationOutbox
from apps.notifications.models import Notification
from apps.opd.models import Encounter, EncounterStatus, OpdFollowUpPlan
from apps.patients.models import ConsentStatus, IdentityStatus, PatientConsent
from apps.prescriptions.models import Prescription

from .adapters import VideoSessionProvisionResult
from .models import (
    TelemedicineChargeTrace,
    TelemedicineConsultation,
    TelemedicineConsultationStatus,
    TelemedicineParticipantAccess,
    TelemedicineParticipantRole,
    TelemedicineProviderConfig,
)
from .serializers import (
    DoctorTelemedicineConsultationDetailSerializer,
    TelemedicineBookingCreateSerializer,
    TelemedicineCancelSerializer,
    TelemedicineChargeTraceSerializer,
    TelemedicineCompleteSerializer,
    TelemedicineConsentCaptureSerializer,
    TelemedicineConsentRecordSerializer,
    TelemedicineConsentWithdrawSerializer,
    TelemedicineConsultationSerializer,
    TelemedicineEnumSchemaCoverageSerializer,
    TelemedicineFollowUpCreateSerializer,
    TelemedicineFollowUpPlanSerializer,
    TelemedicineJoinTokenResponseSerializer,
    TelemedicineParticipantAccessSerializer,
    TelemedicinePrescriptionCreateSerializer,
    TelemedicineProviderConfigSerializer,
    TelemedicineProviderConfigUpsertSerializer,
)

PASSWORD = "synthetic-dev-password-only"

TEL_PERMISSIONS_ALL = [
    ("availability", PermissionAction.VIEW),
    ("provider_config", PermissionAction.VIEW),
    ("provider_config", PermissionAction.CONFIGURE),
    ("consent", PermissionAction.VIEW),
    ("consent", PermissionAction.CREATE),
    ("booking", PermissionAction.VIEW),
    ("booking", PermissionAction.CREATE),
    ("booking", PermissionAction.UPDATE),
    ("booking", PermissionAction.APPROVE),
    ("session", PermissionAction.VIEW),
    ("session", PermissionAction.CREATE),
    ("clinical_note", PermissionAction.CREATE),
    ("prescription", PermissionAction.CREATE),
    ("follow_up", PermissionAction.VIEW),
    ("follow_up", PermissionAction.CREATE),
    ("report", PermissionAction.VIEW),
]


def _err_ctx(resp) -> str:
    body = getattr(resp, "data", None)
    if body is None:
        raw = getattr(resp, "content", b"") or b""
        text = (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    else:
        text = json.dumps(body, default=str)[:400]
    return f"status={resp.status_code} body={text}"


def _data(resp):
    body = getattr(resp, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(resp)
    assert "meta" in body, _err_ctx(resp)
    return body["data"]


def _grant_perm(
    role: Role,
    module_code: str,
    resource_code: str,
    action: str,
    scope_type: str = ScopeType.HOSPITAL,
) -> Permission:
    perm, _ = Permission.objects.get_or_create(
        module_code=module_code,
        resource_code=resource_code,
        action=action,
        defaults={"description": f"{module_code} {resource_code} {action}"},
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=perm,
        scope_type=scope_type,
    )
    return perm


def _get_portal_ws(slug: str) -> Workspace:
    portal = next(p for p in V4_PORTALS if p["slug"] == slug)
    ws, _ = Workspace.objects.get_or_create(
        slug=portal["slug"],
        defaults={
            "portal_index": portal["index"],
            "name": portal["name"],
            "audience": portal["audience"],
            "accent_hex": portal["accent"],
            "requires_grant": portal["requires_grant"],
            "is_enabled": True,
        },
    )
    return ws


class _StubCompliantVideoAdapter:
    adapter_key = "stub_webrtc"

    def __init__(self):
        self.revoked_rooms: list[str] = []

    def provision_session(self, *, consultation, provider_config):
        return VideoSessionProvisionResult(
            adapter_key="stub_webrtc",
            external_room_ref=f"ROOM-{consultation.consultation_number}",
            participant_join_endpoint=f"https://video.example.invalid/rooms/{consultation.consultation_number}",
            expires_at=timezone.now() + timedelta(minutes=30),
        )

    def issue_participant_join(
        self,
        *,
        consultation,
        provider_config,
        role_type,
        participant_user_id,
        expires_at,
    ):
        return {
            "participant_join_endpoint": (
                f"https://video.example.invalid/rooms/{consultation.consultation_number}?role={role_type}"
            ),
            "expires_at": expires_at.isoformat(),
        }

    def revoke_session(self, *, consultation, provider_config, reason):
        self.revoked_rooms.append(consultation.external_room_ref)
        return {"revoked": True, "room": consultation.external_room_ref}


def _setup_tel_env():
    fx = seed_appointment_fixtures()
    hospital = fx["hospital"]
    hospital.address_line = "MG Road, Labbipet"
    hospital.district = "NTR District"
    hospital.state = "Andhra Pradesh"
    hospital.pin_code = "520010"
    hospital.registration_number = "LKSH-REG-001"
    hospital.save()

    # Bind pat_user as portal user for patient_1 and configure active Tariffs for consultation billing
    p1 = fx["patient_1"]
    p1.portal_user = fx["pat_user"]
    p1.identity_status = IdentityStatus.VERIFIED
    p1.save(update_fields=["portal_user", "identity_status"])

    now = timezone.now()
    for svc, price in (
        (fx["svc_gen"], Decimal("500.00")),
        (fx["svc_card"], Decimal("800.00")),
    ):
        Tariff.objects.get_or_create(
            service=svc,
            payer_category="SELF_PAY",
            defaults={
                "unit_price": price,
                "effective_from": now - timedelta(days=1),
                "is_active": True,
            },
        )
    r01, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Hospital Administrator", "is_system_role": True},
    )
    r02, _ = Role.objects.get_or_create(
        code="R-02",
        defaults={"name": "Hospital Director", "is_system_role": True},
    )
    r03 = Role.objects.get(code="R-03")
    r04, _ = Role.objects.get_or_create(
        code="R-04",
        defaults={"name": "Nurse", "is_system_role": True},
    )
    r05 = Role.objects.get(code="R-05")
    r14 = Role.objects.get(code="R-14")
    r15, _ = Role.objects.get_or_create(
        code="R-15",
        defaults={"name": "Auditor", "is_system_role": True},
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in TEL_PERMISSIONS_ALL:
        if act in (PermissionAction.VIEW, PermissionAction.CREATE, PermissionAction.UPDATE, PermissionAction.APPROVE, PermissionAction.CONFIGURE):
            if res not in ("clinical_note", "prescription", "session") or act == PermissionAction.VIEW:
                _grant_perm(r01, "FR-TEL", res, act, ScopeType.HOSPITAL)
            if not (res == "booking" and act == PermissionAction.CREATE):
                _grant_perm(r02, "FR-TEL", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("availability", PermissionAction.VIEW),
        ("provider_config", PermissionAction.VIEW),
        ("consent", PermissionAction.VIEW),
        ("consent", PermissionAction.CREATE),
        ("booking", PermissionAction.VIEW),
        ("booking", PermissionAction.CREATE),
        ("booking", PermissionAction.UPDATE),
        ("session", PermissionAction.VIEW),
        ("session", PermissionAction.CREATE),
        ("clinical_note", PermissionAction.CREATE),
        ("prescription", PermissionAction.CREATE),
        ("follow_up", PermissionAction.VIEW),
        ("follow_up", PermissionAction.CREATE),
    ):
        _grant_perm(r03, "FR-TEL", res, act, ScopeType.DEPARTMENT)

    # Required delegated EMR/RX/APT/RUR permissions for R-03 & R-04
    _grant_perm(r03, "FR-EMR", "clinical_note", PermissionAction.CREATE, ScopeType.DEPARTMENT)
    _grant_perm(r03, "FR-RX", "prescription", PermissionAction.CREATE, ScopeType.DEPARTMENT)
    _grant_perm(r04, "FR-TEL", "availability", PermissionAction.VIEW, ScopeType.DEPARTMENT)
    _grant_perm(r04, "FR-TEL", "session", PermissionAction.VIEW, ScopeType.DEPARTMENT)
    _grant_perm(r04, "FR-RUR", "telemedicine_assist", PermissionAction.CREATE, ScopeType.DEPARTMENT)

    for res, act in (
        ("availability", PermissionAction.VIEW),
        ("provider_config", PermissionAction.VIEW),
        ("consent", PermissionAction.VIEW),
        ("consent", PermissionAction.CREATE),
        ("booking", PermissionAction.VIEW),
        ("booking", PermissionAction.CREATE),
        ("booking", PermissionAction.UPDATE),
        ("booking", PermissionAction.APPROVE),
        ("session", PermissionAction.VIEW),
        ("follow_up", PermissionAction.VIEW),
    ):
        _grant_perm(r05, "FR-TEL", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("availability", PermissionAction.VIEW),
        ("consent", PermissionAction.VIEW),
        ("consent", PermissionAction.CREATE),
        ("booking", PermissionAction.VIEW),
        ("booking", PermissionAction.CREATE),
        ("booking", PermissionAction.UPDATE),
        ("session", PermissionAction.VIEW),
        ("follow_up", PermissionAction.VIEW),
    ):
        _grant_perm(r14, "FR-TEL", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("availability", PermissionAction.VIEW),
        ("provider_config", PermissionAction.VIEW),
        ("consent", PermissionAction.VIEW),
        ("booking", PermissionAction.VIEW),
        ("session", PermissionAction.VIEW),
        ("follow_up", PermissionAction.VIEW),
        ("report", PermissionAction.VIEW),
    ):
        _grant_perm(r15, "FR-TEL", res, act, ScopeType.HOSPITAL)

    ws_adm = _get_portal_ws("administration")
    ws_nur = _get_portal_ws("nursing")
    ws_qual = _get_portal_ws("quality")
    ws_doc = _get_portal_ws("doctor")
    ws_pat = _get_portal_ws("patient")
    _get_portal_ws("management")

    def _mk_staff(prefix: str, role: Role, dept, ws: Workspace, id_type=IdentityType.STAFF):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            password=PASSWORD,
            first_name=prefix.title(),
            last_name="User",
            identity_type=id_type,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        ur = UserRole.objects.create(
            user=u,
            role=role,
            department=dept,
            valid_from=now,
            assigned_by=u,
            is_active=True,
        )
        gr = WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=ws,
            valid_from=now,
            approved_by=u,
        )
        cli = APIClient()
        _attach_session(cli, u, gr)
        return u, gr, cli

    admin_user, admin_grant, admin_client = _mk_staff("teladm", r01, None, ws_adm)
    other_doc_user, _, other_doc_client = _mk_staff("teldoc_other", r03, fx["opd_dept"], ws_doc)
    nurse_user, nurse_grant, nurse_client = _mk_staff("telnur", r04, fx["opd_dept"], ws_nur)
    auditor_user, auditor_grant, auditor_client = _mk_staff("telaud", r15, None, ws_qual)
    it_user, it_grant, it_client = _mk_staff("telit", r16, None, ws_adm)
    pat2_user, pat2_grant, pat2_client = _mk_staff(
        "telpat2", r14, None, ws_pat, id_type=IdentityType.PATIENT
    )
    p2 = fx["patient_2"]
    p2.portal_user = pat2_user
    p2.save(update_fields=["portal_user"])

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    doc1_client = APIClient()
    _attach_session(doc1_client, fx["doc_user_1"], fx["doc1_grant"])
    doc2_client = APIClient()
    _attach_session(doc2_client, fx["doc_user_2"], fx["doc2_grant"])
    pat_client = APIClient()
    _attach_session(pat_client, fx["pat_user"], fx["pat_grant"])

    return {
        **fx,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "admin_client": admin_client,
        "other_doc_user": other_doc_user,
        "other_doc_client": other_doc_client,
        "nurse_user": nurse_user,
        "nurse_grant": nurse_grant,
        "nurse_client": nurse_client,
        "auditor_user": auditor_user,
        "auditor_grant": auditor_grant,
        "auditor_client": auditor_client,
        "it_user": it_user,
        "it_grant": it_grant,
        "it_client": it_client,
        "pat2_user": pat2_user,
        "pat2_client": pat2_client,
        "rec_client": rec_client,
        "doc1_client": doc1_client,
        "doc2_client": doc2_client,
        "pat_client": pat_client,
    }


@pytest.mark.django_db
def test_tel_models_non_deletable_constraints_and_serializers():
    env = _setup_tel_env()
    for ser_cls in (
        TelemedicineProviderConfigSerializer,
        TelemedicineProviderConfigUpsertSerializer,
        TelemedicineConsentRecordSerializer,
        TelemedicineConsentCaptureSerializer,
        TelemedicineConsentWithdrawSerializer,
        TelemedicineBookingCreateSerializer,
        TelemedicineChargeTraceSerializer,
        TelemedicineConsultationSerializer,
        DoctorTelemedicineConsultationDetailSerializer,
        TelemedicineParticipantAccessSerializer,
        TelemedicineJoinTokenResponseSerializer,
        TelemedicineCancelSerializer,
        TelemedicineCompleteSerializer,
        TelemedicineFollowUpCreateSerializer,
        TelemedicineFollowUpPlanSerializer,
        TelemedicinePrescriptionCreateSerializer,
        TelemedicineEnumSchemaCoverageSerializer,
    ):
        assert len(ser_cls().fields) >= 1

    now = timezone.now()
    cfg = TelemedicineProviderConfig.objects.create(
        hospital=env["hospital"],
        provider_code="PROV-1",
        provider_name="Documented Telehealth Adapter",
        adapter_key="fail_closed",
        is_regulatory_approved=True,
        regulatory_reference="TELEMED-GUIDELINES-2020-REG-01",
        approved_by=env["admin_user"],
        approved_at=now,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="telemedicine",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    appt = Appointment.objects.create(
        appointment_number=f"APT-TELM-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        appointment_date=datetime(2026, 12, 7).date(),
        start_at=datetime(2026, 12, 7, 3, 30, tzinfo=UTC),
        end_at=datetime(2026, 12, 7, 3, 45, tzinfo=UTC),
        status=AppointmentStatus.CONFIRMED,
        booked_by=env["rec_user"],
    )
    enc = Encounter.objects.create(
        encounter_number=f"ENC-TELM-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        appointment=appt,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    consult = TelemedicineConsultation.objects.create(
        consultation_number="TEL-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        appointment=appt,
        encounter=enc,
        consent_record=consent,
        provider_config=cfg,
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        status=TelemedicineConsultationStatus.COMPLETED,
        started_at=now - timedelta(minutes=15),
        ended_at=now,
        created_by=env["rec_user"],
        updated_by=env["doc_user_1"],
    )
    acc = TelemedicineParticipantAccess.objects.create(
        consultation=consult,
        user=env["doc_user_1"],
        role_type=TelemedicineParticipantRole.DOCTOR,
        token_digest="a" * 64,
        expires_at=now + timedelta(minutes=15),
        created_by=env["doc_user_1"],
    )
    tariff = env["svc_gen"].tariffs.first()
    trace = TelemedicineChargeTrace.objects.create(
        consultation=consult,
        hospital=env["hospital"],
        patient=env["patient_1"],
        encounter=enc,
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        tariff=tariff,
        charge_key="tel-consult",
        outbox_event_id=uuid.uuid4(),
        amount_snapshot=Decimal("500.00"),
        created_by=env["doc_user_1"],
    )

    # Hard-delete protection (instance and queryset) on all 4 models
    for inst, cls in (
        (trace, TelemedicineChargeTrace),
        (acc, TelemedicineParticipantAccess),
        (consult, TelemedicineConsultation),
        (cfg, TelemedicineProviderConfig),
    ):
        with pytest.raises(PermissionError):
            inst.delete()
        with pytest.raises(PermissionError):
            cls.objects.filter(id=inst.id).delete()

    # Check/Unique DB constraints verified cleanly inside savepoints
    with pytest.raises(IntegrityError), transaction.atomic():
        TelemedicineProviderConfig.objects.create(
            hospital=env["hospital"],
            provider_code="PROV-1",
            provider_name="Dup",
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        TelemedicineProviderConfig.objects.create(
            hospital=env["hospital"],
            provider_code="PROV-NO-REF",
            provider_name="No Ref",
            is_regulatory_approved=True,
            regulatory_reference="",
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        TelemedicineConsultation.objects.create(
            consultation_number="TEL-2026-000002",
            hospital=env["hospital"],
            patient=env["patient_1"],
            doctor=env["doc_profile_1"],
            department=env["opd_dept"],
            appointment=appt,
            consent_record=consent,
            started_at=now,
            ended_at=now - timedelta(minutes=5),
            created_by=env["rec_user"],
            updated_by=env["rec_user"],
        )


@pytest.mark.django_db
def test_tel_booking_availability_fail_closed_adapter_and_consent_gate():
    env = _setup_tel_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    doc1 = env["doc1_client"]
    pat = env["pat_client"]

    # 1. Reuse FR-APT doctor availability engine for Monday 2026-12-07
    avail = pat.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-07"
    )
    assert avail.status_code == 200, _err_ctx(avail)
    slots = _data(avail)["slots"]
    assert len(slots) >= 4
    first_slot = slots[0]

    # 2. Capture purpose-specific telemedicine consent as R-14 Patient
    c_res = pat.post(
        "/api/v1/telemedicine/consents/",
        {"consent_type": "telemedicine", "witness_name": ""},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-cons-{uuid.uuid4()}",
    )
    assert c_res.status_code == 201, _err_ctx(c_res)
    consent_id = _data(c_res)["id"]

    # 3. Patient self-booking enters REQUESTED; cannot start before reception approval
    b_res = pat.post(
        "/api/v1/telemedicine/bookings/",
        {
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": consent_id,
            "start_at": first_slot["start_at"],
            "end_at": first_slot["end_at"],
            "service_code": env["svc_gen"].service_code,
            "modality": "video",
            "chief_complaint": "Mild persistent cough",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-book-pat-{uuid.uuid4()}",
    )
    assert b_res.status_code == 201, _err_ctx(b_res)
    b_data = _data(b_res)
    assert b_data["status"] == TelemedicineConsultationStatus.REQUESTED
    assert b_data["booking_mode"] == "portal_requested"
    doctor_notice_key = f"tel-conf-{b_data['id']}"
    assert not Notification.objects.filter(
        recipient_user=env["doc_user_1"], event_key=doctor_notice_key
    ).exists()

    # Patient cannot approve own booking (403)
    assert (
        pat.post(
            f"/api/v1/telemedicine/bookings/{b_data['id']}/approve/", format="json"
        ).status_code
        == 403
    )

    # Receptionist approves booking -> CONFIRMED on both Appointment & TelemedicineConsultation
    app_res = rec.post(
        f"/api/v1/telemedicine/bookings/{b_data['id']}/approve/", format="json"
    )
    assert app_res.status_code == 200, _err_ctx(app_res)
    assert _data(app_res)["status"] == TelemedicineConsultationStatus.CONFIRMED
    doctor_notice = Notification.objects.get(
        recipient_user=env["doc_user_1"], event_key=doctor_notice_key
    )
    assert doctor_notice.event_type == "tel.session_ready"
    assert doctor_notice.resource_id == uuid.UUID(b_data["id"])
    assert doctor_notice.action_path == "/portal/doctor/modules/TEL"
    assert "New Telemedicine appointment scheduled for" in doctor_notice.message
    assert "IST" in doctor_notice.message
    repeat_approval = rec.post(
        f"/api/v1/telemedicine/bookings/{b_data['id']}/approve/", format="json"
    )
    assert repeat_approval.status_code == 409, _err_ctx(repeat_approval)
    assert Notification.objects.filter(
        recipient_user=env["doc_user_1"], event_key=doctor_notice_key
    ).count() == 1

    # Duplicate slot booking by another patient returns 409 APPOINTMENT_SLOT_UNAVAILABLE
    c_p2 = PatientConsent.objects.create(
        patient=env["patient_2"],
        consent_type="telemedicine",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    dup_slot = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_2"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(c_p2.id),
            "start_at": first_slot["start_at"],
            "end_at": first_slot["end_at"],
            "service_code": env["svc_gen"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-dup-slot-{uuid.uuid4()}",
    )
    assert dup_slot.status_code == 409, _err_ctx(dup_slot)
    assert dup_slot.data["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"

    # 4. Fail-closed session start: no config -> 424; unapproved config -> 424; default adapter -> 424
    start_no_cfg = doc1.post(
        f"/api/v1/telemedicine/sessions/{b_data['id']}/start/", format="json"
    )
    assert start_no_cfg.status_code == 424, _err_ctx(start_no_cfg)
    assert start_no_cfg.data["error"]["code"] == "TELEMEDICINE_PROVIDER_UNAVAILABLE"

    cfg_unapp = admin.post(
        "/api/v1/telemedicine/providers/",
        {
            "provider_code": "WEBRTC-HOSP",
            "provider_name": "Pending Regulatory Telehealth",
            "adapter_key": "fail_closed",
            "is_active": True,
            "is_regulatory_approved": False,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prov-1-{uuid.uuid4()}",
    )
    assert cfg_unapp.status_code == 201, _err_ctx(cfg_unapp)

    start_unapp = doc1.post(
        f"/api/v1/telemedicine/sessions/{b_data['id']}/start/", format="json"
    )
    assert start_unapp.status_code == 424, _err_ctx(start_unapp)
    assert start_unapp.data["error"]["code"] == "TELEMEDICINE_REGULATORY_APPROVAL_REQUIRED"

    cfg_app = admin.post(
        "/api/v1/telemedicine/providers/",
        {
            "provider_code": "WEBRTC-HOSP",
            "provider_name": "Approved Telehealth Config",
            "adapter_key": "fail_closed",
            "is_active": True,
            "is_regulatory_approved": True,
            "regulatory_reference": "MOHFW-TPG-2020-LKSH-01",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prov-2-{uuid.uuid4()}",
    )
    assert cfg_app.status_code == 200, _err_ctx(cfg_app)

    start_fail_adapter = doc1.post(
        f"/api/v1/telemedicine/sessions/{b_data['id']}/start/", format="json"
    )
    assert start_fail_adapter.status_code == 424, _err_ctx(start_fail_adapter)
    assert start_fail_adapter.data["error"]["code"] == "TELEMEDICINE_PROVIDER_UNAVAILABLE"
    assert TelemedicineConsultation.objects.get(id=b_data["id"]).encounter is None


@pytest.mark.django_db(transaction=True)
def test_tel_and_opd_share_atomic_doctor_slot_conflicts_and_approval_rechecks():
    env = _setup_tel_env()
    rec = env["rec_client"]
    pat = env["pat_client"]
    availability = rec.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-07"
    )
    assert availability.status_code == 200, _err_ctx(availability)
    slots = _data(availability)["slots"]
    assert len(slots) >= 3

    consent_response = pat.post(
        "/api/v1/telemedicine/consents/",
        {"consent_type": "telemedicine", "witness_name": ""},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-opd-consent-{uuid.uuid4()}",
    )
    assert consent_response.status_code == 201, _err_ctx(consent_response)
    consent_id = _data(consent_response)["id"]

    def book_opd(patient_id: uuid.UUID, slot: dict, key: str, *, client=None):
        return (client or rec).post(
            "/api/v1/appointments/",
            {
                "patient_id": str(patient_id),
                "doctor_id": str(env["doc_profile_1"].id),
                "department_id": str(env["opd_dept"].id),
                "start_at": slot["start_at"],
                "end_at": slot["end_at"],
                "visit_type": "new",
                "booking_source": "counter",
                "remarks": "Synthetic OPD/TEL conflict regression",
                "service_code": env["svc_gen"].service_code,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def book_tel(patient_id: uuid.UUID | None, slot: dict, key: str, *, client=None):
        payload = {
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": consent_id,
            "start_at": slot["start_at"],
            "end_at": slot["end_at"],
            "service_code": env["svc_gen"].service_code,
            "modality": "video",
        }
        if patient_id is not None:
            payload["patient_id"] = str(patient_id)
        return (client or rec).post(
            "/api/v1/telemedicine/bookings/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    # Portal requests do not reserve a slot until Reception approves them.
    pending = book_tel(None, slots[0], f"tel-opd-pending-{uuid.uuid4()}", client=pat)
    assert pending.status_code == 201, _err_ctx(pending)
    pending_id = _data(pending)["id"]
    opd_first = book_opd(
        env["patient_2"].id, slots[0], f"opd-before-tel-approval-{uuid.uuid4()}"
    )
    assert opd_first.status_code == 201, _err_ctx(opd_first)
    approval_conflict = rec.post(
        f"/api/v1/telemedicine/bookings/{pending_id}/approve/", format="json"
    )
    assert approval_conflict.status_code == 409, _err_ctx(approval_conflict)
    assert approval_conflict.data["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"
    assert (
        TelemedicineConsultation.objects.get(id=pending_id).status
        == TelemedicineConsultationStatus.REQUESTED
    )
    assert not Notification.objects.filter(
        recipient_user=env["doc_user_1"], event_key=f"tel-conf-{pending_id}"
    ).exists()

    # A confirmed TEL reservation blocks a later ordinary OPD appointment.
    patient_two_consent = PatientConsent.objects.create(
        patient=env["patient_2"],
        consent_type="telemedicine",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    patient_two_tel = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_2"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(patient_two_consent.id),
            "start_at": slots[1]["start_at"],
            "end_at": slots[1]["end_at"],
            "service_code": env["svc_gen"].service_code,
            "modality": "video",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-before-opd-{uuid.uuid4()}",
    )
    assert patient_two_tel.status_code == 201, _err_ctx(patient_two_tel)
    direct_consultation_id = _data(patient_two_tel)["id"]
    assert Notification.objects.filter(
        recipient_user=env["doc_user_1"],
        event_key=f"tel-conf-{direct_consultation_id}",
        action_path="/portal/doctor/modules/TEL",
    ).exists()
    opd_conflict = book_opd(
        env["patient_1"].id, slots[1], f"opd-after-tel-{uuid.uuid4()}"
    )
    assert opd_conflict.status_code == 409, _err_ctx(opd_conflict)
    assert opd_conflict.data["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"

    # Simultaneous ordinary OPD and confirmed TEL bookings share the same doctor lock
    # and PostgreSQL exclusion constraint: exactly one request may reserve this slot.
    def competing_opd() -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            return book_opd(
                env["patient_2"].id,
                slots[2],
                f"opd-race-{uuid.uuid4()}",
                client=cli,
            ).status_code
        finally:
            connections.close_all()

    def competing_tel() -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            return book_tel(
                env["patient_1"].id,
                slots[2],
                f"tel-race-{uuid.uuid4()}",
                client=cli,
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        race_statuses = [
            pool.submit(competing_opd),
            pool.submit(competing_tel),
        ]
        race_statuses = [future.result() for future in race_statuses]
    assert sorted(race_statuses) == [201, 409], race_statuses
    active_race_bookings = Appointment.objects.filter(
        doctor=env["doc_profile_1"],
        start_at__lt=slots[2]["end_at"],
        end_at__gt=slots[2]["start_at"],
        status=AppointmentStatus.CONFIRMED,
    )
    assert active_race_bookings.count() == 1


@pytest.mark.django_db
def test_tel_live_session_join_tokens_emr_rx_billing_followup_and_rural_handoff(monkeypatch):
    env = _setup_tel_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    doc1 = env["doc1_client"]
    pat = env["pat_client"]
    nurse = env["nurse_client"]

    # Configure active & regulatory-approved provider record
    cfg_res = admin.post(
        "/api/v1/telemedicine/providers/",
        {
            "provider_code": "STUB-WEBRTC",
            "provider_name": "Verified Telehealth Provider",
            "adapter_key": "stub_webrtc",
            "is_active": True,
            "is_regulatory_approved": True,
            "regulatory_reference": "REG-LKSH-TEL-2026",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"live-prov-{uuid.uuid4()}",
    )
    assert cfg_res.status_code == 201, _err_ctx(cfg_res)

    stub = _StubCompliantVideoAdapter()
    monkeypatch.setattr(
        "apps.telemedicine.services.get_video_provider_adapter", lambda _cfg: stub
    )

    avail = rec.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-07"
    )
    assert avail.status_code == 200, _err_ctx(avail)
    slots = _data(avail)["slots"]

    # Session 1: verify consent withdrawal revokes join tokens immediately
    c1_res = rec.post(
        "/api/v1/telemedicine/consents/",
        {"patient_id": str(env["patient_1"].id), "consent_type": "telemedicine"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"c1-{uuid.uuid4()}",
    )
    assert c1_res.status_code == 201, _err_ctx(c1_res)
    c1_id = _data(c1_res)["id"]

    b1 = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": c1_id,
            "start_at": slots[0]["start_at"],
            "end_at": slots[0]["end_at"],
            "service_code": env["svc_gen"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"b1-{uuid.uuid4()}",
    )
    assert b1.status_code == 201, _err_ctx(b1)
    s1_id = _data(b1)["id"]

    s1_start = doc1.post(f"/api/v1/telemedicine/sessions/{s1_id}/start/", format="json")
    assert s1_start.status_code == 200, _err_ctx(s1_start)
    assert _data(s1_start)["status"] == TelemedicineConsultationStatus.IN_SESSION
    assert _data(s1_start)["encounter"] is not None

    j_doc = doc1.post(f"/api/v1/telemedicine/sessions/{s1_id}/join-token/", format="json")
    assert j_doc.status_code == 200, _err_ctx(j_doc)
    assert _data(j_doc)["role_type"] == TelemedicineParticipantRole.DOCTOR
    assert _data(j_doc)["participant_token"]

    j_pat = pat.post(f"/api/v1/telemedicine/sessions/{s1_id}/join-token/", format="json")
    assert j_pat.status_code == 200, _err_ctx(j_pat)
    assert _data(j_pat)["role_type"] == TelemedicineParticipantRole.PATIENT

    # Detail response enforces canonical envelope and NEVER exposes raw participant tokens
    detail_res = pat.get(f"/api/v1/telemedicine/sessions/{s1_id}/")
    assert detail_res.status_code == 200, _err_ctx(detail_res)
    detail_data = _data(detail_res)
    assert "participant_token" not in detail_data
    raw_detail_body = detail_res.content.decode("utf-8")
    assert _data(j_doc)["participant_token"] not in raw_detail_body
    assert _data(j_pat)["participant_token"] not in raw_detail_body

    # Withdrawing consent revokes existing tokens, triggers provider room revocation, terminates active session & frees slot
    wd = pat.post(
        f"/api/v1/telemedicine/consents/{c1_id}/withdraw/",
        {"withdrawal_reason": "Patient prefers in-person OPD"},
        format="json",
    )
    assert wd.status_code == 200, _err_ctx(wd)
    assert f"ROOM-{_data(b1)['consultation_number']}" in stub.revoked_rooms
    assert (
        TelemedicineParticipantAccess.objects.filter(
            consultation_id=s1_id, revoked_at__isnull=True
        ).count()
        == 0
    )
    assert (
        TelemedicineConsultation.objects.get(id=s1_id).status
        == TelemedicineConsultationStatus.CANCELLED
    )
    j_revoked = pat.post(
        f"/api/v1/telemedicine/sessions/{s1_id}/join-token/", format="json"
    )
    assert j_revoked.status_code == 409, _err_ctx(j_revoked)
    assert j_revoked.data["error"]["code"] in ("SESSION_NOT_ACTIVE", "CONSENT_NOT_GRANTED")

    # Unconfigured tariff fails closed with 422 TARIFF_NOT_CONFIGURED on booking
    no_tariff_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="CONS-TEL-NOTARIFF",
        defaults={
            "name": "Unpriced Teleconsult",
            "service_category": "CONSULTATION",
            "department": env["opd_dept"],
            "is_active": True,
        },
    )
    no_tariff_res = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(
                PatientConsent.objects.create(
                    patient=env["patient_1"],
                    consent_type="telemedicine",
                    consent_status=ConsentStatus.GRANTED,
                    captured_by_id=env["rec_user"].id,
                ).id
            ),
            "start_at": slots[3]["start_at"],
            "end_at": slots[3]["end_at"],
            "service_code": no_tariff_svc.service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"no-tariff-{uuid.uuid4()}",
    )
    assert no_tariff_res.status_code == 422, _err_ctx(no_tariff_res)
    assert no_tariff_res.data["error"]["code"] == "TARIFF_NOT_CONFIGURED"

    # Session 2: Full clinical workflow -> start -> EMR note -> Rx -> complete -> Billing + Follow-up -> History
    c2_res = pat.post(
        "/api/v1/telemedicine/consents/",
        {"consent_type": "telemedicine"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"c2-{uuid.uuid4()}",
    )
    assert c2_res.status_code == 201, _err_ctx(c2_res)
    c2_id = _data(c2_res)["id"]

    b2 = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": c2_id,
            "start_at": slots[1]["start_at"],
            "end_at": slots[1]["end_at"],
            "service_code": env["svc_gen"].service_code,
            "chief_complaint": "Video follow-up",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"b2-{uuid.uuid4()}",
    )
    assert b2.status_code == 201, _err_ctx(b2)
    s2_id = _data(b2)["id"]

    s2_start = doc1.post(f"/api/v1/telemedicine/sessions/{s2_id}/start/", format="json")
    assert s2_start.status_code == 200, _err_ctx(s2_start)
    s2_enc_id = str(_data(s2_start)["encounter"])
    configure_outpatient_payer_selection(
        hospital_id=env["hospital"].id, encounter_id=s2_enc_id,
        actor_user=env["doc_user_1"], self_pay=True,
    )

    note_res = doc1.post(
        f"/api/v1/telemedicine/sessions/{s2_id}/clinical-note/",
        {
            "note_type": "consultation",
            "note_status": "draft",
            "content": {
                "chief_complaint": "Viral URI resolution check",
                "assessment": "Improving",
                "plan": "Continue hydration and rest",
            },
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-note-{uuid.uuid4()}",
    )
    assert note_res.status_code == 201, _err_ctx(note_res)
    assert ClinicalNote.objects.filter(encounter_id=s2_enc_id).exists()

    rx_res = doc1.post(
        f"/api/v1/telemedicine/sessions/{s2_id}/prescription/",
        {
            "clinical_instructions": "Take warm saline gargles twice daily",
            "items": [],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-rx-{uuid.uuid4()}",
    )
    assert rx_res.status_code == 201, _err_ctx(rx_res)
    assert Prescription.objects.filter(encounter_id=s2_enc_id).exists()

    comp_res = doc1.post(
        f"/api/v1/telemedicine/sessions/{s2_id}/complete/",
        {
            "clinical_summary": "Patient stable via video review",
            "follow_up_date": "2026-12-21",
            "follow_up_instructions": "Book video follow-up if fever recurs.",
            "follow_up_warning_signs": "High fever or dyspnea",
            "issue_billing_charge": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-comp-{uuid.uuid4()}",
    )
    assert comp_res.status_code == 200, _err_ctx(comp_res)
    comp_data = _data(comp_res)
    assert comp_data["status"] == TelemedicineConsultationStatus.COMPLETED
    assert comp_data["charge_trace"]["charge_key"] == "tel-consult"

    # Draft EMR note auto-finalized & canonical OpdFollowUpPlan recorded
    assert ClinicalNote.objects.filter(
        encounter_id=s2_enc_id, note_status=NoteStatus.FINAL
    ).exists()
    assert OpdFollowUpPlan.objects.filter(encounter_id=s2_enc_id).exists()

    # Duplicate completion with new Idempotency-Key cannot double-charge or double-complete
    comp_dup = doc1.post(
        f"/api/v1/telemedicine/sessions/{s2_id}/complete/",
        {"issue_billing_charge": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-comp-dup-{uuid.uuid4()}",
    )
    assert comp_dup.status_code == 409, _err_ctx(comp_dup)

    # Consume emitted billing.charge_requested.v1 outbox event into BillingChargeRequest cleanly
    outbox_row = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1",
        aggregate_type="TelemedicineConsultation",
        aggregate_id=s2_id,
    )
    consume_res = consume_billing_charge_requested_event(outbox_row.payload)
    assert consume_res.status in ("processed", "idempotent")
    assert consume_res.charge_request is not None
    assert consume_res.charge_request.charge_key == "tel-consult"

    # Longitudinal history visible to both Patient Portal (own) and Doctor (scoped)
    pat_hist = pat.get("/api/v1/telemedicine/history/")
    assert pat_hist.status_code == 200, _err_ctx(pat_hist)
    assert any(str(row["id"]) == str(s2_id) for row in _data(pat_hist))

    # FR-RUR -> FR-TEL documented handoff creates linked TelemedicineConsultation & updates status
    rur_create = nurse.post(
        "/api/v1/rural/telemedicine-requests/",
        {
            "patient_id": str(env["patient_1"].id),
            "department_id": str(env["opd_dept"].id),
            "preferred_doctor_id": str(env["doc_profile_1"].id),
            "consent_record_id": c2_id,
            "clinical_summary": "Outreach camp vitals tele-consult needed",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rur-tel-{uuid.uuid4()}",
    )
    assert rur_create.status_code == 201, _err_ctx(rur_create)
    rur_id = _data(rur_create)["id"]

    rur_dispatch = nurse.post(
        f"/api/v1/rural/telemedicine-requests/{rur_id}/dispatch/", format="json"
    )
    assert rur_dispatch.status_code == 200, _err_ctx(rur_dispatch)
    rur_disp_data = _data(rur_dispatch)
    assert rur_disp_data["status"] == "dispatched"
    linked_tel = TelemedicineConsultation.objects.get(
        id=rur_disp_data["telemedicine_consultation_id"]
    )
    assert linked_tel.booking_mode == "assisted_rural"
    assert str(linked_tel.rural_request_id) == str(rur_id)


@pytest.mark.django_db
def test_tel_rbac_ownership_department_isolation_and_audit():
    env = _setup_tel_env()
    env["patient_1"].mobile_primary = "+919876543210"
    env["patient_1"].save(update_fields=["mobile_primary"])
    rec = env["rec_client"]
    doc1 = env["doc1_client"]
    doc2 = env["doc2_client"]
    other_doc = env["other_doc_client"]
    aud = env["auditor_client"]
    it_cli = env["it_client"]
    pat = env["pat_client"]
    pat2 = env["pat2_client"]

    avail = rec.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-07"
    )
    slot = _data(avail)["slots"][0]
    c1 = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="telemedicine",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    b_res = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(c1.id),
            "start_at": slot["start_at"],
            "end_at": slot["end_at"],
            "service_code": env["svc_gen"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rbac-book-{uuid.uuid4()}",
    )
    assert b_res.status_code == 201, _err_ctx(b_res)
    cid = _data(b_res)["id"]

    # Doctor collection reads are assigned-practitioner scoped even where the
    # role's effective permission is hospital-scoped.
    assigned_consultations = _data(doc1.get("/api/v1/telemedicine/sessions/"))
    other_doctor_consultations = _data(other_doc.get("/api/v1/telemedicine/sessions/"))
    assert any(item["id"] == cid for item in assigned_consultations)
    assert all(item["id"] != cid for item in other_doctor_consultations)

    # Patient phone is available only on the assigned Doctor's detail response,
    # never on consultation lists or Patient/Reception detail responses.
    doctor_detail = doc1.get(f"/api/v1/telemedicine/sessions/{cid}/")
    assert doctor_detail.status_code == 200, _err_ctx(doctor_detail)
    assert _data(doctor_detail)["patient_phone"] == "+919876543210"
    assert not any("patient_phone" in item for item in assigned_consultations)
    patient_detail = pat.get(f"/api/v1/telemedicine/sessions/{cid}/")
    assert patient_detail.status_code == 200, _err_ctx(patient_detail)
    assert "patient_phone" not in _data(patient_detail)
    reception_detail = rec.get(f"/api/v1/telemedicine/sessions/{cid}/")
    assert reception_detail.status_code == 200, _err_ctx(reception_detail)
    assert "patient_phone" not in _data(reception_detail)
    assert other_doc.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 403
    assert AuditEvent.objects.filter(
        actor_user=env["doc_user_1"],
        action="tel.patient_contact.viewed",
        resource_id=env["patient_1"].id,
        outcome=AuditOutcome.SUCCESS,
    ).exists()

    # Patient 2 cannot read Patient 1's consent, consultation detail, join-token, or cancel
    assert pat2.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 403
    assert pat2.post(f"/api/v1/telemedicine/sessions/{cid}/join-token/", format="json").status_code == 403
    assert (
        pat2.post(
            f"/api/v1/telemedicine/sessions/{cid}/cancel/",
            {"reason": "Unauthorized cancel"},
            format="json",
        ).status_code
        == 403
    )

    # Cross-department doctor (cardio_dept) cannot view or start opd_dept consultation
    assert doc2.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 403
    assert doc2.post(f"/api/v1/telemedicine/sessions/{cid}/start/", format="json").status_code == 403

    # Same-department non-assigned doctor cannot hijack session start
    assert other_doc.post(f"/api/v1/telemedicine/sessions/{cid}/start/", format="json").status_code == 403

    # Receptionist & Admin cannot start or clinically document teleconsultations
    assert rec.post(f"/api/v1/telemedicine/sessions/{cid}/start/", format="json").status_code == 403

    # R-15 Auditor read-only (GET 200, writes 403)
    for path in (
        "/api/v1/telemedicine/providers/",
        "/api/v1/telemedicine/consents/",
        "/api/v1/telemedicine/sessions/",
    ):
        assert aud.get(path).status_code == 200, path
    assert aud.post(f"/api/v1/telemedicine/sessions/{cid}/start/", format="json").status_code == 403

    # R-16 IT Admin denied clinical/teleconsultation access
    assert it_cli.get("/api/v1/telemedicine/sessions/").status_code == 403
    assert doc1.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 200
    assert pat.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 200

    # A department permission with no department on the active grant must not
    # become hospital-wide when TEL supplies resource scope from the session.
    doc1_user_role = env["doc1_grant"].user_role
    assigned_department_id = doc1_user_role.department_id
    doc1_user_role.department = None
    doc1_user_role.save(update_fields=["department"])
    assert doc1.get(f"/api/v1/telemedicine/sessions/{cid}/").status_code == 403
    doc1_user_role.department_id = assigned_department_id
    doc1_user_role.save(update_fields=["department"])

    assert AuditEvent.objects.filter(
        module_code="FR-TEL", outcome=AuditOutcome.DENIED
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_tel_transaction_rollback_concurrency_and_seed_demo_idempotency(
    monkeypatch, settings
):
    env = _setup_tel_env()
    rec = env["rec_client"]

    # Pre-seed an active consent and fetch Tuesday slots (sched_1_tue)
    consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="telemedicine",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    avail = rec.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-08"
    )
    assert avail.status_code == 200, _err_ctx(avail)
    slots = _data(avail)["slots"]
    assert len(slots) >= 6

    # 1. Transaction rollback on outbox failure returns canonical 500 & rolls back Appointment + Consultation + Seq
    outbox_mock = Mock(side_effect=RuntimeError("Outbox write failed"))
    monkeypatch.setattr("apps.telemedicine.services._emit_tel_outbox", outbox_mock)

    before_consults = TelemedicineConsultation.objects.count()
    before_appts = Appointment.objects.count()
    before_outbox = IntegrationOutbox.objects.count()
    before_audits = AuditEvent.objects.count()
    seq_obj = DocumentNumberSequence.objects.filter(
        document_type="TELEMEDICINE_SESSION"
    ).first()
    before_seq_val = seq_obj.current_value if seq_obj else None

    rb_key = f"rb-tel-{uuid.uuid4()}"
    rb_payload = {
        "patient_id": str(env["patient_1"].id),
        "doctor_id": str(env["doc_profile_1"].id),
        "department_id": str(env["opd_dept"].id),
        "consent_record_id": str(consent.id),
        "start_at": slots[0]["start_at"],
        "end_at": slots[0]["end_at"],
        "service_code": env["svc_gen"].service_code,
    }
    try:
        rb_res = rec.post(
            "/api/v1/telemedicine/bookings/",
            rb_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
    finally:
        monkeypatch.undo()

    outbox_mock.assert_called_once()
    assert rb_res.status_code == 500, _err_ctx(rb_res)
    assert rb_res.data["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert TelemedicineConsultation.objects.count() == before_consults
    assert Appointment.objects.count() == before_appts
    assert IntegrationOutbox.objects.count() == before_outbox
    assert AuditEvent.objects.count() == before_audits + 1
    operational_failure = AuditEvent.objects.get(
        request_id=rb_res.data["error"]["request_id"],
        action="sys.operational_failure",
        module_code="FR-SYS",
        resource_type="OperationalError",
        outcome=AuditOutcome.FAILURE,
    )
    assert operational_failure.reason == "api"
    assert operational_failure.after_snapshot == {
        "category": "RuntimeError",
        "severity": "error",
    }
    after_seq = DocumentNumberSequence.objects.filter(
        document_type="TELEMEDICINE_SESSION"
    ).first()
    assert (after_seq.current_value if after_seq else None) == before_seq_val

    retry_res = rec.post(
        "/api/v1/telemedicine/bookings/",
        rb_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)

    # 2. Concurrent same-key booking -> [200, 200, 200, 201], single TEL- sequence, 409 mismatch
    seq_before_conc = DocumentNumberSequence.objects.filter(
        document_type="TELEMEDICINE_SESSION"
    ).first()
    conc_seq_start = seq_before_conc.current_value if seq_before_conc else 0
    shared_key = f"conc-tel-{uuid.uuid4()}"
    shared_payload = {
        "patient_id": str(env["patient_1"].id),
        "doctor_id": str(env["doc_profile_1"].id),
        "department_id": str(env["opd_dept"].id),
        "consent_record_id": str(consent.id),
        "start_at": slots[1]["start_at"],
        "end_at": slots[1]["end_at"],
        "service_code": env["svc_gen"].service_code,
    }

    def _same_key_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            resp = cli.post(
                "/api/v1/telemedicine/bookings/",
                shared_payload,
                format="json",
                HTTP_IDEMPOTENCY_KEY=shared_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_same_key_worker, range(4)))
    assert sorted(statuses) == [200, 200, 200, 201], statuses
    assert (
        DocumentNumberSequence.objects.get(
            document_type="TELEMEDICINE_SESSION"
        ).current_value
        == conc_seq_start + 1
    )

    mismatch = rec.post(
        "/api/v1/telemedicine/bookings/",
        {**shared_payload, "chief_complaint": "Tampered"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=shared_key,
    )
    assert mismatch.status_code == 409, _err_ctx(mismatch)

    # 3. 4 concurrent different-key requests on SAME slot -> 1x 201 + 3x 409 (no double-booking!)
    def _contended_slot_worker(idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            resp = cli.post(
                "/api/v1/telemedicine/bookings/",
                {
                    "patient_id": str(env["patient_1"].id),
                    "doctor_id": str(env["doc_profile_1"].id),
                    "department_id": str(env["opd_dept"].id),
                    "consent_record_id": str(consent.id),
                    "start_at": slots[2]["start_at"],
                    "end_at": slots[2]["end_at"],
                    "service_code": env["svc_gen"].service_code,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"slot-race-{idx}-{uuid.uuid4()}",
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        race_statuses = list(pool.map(_contended_slot_worker, range(4)))
    assert sorted(race_statuses) == [201, 409, 409, 409], race_statuses

    # 3b. Concurrent session start and completion on one consultation -> single Encounter, single Billing charge
    TelemedicineProviderConfig.objects.create(
        hospital=env["hospital"],
        provider_code="CONC-PROV",
        provider_name="Concurrent Stub Config",
        adapter_key="stub_webrtc",
        is_active=True,
        is_regulatory_approved=True,
        regulatory_reference="REG-CONC-2026",
        approved_by=env["admin_user"],
        approved_at=timezone.now(),
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    stub = _StubCompliantVideoAdapter()
    monkeypatch.setattr("apps.telemedicine.services.get_video_provider_adapter", lambda _cfg: stub)
    c_consult_res = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(consent.id),
            "start_at": slots[3]["start_at"],
            "end_at": slots[3]["end_at"],
            "service_code": env["svc_gen"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"conc-lifecycle-b-{uuid.uuid4()}",
    )
    assert c_consult_res.status_code == 201, _err_ctx(c_consult_res)
    conc_cid = _data(c_consult_res)["id"]

    def _start_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["doc_user_1"], env["doc1_grant"])
            return cli.post(
                f"/api/v1/telemedicine/sessions/{conc_cid}/start/", format="json"
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        start_statuses = list(pool.map(_start_worker, range(4)))
    assert all(code == 200 for code in start_statuses), start_statuses
    conc_obj = TelemedicineConsultation.objects.get(id=conc_cid)
    assert conc_obj.encounter_id is not None
    assert Encounter.objects.filter(appointment_id=conc_obj.appointment_id).count() == 1

    def _comp_worker(idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["doc_user_1"], env["doc1_grant"])
            return cli.post(
                f"/api/v1/telemedicine/sessions/{conc_cid}/complete/",
                {"clinical_summary": "Done", "issue_billing_charge": True},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"comp-race-{idx}-{uuid.uuid4()}",
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        comp_statuses = list(pool.map(_comp_worker, range(4)))
    assert sorted(comp_statuses) == [200, 409, 409, 409], comp_statuses
    assert TelemedicineChargeTrace.objects.filter(consultation_id=conc_cid).count() == 1
    monkeypatch.undo()

    # 4. seed_demo idempotency verification for FR-TEL
    settings.DEBUG = True
    call_command("seed_demo")
    ws_count_1 = Workspace.objects.count()
    call_command("seed_demo")
    assert Workspace.objects.count() == ws_count_1 == len(V4_PORTALS)
    assert Permission.objects.filter(module_code="FR-TEL").count() == 16
    assert DocumentNumberSequence.objects.filter(
        document_type="TELEMEDICINE_SESSION"
    ).exists()


@pytest.mark.django_db
def test_tel_manual_telephone_provider_starts_and_completes_consultation_when_approved():
    env = _setup_tel_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    doc = env["doc1_client"]

    prov_res = admin.post(
        "/api/v1/telemedicine/providers/",
        {
            "provider_code": "MANUAL-PHONE",
            "provider_name": "Hospital Manual Telephone Consultation",
            "adapter_key": "manual_telephone",
            "is_active": True,
            "is_regulatory_approved": True,
            "regulatory_reference": "HOSP-TEL-PHONE-2026-01",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-manual-prov-{uuid.uuid4()}",
    )
    assert prov_res.status_code == 201, _err_ctx(prov_res)

    avail = rec.get(
        f"/api/v1/telemedicine/availability/?doctor_id={env['doc_profile_1'].id}&date=2026-12-07"
    )
    slot = _data(avail)["slots"][0]
    consent_res = rec.post(
        "/api/v1/telemedicine/consents/",
        {"patient_id": str(env["patient_1"].id), "consent_type": "telemedicine"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-manual-c-{uuid.uuid4()}",
    )
    booking_res = rec.post(
        "/api/v1/telemedicine/bookings/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": _data(consent_res)["id"],
            "start_at": slot["start_at"],
            "end_at": slot["end_at"],
            "modality": "audio_fallback",
            "service_code": env["svc_gen"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-manual-b-{uuid.uuid4()}",
    )
    assert booking_res.status_code == 201, _err_ctx(booking_res)
    cid = _data(booking_res)["id"]

    start_res = doc.post(f"/api/v1/telemedicine/sessions/{cid}/start/", format="json")
    assert start_res.status_code == 200, _err_ctx(start_res)
    started = _data(start_res)
    assert started["status"] == TelemedicineConsultationStatus.IN_SESSION
    assert started["provider_adapter_key"] == "manual_telephone"
    assert started["encounter"] is not None

    complete_res = doc.post(
        f"/api/v1/telemedicine/sessions/{cid}/complete/",
        {"clinical_summary": "Manual phone review completed.", "issue_billing_charge": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-manual-done-{uuid.uuid4()}",
    )
    assert complete_res.status_code == 200, _err_ctx(complete_res)
    assert _data(complete_res)["status"] == TelemedicineConsultationStatus.COMPLETED
    assert TelemedicineChargeTrace.objects.filter(consultation_id=cid).count() == 1
