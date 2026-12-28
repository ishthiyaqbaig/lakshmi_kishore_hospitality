from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import DocumentNumberSequence
from apps.appointments.models import QueueToken
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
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
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import (
    ConsentStatus,
    Patient,
    PatientConsent,
    PreferredLanguage,
)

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
    RuralConcessionTag,
    RuralReferralStatus,
    RuralReferralTrack,
)
from .serializers import (
    AssistedGuardianInputSerializer,
    AssistedRuralPatientCreateSerializer,
    AssistedRuralPatientResponseSerializer,
    AssistedTelemedicineCreateSerializer,
    AssistedTelemedicineRequestSerializer,
    DowntimeItemReconcileSerializer,
    DowntimeSyncBatchCreateSerializer,
    DowntimeSyncBatchSerializer,
    DowntimeSyncEntryInputSerializer,
    DowntimeSyncItemSerializer,
    GovernmentSchemeInfoSerializer,
    GovernmentSchemeInfoUpsertSerializer,
    HealthCampCreateSerializer,
    HealthCampEnrollSerializer,
    HealthCampRegistrationSerializer,
    HealthCampSerializer,
    HealthCampUpdateSerializer,
    RegionalAnnouncementRequestSerializer,
    RuralConcessionReviewSerializer,
    RuralConcessionTagCreateSerializer,
    RuralConcessionTagSerializer,
    RuralEnumSchemaCoverageMixin,
    RuralReferralCreateSerializer,
    RuralReferralTrackSerializer,
    RuralReferralUpdateSerializer,
    VillageReportRowSerializer,
)

PASSWORD = "synthetic-dev-password-only"

