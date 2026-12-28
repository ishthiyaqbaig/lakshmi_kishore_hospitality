"""FR-MRD Medical Records Department Section 12/13 backend & integration test suite."""

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.exceptions import NextCareApiError
from apps.emr.models import (
    ClinicalDiagnosis,
    ClinicalNote,
    ClinicalNoteVersion,
    DiagnosisType,
    NoteStatus,
    NoteType,
    NoteVersionApprovalStatus,
)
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
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import Admission, AdmissionStatus, DischargeSummary, DischargeType
from apps.medical_records.contracts import get_mrd_clearance_for_patient_or_encounter
from apps.medical_records.models import (
    DischargeTrackingStatus,
    MedicalRecordIndex,
    MrdAccessAuditLog,
    MrdAccessType,
    MrdCompletenessCheck,
    MrdCompletenessDecision,
    MrdCompletenessStatus,
    MrdDocumentCategory,
    MrdDocumentRecord,
    MrdMortuaryClearance,
    MrdMortuaryClearanceStatus,
    MrdRecordAmendment,
    MrdRecordRequest,
    MrdRecordSourceType,
    MrdRecordStatus,
    MrdRequestPurpose,
    MrdRequestScope,
    MrdRequestStatus,
    MrdRetentionPolicy,
)
from apps.medical_records.serializers import (
    MedicalRecordDetailSerializer,
    MedicalRecordIndexCreateSerializer,
    MedicalRecordIndexSerializer,
    MrdAccessAuditLogSerializer,
    MrdCompletenessCheckCreateSerializer,
    MrdCompletenessCheckSerializer,
    MrdDocumentCreateSerializer,
    MrdDocumentRecordSerializer,
    MrdDocumentUploadSerializer,
    MrdMortuaryClearanceCreateSerializer,
    MrdMortuaryClearanceDecideSerializer,
    MrdMortuaryClearanceSerializer,
    MrdRecordAmendmentCreateSerializer,
    MrdRecordAmendmentSerializer,
    MrdRecordExportSerializer,
    MrdRecordRequestCreateSerializer,
    MrdRecordRequestDecideSerializer,
    MrdRecordRequestReleaseSerializer,
    MrdRecordRequestSerializer,
    MrdRetentionActionSerializer,
    MrdRetentionPolicySerializer,
    MrdRetentionPolicyUpsertSerializer,
)
from apps.medical_records.services import (
    resolve_hospital,
    upload_scanned_document_fail_closed,
    validate_uploaded_filename,
)
from apps.notifications.models import Notification
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import ConsentStatus, IdentityStatus, PatientConsent

PASSWORD = "synthetic-dev-password-only"

MRD_PERMISSIONS_ALL = (
    ("record_index", PermissionAction.VIEW),
    ("record_index", PermissionAction.CREATE),
    ("record_index", PermissionAction.UPDATE),
    ("record_index", PermissionAction.EXPORT),
    ("document", PermissionAction.VIEW),
    ("document", PermissionAction.CREATE),
    ("document", PermissionAction.UPDATE),
    ("record_request", PermissionAction.VIEW),
    ("record_request", PermissionAction.CREATE),
    ("record_request", PermissionAction.APPROVE),
    ("record_request", PermissionAction.REJECT),
    ("record_request", PermissionAction.RELEASE),
    ("completeness", PermissionAction.VIEW),
    ("completeness", PermissionAction.CREATE),
    ("completeness", PermissionAction.UPDATE),
    ("amendment", PermissionAction.VIEW),
    ("amendment", PermissionAction.CREATE),
    ("retention_policy", PermissionAction.VIEW),
    ("retention_policy", PermissionAction.CONFIGURE),
    ("access_audit", PermissionAction.VIEW),
    ("mortuary_clearance", PermissionAction.VIEW),
    ("mortuary_clearance", PermissionAction.APPROVE),
)