RUR_PERMISSIONS_ALL = [
    ("assisted_patient", PermissionAction.VIEW),
    ("assisted_patient", PermissionAction.CREATE),
    ("assisted_patient", PermissionAction.UPDATE),
    ("camp", PermissionAction.VIEW),
    ("camp", PermissionAction.CREATE),
    ("camp", PermissionAction.UPDATE),
    ("referral", PermissionAction.VIEW),
    ("referral", PermissionAction.CREATE),
    ("referral", PermissionAction.UPDATE),
    ("scheme_info", PermissionAction.VIEW),
    ("scheme_info", PermissionAction.CONFIGURE),
    ("concession_tag", PermissionAction.VIEW),
    ("concession_tag", PermissionAction.CREATE),
    ("concession_tag", PermissionAction.APPROVE),
    ("telemedicine_assist", PermissionAction.VIEW),
    ("telemedicine_assist", PermissionAction.CREATE),
    ("downtime_batch", PermissionAction.VIEW),
    ("downtime_batch", PermissionAction.CREATE),
    ("downtime_batch", PermissionAction.APPROVE),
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
        defaults={
            "description": f"{module_code} {resource_code} {action}",
        },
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


def _setup_rur_env():
    fx = seed_appointment_fixtures()
    hospital = fx["hospital"]
    hospital.address_line = "MG Road, Labbipet"
    hospital.district = "NTR District"
    hospital.state = "Andhra Pradesh"
    hospital.pin_code = "520010"
    hospital.registration_number = "LKSH-REG-001"
    hospital.save()

    now = timezone.now()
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
    r10 = Role.objects.get(code="R-10")
    r15, _ = Role.objects.get_or_create(
        code="R-15",
        defaults={"name": "Auditor", "is_system_role": True},
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in RUR_PERMISSIONS_ALL:
        _grant_perm(r01, "FR-RUR", res, act, ScopeType.HOSPITAL)
        if not (res == "assisted_patient" and act == PermissionAction.UPDATE):
            _grant_perm(r02, "FR-RUR", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("assisted_patient", PermissionAction.VIEW),
        ("camp", PermissionAction.VIEW),
        ("camp", PermissionAction.CREATE),
        ("camp", PermissionAction.UPDATE),
        ("referral", PermissionAction.VIEW),
        ("referral", PermissionAction.CREATE),
        ("referral", PermissionAction.UPDATE),
        ("scheme_info", PermissionAction.VIEW),
        ("concession_tag", PermissionAction.VIEW),
        ("concession_tag", PermissionAction.CREATE),
        ("telemedicine_assist", PermissionAction.CREATE),
        ("report", PermissionAction.VIEW),
    ):
        _grant_perm(r03, "FR-RUR", res, act, ScopeType.DEPARTMENT)

    for res, act in (
        ("assisted_patient", PermissionAction.VIEW),
        ("camp", PermissionAction.VIEW),
        ("referral", PermissionAction.VIEW),
        ("scheme_info", PermissionAction.VIEW),
        ("telemedicine_assist", PermissionAction.CREATE),
    ):
        _grant_perm(r04, "FR-RUR", res, act, ScopeType.DEPARTMENT)

    for res, act in RUR_PERMISSIONS_ALL:
        if (res, act) in (
            ("scheme_info", PermissionAction.CONFIGURE),
            ("concession_tag", PermissionAction.APPROVE),
            ("telemedicine_assist", PermissionAction.VIEW),
        ):
            continue
        _grant_perm(r05, "FR-RUR", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("scheme_info", PermissionAction.VIEW),
        ("concession_tag", PermissionAction.VIEW),
        ("concession_tag", PermissionAction.APPROVE),
        ("report", PermissionAction.VIEW),
    ):
        _grant_perm(r10, "FR-RUR", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("assisted_patient", PermissionAction.VIEW),
        ("camp", PermissionAction.VIEW),
        ("referral", PermissionAction.VIEW),
        ("scheme_info", PermissionAction.VIEW),
        ("concession_tag", PermissionAction.VIEW),
        ("downtime_batch", PermissionAction.VIEW),
        ("report", PermissionAction.VIEW),
    ):
        _grant_perm(r15, "FR-RUR", res, act, ScopeType.HOSPITAL)

    ws_adm = _get_portal_ws("administration")
    ws_nur = _get_portal_ws("nursing")
    ws_qual = _get_portal_ws("quality")
    _get_portal_ws("management")

    def _mk_staff(prefix: str, role: Role, dept, ws: Workspace):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            password=PASSWORD,
            first_name=prefix.title(),
            last_name="Staff",
            identity_type=IdentityType.STAFF,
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

    admin_user, admin_grant, admin_client = _mk_staff("ruradm", r01, None, ws_adm)
    nurse_user, nurse_grant, nurse_client = _mk_staff(
        "rurnur", r04, fx["opd_dept"], ws_nur
    )
    auditor_user, auditor_grant, auditor_client = _mk_staff("ruraud", r15, None, ws_qual)
    it_user, it_grant, it_client = _mk_staff("rurit", r16, None, ws_adm)

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    doc1_client = APIClient()
    _attach_session(doc1_client, fx["doc_user_1"], fx["doc1_grant"])
    doc2_client = APIClient()
    _attach_session(doc2_client, fx["doc_user_2"], fx["doc2_grant"])
    bil_client = APIClient()
    _attach_session(bil_client, fx["bil_user"], fx["bil_grant"])
    pat_client = APIClient()
    _attach_session(pat_client, fx["pat_user"], fx["pat_grant"])

    return {
        **fx,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "admin_client": admin_client,
        "nurse_user": nurse_user,
        "nurse_grant": nurse_grant,
        "nurse_client": nurse_client,
        "auditor_user": auditor_user,
        "auditor_grant": auditor_grant,
        "auditor_client": auditor_client,
        "it_user": it_user,
        "it_grant": it_grant,
        "it_client": it_client,
        "rec_client": rec_client,
        "doc1_client": doc1_client,
        "doc2_client": doc2_client,
        "bil_client": bil_client,
        "pat_client": pat_client,
    }


@pytest.mark.django_db
def test_rur_models_non_deletable_constraints_and_serializers():
    env = _setup_rur_env()
    for ser_cls in (
        AssistedGuardianInputSerializer,
        AssistedRuralPatientCreateSerializer,
        AssistedRuralPatientResponseSerializer,
        GovernmentSchemeInfoSerializer,
        GovernmentSchemeInfoUpsertSerializer,
        HealthCampSerializer,
        HealthCampCreateSerializer,
        HealthCampUpdateSerializer,
        HealthCampRegistrationSerializer,
        HealthCampEnrollSerializer,
        RuralReferralTrackSerializer,
        RuralReferralCreateSerializer,
        RuralReferralUpdateSerializer,
        RuralConcessionTagSerializer,
        RuralConcessionTagCreateSerializer,
        RuralConcessionReviewSerializer,
        AssistedTelemedicineRequestSerializer,
        AssistedTelemedicineCreateSerializer,
        RegionalAnnouncementRequestSerializer,
        DowntimeSyncEntryInputSerializer,
        DowntimeSyncBatchCreateSerializer,
        DowntimeSyncItemSerializer,
        DowntimeSyncBatchSerializer,
        DowntimeItemReconcileSerializer,
        VillageReportRowSerializer,
        RuralEnumSchemaCoverageMixin,
    ):
        assert len(ser_cls().fields) >= 1

    scheme = GovernmentSchemeInfo.objects.create(
        hospital=env["hospital"],
        scheme_code="NTR-VAIDYA",
        name_en="NTR Vaidyaseva Reference",
        official_authority="AP Health Authority",
        eligibility_summary_en="White ration card families (reference only).",
        approved_by=env["admin_user"],
        approved_at=timezone.now(),
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    camp = HealthCamp.objects.create(
        camp_code="CAMP-2026-000001",
        hospital=env["hospital"],
        department=env["opd_dept"],
        title_en="Nuzvid Rural Camp",
        village_or_locality="Nuzvid",
        district="Eluru",
        scheduled_date=date(2026, 12, 15),
        lead_user=env["rec_user"],
        created_by=env["rec_user"],
        updated_by=env["rec_user"],
    )
    camp_reg = HealthCampRegistration.objects.create(
        registration_number="CRG-2026-000001",
        hospital=env["hospital"],
        camp=camp,
        patient=env["patient_1"],
        department=env["opd_dept"],
        created_by=env["rec_user"],
    )
    ref = RuralReferralTrack.objects.create(
        tracking_number="RREF-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        camp=camp,
        department=env["opd_dept"],
        target_department=env["cardio_dept"],
        referral_reason="Outreach chest pain screening follow-up",
        created_by=env["rec_user"],
        updated_by=env["rec_user"],
    )
    tag = RuralConcessionTag.objects.create(
        tag_number="RCON-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        camp=camp,
        scheme_info=scheme,
        concession_category=ConcessionCategory.GOVT_SCHEME_BENEFICIARY,
        tagged_by=env["rec_user"],
    )
    consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="telemedicine_assisted",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    tel_req = AssistedTelemedicineRequest.objects.create(
        request_number="RTEL-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        camp=camp,
        department=env["opd_dept"],
        consent_record=consent,
        clinical_summary="Assisted outreach consultation request",
        coordinator_user=env["nurse_user"],
    )
    batch = DowntimeSyncBatch.objects.create(
        batch_number="RSB-2026-000001",
        batch_client_id="tablet-01-batch-001",
        hospital=env["hospital"],
        camp=camp,
        department=env["opd_dept"],
        source_device_label="Camp Tablet 01",
        captured_offline_at=timezone.now(),
        total_items=1,
        submitted_by=env["rec_user"],
    )
    sync_item = DowntimeSyncItem.objects.create(
        hospital=env["hospital"],
        batch=batch,
        client_entry_id="entry-001",
        item_type=DowntimeItemType.CAMP_REGISTRATION,
        payload={"camp_id": str(camp.id)},
        payload_sha256="abc123",
        created_camp_registration=camp_reg,
    )

    # Instance and queryset hard-delete protection on all 8 models
    for inst, cls in (
        (sync_item, DowntimeSyncItem),
        (batch, DowntimeSyncBatch),
        (tel_req, AssistedTelemedicineRequest),
        (tag, RuralConcessionTag),
        (ref, RuralReferralTrack),
        (camp_reg, HealthCampRegistration),
        (camp, HealthCamp),
        (scheme, GovernmentSchemeInfo),
    ):
        with pytest.raises(PermissionError):
            inst.delete()
        with pytest.raises(PermissionError):
            cls.objects.filter(id=inst.id).delete()

    # DB uniqueness and check constraints verified cleanly via savepoints
    with pytest.raises(IntegrityError), transaction.atomic():
        GovernmentSchemeInfo.objects.create(
            hospital=env["hospital"],
            scheme_code="NTR-VAIDYA",
            name_en="Duplicate Scheme",
            official_authority="Authority",
            eligibility_summary_en="Summary",
            approved_by=env["admin_user"],
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        HealthCampRegistration.objects.create(
            registration_number="CRG-2026-000002",
            hospital=env["hospital"],
            camp=camp,
            patient=env["patient_1"],
            department=env["opd_dept"],
            created_by=env["rec_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        DowntimeSyncBatch.objects.create(
            batch_number="RSB-2026-000002",
            batch_client_id="tablet-01-batch-001",
            hospital=env["hospital"],
            source_device_label="Tablet",
            captured_offline_at=timezone.now(),
            submitted_by=env["rec_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        DowntimeSyncItem.objects.create(
            hospital=env["hospital"],
            batch=batch,
            client_entry_id="entry-001",
            item_type=DowntimeItemType.CAMP_REGISTRATION,
            payload={"x": 1},
            payload_sha256="def",
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        HealthCamp.objects.create(
            camp_code="CAMP-2026-000002",
            hospital=env["hospital"],
            department=env["opd_dept"],
            title_en="",
            village_or_locality="Nuzvid",
            district="Eluru",
            scheduled_date=date(2026, 12, 16),
            created_by=env["rec_user"],
            updated_by=env["rec_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        RuralReferralTrack.objects.create(
            tracking_number="RREF-2026-000002",
            hospital=env["hospital"],
            patient=env["patient_1"],
            department=env["opd_dept"],
            target_department=env["cardio_dept"],
            referral_reason="",
            created_by=env["rec_user"],
            updated_by=env["rec_user"],
        )


@pytest.mark.django_db
def test_rur_assisted_registration_shared_family_phone_bilingual_and_pdf():
    env = _setup_rur_env()
    rec = env["rec_client"]

    # Create a rural health camp first
    camp_res = rec.post(
        "/api/v1/rural/camps/",
        {
            "department_id": str(env["opd_dept"].id),
            "title_en": "Nuzvid Mobile Camp",
            "title_te": "నూజివీడు గ్రామీణ వైద్య శిబిరం",
            "village_or_locality": "Nuzvid",
            "mandal_or_taluk": "Nuzvid Mandal",
            "district": "Eluru",
            "scheduled_date": "2026-12-20",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"camp-reg-{uuid.uuid4()}",
    )
    assert camp_res.status_code == 201, _err_ctx(camp_res)
    camp_id = _data(camp_res)["id"]

    # 1. Register mother without email or personal phone, using shared family mobile
    key_mother = f"rur-pat-mother-{uuid.uuid4()}"
    mother_payload = {
        "first_name": "Venkata",
        "last_name": "Lakshmi",
        "approximate_age": 34,
        "sex": "female",
        "phone": "9848099881",
        "shared_phone_belongs_to": "Husband Raju",
        "preferred_language": PreferredLanguage.TE,
        "village": "Nuzvid",
        "mandal": "Nuzvid Mandal",
        "district": "Eluru",
        "state": "Andhra Pradesh",
        "referring_party_name": "ASHA Worker Padma",
        "guardian": {
            "full_name": "Raju Rao",
            "relationship": "Spouse",
            "phone": "9848099881",
            "is_legal_guardian": False,
        },
        "camp_id": camp_id,
        "chief_complaint": "Fever and joint ache",
        "concession_category": ConcessionCategory.BPL_CARD,
        "supporting_reference_number": "BPL-ELR-7788",
    }
    res_mother = rec.post(
        "/api/v1/rural/assisted-registrations/",
        mother_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key_mother,
    )
    assert res_mother.status_code == 201, _err_ctx(res_mother)
    m_data = _data(res_mother)
    assert m_data["is_assisted_registration"] is True
    assert m_data["preferred_language"] == PreferredLanguage.TE
    assert m_data["shared_phone_belongs_to"] == "Husband Raju"
    assert m_data["camp_registration_number"]
    assert m_data["concession_tag_number"]

    mother_obj = Patient.objects.get(id=m_data["patient_id"])
    assert mother_obj.email is None
    assert (
        IntegrationOutbox.objects.filter(
            event_type="rur.patient.assisted_registered.v1",
            aggregate_id=mother_obj.id,
        ).count()
        == 1
    )

    # Same-key replay -> 200; same-key payload mismatch -> 409
    replay_mother = rec.post(
        "/api/v1/rural/assisted-registrations/",
        mother_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key_mother,
    )
    assert replay_mother.status_code == 200, _err_ctx(replay_mother)
    mismatch_mother = rec.post(
        "/api/v1/rural/assisted-registrations/",
        {**mother_payload, "first_name": "Changed"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key_mother,
    )
    assert mismatch_mother.status_code == 409, _err_ctx(mismatch_mother)

    # 2. Register dependent child sharing EXACT SAME mobile number -> creates distinct UHID (no merge!)
    res_child = rec.post(
        "/api/v1/rural/assisted-registrations/",
        {
            "first_name": "Srinivas",
            "last_name": "Rao",
            "approximate_age": 7,
            "sex": "male",
            "phone": "9848099881",
            "shared_phone_belongs_to": "Mother Venkata Lakshmi",
            "preferred_language": PreferredLanguage.TE,
            "village": "Nuzvid",
            "mandal": "Nuzvid Mandal",
            "district": "Eluru",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rur-pat-child-{uuid.uuid4()}",
    )
    assert res_child.status_code == 201, _err_ctx(res_child)
    c_data = _data(res_child)
    assert c_data["patient_id"] != m_data["patient_id"]
    assert c_data["uhid"] != m_data["uhid"]

    # 3. Bilingual EN/TE patient instructions & printable links
    inst_res = rec.get(f"/api/v1/rural/patients/{m_data['patient_id']}/instructions/")
    assert inst_res.status_code == 200, _err_ctx(inst_res)
    inst = _data(inst_res)
    assert inst["uhid"] == m_data["uhid"]
    assert len(inst["instructions_en"]) >= 2
    assert len(inst["instructions_te"]) >= 2
    assert inst["printable_assist_card_url"].endswith("/assist-card-pdf/")

    # 4. Offline-friendly Rural Assist Card PDF
    pdf_res = rec.get(f"/api/v1/rural/patients/{m_data['patient_id']}/assist-card-pdf/")
    assert pdf_res.status_code == 200, _err_ctx(pdf_res)
    assert "application/pdf" in pdf_res["Content-Type"]
    assert pdf_res.content[:4] == b"%PDF"
    assert "no-store" in pdf_res["Cache-Control"]

    # 5. Zero-PHI Queue Token Announcement & fail-closed FR-COM gate
    tok = QueueToken.objects.create(
        token_number="OPD-014",
        sequence_number=14,
        queue_date=timezone.localdate(),
        department=env["opd_dept"],
        patient=mother_obj,
        counter_label="Desk 2",
        created_by=env["rec_user"],
    )
    ann_ok = rec.post(
        "/api/v1/rural/instructions/announcements/",
        {"queue_token_id": str(tok.id), "deliver_external_sms": False},
        format="json",
    )
    assert ann_ok.status_code == 200, _err_ctx(ann_ok)
    ann_data = _data(ann_ok)
    assert ann_data["zero_phi"] is True
    assert "OPD-014" in ann_data["announcement_en"]
    assert "Venkata" not in ann_data["announcement_en"]
    assert "9848099881" not in ann_data["announcement_te"]

    ann_sms = rec.post(
        "/api/v1/rural/instructions/announcements/",
        {"queue_token_id": str(tok.id), "deliver_external_sms": True},
        format="json",
    )
    assert ann_sms.status_code == 424, _err_ctx(ann_sms)
    assert ann_sms.data["error"]["code"] == "FR_COM_PROVIDER_UNAVAILABLE"


@pytest.mark.django_db
def test_rur_camps_referrals_concessions_schemes_telemedicine_and_village_report():
    env = _setup_rur_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    doc1 = env["doc1_client"]
    bil = env["bil_client"]

    # 1. Hospital-approved government scheme info configure + upsert
    s_create = admin.post(
        "/api/v1/rural/schemes/",
        {
            "scheme_code": "AB-PMJAY",
            "name_en": "Ayushman Bharat PM-JAY",
            "name_te": "ఆయుష్మాన్ భారత్",
            "official_authority": "National Health Authority",
            "eligibility_summary_en": "SECC eligible households (verified manually or via FR-GOV).",
            "required_documents": ["Ration Card", "ABHA / Govt ID"],
            "helpline_number": "14555",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"sch-1-{uuid.uuid4()}",
    )
    assert s_create.status_code == 201, _err_ctx(s_create)
    scheme_id = _data(s_create)["id"]

    s_upsert = admin.post(
        "/api/v1/rural/schemes/",
        {
            "scheme_code": "AB-PMJAY",
            "name_en": "Ayushman Bharat PM-JAY (Updated)",
            "official_authority": "National Health Authority",
            "eligibility_summary_en": "Updated reference text.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"sch-2-{uuid.uuid4()}",
    )
    assert s_upsert.status_code == 200, _err_ctx(s_upsert)
    assert _data(s_upsert)["version"] == 2

    # 2. Rural Health Camp lifecycle & enrollment duplicate prevention
    c_res = rec.post(
        "/api/v1/rural/camps/",
        {
            "department_id": str(env["opd_dept"].id),
            "title_en": "Vissannapeta Outreach",
            "village_or_locality": "Vissannapeta",
            "mandal_or_taluk": "Vissannapeta Mandal",
            "district": "Eluru",
            "scheduled_date": "2026-12-22",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"camp-wf-{uuid.uuid4()}",
    )
    assert c_res.status_code == 201, _err_ctx(c_res)
    camp_id = _data(c_res)["id"]

    c_patch = rec.patch(
        f"/api/v1/rural/camps/{camp_id}/",
        {"status": "active", "notes": "Camp team checked in"},
        format="json",
    )
    assert c_patch.status_code == 200, _err_ctx(c_patch)
    assert _data(c_patch)["status"] == "active"

    # Register a rural patient in Vissannapeta (not enrolled at creation, then enroll)
    p_res = rec.post(
        "/api/v1/rural/assisted-registrations/",
        {
            "first_name": "Nageswara",
            "last_name": "Rao",
            "approximate_age": 52,
            "sex": "male",
            "preferred_language": PreferredLanguage.TE,
            "village": "Vissannapeta",
            "mandal": "Vissannapeta Mandal",
            "district": "Eluru",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pat-vis-{uuid.uuid4()}",
    )
    assert p_res.status_code == 201, _err_ctx(p_res)
    pat_id = _data(p_res)["patient_id"]

    enr_1 = rec.post(
        f"/api/v1/rural/camps/{camp_id}/enroll/",
        {"patient_id": pat_id, "chief_complaint": "Vision screening"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"enr-1-{uuid.uuid4()}",
    )
    assert enr_1.status_code == 201, _err_ctx(enr_1)

    enr_dup = rec.post(
        f"/api/v1/rural/camps/{camp_id}/enroll/",
        {"patient_id": pat_id, "chief_complaint": "Vision screening"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"enr-dup-{uuid.uuid4()}",
    )
    assert enr_dup.status_code == 409, _err_ctx(enr_dup)

    # 3. Referral tracking & arrival completion linked to Encounter
    ref_res = rec.post(
        "/api/v1/rural/referrals/",
        {
            "patient_id": pat_id,
            "camp_id": camp_id,
            "department_id": str(env["opd_dept"].id),
            "target_department_id": str(env["opd_dept"].id),
            "referral_reason": "Elevated BP noted at camp",
            "instructions_en": "Report to OPD Room 3",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-1-{uuid.uuid4()}",
    )
    assert ref_res.status_code == 201, _err_ctx(ref_res)
    ref_id = _data(ref_res)["id"]

    wrong_department_ref_update = env["doc2_client"].patch(
        f"/api/v1/rural/referrals/{ref_id}/",
        {"status": RuralReferralStatus.COMPLETED},
        format="json",
    )
    assert wrong_department_ref_update.status_code == 403, _err_ctx(
        wrong_department_ref_update
    )

    enc = Encounter.objects.create(
        encounter_number=f"ENC-RUR-{uuid.uuid4().hex[:6].upper()}",
        patient_id=pat_id,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    ref_upd = doc1.patch(
        f"/api/v1/rural/referrals/{ref_id}/",
        {
            "status": RuralReferralStatus.COMPLETED,
            "linked_encounter_id": str(enc.id),
            "outcome_notes": "Evaluated in OPD",
        },
        format="json",
    )
    assert ref_upd.status_code == 200, _err_ctx(ref_upd)
    assert _data(ref_upd)["status"] == RuralReferralStatus.COMPLETED
    assert str(_data(ref_upd)["linked_encounter"]) == str(enc.id)

    # 4. Concession tagging, R-10 billing review, and fail-closed FR-GOV verification
    tag_res = rec.post(
        "/api/v1/rural/concessions/",
        {
            "patient_id": pat_id,
            "camp_id": camp_id,
            "department_id": str(env["opd_dept"].id),
            "scheme_info_id": scheme_id,
            "concession_category": ConcessionCategory.GOVT_SCHEME_BENEFICIARY,
            "supporting_reference_number": "PMJAY-AP-9921",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tag-1-{uuid.uuid4()}",
    )
    assert tag_res.status_code == 201, _err_ctx(tag_res)
    tag_data = _data(tag_res)
    assert tag_data["verification_status"] == ConcessionVerificationStatus.PENDING_FR_GOV_VERIFICATION
    assert tag_data["scheme_code"] == "AB-PMJAY"

    gov_fail = bil.post(
        f"/api/v1/rural/concessions/{tag_data['id']}/review/",
        {"verification_status": "verified_external_gov"},
        format="json",
    )
    assert gov_fail.status_code == 424, _err_ctx(gov_fail)
    assert gov_fail.data["error"]["code"] == "FR_GOV_SERVICE_UNAVAILABLE"

    bil_ok = bil.post(
        f"/api/v1/rural/concessions/{tag_data['id']}/review/",
        {"verification_status": "documented_pending_billing", "notes": "Physical card sighted"},
        format="json",
    )
    assert bil_ok.status_code == 200, _err_ctx(bil_ok)
    assert _data(bil_ok)["verification_status"] == "documented_pending_billing"

    # 5. Assisted telemedicine consent gate & fail-closed FR-TEL dispatch
    withdrawn_consent = PatientConsent.objects.create(
        patient_id=pat_id,
        consent_type="telemedicine_assisted",
        consent_status=ConsentStatus.WITHDRAWN,
        captured_by_id=env["rec_user"].id,
    )
    tel_denied = doc1.post(
        "/api/v1/rural/telemedicine-requests/",
        {
            "patient_id": pat_id,
            "camp_id": camp_id,
            "department_id": str(env["opd_dept"].id),
            "consent_record_id": str(withdrawn_consent.id),
            "clinical_summary": "Need tele-opinion",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-bad-{uuid.uuid4()}",
    )
    assert tel_denied.status_code == 409, _err_ctx(tel_denied)
    assert tel_denied.data["error"]["code"] == "CONSENT_NOT_GRANTED"

    granted_consent = PatientConsent.objects.create(
        patient_id=pat_id,
        consent_type="telemedicine_assisted",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    tel_ok = env["nurse_client"].post(
        "/api/v1/rural/telemedicine-requests/",
        {
            "patient_id": pat_id,
            "camp_id": camp_id,
            "department_id": str(env["opd_dept"].id),
            "preferred_doctor_id": str(env["doc_profile_1"].id),
            "consent_record_id": str(granted_consent.id),
            "clinical_summary": "Hypertension tele-follow-up from camp",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tel-ok-{uuid.uuid4()}",
    )
    assert tel_ok.status_code == 201, _err_ctx(tel_ok)
    tel_id = _data(tel_ok)["id"]

    tel_dispatch = env["nurse_client"].post(
        f"/api/v1/rural/telemedicine-requests/{tel_id}/dispatch/",
        format="json",
    )
    assert tel_dispatch.status_code == 424, _err_ctx(tel_dispatch)
    assert tel_dispatch.data["error"]["code"] in (
        "FR_TEL_SERVICE_UNAVAILABLE",
        "TELEMEDICINE_PROVIDER_UNAVAILABLE",
        "TELEMEDICINE_REGULATORY_APPROVAL_REQUIRED",
    )

    # Withdrawing consent AFTER intake request creation blocks dispatch with 409 (before FR-TEL check)
    granted_consent.consent_status = ConsentStatus.WITHDRAWN
    granted_consent.withdrawn_at = timezone.now()
    granted_consent.save()
    tel_dispatch_revoked = env["nurse_client"].post(
        f"/api/v1/rural/telemedicine-requests/{tel_id}/dispatch/",
        format="json",
    )
    assert tel_dispatch_revoked.status_code == 409, _err_ctx(tel_dispatch_revoked)
    assert tel_dispatch_revoked.data["error"]["code"] == "CONSENT_NOT_GRANTED"

    # 6. Village-wise coverage report aggregation
    rep = rec.get("/api/v1/rural/reports/village-summary/?district=Eluru&village=Vissannapeta")
    assert rep.status_code == 200, _err_ctx(rep)
    rows = _data(rep)
    assert len(rows) == 1
    assert rows[0]["village_or_locality"] == "Vissannapeta"
    assert rows[0]["total_patients"] == 1
    assert rows[0]["assisted_patients"] == 1
    assert rows[0]["patients_without_email"] == 1
    assert rows[0]["camp_registrations"] == 1
    assert rows[0]["completed_referrals"] == 1
    assert rows[0]["concession_tags"] == 1


@pytest.mark.django_db
def test_rur_rbac_department_isolation_and_audit_constraints():
    env = _setup_rur_env()
    rec = env["rec_client"]
    aud = env["auditor_client"]
    it_cli = env["it_client"]
    pat_cli = env["pat_client"]
    doc1 = env["doc1_client"]
    doc2 = env["doc2_client"]

    # Setup a cardio camp via reception (hospital-scoped) and an OPD referral
    c_cardio = rec.post(
        "/api/v1/rural/camps/",
        {
            "department_id": str(env["cardio_dept"].id),
            "title_en": "Cardio Outreach",
            "village_or_locality": "Tiruvuru",
            "district": "NTR District",
            "scheduled_date": "2026-12-23",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rbac-c-{uuid.uuid4()}",
    )
    assert c_cardio.status_code == 201, _err_ctx(c_cardio)
    cardio_camp_id = _data(c_cardio)["id"]

    tag_res = rec.post(
        "/api/v1/rural/concessions/",
        {
            "patient_id": str(env["patient_1"].id),
            "concession_category": ConcessionCategory.SENIOR_CITIZEN,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rbac-tag-{uuid.uuid4()}",
    )
    assert tag_res.status_code == 201, _err_ctx(tag_res)
    tag_id = _data(tag_res)["id"]

    # R-15 Auditor: read-only GET 200, writes 403
    for path in (
        "/api/v1/rural/schemes/",
        "/api/v1/rural/camps/",
        "/api/v1/rural/referrals/",
        "/api/v1/rural/concessions/",
        "/api/v1/rural/sync-batches/",
        "/api/v1/rural/reports/village-summary/",
    ):
        assert aud.get(path).status_code == 200, path

    assert (
        aud.post(
            "/api/v1/rural/camps/",
            {
                "department_id": str(env["opd_dept"].id),
                "title_en": "Aud Denied",
                "village_or_locality": "X",
                "district": "Y",
                "scheduled_date": "2026-12-24",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="aud-deny-1",
        ).status_code
        == 403
    )
    assert (
        aud.post(
            f"/api/v1/rural/concessions/{tag_id}/review/",
            {"verification_status": "documented_pending_billing"},
            format="json",
        ).status_code
        == 403
    )

    # R-16 IT Admin and R-14 Patient denied completely
    assert it_cli.get("/api/v1/rural/camps/").status_code == 403
    assert pat_cli.get("/api/v1/rural/camps/").status_code == 403
    assert pat_cli.get("/api/v1/rural/reports/village-summary/").status_code == 403

    # R-05 Receptionist cannot configure schemes or approve concessions
    assert (
        rec.post(
            "/api/v1/rural/schemes/",
            {
                "scheme_code": "DENY",
                "name_en": "Denied",
                "official_authority": "X",
                "eligibility_summary_en": "Y",
            },
            format="json",
        ).status_code
        == 403
    )
    assert (
        rec.post(
            f"/api/v1/rural/concessions/{tag_id}/review/",
            {"verification_status": "documented_pending_billing"},
            format="json",
        ).status_code
        == 403
    )

    # R-03 Doctor department isolation: opd_dept doctor cannot mutate cardio_dept camp, nor see it in list
    assert (
        doc1.patch(
            f"/api/v1/rural/camps/{cardio_camp_id}/",
            {"status": "active"},
            format="json",
        ).status_code
        == 403
    )
    doc1_camps = doc1.get("/api/v1/rural/camps/")
    assert doc1_camps.status_code == 200
    assert all(c["id"] != cardio_camp_id for c in _data(doc1_camps))
    doc2_camps = doc2.get("/api/v1/rural/camps/")
    assert doc2_camps.status_code == 200
    assert any(c["id"] == cardio_camp_id for c in _data(doc2_camps))

    # Cross-department doctor cannot read another department patient's rural docs/token or merged patient
    Encounter.objects.create(
        encounter_number=f"ENC-RBAC-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    assert (
        doc2.get(f"/api/v1/rural/patients/{env['patient_1'].id}/instructions/").status_code
        == 403
    )
    assert (
        doc2.get(f"/api/v1/rural/patients/{env['patient_1'].id}/assist-card-pdf/").status_code
        == 403
    )
    assert (
        rec.post(
            "/api/v1/rural/referrals/",
            {
                "patient_id": str(env["merged_patient"].id),
                "target_department_id": str(env["opd_dept"].id),
                "referral_reason": "Merged patient should be rejected",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"merged-ref-{uuid.uuid4()}",
        ).status_code
        == 409
    )

    assert AuditEvent.objects.filter(
        module_code="FR-RUR", outcome=AuditOutcome.DENIED
    ).exists()


@pytest.mark.django_db
def test_rur_downtime_batch_reconciliation_conflict_and_resolution():
    env = _setup_rur_env()
    rec = env["rec_client"]

    # Create camp and canonical rural patients for downtime reconciliation scenarios
    camp_res = rec.post(
        "/api/v1/rural/camps/",
        {
            "department_id": str(env["opd_dept"].id),
            "title_en": "Offline Camp Nandigama",
            "village_or_locality": "Nandigama",
            "district": "NTR District",
            "scheduled_date": "2026-12-25",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dt-camp-{uuid.uuid4()}",
    )
    assert camp_res.status_code == 201, _err_ctx(camp_res)
    camp_id = _data(camp_res)["id"]

    pat_existing_res = rec.post(
        "/api/v1/rural/assisted-registrations/",
        {
            "first_name": "Koteswara",
            "last_name": "Goud",
            "date_of_birth": "1982-04-10",
            "sex": "male",
            "phone": "9848011122",
            "shared_phone_belongs_to": "Self",
            "preferred_language": PreferredLanguage.TE,
            "village": "Nandigama",
            "district": "NTR District",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dt-p1-{uuid.uuid4()}",
    )
    assert pat_existing_res.status_code == 201, _err_ctx(pat_existing_res)
    existing_pat = _data(pat_existing_res)

    pat_conflict_target_res = rec.post(
        "/api/v1/rural/assisted-registrations/",
        {
            "first_name": "Anitha",
            "last_name": "Kumari",
            "date_of_birth": "1994-09-12",
            "sex": "female",
            "preferred_language": PreferredLanguage.TE,
            "village": "Nandigama",
            "district": "NTR District",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dt-p2-{uuid.uuid4()}",
    )
    assert pat_conflict_target_res.status_code == 201, _err_ctx(pat_conflict_target_res)
    conflict_target = _data(pat_conflict_target_res)

    batch_payload = {
        "batch_client_id": "offline-tablet-nandigama-001",
        "camp_id": camp_id,
        "department_id": str(env["opd_dept"].id),
        "source_device_label": "Field Tablet B2",
        "captured_offline_at": "2026-12-25T10:30:00+05:30",
        "entries": [
            {
                "client_entry_id": "nt-entry-1",
                "item_type": DowntimeItemType.ASSISTED_PATIENT,
                "payload": {"uhid": existing_pat["uhid"]},
            },
            {
                "client_entry_id": "nt-entry-2",
                "item_type": DowntimeItemType.ASSISTED_PATIENT,
                "payload": {
                    "first_name": "Satyavati",
                    "last_name": "Goud",
                    "approximate_age": 38,
                    "sex": "female",
                    "phone": "9848011122",
                    "shared_phone_belongs_to": "Husband Koteswara",
                    "preferred_language": PreferredLanguage.TE,
                    "village": "Nandigama",
                    "district": "NTR District",
                },
            },
            {
                "client_entry_id": "nt-entry-3",
                "item_type": DowntimeItemType.ASSISTED_PATIENT,
                "payload": {
                    "first_name": "anitha",
                    "last_name": "KUMARI",
                    "date_of_birth": "1994-09-12",
                    "sex": "female",
                    "village": "Nandigama",
                    "district": "NTR District",
                },
            },
            {
                "client_entry_id": "nt-entry-4",
                "item_type": DowntimeItemType.CAMP_REGISTRATION,
                "payload": {
                    "patient_id": existing_pat["patient_id"],
                    "camp_id": camp_id,
                    "chief_complaint": "Offline follow-up vitals",
                },
            },
        ],
    }

    batch_key = f"sync-batch-{uuid.uuid4()}"
    sync_res = rec.post(
        "/api/v1/rural/sync-batches/",
        batch_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=batch_key,
    )
    assert sync_res.status_code == 201, _err_ctx(sync_res)
    b_data = _data(sync_res)
    assert b_data["status"] == DowntimeBatchStatus.PARTIAL_CONFLICTS
    assert b_data["total_items"] == 4
    assert b_data["reconciled_existing_count"] == 1
    assert b_data["created_new_count"] == 2
    assert b_data["conflict_count"] == 1

    items_by_cid = {it["client_entry_id"]: it for it in b_data["items"]}
    assert items_by_cid["nt-entry-1"]["status"] == DowntimeItemStatus.RECONCILED_EXISTING
    # Shared family phone MUST create a distinct UHID/patient, never merge with Koteswara
    assert items_by_cid["nt-entry-2"]["status"] == DowntimeItemStatus.CREATED_NEW
    assert str(items_by_cid["nt-entry-2"]["reconciled_patient"]) != str(existing_pat["patient_id"])
    # Canonical name+DOB+sex collision flagged for review, never auto-merged
    conflict_item = items_by_cid["nt-entry-3"]
    assert conflict_item["status"] == DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
    assert str(conflict_target["patient_id"]) in conflict_item["candidate_patient_ids"]
    assert items_by_cid["nt-entry-4"]["status"] == DowntimeItemStatus.CREATED_NEW

    # Reception conflict notification triggered for R-05
    assert Notification.objects.filter(
        recipient_user=env["rec_user"],
        event_type="rur.downtime_conflict",
        resource_id=b_data["id"],
    ).exists()

    # Replay same Idempotency-Key -> 200; metadata mismatch on same key -> 409; different key same batch_client_id -> 409
    replay_sync = rec.post(
        "/api/v1/rural/sync-batches/",
        batch_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=batch_key,
    )
    assert replay_sync.status_code == 200, _err_ctx(replay_sync)

    mismatch_sync = rec.post(
        "/api/v1/rural/sync-batches/",
        {**batch_payload, "source_device_label": "Tampered Tablet"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=batch_key,
    )
    assert mismatch_sync.status_code == 409, _err_ctx(mismatch_sync)

    # UHID supplied with conflicting demographic identity is flagged for review (never auto-merged)
    uhid_conflict_res = rec.post(
        "/api/v1/rural/sync-batches/",
        {
            "batch_client_id": "offline-tablet-nandigama-uhid-mismatch",
            "department_id": str(env["opd_dept"].id),
            "source_device_label": "Field Tablet B2",
            "captured_offline_at": "2026-12-25T11:00:00+05:30",
            "entries": [
                {
                    "client_entry_id": "nt-entry-uhid-mismatch",
                    "item_type": DowntimeItemType.ASSISTED_PATIENT,
                    "payload": {
                        "uhid": existing_pat["uhid"],
                        "first_name": "WrongPerson",
                        "last_name": "Mismatch",
                    },
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"uhid-mismatch-{uuid.uuid4()}",
    )
    assert uhid_conflict_res.status_code == 201, _err_ctx(uhid_conflict_res)
    uhid_c_item = _data(uhid_conflict_res)["items"][0]
    assert uhid_c_item["status"] == DowntimeItemStatus.CONFLICT_REVIEW_REQUIRED
    assert uhid_c_item["conflict_reason"] == "UHID_IDENTITY_MISMATCH"
    assert uhid_c_item["reconciled_patient"] is None
    assert str(existing_pat["patient_id"]) in uhid_c_item["candidate_patient_ids"]

    dup_batch_res = rec.post(
        "/api/v1/rural/sync-batches/",
        batch_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"diff-batch-key-{uuid.uuid4()}",
    )
    assert dup_batch_res.status_code == 409, _err_ctx(dup_batch_res)
    assert dup_batch_res.data["error"]["code"] == "DUPLICATE_BATCH_CLIENT_ID"

    # Different batch_client_id reusing client_entry_id -> 409
    dup_entry_res = rec.post(
        "/api/v1/rural/sync-batches/",
        {
            **batch_payload,
            "batch_client_id": "offline-tablet-nandigama-002",
            "entries": [batch_payload["entries"][0]],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dup-entry-key-{uuid.uuid4()}",
    )
    assert dup_entry_res.status_code == 409, _err_ctx(dup_entry_res)
    assert dup_entry_res.data["error"]["code"] == "DUPLICATE_CLIENT_ENTRY_ID"

    # Authorized manual conflict reconciliation -> clears conflict & transitions batch to reconciled
    reconcile_res = rec.post(
        f"/api/v1/rural/sync-batches/items/{conflict_item['id']}/reconcile/",
        {
            "action": "link_existing_patient",
            "existing_patient_id": str(conflict_target["patient_id"]),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rec-item-{uuid.uuid4()}",
    )
    assert reconcile_res.status_code == 200, _err_ctx(reconcile_res)
    assert _data(reconcile_res)["status"] == DowntimeItemStatus.MANUALLY_RECONCILED

    refreshed_batch = DowntimeSyncBatch.objects.get(id=b_data["id"])
    assert refreshed_batch.status == DowntimeBatchStatus.RECONCILED
    assert refreshed_batch.conflict_count == 0
    assert refreshed_batch.reconciled_existing_count == 2

    # Already reconciled item cannot be reconciled again with a different key
    reconcile_again = rec.post(
        f"/api/v1/rural/sync-batches/items/{conflict_item['id']}/reconcile/",
        {"action": "reject_duplicate"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rec-again-{uuid.uuid4()}",
    )
    assert reconcile_again.status_code == 409, _err_ctx(reconcile_again)


@pytest.mark.django_db(transaction=True)
def test_rur_transaction_rollback_concurrency_and_seed_demo_idempotency(
    monkeypatch, settings
):
    env = _setup_rur_env()
    rec = env["rec_client"]

    # 1. Transaction rollback when outbox write raises RuntimeError
    outbox_mock = Mock(side_effect=RuntimeError("Outbox write failed"))
    monkeypatch.setattr("apps.rural_healthcare.services._emit_rur_outbox", outbox_mock)

    before_batches = DowntimeSyncBatch.objects.count()
    before_items = DowntimeSyncItem.objects.count()
    before_patients = Patient.objects.count()
    before_outbox = IntegrationOutbox.objects.count()
    before_audits = AuditEvent.objects.count()
    seq_obj = DocumentNumberSequence.objects.filter(document_type="RURAL_SYNC_BATCH").first()
    before_seq_val = seq_obj.current_value if seq_obj else None

    rb_key = f"rb-rur-{uuid.uuid4()}"
    rb_payload = {
        "batch_client_id": f"rb-batch-{uuid.uuid4().hex[:8]}",
        "department_id": str(env["opd_dept"].id),
        "source_device_label": "RB Tablet",
        "captured_offline_at": "2026-12-26T09:00:00+05:30",
        "entries": [
            {
                "client_entry_id": f"rb-entry-{uuid.uuid4().hex[:8]}",
                "item_type": DowntimeItemType.ASSISTED_PATIENT,
                "payload": {
                    "first_name": "Rollback",
                    "last_name": "Rural",
                    "approximate_age": 41,
                    "sex": "male",
                    "village": "Jaggayyapeta",
                    "district": "NTR District",
                },
            }
        ],
    }
    try:
        rb_res = rec.post(
            "/api/v1/rural/sync-batches/",
            rb_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
    finally:
        monkeypatch.undo()

    outbox_mock.assert_called_once()
    assert rb_res.status_code == 500, _err_ctx(rb_res)
    assert rb_res.data["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert DowntimeSyncBatch.objects.count() == before_batches
    assert DowntimeSyncItem.objects.count() == before_items
    assert Patient.objects.count() == before_patients
    assert IntegrationOutbox.objects.count() == before_outbox
    assert AuditEvent.objects.count() == before_audits
    after_seq = DocumentNumberSequence.objects.filter(document_type="RURAL_SYNC_BATCH").first()
    assert (after_seq.current_value if after_seq else None) == before_seq_val

    retry_res = rec.post(
        "/api/v1/rural/sync-batches/",
        rb_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)

    # 2. Concurrent same-key camp creation -> [200, 200, 200, 201], single CAMP sequence increment
    seq_camp_before = DocumentNumberSequence.objects.filter(
        document_type="RURAL_CAMP"
    ).first()
    camp_seq_start = seq_camp_before.current_value if seq_camp_before else 0
    shared_camp_key = f"conc-camp-{uuid.uuid4()}"
    shared_camp_payload = {
        "department_id": str(env["opd_dept"].id),
        "title_en": "Concurrent Camp",
        "village_or_locality": "Mylavaram",
        "district": "NTR District",
        "scheduled_date": "2026-12-27",
    }

    def _same_key_camp_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            resp = cli.post(
                "/api/v1/rural/camps/",
                shared_camp_payload,
                format="json",
                HTTP_IDEMPOTENCY_KEY=shared_camp_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_same_key_camp_worker, range(4)))
    assert sorted(statuses) == [200, 200, 200, 201], statuses
    assert (
        DocumentNumberSequence.objects.get(document_type="RURAL_CAMP").current_value
        == camp_seq_start + 1
    )

    # 3. 4 concurrent unique camp creations allocate 4 distinct CAMP- numbers
    def _distinct_camp_worker(idx: int) -> tuple[int, str]:
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            resp = cli.post(
                "/api/v1/rural/camps/",
                {
                    "department_id": str(env["opd_dept"].id),
                    "title_en": f"Parallel Camp {idx}",
                    "village_or_locality": f"Village {idx}",
                    "district": "Eluru",
                    "scheduled_date": "2026-12-28",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"seq-camp-{idx}-{uuid.uuid4()}",
            )
            code = _data(resp)["camp_code"] if resp.status_code in (200, 201) else ""
            return resp.status_code, code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        camp_results = list(pool.map(_distinct_camp_worker, range(4)))
    assert all(code == 201 for code, _ in camp_results), camp_results
    assert len({num for _, num in camp_results}) == 4

    # 4. seed_demo idempotency verification for FR-RUR
    settings.DEBUG = True
    call_command("seed_demo")
    ws_count_1 = Workspace.objects.count()
    call_command("seed_demo")
    assert Workspace.objects.count() == ws_count_1 == len(V4_PORTALS)
    assert Permission.objects.filter(module_code="FR-RUR").count() == 20
    for seq_type in (
        "RURAL_CAMP",
        "RURAL_CAMP_REG",
        "RURAL_REFERRAL",
        "RURAL_CONCESSION",
        "RURAL_TELEMED",
        "RURAL_SYNC_BATCH",
    ):
        assert DocumentNumberSequence.objects.filter(document_type=seq_type).exists()


@pytest.mark.django_db
def test_rur_telemedicine_handoff_uses_verified_department_scope():
    env = _setup_rur_env()
    patient = env["patient_1"]
    consent = PatientConsent.objects.create(
        patient=patient,
        consent_type="telemedicine_assisted",
        consent_status=ConsentStatus.GRANTED,
        captured_by_id=env["rec_user"].id,
    )
    payload = {
        "patient_id": str(patient.id),
        "department_id": str(env["opd_dept"].id),
        "consent_record_id": str(consent.id),
        "clinical_summary": "Synthetic assisted telemedicine handoff",
    }

    wrong_department_payload = {
        **payload,
        "department_id": str(env["cardio_dept"].id),
    }
    wrong_department = env["nurse_client"].post(
        "/api/v1/rural/telemedicine-requests/",
        wrong_department_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rur-tel-wrong-dept-{uuid.uuid4()}",
    )
    assert wrong_department.status_code == 403, _err_ctx(wrong_department)

    created = env["nurse_client"].post(
        "/api/v1/rural/telemedicine-requests/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rur-tel-create-{uuid.uuid4()}",
    )
    assert created.status_code == 201, _err_ctx(created)
    request_id = _data(created)["id"]

    nurse_role = env["nurse_grant"].user_role
    assigned_department_id = nurse_role.department_id
    nurse_role.department = env["cardio_dept"]
    nurse_role.save(update_fields=["department"])
    wrong_department_dispatch = env["nurse_client"].post(
        f"/api/v1/rural/telemedicine-requests/{request_id}/dispatch/",
        format="json",
    )
    assert wrong_department_dispatch.status_code == 403, _err_ctx(wrong_department_dispatch)

    nurse_role.department_id = assigned_department_id
    nurse_role.save(update_fields=["department"])
    dispatched = env["nurse_client"].post(
        f"/api/v1/rural/telemedicine-requests/{request_id}/dispatch/",
        format="json",
    )
    assert dispatched.status_code == 424, _err_ctx(dispatched)
    assert dispatched.data["error"]["code"] in (
        "FR_TEL_SERVICE_UNAVAILABLE",
        "TELEMEDICINE_PROVIDER_UNAVAILABLE",
        "TELEMEDICINE_REGULATORY_APPROVAL_REQUIRED",
    )