def _err_ctx(response) -> str:
    body = getattr(response, "data", None)
    if body is None:
        raw = getattr(response, "content", b"") or b""
        text = (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    else:
        text = json.dumps(body, default=str)[:400]
    return f"status={response.status_code} body={text}"


def _data(response):
    body = getattr(response, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(response)
    assert "meta" in body, _err_ctx(response)
    return body["data"]


def _grant_perm(
    role: Role,
    module_code: str,
    resource_code: str,
    action: str,
    scope_type: str = ScopeType.HOSPITAL,
):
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


def _setup_mrd_env():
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
    r15, _ = Role.objects.get_or_create(
        code="R-15",
        defaults={"name": "Auditor", "is_system_role": True},
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in MRD_PERMISSIONS_ALL:
        _grant_perm(r01, "FR-MRD", res, act, ScopeType.HOSPITAL)
        _grant_perm(r02, "FR-MRD", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("record_index", PermissionAction.VIEW),
        ("document", PermissionAction.VIEW),
        ("record_request", PermissionAction.VIEW),
        ("completeness", PermissionAction.VIEW),
        ("amendment", PermissionAction.VIEW),
        ("retention_policy", PermissionAction.VIEW),
        ("access_audit", PermissionAction.VIEW),
        ("mortuary_clearance", PermissionAction.VIEW),
    ):
        _grant_perm(r15, "FR-MRD", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("record_index", PermissionAction.VIEW),
        ("record_request", PermissionAction.VIEW),
        ("record_request", PermissionAction.CREATE),
    ):
        _grant_perm(r03, "FR-MRD", res, act, ScopeType.DEPARTMENT)

    mrd_portal = next(p for p in V4_PORTALS if p["slug"] == "medical-records")
    ws_mrd, _ = Workspace.objects.get_or_create(
        slug="medical-records",
        defaults={
            "portal_index": mrd_portal["index"],
            "name": mrd_portal["name"],
            "audience": mrd_portal["audience"],
            "accent_hex": mrd_portal["accent"],
            "requires_grant": mrd_portal["requires_grant"],
            "is_enabled": True,
        },
    )
    adm_portal = next(p for p in V4_PORTALS if p["slug"] == "administration")
    ws_adm, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": adm_portal["index"],
            "name": adm_portal["name"],
            "audience": adm_portal["audience"],
            "accent_hex": adm_portal["accent"],
            "requires_grant": adm_portal["requires_grant"],
            "is_enabled": True,
        },
    )
    nur_portal = next(p for p in V4_PORTALS if p["slug"] == "nursing")
    ws_nur, _ = Workspace.objects.get_or_create(
        slug="nursing",
        defaults={
            "portal_index": nur_portal["index"],
            "name": nur_portal["name"],
            "audience": nur_portal["audience"],
            "accent_hex": nur_portal["accent"],
            "requires_grant": nur_portal["requires_grant"],
            "is_enabled": True,
        },
    )

    mrd_dept, _ = Department.objects.get_or_create(
        code="MRD",
        defaults={
            "hospital": hospital,
            "name": "Medical Records Department",
            "is_clinical": False,
            "allows_appointments": False,
            "is_active": True,
        },
    )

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

    admin_user, admin_grant, admin_client = _mk_staff("mrdadm", r01, None, ws_mrd)
    dir_user, dir_grant, dir_client = _mk_staff("mrddir", r02, None, ws_mrd)
    auditor_user, auditor_grant, auditor_client = _mk_staff(
        "mrdaud", r15, None, ws_mrd
    )
    nurse_user, nurse_grant, nurse_client = _mk_staff(
        "mrdnur", r04, fx["opd_dept"], ws_nur
    )
    it_user, it_grant, it_client = _mk_staff("mrdit", r16, None, ws_adm)

    doc1_client = APIClient()
    _attach_session(doc1_client, fx["doc_user_1"], fx["doc1_grant"])
    doc2_client = APIClient()
    _attach_session(doc2_client, fx["doc_user_2"], fx["doc2_grant"])
    pat_client = APIClient()
    _attach_session(pat_client, fx["pat_user"], fx["pat_grant"])

    return {
        **fx,
        "mrd_dept": mrd_dept,
        "ws_mrd": ws_mrd,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "admin_client": admin_client,
        "dir_user": dir_user,
        "dir_client": dir_client,
        "auditor_user": auditor_user,
        "auditor_client": auditor_client,
        "nurse_client": nurse_client,
        "it_client": it_client,
        "doc1_client": doc1_client,
        "doc2_client": doc2_client,
        "pat_client": pat_client,
        "anon_client": APIClient(),
    }


@pytest.mark.django_db
def test_mrd_models_non_deletable_append_only_constraints_and_serializers():
    env = _setup_mrd_env()
    now = timezone.now()

    policy = MrdRetentionPolicy.objects.create(
        hospital=env["hospital"],
        policy_code="RET-GEN-OPD",
        name="OPD General Retention",
        record_category=MrdRecordSourceType.OPD_ENCOUNTER,
        retention_years=5,
        policy_basis="Hospital MRD SOP Section 4.1",
        approved_by=env["admin_user"],
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    enc = Encounter.objects.create(
        encounter_number=f"ENC-{uuid.uuid4().hex[:8].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    rec = MedicalRecordIndex.objects.create(
        record_number=f"MRD-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        patient=env["patient_1"],
        encounter=enc,
        department=env["opd_dept"],
        record_source_type=MrdRecordSourceType.OPD_ENCOUNTER,
        retention_policy=policy,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    doc = MrdDocumentRecord.objects.create(
        document_number=f"MRDOC-{uuid.uuid4().hex[:8].upper()}",
        record=rec,
        patient=env["patient_1"],
        department=env["opd_dept"],
        document_category=MrdDocumentCategory.OPD_CASE_SHEET,
        title="OPD Case Sheet",
        classified_by=env["admin_user"],
    )
    req_obj = MrdRecordRequest.objects.create(
        request_number=f"MRR-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        record=rec,
        patient=env["patient_1"],
        department=env["opd_dept"],
        requester_user=env["admin_user"],
        requester_name="Patient Self",
        requester_type=MrdRequestPurpose.PATIENT_COPY,
        requested_scope=MrdRequestScope.FULL_RECORD,
        justification="Personal record copy",
        created_by=env["admin_user"],
    )
    chk = MrdCompletenessCheck.objects.create(
        check_number=f"MRDCK-{uuid.uuid4().hex[:8].upper()}",
        record=rec,
        patient=env["patient_1"],
        decision=MrdCompletenessDecision.INCOMPLETE,
        checklist_snapshot={"identity": True},
        missing_items=["final_clinical_note_missing"],
        checked_by=env["admin_user"],
    )
    amend = MrdRecordAmendment.objects.create(
        amendment_number=f"MRDA-{uuid.uuid4().hex[:8].upper()}",
        record=rec,
        patient=env["patient_1"],
        version_number=1,
        amendment_reason="Added rack shelf reference.",
        previous_snapshot={"storage_location_label": ""},
        new_snapshot={"storage_location_label": "Rack A-1"},
        amended_by=env["admin_user"],
    )
    log_row = MrdAccessAuditLog.objects.create(
        record=rec,
        patient=env["patient_1"],
        actor_user=env["admin_user"],
        actor_role_code="R-01",
        workspace_slug="medical-records",
        access_type=MrdAccessType.RECORD_VIEW,
        outcome=AuditOutcome.SUCCESS,
    )
    clr = MrdMortuaryClearance.objects.create(
        clearance_number=f"MRDMC-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        record=rec,
        patient=env["patient_1"],
        encounter=enc,
        clearance_status=MrdMortuaryClearanceStatus.BLOCKED,
        blocking_reasons=["DEATH_DOCUMENTATION_UNVERIFIED"],
        created_by=env["admin_user"],
    )

    # Non-deletable guards on instance AND queryset for all 8 models
    for model_cls, obj in (
        (MrdRetentionPolicy, policy),
        (MedicalRecordIndex, rec),
        (MrdDocumentRecord, doc),
        (MrdRecordRequest, req_obj),
        (MrdCompletenessCheck, chk),
        (MrdRecordAmendment, amend),
        (MrdAccessAuditLog, log_row),
        (MrdMortuaryClearance, clr),
    ):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            model_cls.objects.filter(id=obj.id).delete()

    # Append-only guards on completeness checks, amendments, and access logs
    with pytest.raises(PermissionError):
        chk.deficiency_notes = "Tamper"
        chk.save()
    with pytest.raises(PermissionError):
        MrdCompletenessCheck.objects.filter(id=chk.id).update(deficiency_notes="Tamper")
    with pytest.raises(PermissionError):
        amend.amendment_reason = "Tamper"
        amend.save()
    with pytest.raises(PermissionError):
        MrdRecordAmendment.objects.filter(id=amend.id).update(amendment_reason="Tamper")
    with pytest.raises(PermissionError):
        log_row.outcome = "tampered"
        log_row.save()
    with pytest.raises(PermissionError):
        MrdAccessAuditLog.objects.filter(id=log_row.id).update(outcome="tampered")

    # DB constraints verification with isolated savepoints
    with pytest.raises(IntegrityError), transaction.atomic():
        MedicalRecordIndex.objects.create(
            record_number=f"MRD-DUP-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            patient=env["patient_1"],
            encounter=enc,
            record_source_type=MrdRecordSourceType.OPD_ENCOUNTER,
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        MrdRetentionPolicy.objects.create(
            hospital=env["hospital"],
            policy_code="RET-BAD",
            name="Invalid Years",
            record_category=MrdRecordSourceType.OPD_ENCOUNTER,
            retention_years=0,
            policy_basis="Invalid",
            approved_by=env["admin_user"],
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        MedicalRecordIndex.objects.create(
            record_number=f"MRD-LH-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            patient=env["patient_2"],
            record_source_type=MrdRecordSourceType.PATIENT_DOSSIER,
            is_legal_hold=True,
            legal_hold_reason="",
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        MrdRecordRequest.objects.create(
            request_number=f"MRR-REL-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            record=rec,
            patient=env["patient_1"],
            requester_name="Unverified",
            requester_type=MrdRequestPurpose.PATIENT_COPY,
            justification="Test missing metadata",
            status=MrdRequestStatus.RELEASED,
            identity_verified=False,
            authority_verified=False,
            created_by=env["admin_user"],
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        MrdMortuaryClearance.objects.create(
            clearance_number=f"MRDMC-BAD-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            record=rec,
            patient=env["patient_1"],
            clearance_status=MrdMortuaryClearanceStatus.CLEARED,
            death_documentation_verified=False,
            identity_verified=True,
            cleared_by=env["admin_user"],
            cleared_at=now,
            created_by=env["admin_user"],
        )

    # Instantiate every MRD serializer and evaluate .fields for OpenAPI/model alignment
    for ser_cls in (
        MrdRetentionPolicySerializer,
        MrdRetentionPolicyUpsertSerializer,
        MedicalRecordIndexSerializer,
        MedicalRecordIndexCreateSerializer,
        MrdDocumentRecordSerializer,
        MrdDocumentCreateSerializer,
        MrdDocumentUploadSerializer,
        MrdCompletenessCheckSerializer,
        MrdCompletenessCheckCreateSerializer,
        MrdRecordAmendmentSerializer,
        MrdRecordAmendmentCreateSerializer,
        MrdRetentionActionSerializer,
        MrdRecordRequestSerializer,
        MrdRecordRequestCreateSerializer,
        MrdRecordRequestDecideSerializer,
        MrdRecordRequestReleaseSerializer,
        MrdAccessAuditLogSerializer,
        MrdMortuaryClearanceSerializer,
        MrdMortuaryClearanceCreateSerializer,
        MrdMortuaryClearanceDecideSerializer,
        MedicalRecordDetailSerializer,
        MrdRecordExportSerializer,
    ):
        assert len(ser_cls().fields) > 0


@pytest.mark.django_db
def test_mrd_index_search_completeness_discharge_tracking_and_merge_lineage():
    env = _setup_mrd_env()
    admin_cli = env["admin_client"]
    now = timezone.now()

    enc = Encounter.objects.create(
        encounter_number=f"ENC-MRD-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.IN_PROGRESS,
        created_by=env["doc_user_1"],
    )
    adm = Admission.objects.create(
        admission_number=f"IPD-MRD-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=env["patient_1"],
        encounter=enc,
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        provisional_diagnosis="Acute Bronchitis",
        status=AdmissionStatus.DISCHARGED,
        discharged_at=now,
        discharged_by=env["doc_user_1"],
        discharge_type=DischargeType.ROUTINE,
        created_by=env["doc_user_1"],
    )

    idx_key = f"mrd-idx-{uuid.uuid4()}"
    idx_payload = {
        "patient_id": str(env["patient_1"].id),
        "encounter_id": str(enc.id),
        "admission_id": str(adm.id),
        "storage_location_label": "Vault-B Shelf-4",
    }
    create_res = admin_cli.post(
        "/api/v1/mrd/records/",
        idx_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idx_key,
    )
    assert create_res.status_code == 201, _err_ctx(create_res)
    rec_data = _data(create_res)
    rec_id = str(rec_data["id"])
    assert rec_data["record_number"].startswith("MRD-")
    assert rec_data["discharge_tracking_status"] == DischargeTrackingStatus.AWAITING_CHART_ASSEMBLY

    # Idempotency replay -> 200; duplicate new key -> 409; payload mismatch -> 409
    replay_res = admin_cli.post(
        "/api/v1/mrd/records/",
        idx_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idx_key,
    )
    assert replay_res.status_code == 200, _err_ctx(replay_res)
    assert str(_data(replay_res)["id"]) == rec_id

    dup_res = admin_cli.post(
        "/api/v1/mrd/records/",
        idx_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dup-{uuid.uuid4()}",
    )
    assert dup_res.status_code == 409, _err_ctx(dup_res)

    mismatch_res = admin_cli.post(
        "/api/v1/mrd/records/",
        {**idx_payload, "is_mlc": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idx_key,
    )
    assert mismatch_res.status_code == 409, _err_ctx(mismatch_res)

    # First completeness check: clinical diagnosis, finalized note, encounter complete & DSUM missing
    chk1 = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/completeness-check/",
        {"deficiency_notes": "Awaiting final note & discharge summary"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"chk1-{uuid.uuid4()}",
    )
    assert chk1.status_code == 201, _err_ctx(chk1)
    chk1_data = _data(chk1)
    assert chk1_data["decision"] == MrdCompletenessDecision.INCOMPLETE
    assert "patient_identity_unverified_or_merged" in chk1_data["missing_items"]
    assert "ipd_discharge_summary_missing" in chk1_data["missing_items"]
    assert Notification.objects.filter(
        recipient_user=env["doc_user_1"],
        module_code="FR-MRD",
        resource_id=rec_id,
        event_type="mrd.completeness_deficiency",
    ).exists()

    # Cannot force COMPLETE while deficiencies remain -> 409
    bad_override = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/completeness-check/",
        {"override_decision": MrdCompletenessDecision.COMPLETE},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"chk-bad-{uuid.uuid4()}",
    )
    assert bad_override.status_code == 409, _err_ctx(bad_override)

    # Complete patient verification (FR-PAT), encounter, diagnosis, finalized note, and DSUM
    env["patient_1"].identity_status = IdentityStatus.VERIFIED
    env["patient_1"].save(update_fields=["identity_status"])
    enc.status = EncounterStatus.COMPLETED
    enc.completed_at = now
    enc.save(update_fields=["status", "completed_at"])
    ClinicalDiagnosis.objects.create(
        encounter=enc,
        patient=env["patient_1"],
        diagnosis_text="Acute Bronchitis",
        diagnosis_type=DiagnosisType.FINAL,
        is_primary=True,
        recorded_by=env["doc_user_1"],
    )
    cnote = ClinicalNote.objects.create(
        encounter=enc,
        patient=env["patient_1"],
        note_type=NoteType.DISCHARGE,
        note_status=NoteStatus.FINAL,
        created_by=env["doc_user_1"],
        finalized_by=env["doc_user_1"],
        finalized_at=now,
    )
    ClinicalNoteVersion.objects.create(
        clinical_note=cnote,
        version_number=1,
        content={"assessment": "Resolved"},
        author=env["doc_user_1"],
        approval_status=NoteVersionApprovalStatus.FINAL,
    )
    DischargeSummary.objects.create(
        summary_number=f"DSUM-{uuid.uuid4().hex[:8].upper()}",
        admission=adm,
        patient=env["patient_1"],
        encounter=enc,
        discharge_type=DischargeType.ROUTINE,
        final_diagnosis="Acute Bronchitis",
        hospital_course="Treated with nebulization and oral antibiotics.",
        is_finalized=True,
        approved_by=env["doc_user_1"],
        created_by=env["doc_user_1"],
    )

    chk2 = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/completeness-check/",
        {"deficiency_notes": "All discharge artifacts verified."},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"chk2-{uuid.uuid4()}",
    )
    assert chk2.status_code == 201, _err_ctx(chk2)
    chk2_data = _data(chk2)
    assert chk2_data["decision"] == MrdCompletenessDecision.COMPLETE
    assert chk2_data["missing_items"] == []
    assert chk2_data["discharge_summary_finalized"] is True

    # Search index & detail endpoint
    search_res = admin_cli.get(
        "/api/v1/mrd/records/",
        {"admission_number": adm.admission_number, "completeness_status": MrdCompletenessStatus.COMPLETE},
    )
    assert search_res.status_code == 200, _err_ctx(search_res)
    assert search_res.data["meta"]["pagination"]["count"] == 1
    assert str(search_res.data["data"][0]["id"]) == rec_id

    detail_res = admin_cli.get(f"/api/v1/mrd/records/{rec_id}/")
    assert detail_res.status_code == 200, _err_ctx(detail_res)
    detail_data = _data(detail_res)
    assert detail_data["record"]["record_status"] == MrdRecordStatus.VERIFIED_COMPLETE
    assert detail_data["record"]["discharge_tracking_status"] == DischargeTrackingStatus.COMPLETE_VERIFIED
    assert len(detail_data["clinical_summary"]["diagnoses"]) == 1
    assert detail_data["clinical_summary"]["discharge_summary"]["is_finalized"] is True
    assert len(detail_data["pending_dependencies"]) >= 2

    # Merged patient index surfaces canonical merged_into_patient_id
    merged_idx = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["merged_patient"].id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"merged-{uuid.uuid4()}",
    )
    assert merged_idx.status_code == 201, _err_ctx(merged_idx)
    merged_detail = admin_cli.get(f"/api/v1/mrd/records/{_data(merged_idx)['id']}/")
    assert merged_detail.status_code == 200, _err_ctx(merged_detail)
    assert _data(merged_detail)["patient_summary"]["merged_into_patient_id"] == str(
        env["merged_patient"].merged_into_patient_id
    )


@pytest.mark.django_db
def test_mrd_document_classification_and_documentfile_security_fail_closed():
    env = _setup_mrd_env()
    admin_cli = env["admin_client"]

    enc = Encounter.objects.create(
        encounter_number=f"ENC-DOC-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    cnote = ClinicalNote.objects.create(
        encounter=enc,
        patient=env["patient_1"],
        note_type=NoteType.CONSULTATION,
        note_status=NoteStatus.FINAL,
        created_by=env["doc_user_1"],
        finalized_by=env["doc_user_1"],
        finalized_at=timezone.now(),
    )
    rec = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["patient_1"].id), "encounter_id": str(enc.id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"doc-rec-{uuid.uuid4()}",
    )
    assert rec.status_code == 201, _err_ctx(rec)
    rec_id = str(_data(rec)["id"])

    # Classify canonical note reference -> 201
    cls_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/",
        {
            "document_category": MrdDocumentCategory.OPD_CASE_SHEET,
            "title": "Signed OPD Case Sheet",
            "classification_tags": ["opd", "verified"],
            "source_reference_type": "emr.ClinicalNote",
            "source_reference_id": str(cnote.id),
            "is_confidential": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cls-{uuid.uuid4()}",
    )
    assert cls_res.status_code == 201, _err_ctx(cls_res)
    doc_id = str(_data(cls_res)["id"])
    assert _data(cls_res)["document_number"].startswith("MRDOC-")

    # Reject raw unverified document_file_id -> fail-closed 424
    raw_docfile = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/",
        {
            "document_category": MrdDocumentCategory.EXTERNAL_SCAN,
            "title": "Unverified External Link",
            "document_file_id": str(uuid.uuid4()),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rawdf-{uuid.uuid4()}",
    )
    assert raw_docfile.status_code == 424, _err_ctx(raw_docfile)
    assert raw_docfile.data["error"]["code"] == "DOCUMENT_SERVICE_UNAVAILABLE"

    # Reject cross-patient clinical note reference -> 404
    other_enc = Encounter.objects.create(
        encounter_number=f"ENC-OTH-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_2"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    other_note = ClinicalNote.objects.create(
        encounter=other_enc,
        patient=env["patient_2"],
        note_type=NoteType.CONSULTATION,
        note_status=NoteStatus.DRAFT,
        created_by=env["doc_user_1"],
    )
    mismatch_ref = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/",
        {
            "document_category": MrdDocumentCategory.OPD_CASE_SHEET,
            "title": "Wrong Patient Note",
            "source_reference_type": "emr.ClinicalNote",
            "source_reference_id": str(other_note.id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"badref-{uuid.uuid4()}",
    )
    assert mismatch_ref.status_code == 404, _err_ctx(mismatch_ref)

    # Scanned file upload security validation:
    # 1) Test traversal rejection directly at validation/service boundary (since Django's
    #    SimpleUploadedFile strips directory prefixes via os.path.basename).
    for unsafe_name in ("../traversal.pdf", "sub/evil.pdf", "sub\\evil.pdf", ".hidden.pdf"):
        with pytest.raises(NextCareApiError) as fn_exc:
            validate_uploaded_filename(unsafe_name)
        assert fn_exc.value.status_code == 400
        assert fn_exc.value.code == "INVALID_DOCUMENT_FILENAME"

    rf = APIRequestFactory()
    direct_req = rf.post(f"/api/v1/mrd/records/{rec_id}/documents/upload/")
    direct_req.user = env["admin_user"]
    direct_req.active_grant = env["admin_grant"]
    with pytest.raises(NextCareApiError) as svc_trav_exc:
        upload_scanned_document_fail_closed(
            direct_req,
            rec_id,
            {
                "file": SimpleNamespace(
                    name="../traversal.pdf",
                    content_type="application/pdf",
                    size=9,
                    read=lambda: b"%PDF-1.4\n",
                )
            },
        )
    assert svc_trav_exc.value.status_code == 400
    assert svc_trav_exc.value.code == "INVALID_DOCUMENT_FILENAME"

    # 2) Multipart security tests (empty file 400, disallowed extension 400, bad MIME 415, bad checksum 400)
    empty_file = SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf")
    r_empty = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/upload/",
        {
            "file": empty_file,
            "document_category": MrdDocumentCategory.EXTERNAL_SCAN,
            "title": "Empty File",
        },
        format="multipart",
    )
    assert r_empty.status_code == 400, _err_ctx(r_empty)

    bad_ext = SimpleUploadedFile("payload.exe", b"MZ", content_type="application/pdf")
    r_ext = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/upload/",
        {
            "file": bad_ext,
            "document_category": MrdDocumentCategory.EXTERNAL_SCAN,
            "title": "Bad Ext",
        },
        format="multipart",
    )
    assert r_ext.status_code == 400, _err_ctx(r_ext)

    bad_mime = SimpleUploadedFile("scan.pdf", b"%PDF-1.4\n", content_type="text/html")
    r_mime = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/upload/",
        {
            "file": bad_mime,
            "document_category": MrdDocumentCategory.EXTERNAL_SCAN,
            "title": "Bad Mime",
        },
        format="multipart",
    )
    assert r_mime.status_code == 415, _err_ctx(r_mime)

    valid_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n"
    r_csum = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/upload/",
        {
            "file": SimpleUploadedFile("scan.pdf", valid_bytes, content_type="application/pdf"),
            "document_category": MrdDocumentCategory.EXTERNAL_SCAN,
            "title": "Checksum Mismatch",
            "sha256_checksum": "0" * 64,
        },
        format="multipart",
    )
    assert r_csum.status_code == 400, _err_ctx(r_csum)
    assert r_csum.data["error"]["code"] == "CHECKSUM_MISMATCH"

    # Valid upload fails closed cleanly at Developer A DocumentFile gate (424)
    good_sha = hashlib.sha256(valid_bytes).hexdigest()
    r_gate = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/documents/upload/",
        {
            "file": SimpleUploadedFile("consent_scan.pdf", valid_bytes, content_type="application/pdf"),
            "document_category": MrdDocumentCategory.CONSENT_FORM,
            "title": "Signed Consent Scan",
            "sha256_checksum": good_sha,
        },
        format="multipart",
    )
    assert r_gate.status_code == 424, _err_ctx(r_gate)
    assert r_gate.data["error"]["code"] == "DOCUMENT_SERVICE_UNAVAILABLE"
    assert MrdAccessAuditLog.objects.filter(
        record_id=rec_id, access_type=MrdAccessType.UPLOAD_ATTEMPT
    ).exists()

    # Private download fails closed (424) and logs access attempt; anonymous gets 401
    assert (
        env["anon_client"].get(f"/api/v1/mrd/documents/{doc_id}/download/").status_code == 401
    )
    dl_res = admin_cli.get(f"/api/v1/mrd/documents/{doc_id}/download/")
    assert dl_res.status_code == 424, _err_ctx(dl_res)
    assert MrdAccessAuditLog.objects.filter(
        record_id=rec_id, access_type=MrdAccessType.DOCUMENT_DOWNLOAD
    ).exists()


@pytest.mark.django_db
def test_mrd_requests_consent_release_export_pdf_amendments_and_retention():
    env = _setup_mrd_env()
    admin_cli = env["admin_client"]
    dir_cli = env["dir_client"]

    # Create verified complete OPD record
    env["patient_1"].identity_status = IdentityStatus.VERIFIED
    env["patient_1"].save(update_fields=["identity_status"])
    enc = Encounter.objects.create(
        encounter_number=f"ENC-REL-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        completed_at=timezone.now(),
        created_by=env["doc_user_1"],
    )
    ClinicalDiagnosis.objects.create(
        encounter=enc,
        patient=env["patient_1"],
        diagnosis_text="Hypertension Stage 1",
        diagnosis_type=DiagnosisType.FINAL,
        is_primary=True,
        recorded_by=env["doc_user_1"],
    )
    cnote = ClinicalNote.objects.create(
        encounter=enc,
        patient=env["patient_1"],
        note_type=NoteType.CONSULTATION,
        note_status=NoteStatus.FINAL,
        created_by=env["doc_user_1"],
        finalized_by=env["doc_user_1"],
        finalized_at=timezone.now(),
    )
    note_ver = ClinicalNoteVersion.objects.create(
        clinical_note=cnote,
        version_number=1,
        content={"plan": "Continue antihypertensive"},
        author=env["doc_user_1"],
        approval_status=NoteVersionApprovalStatus.FINAL,
    )
    rec = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["patient_1"].id), "encounter_id": str(enc.id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rel-rec-{uuid.uuid4()}",
    )
    assert rec.status_code == 201, _err_ctx(rec)
    rec_id = str(_data(rec)["id"])
    rel_chk = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/completeness-check/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rel-chk-{uuid.uuid4()}",
    )
    assert rel_chk.status_code == 201, _err_ctx(rel_chk)
    assert _data(rel_chk)["decision"] == MrdCompletenessDecision.COMPLETE, _err_ctx(rel_chk)

    # Withdrawn consent rejected (409); Granted consent accepted (201)
    withdrawn_consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="medical_record_release",
        consent_status=ConsentStatus.WITHDRAWN,
    )
    bad_req = admin_cli.post(
        "/api/v1/mrd/requests/",
        {
            "record_id": rec_id,
            "requester_name": "Insurance TPA",
            "requester_type": MrdRequestPurpose.INSURANCE_CLAIM,
            "requested_scope": MrdRequestScope.FULL_RECORD,
            "justification": "Claim adjudication",
            "consent_record_id": str(withdrawn_consent.id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"bad-req-{uuid.uuid4()}",
    )
    assert bad_req.status_code == 409, _err_ctx(bad_req)

    granted_consent = PatientConsent.objects.create(
        patient=env["patient_1"],
        consent_type="medical_record_release",
        consent_status=ConsentStatus.GRANTED,
    )
    req_res = admin_cli.post(
        "/api/v1/mrd/requests/",
        {
            "record_id": rec_id,
            "requester_name": "Star Health TPA",
            "requester_type": MrdRequestPurpose.INSURANCE_CLAIM,
            "requested_scope": MrdRequestScope.FULL_RECORD,
            "justification": "Cashless claim verification",
            "consent_record_id": str(granted_consent.id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ok-req-{uuid.uuid4()}",
    )
    assert req_res.status_code == 201, _err_ctx(req_res)
    req_id = str(_data(req_res)["id"])
    assert _data(req_res)["request_number"].startswith("MRR-")

    # Cannot release before approval (409), cannot export before release (409)
    assert (
        admin_cli.post(
            f"/api/v1/mrd/requests/{req_id}/release/",
            {"identity_verified": True, "authority_verified": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"early-rel-{uuid.uuid4()}",
        ).status_code
        == 409
    )
    assert admin_cli.get(f"/api/v1/mrd/requests/{req_id}/export/").status_code == 409

    # Director approves; release requires identity_verified & authority_verified (422)
    dec_res = dir_cli.post(
        f"/api/v1/mrd/requests/{req_id}/decide/",
        {"decision": "approve", "decision_notes": "TPA authorization verified."},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dec-{uuid.uuid4()}",
    )
    assert dec_res.status_code == 200, _err_ctx(dec_res)
    assert _data(dec_res)["status"] == MrdRequestStatus.APPROVED

    unverified_rel = admin_cli.post(
        f"/api/v1/mrd/requests/{req_id}/release/",
        {"release_notes": "Trying without verification flags"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"unv-rel-{uuid.uuid4()}",
    )
    assert unverified_rel.status_code == 422, _err_ctx(unverified_rel)

    rel_res = admin_cli.post(
        f"/api/v1/mrd/requests/{req_id}/release/",
        {
            "identity_verified": True,
            "authority_verified": True,
            "release_notes": "Released sealed copy to authorized TPA portal.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rel-ok-{uuid.uuid4()}",
    )
    assert rel_res.status_code == 200, _err_ctx(rel_res)
    assert _data(rel_res)["status"] == MrdRequestStatus.RELEASED

    # JSON export + PDF export with private Cache-Control
    exp_json = admin_cli.get(f"/api/v1/mrd/requests/{req_id}/export/")
    assert exp_json.status_code == 200, _err_ctx(exp_json)
    assert _data(exp_json)["request"]["export_count"] == 1

    exp_pdf = admin_cli.get(
        f"/api/v1/mrd/requests/{req_id}/export/",
        {"export_format": "pdf"},
    )
    assert exp_pdf.status_code == 200
    assert exp_pdf["Content-Type"] == "application/pdf"
    assert exp_pdf["Cache-Control"] == "private, no-store"
    assert "attachment;" in exp_pdf["Content-Disposition"]
    assert exp_pdf.content.startswith(b"%PDF")
    assert IntegrationOutbox.objects.filter(
        event_type="mrd.record.exported.v1", aggregate_id=req_id
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-MRD", action="mrd.record.exported", outcome=AuditOutcome.SUCCESS
    ).exists()

    # Immutable amendment history
    amend_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/amendments/",
        {
            "amendment_reason": "Indexed post-discharge physical rack location.",
            "storage_location_label": "Vault-C Rack-12",
            "emr_note_version_id": str(note_ver.id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"am-{uuid.uuid4()}",
    )
    assert amend_res.status_code == 201, _err_ctx(amend_res)
    amend_data = _data(amend_res)
    assert amend_data["version_number"] == 1
    assert amend_data["new_snapshot"]["storage_location_label"] == "Vault-C Rack-12"

    # Retention policy fail-closed when none configured -> 422
    no_pol = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "assign_policy"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"nopol-{uuid.uuid4()}",
    )
    assert no_pol.status_code == 422, _err_ctx(no_pol)
    assert no_pol.data["error"]["code"] == "RETENTION_POLICY_NOT_CONFIGURED"

    # Configure hospital retention policy -> assign -> legal hold -> blocked archive -> release hold -> archive
    pol_res = dir_cli.post(
        "/api/v1/mrd/retention-policies/",
        {
            "policy_code": "OPD-STD-5Y",
            "name": "Standard Adult OPD Retention",
            "record_category": MrdRecordSourceType.OPD_ENCOUNTER,
            "retention_years": 5,
            "policy_basis": "Hospital Board Resolution 2026-MRD-01",
            "is_active": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pol-{uuid.uuid4()}",
    )
    assert pol_res.status_code in (200, 201), _err_ctx(pol_res)
    pol_id = str(_data(pol_res)["id"])

    assign_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "assign_policy", "retention_policy_id": pol_id},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"assign-{uuid.uuid4()}",
    )
    assert assign_res.status_code == 200, _err_ctx(assign_res)
    assert _data(assign_res)["retention_until"] is not None

    hold_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "set_legal_hold", "reason": "Insurance ombudsman inquiry"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"hold-{uuid.uuid4()}",
    )
    assert hold_res.status_code == 200, _err_ctx(hold_res)
    assert _data(hold_res)["record_status"] == MrdRecordStatus.RETENTION_HOLD

    blocked_arch = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "archive"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"arch1-{uuid.uuid4()}",
    )
    assert blocked_arch.status_code == 409, _err_ctx(blocked_arch)
    assert blocked_arch.data["error"]["code"] == "LEGAL_HOLD_ACTIVE"

    unhold_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "release_legal_hold", "reason": "Inquiry closed"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"unhold-{uuid.uuid4()}",
    )
    assert unhold_res.status_code == 200, _err_ctx(unhold_res)
    assert _data(unhold_res)["record_status"] == MrdRecordStatus.VERIFIED_COMPLETE

    # Incomplete record cannot be archived even with active retention policy (409)
    inc_rec = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["patient_2"].id), "record_source_type": MrdRecordSourceType.OPD_ENCOUNTER},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-rec-{uuid.uuid4()}",
    )
    assert inc_rec.status_code == 201, _err_ctx(inc_rec)
    inc_rec_id = str(_data(inc_rec)["id"])
    inc_assign = admin_cli.post(
        f"/api/v1/mrd/records/{inc_rec_id}/retention/",
        {"action": "assign_policy", "retention_policy_id": pol_id},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-asg-{uuid.uuid4()}",
    )
    assert inc_assign.status_code == 200, _err_ctx(inc_assign)
    inc_arch = admin_cli.post(
        f"/api/v1/mrd/records/{inc_rec_id}/retention/",
        {"action": "archive"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-arch-{uuid.uuid4()}",
    )
    assert inc_arch.status_code == 409, _err_ctx(inc_arch)
    assert inc_arch.data["error"]["code"] == "INCOMPLETE_RECORD_CANNOT_ARCHIVE"

    arch_res = admin_cli.post(
        f"/api/v1/mrd/records/{rec_id}/retention/",
        {"action": "archive"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"arch2-{uuid.uuid4()}",
    )
    assert arch_res.status_code == 200, _err_ctx(arch_res)
    assert _data(arch_res)["record_status"] == MrdRecordStatus.ARCHIVED


@pytest.mark.django_db
def test_mrd_rbac_department_isolation_and_mortuary_contract():
    env = _setup_mrd_env()
    admin_cli = env["admin_client"]
    aud_cli = env["auditor_client"]
    now = timezone.now()

    # Create records in OPD and Cardiology departments
    enc_opd = Encounter.objects.create(
        encounter_number=f"ENC-OPD-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    enc_card = Encounter.objects.create(
        encounter_number=f"ENC-CRD-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_2"],
        department=env["cardio_dept"],
        doctor=env["doc_profile_2"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_2"],
    )
    r_opd = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["patient_1"].id), "encounter_id": str(enc_opd.id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ropd-{uuid.uuid4()}",
    )
    r_card = admin_cli.post(
        "/api/v1/mrd/records/",
        {"patient_id": str(env["patient_2"].id), "encounter_id": str(enc_card.id), "is_mlc": True, "mlc_number": "MLC-2026-88"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rcrd-{uuid.uuid4()}",
    )
    assert r_opd.status_code == 201, _err_ctx(r_opd)
    assert r_card.status_code == 201, _err_ctx(r_card)
    opd_rec_id = str(_data(r_opd)["id"])
    card_rec_id = str(_data(r_card)["id"])

    # Role matrix enforcement: Nurse (R-04), IT Admin (R-16), Patient (R-14) denied (403)
    for denied_cli in (env["nurse_client"], env["it_client"], env["pat_client"]):
        assert denied_cli.get("/api/v1/mrd/records/").status_code == 403
        assert (
            denied_cli.post(
                "/api/v1/mrd/records/",
                {"patient_id": str(env["patient_1"].id)},
                format="json",
            ).status_code
            == 403
        )

    # R-15 Auditor: strict read-only (GET 200, writes 403)
    assert aud_cli.get("/api/v1/mrd/records/").status_code == 200
    assert aud_cli.get(f"/api/v1/mrd/records/{opd_rec_id}/").status_code == 200
    assert aud_cli.get("/api/v1/mrd/access-logs/").status_code == 200
    assert aud_cli.get("/api/v1/mrd/mortuary-clearances/").status_code == 200
    assert (
        aud_cli.post(
            "/api/v1/mrd/records/",
            {"patient_id": str(env["patient_1"].id)},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"aud-blk-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    # Cross-department isolation for R-03 Doctor 1 (scoped to opd_dept)
    opd_detail = env["doc1_client"].get(f"/api/v1/mrd/records/{opd_rec_id}/")
    assert opd_detail.status_code == 200, _err_ctx(opd_detail)
    cross_department_detail = env["doc1_client"].get(
        f"/api/v1/mrd/records/{card_rec_id}/"
    )
    assert cross_department_detail.status_code == 403, _err_ctx(cross_department_detail)
    assert cross_department_detail.data["error"]["code"] == "AUTH_PERMISSION_DENIED"

    # Developer D FR-MOR pre-mortuary clearance contract:
    # 1. Fail closed before evaluation
    uninit = get_mrd_clearance_for_patient_or_encounter(
        patient_id=env["patient_1"].id, encounter_id=enc_opd.id
    )
    assert uninit["is_cleared"] is False
    assert "NO_MRD_MORTUARY_CLEARANCE_EVALUATED" in uninit["blocking_reasons"]

    # 2. Record without expired death documentation -> BLOCKED, cannot clear
    clr1 = admin_cli.post(
        "/api/v1/mrd/mortuary-clearances/",
        {"record_id": opd_rec_id},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mc1-{uuid.uuid4()}",
    )
    assert clr1.status_code == 201, _err_ctx(clr1)
    clr1_data = _data(clr1)
    assert clr1_data["clearance_status"] == MrdMortuaryClearanceStatus.BLOCKED
    assert "DEATH_DOCUMENTATION_UNVERIFIED" in clr1_data["blocking_reasons"]
    assert (
        admin_cli.post(
            f"/api/v1/mrd/mortuary-clearances/{clr1_data['id']}/decide/",
            {"decision": "clear"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"mc1-clr-{uuid.uuid4()}",
        ).status_code
        == 409
    )

    # 3. Record with finalized EXPIRED IPD DischargeSummary + MLC clearance check
    adm_exp = Admission.objects.create(
        admission_number=f"IPD-EXP-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=env["patient_2"],
        encounter=enc_card,
        department=env["cardio_dept"],
        admitting_doctor=env["doc_profile_2"],
        attending_doctor=env["doc_profile_2"],
        provisional_diagnosis="Cardiogenic Shock",
        status=AdmissionStatus.DISCHARGED,
        discharged_at=now,
        discharged_by=env["doc_user_2"],
        discharge_type=DischargeType.EXPIRED,
        created_by=env["doc_user_2"],
    )
    DischargeSummary.objects.create(
        summary_number=f"DSUM-EXP-{uuid.uuid4().hex[:6].upper()}",
        admission=adm_exp,
        patient=env["patient_2"],
        encounter=enc_card,
        discharge_type=DischargeType.EXPIRED,
        final_diagnosis="Refractory Cardiogenic Shock",
        hospital_course="Resuscitation unsuccessful.",
        is_finalized=True,
        approved_by=env["doc_user_2"],
        created_by=env["doc_user_2"],
    )
    MedicalRecordIndex.objects.filter(id=card_rec_id).update(admission=adm_exp)

    clr2 = admin_cli.post(
        "/api/v1/mrd/mortuary-clearances/",
        {"record_id": card_rec_id, "mlc_clearance_verified": False},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mc2-{uuid.uuid4()}",
    )
    assert clr2.status_code == 201, _err_ctx(clr2)
    clr2_data = _data(clr2)
    assert clr2_data["clearance_status"] == MrdMortuaryClearanceStatus.BLOCKED
    assert "PATIENT_IDENTITY_UNVERIFIED" in clr2_data["blocking_reasons"]
    assert "MLC_CLEARANCE_REQUIRED" in clr2_data["blocking_reasons"]

    # Unverified patient remains blocked even when MLC flag is supplied (409)
    unver_clear = admin_cli.post(
        f"/api/v1/mrd/mortuary-clearances/{clr2_data['id']}/decide/",
        {"decision": "clear", "mlc_clearance_verified": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mc2-unv-{uuid.uuid4()}",
    )
    assert unver_clear.status_code == 409, _err_ctx(unver_clear)

    # Verify patient identity canonically -> mortuary clearance succeeds
    env["patient_2"].identity_status = IdentityStatus.VERIFIED
    env["patient_2"].save(update_fields=["identity_status"])

    clr2_pass = admin_cli.post(
        f"/api/v1/mrd/mortuary-clearances/{clr2_data['id']}/decide/",
        {
            "decision": "clear",
            "mlc_clearance_verified": True,
            "clearance_notes": "Death summary and MLC police intimation verified.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mc2-pass-{uuid.uuid4()}",
    )
    assert clr2_pass.status_code == 200, _err_ctx(clr2_pass)
    assert _data(clr2_pass)["clearance_status"] == MrdMortuaryClearanceStatus.CLEARED

    contract_out = get_mrd_clearance_for_patient_or_encounter(
        patient_id=env["patient_2"].id, admission_id=adm_exp.id
    )
    assert contract_out["is_cleared"] is True
    assert contract_out["death_documentation_verified"] is True
    assert contract_out["mlc_clearance_verified"] is True


@pytest.mark.django_db(transaction=True)
def test_mrd_transaction_rollback_concurrency_and_seed_demo_idempotency(
    monkeypatch, settings
):
    env = _setup_mrd_env()
    admin_cli = env["admin_client"]

    # 1. Transaction rollback on outbox failure returns canonical 500 & rolls back all state
    outbox_mock = Mock(side_effect=RuntimeError("Outbox write failed"))
    monkeypatch.setattr(
        "apps.medical_records.services._emit_mrd_outbox",
        outbox_mock,
    )
    before_idx = MedicalRecordIndex.objects.count()
    before_outbox = IntegrationOutbox.objects.count()
    before_logs = MrdAccessAuditLog.objects.count()
    before_audits = AuditEvent.objects.count()
    before_seq = DocumentNumberSequence.objects.filter(
        document_type="MRD_RECORD"
    ).first()
    before_seq_val = before_seq.current_value if before_seq else None

    rb_key = f"rb-mrd-{uuid.uuid4()}"
    rb_payload = {"patient_id": str(env["patient_1"].id), "storage_location_label": "RB Shelf"}
    try:
        rb_res = admin_cli.post(
            "/api/v1/mrd/records/",
            rb_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
    finally:
        monkeypatch.undo()

    outbox_mock.assert_called_once()
    assert rb_res.status_code == 500, _err_ctx(rb_res)
    assert rb_res.data["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert MedicalRecordIndex.objects.count() == before_idx
    assert IntegrationOutbox.objects.count() == before_outbox
    assert MrdAccessAuditLog.objects.count() == before_logs
    assert AuditEvent.objects.count() == before_audits
    after_seq = DocumentNumberSequence.objects.filter(
        document_type="MRD_RECORD"
    ).first()
    assert (after_seq.current_value if after_seq else None) == before_seq_val

    retry_res = admin_cli.post(
        "/api/v1/mrd/records/",
        rb_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)

    # 2. Concurrent duplicate index creation with same Idempotency-Key -> 1x 201 + 3x 200
    enc_dup = Encounter.objects.create(
        encounter_number=f"ENC-CONC-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=env["doc_user_1"],
    )
    shared_key = f"conc-mrd-{uuid.uuid4()}"
    shared_payload = {"patient_id": str(env["patient_1"].id), "encounter_id": str(enc_dup.id)}

    before_seq_conc = DocumentNumberSequence.objects.filter(
        document_type="MRD_RECORD"
    ).first()
    conc_seq_before = before_seq_conc.current_value if before_seq_conc else 0

    def _same_key_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            _attach_session(cli, env["admin_user"], env["admin_grant"])
            resp = cli.post(
                "/api/v1/mrd/records/",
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
    conc_rec = MedicalRecordIndex.objects.get(encounter_id=enc_dup.id)
    assert (
        DocumentNumberSequence.objects.get(document_type="MRD_RECORD").current_value
        == conc_seq_before + 1
    )
    assert (
        IntegrationOutbox.objects.filter(
            event_type="mrd.record.indexed.v1", aggregate_id=conc_rec.id
        ).count()
        == 1
    )
    # Different-key duplicate on same encounter still returns 409
    diff_key_dup = admin_cli.post(
        "/api/v1/mrd/records/",
        shared_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"diff-dup-{uuid.uuid4()}",
    )
    assert diff_key_dup.status_code == 409, _err_ctx(diff_key_dup)
    # Payload mismatch on same key returns 409
    same_key_mismatch = admin_cli.post(
        "/api/v1/mrd/records/",
        {**shared_payload, "is_mlc": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=shared_key,
    )
    assert same_key_mismatch.status_code == 409, _err_ctx(same_key_mismatch)

    # 3. 4 concurrent unique encounter indexes allocate 4 distinct MRD- sequence numbers
    distinct_encs = [
        Encounter.objects.create(
            encounter_number=f"ENC-SEQ-{i}-{uuid.uuid4().hex[:6].upper()}",
            patient=env["patient_1"],
            department=env["opd_dept"],
            doctor=env["doc_profile_1"],
            status=EncounterStatus.COMPLETED,
            created_by=env["doc_user_1"],
        )
        for i in range(4)
    ]

    def _distinct_worker(idx: int) -> tuple[int, str]:
        try:
            cli = APIClient()
            _attach_session(cli, env["admin_user"], env["admin_grant"])
            resp = cli.post(
                "/api/v1/mrd/records/",
                {"patient_id": str(env["patient_1"].id), "encounter_id": str(distinct_encs[idx].id)},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"seq-mrd-{idx}-{uuid.uuid4()}",
            )
            rec_num = _data(resp)["record_number"] if resp.status_code in (200, 201) else ""
            return resp.status_code, rec_num
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        seq_results = list(pool.map(_distinct_worker, range(4)))
    assert all(code == 201 for code, _ in seq_results), seq_results
    assert len({num for _, num in seq_results}) == 4

    # 4. seed_demo idempotency verification for FR-MRD
    settings.DEBUG = True
    call_command("seed_demo")
    ws_count_1 = Workspace.objects.count()
    call_command("seed_demo")
    assert Workspace.objects.count() == ws_count_1 == len(V4_PORTALS)
    assert Workspace.objects.get(slug="medical-records").portal_index == 20
    assert Department.objects.filter(code="MRD").exists()
    assert Permission.objects.filter(module_code="FR-MRD").count() == 22
    for seq_type in (
        "MRD_RECORD",
        "MRD_DOCUMENT",
        "MRD_REQUEST",
        "MRD_COMPLETENESS",
        "MRD_AMENDMENT",
        "MRD_MORTUARY_CLEARANCE",
    ):
        assert DocumentNumberSequence.objects.filter(document_type=seq_type).exists()

@pytest.mark.django_db
def test_mrd_hospital_resolution_uses_configured_hospital_and_fails_closed():
    _setup_mrd_env()
    configured_hospital = HospitalProfile.objects.create(
        hospital_code="MRD-CONFIGURED",
        hospital_name="Configured MRD Hospital",
        timezone_name="Asia/Kolkata",
    )
    request = SimpleNamespace(
        active_grant=SimpleNamespace(user_role=SimpleNamespace(department=None))
    )

    with override_settings(NEXTCARE_HOSPITAL_CODE=configured_hospital.hospital_code):
        assert resolve_hospital(request) == configured_hospital

    with (
        override_settings(NEXTCARE_HOSPITAL_CODE="MRD-MISSING"),
        pytest.raises(NextCareApiError) as exc_info,
    ):
        resolve_hospital(request)
    assert exc_info.value.code == "HOSPITAL_NOT_CONFIGURED"
    assert exc_info.value.status_code == 409


@pytest.mark.django_db
def test_mrd_recordless_access_logs_are_hospital_scoped():
    env = _setup_mrd_env()
    foreign_hospital = HospitalProfile.objects.create(
        hospital_code="MRD-FOREIGN",
        hospital_name="Other MRD Hospital",
        timezone_name="Asia/Kolkata",
    )
    own_log = MrdAccessAuditLog.objects.create(
        hospital=env["hospital"],
        actor_user=env["admin_user"],
        actor_role_code="R-01",
        workspace_slug="medical-records",
        access_type=MrdAccessType.INDEX_SEARCH,
        details={"match_count": 0},
    )
    foreign_log = MrdAccessAuditLog.objects.create(
        hospital=foreign_hospital,
        actor_user=env["admin_user"],
        actor_role_code="R-01",
        workspace_slug="medical-records",
        access_type=MrdAccessType.INDEX_SEARCH,
        details={"match_count": 1},
    )

    response = env["admin_client"].get("/api/v1/mrd/access-logs/")
    assert response.status_code == 200, _err_ctx(response)
    visible_ids = {row["id"] for row in _data(response)}
    assert str(own_log.id) in visible_ids
    assert str(foreign_log.id) not in visible_ids
