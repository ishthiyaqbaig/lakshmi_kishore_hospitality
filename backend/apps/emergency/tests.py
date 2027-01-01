import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    ServiceCatalog,
    SystemConfiguration,
    Tariff,
)
from apps.appointments.models import DoctorProfile
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.beds.models import (
    Bed,
    BedStatus,
    BedType,
    Room,
    RoomType,
    Ward,
    WardGenderPolicy,
    WardType,
)
from apps.billing.models import BillingChargeRequest
from apps.billing.services import consume_billing_charge_requested_event
from apps.emergency.contracts import (
    get_active_er_visit_for_patient,
    get_er_visit_summary_for_admission,
)
from apps.emergency.models import (
    EmergencyTriage,
    EmergencyVisit,
    ErArrivalMode,
    ErBillingExceptionType,
    ErDispositionType,
    ErReconciliationDecisionStatus,
    ErReconciliationMode,
    ErReconciliationStatus,
    ErStatOrderType,
    ErTriageCategory,
    ErVisitStatus,
)
from apps.emr.models import (
    AllergyStatus,
    ClinicalNote,
    PatientAllergy,
)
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
from apps.laboratory.models import LabOrder, LabTest, LabTestCategory
from apps.notifications.models import Notification
from apps.nursing.models import NursingAssessment
from apps.opd.models import Encounter, EncounterStatus, OpdReferral
from apps.patients.models import (
    IdentityStatus,
    MergeStatus,
    PatientIdentifier,
    PatientIdentityMerge,
    PatientType,
)
from apps.prescriptions.models import (
    Medicine,
    MedicineDosageForm,
    Prescription,
    PrescriptionStatus,
)
from apps.radiology.models import ImagingModality, ImagingOrder, ImagingProcedure


def _grant_er_permissions():
    perm_specs = [
        ("FR-ER", "visit", PermissionAction.VIEW),
        ("FR-ER", "visit", PermissionAction.CREATE),
        ("FR-ER", "visit", PermissionAction.UPDATE),
        ("FR-ER", "triage", PermissionAction.VIEW),
        ("FR-ER", "triage", PermissionAction.CREATE),
        ("FR-ER", "assessment", PermissionAction.VIEW),
        ("FR-ER", "assessment", PermissionAction.CREATE),
        ("FR-ER", "stat_order", PermissionAction.VIEW),
        ("FR-ER", "stat_order", PermissionAction.CREATE),
        ("FR-ER", "stat_order", PermissionAction.UPDATE),
        ("FR-ER", "billing_exception", PermissionAction.VIEW),
        ("FR-ER", "billing_exception", PermissionAction.CREATE),
        ("FR-ER", "billing_exception", PermissionAction.APPROVE),
        ("FR-ER", "reconciliation", PermissionAction.VIEW),
        ("FR-ER", "reconciliation", PermissionAction.CREATE),
        ("FR-ER", "reconciliation", PermissionAction.APPROVE),
        ("FR-ER", "disposition", PermissionAction.CREATE),
    ]
    perms = {}
    for mod, res, act in perm_specs:
        perm, _ = Permission.objects.get_or_create(
            module_code=mod,
            resource_code=res,
            action=act,
            defaults={"description": f"{mod} {res}:{act}"},
        )
        perms[(res, act)] = perm

    matrix = {
        "R-01": (ScopeType.HOSPITAL, list(perms.keys())),
        "R-02": (
            ScopeType.HOSPITAL,
            [
                ("visit", PermissionAction.VIEW),
                ("triage", PermissionAction.VIEW),
                ("assessment", PermissionAction.VIEW),
                ("stat_order", PermissionAction.VIEW),
                ("billing_exception", PermissionAction.VIEW),
                ("reconciliation", PermissionAction.VIEW),
            ],
        ),
        "R-03": (ScopeType.DEPARTMENT, list(perms.keys())),
        "R-04": (
            ScopeType.DEPARTMENT,
            [
                ("visit", PermissionAction.VIEW),
                ("visit", PermissionAction.CREATE),
                ("visit", PermissionAction.UPDATE),
                ("triage", PermissionAction.VIEW),
                ("triage", PermissionAction.CREATE),
                ("assessment", PermissionAction.VIEW),
                ("assessment", PermissionAction.CREATE),
                ("stat_order", PermissionAction.VIEW),
                ("billing_exception", PermissionAction.VIEW),
                ("billing_exception", PermissionAction.CREATE),
                ("reconciliation", PermissionAction.VIEW),
                ("reconciliation", PermissionAction.CREATE),
            ],
        ),
        "R-05": (
            ScopeType.HOSPITAL,
            [
                ("visit", PermissionAction.VIEW),
                ("visit", PermissionAction.CREATE),
                ("reconciliation", PermissionAction.VIEW),
                ("reconciliation", PermissionAction.CREATE),
                ("reconciliation", PermissionAction.APPROVE),
            ],
        ),
        "R-10": (
            ScopeType.HOSPITAL,
            [
                ("visit", PermissionAction.VIEW),
                ("billing_exception", PermissionAction.VIEW),
            ],
        ),
    }
    for role_code, (scope, items) in matrix.items():
        role, _ = Role.objects.get_or_create(
            code=role_code,
            defaults={"name": role_code, "is_system_role": True, "is_active": True},
        )
        for item in items:
            RolePermission.objects.get_or_create(
                role=role,
                permission=perms[item],
                defaults={"scope_type": scope},
            )


def _seed_er_sequences():
    for doc_type, prefix in (
        ("UHID", "NC"),
        ("ENCOUNTER", "ENC"),
        ("OPD_REFERRAL", "REF"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("NURSING_ASSESSMENT", "NUR"),
        ("PRESCRIPTION", "RX"),
        ("RAD_ORDER", "RAD"),
        ("ER_VISIT", "ER"),
        ("ER_TEMP_PATIENT", "TMP"),
        ("ER_TRIAGE", "ERT"),
        ("ER_STAT_ORDER", "ERST"),
        ("ER_BILLING_EXCEPTION", "ERBX"),
        ("ER_RECONCILIATION", "ERREC"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )


def _setup_er_env():
    fx = seed_appointment_fixtures()
    _grant_er_permissions()
    _seed_er_sequences()
    now = timezone.now()
    hospital = fx["hospital"]
    fixture_admin = fx["rec_grant"].approved_by

    er_dept, _ = Department.objects.get_or_create(
        code="EMER",
        defaults={
            "hospital": hospital,
            "name": "Emergency & Casualty",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )
    lab_dept, _ = Department.objects.get_or_create(
        code="LAB",
        defaults={
            "hospital": hospital,
            "name": "Central Laboratory",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )
    rad_dept, _ = Department.objects.get_or_create(
        code="RAD",
        defaults={
            "hospital": hospital,
            "name": "Radiology",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )

    er_ws, _ = Workspace.objects.get_or_create(
        slug="emergency",
        defaults={
            "portal_index": 4,
            "name": "Emergency",
            "audience": "staff",
            "accent_hex": "#B42335",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    admin_ws, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": 0,
            "name": "Administration",
            "audience": "staff",
            "accent_hex": "#102D43",
            "requires_grant": True,
            "is_enabled": True,
        },
    )

    r01 = Role.objects.get(code="R-01")
    r03 = Role.objects.get(code="R-03")
    r04 = Role.objects.get(code="R-04")

    def _mk_user(username: str, role_obj: Role, dept, ws: Workspace):
        user, _ = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": "ER",
                "last_name": username,
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
            },
        )
        ur, _ = UserRole.objects.get_or_create(
            user=user,
            role=role_obj,
            department=dept,
            is_active=True,
            defaults={"valid_from": now, "assigned_by": fixture_admin},
        )
        grant, _ = WorkspaceGrant.objects.get_or_create(
            user_role=ur,
            workspace=ws,
            revoked_at__isnull=True,
            defaults={"valid_from": now, "approved_by": fixture_admin},
        )
        return user, grant

    admin_user, admin_grant = _mk_user("er.admin", r01, None, er_ws)
    er_doc_user, er_doc_grant = _mk_user("er.doctor", r03, er_dept, er_ws)
    er_nurse_user, er_nurse_grant = _mk_user("er.nurse", r04, er_dept, er_ws)

    er_doc_profile, _ = DoctorProfile.objects.get_or_create(
        user=er_doc_user,
        defaults={
            "department": er_dept,
            "registration_number": f"ER-DOC-{uuid.uuid4().hex[:6].upper()}",
            "consultation_duration_minutes": 15,
            "consultation_room_label": "ER Trauma Bay 1",
            "is_available_for_booking": True,
        },
    )

    rec_er_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["rec_grant"].user_role,
        workspace=er_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    bil_er_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["bil_grant"].user_role,
        workspace=er_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    opd_doc_er_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc1_grant"].user_role,
        workspace=er_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    er_ward = Ward.objects.create(
        hospital=hospital,
        department=er_dept,
        code="ER-OBS-01",
        name="Emergency Observation Bay",
        ward_type=WardType.EMERGENCY,
        floor_label="GF",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    er_room = Room.objects.create(
        hospital=hospital,
        ward=er_ward,
        room_number="ER-BAY-1",
        room_type=RoomType.OBSERVATION_ER,
        floor_label="GF",
        bed_capacity=4,
        created_by=admin_user,
    )
    clean_er_bed = Bed.objects.create(
        hospital=hospital,
        ward=er_ward,
        room=er_room,
        bed_code="ER-TRL-01",
        bed_label="ER Trolley 01",
        bed_type=BedType.ER_TROLLEY,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    unclean_er_bed = Bed.objects.create(
        hospital=hospital,
        ward=er_ward,
        room=er_room,
        bed_code="ER-TRL-02",
        bed_label="ER Trolley 02",
        bed_type=BedType.ER_TROLLEY,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        status_reason="Needs sanitization",
        created_by=admin_user,
    )

    ipd_ward = Ward.objects.create(
        hospital=hospital,
        department=fx["opd_dept"],
        code="GEN-W-01",
        name="General Medical Ward",
        ward_type=WardType.GENERAL,
        floor_label="2F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    ipd_room = Room.objects.create(
        hospital=hospital,
        ward=ipd_ward,
        room_number="201",
        room_type=RoomType.GENERAL_BAY,
        floor_label="2F",
        bed_capacity=4,
        created_by=admin_user,
    )
    clean_ipd_bed = Bed.objects.create(
        hospital=hospital,
        ward=ipd_ward,
        room=ipd_room,
        bed_code="IPD-GEN-01",
        bed_label="Ward Bed 01",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    unclean_ipd_bed = Bed.objects.create(
        hospital=hospital,
        ward=ipd_ward,
        room=ipd_room,
        bed_code="IPD-GEN-02",
        bed_label="Ward Bed 02",
        bed_type=BedType.STANDARD,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        status_reason="Pending cleaning",
        created_by=admin_user,
    )

    lab_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="LAB-TROP-STAT",
        defaults={
            "name": "STAT Troponin I",
            "service_category": "LABORATORY",
            "department": lab_dept,
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=lab_svc,
        payer_category="SELF_PAY",
        defaults={"unit_price": Decimal("900.00"), "effective_from": now - timedelta(days=1), "is_active": True},
    )
    lab_cat, _ = LabTestCategory.objects.get_or_create(
        hospital=hospital,
        code="CARDIAC-STAT",
        defaults={"name": "Cardiac STAT Panel", "created_by": admin_user},
    )
    lab_test, _ = LabTest.objects.get_or_create(
        hospital=hospital,
        test_code="TROP-I",
        defaults={
            "category": lab_cat,
            "service": lab_svc,
            "test_name": "Troponin I Quantitative",
            "sample_type": "Whole Blood / Serum",
            "unit": "ng/mL",
            "is_critical_capable": True,
            "created_by": admin_user,
        },
    )

    rad_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="RAD-CT-HEAD",
        defaults={
            "name": "CT Head Plain STAT",
            "service_category": "RADIOLOGY",
            "department": rad_dept,
            "is_active": True,
        },
    )
    rad_mod, _ = ImagingModality.objects.get_or_create(
        hospital=hospital,
        code="CT",
        defaults={"name": "Computed Tomography", "created_by": admin_user},
    )
    rad_proc, _ = ImagingProcedure.objects.get_or_create(
        hospital=hospital,
        code="CT-HEAD-PLAIN",
        defaults={
            "modality": rad_mod,
            "service": rad_svc,
            "name": "CT Head Plain",
            "created_by": admin_user,
        },
    )

    med_adren, _ = Medicine.objects.get_or_create(
        medicine_code="MED-ADREN-1",
        defaults={
            "generic_name": "Epinephrine",
            "brand_name": "Adrenalin STAT",
            "strength": "1 mg/mL",
            "dosage_form": MedicineDosageForm.INJECTION,
            "applicable_routes": ["iv", "im"],
            "default_route": "iv",
            "is_active": True,
            "created_by": admin_user,
            "updated_by": admin_user,
        },
    )

    er_doc_client = APIClient()
    _attach_session(er_doc_client, er_doc_user, er_doc_grant)
    er_nurse_client = APIClient()
    _attach_session(er_nurse_client, er_nurse_user, er_nurse_grant)
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], rec_er_grant)
    admin_client = APIClient()
    _attach_session(admin_client, admin_user, admin_grant)
    payer_permission, _ = Permission.objects.get_or_create(
        module_code="FR-BIL",
        resource_code="payer_selection",
        action=PermissionAction.CONFIGURE,
    )
    RolePermission.objects.get_or_create(
        role=fx["bil_grant"].user_role.role,
        permission=payer_permission,
        scope_type=ScopeType.HOSPITAL,
    )
    billing_payer_client = APIClient()
    _attach_session(billing_payer_client, fx["bil_user"], fx["bil_grant"])
    bil_client = APIClient()
    _attach_session(bil_client, fx["bil_user"], bil_er_grant)
    opd_doc_client = APIClient()
    _attach_session(opd_doc_client, fx["doc_user_1"], opd_doc_er_grant)
    pat_client = APIClient()
    _attach_session(pat_client, fx["pat_user"], fx["pat_grant"])

    return {
        **fx,
        "er_dept": er_dept,
        "lab_dept": lab_dept,
        "rad_dept": rad_dept,
        "er_ws": er_ws,
        "admin_ws": admin_ws,
        "admin_user": admin_user,
        "er_doc_user": er_doc_user,
        "er_doc_profile": er_doc_profile,
        "er_nurse_user": er_nurse_user,
        "er_doc_client": er_doc_client,
        "er_nurse_client": er_nurse_client,
        "rec_client": rec_client,
        "admin_client": admin_client,
        "billing_payer_client": billing_payer_client,
        "bil_client": bil_client,
        "opd_doc_client": opd_doc_client,
        "pat_client": pat_client,
        "clean_er_bed": clean_er_bed,
        "unclean_er_bed": unclean_er_bed,
        "clean_ipd_bed": clean_ipd_bed,
        "unclean_ipd_bed": unclean_ipd_bed,
        "lab_svc": lab_svc,
        "lab_test": lab_test,
        "rad_proc": rad_proc,
        "med_adren": med_adren,
    }


@pytest.mark.django_db
def test_er_models_non_deletable_and_db_constraints():
    env = _setup_er_env()
    now = timezone.now()
    enc = Encounter.objects.create(
        encounter_number=f"ENC-ER-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["er_dept"],
        consultation_service_snapshot_status="unconfigured",
        consultation_service_snapshot_at=now,
        status=EncounterStatus.IN_PROGRESS,
        started_at=now,
        created_by=env["er_doc_user"],
    )
    visit = EmergencyVisit.objects.create(
        visit_number=f"ER-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        department=env["er_dept"],
        patient=env["patient_1"],
        encounter=enc,
        chief_complaint="Acute chest pain",
        status=ErVisitStatus.REGISTERED,
        created_by=env["er_doc_user"],
        updated_by=env["er_doc_user"],
    )

    with pytest.raises(PermissionError):
        visit.delete()
    with pytest.raises(PermissionError):
        EmergencyVisit.objects.filter(id=visit.id).delete()

    # Duplicate active ER visit for same patient blocked at DB level
    enc2 = Encounter.objects.create(
        encounter_number=f"ENC-ER-{uuid.uuid4().hex[:6].upper()}",
        patient=env["patient_1"],
        department=env["er_dept"],
        consultation_service_snapshot_status="unconfigured",
        consultation_service_snapshot_at=now,
        status=EncounterStatus.IN_PROGRESS,
        started_at=now,
        created_by=env["er_doc_user"],
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        EmergencyVisit.objects.create(
            visit_number=f"ER-{uuid.uuid4().hex[:6].upper()}",
            hospital=env["hospital"],
            department=env["er_dept"],
            patient=env["patient_1"],
            encounter=enc2,
            chief_complaint="Second duplicate ER visit",
            status=ErVisitStatus.TRIAGED,
            created_by=env["er_doc_user"],
            updated_by=env["er_doc_user"],
        )

    # Triage DB check: systolic <= diastolic must fail
    with pytest.raises(IntegrityError), transaction.atomic():
        EmergencyTriage.objects.create(
            triage_number=f"ERT-{uuid.uuid4().hex[:6].upper()}",
            hospital=env["hospital"],
            emergency_visit=visit,
            patient=env["patient_1"],
            encounter=enc,
            department=env["er_dept"],
            triage_category=ErTriageCategory.RED,
            priority_score=1,
            systolic_bp_mmhg=80,
            diastolic_bp_mmhg=90,
            triaged_by=env["er_nurse_user"],
            triaged_at=now,
        )


@pytest.mark.django_db(transaction=True)
def test_er_registration_triage_configurable_priority_nursing_emr_and_obs_bed(
    monkeypatch, django_capture_on_commit_callbacks
):
    env = _setup_er_env()
    layer = Mock()
    layer.group_send = AsyncMock()
    monkeypatch.setattr("apps.common.realtime.get_channel_layer", lambda: layer)

    # Custom configurable triage policy: make orange priority 1 as well
    SystemConfiguration.objects.update_or_create(
        config_key="er.triage_priority_policy",
        defaults={
            "config_value": {
                "category_priority_map": {"red": 1, "orange": 1, "yellow": 2, "green": 4, "black": 5},
                "allow_manual_priority_override": False,
            },
            "effective_from": timezone.now() - timedelta(hours=1),
            "is_active": True,
        },
    )

    reg_key = f"er-reg-{uuid.uuid4().hex}"
    payload = {
        "patient_id": str(env["patient_1"].id),
        "arrival_mode": ErArrivalMode.AMBULANCE,
        "chief_complaint": "Severe dyspnea & hypoxia",
        "is_mlc": True,
        "mlc_reference": "MLC-2026-0042",
    }
    res = env["er_nurse_client"].post(
        "/api/v1/emergency/visits/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=reg_key,
    )
    assert res.status_code == 201
    visit_id = res.json()["data"]["id"]
    visit_data = res.json()["data"]
    assert visit_data["is_temporary_identity"] is False
    assert visit_data["reconciliation_status"] == ErReconciliationStatus.NOT_REQUIRED
    assert get_active_er_visit_for_patient(hospital_id=env["hospital"].id, patient_id=env["patient_1"].id) is not None

    # Idempotent replay returns 200 without duplicating visit
    replay = env["er_nurse_client"].post(
        "/api/v1/emergency/visits/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=reg_key,
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == visit_id

    # Idempotency mismatch returns 409
    mismatch = env["er_nurse_client"].post(
        "/api/v1/emergency/visits/",
        data={**payload, "chief_complaint": "Different complaint"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=reg_key,
    )
    assert mismatch.status_code == 409

    # Triage with Red + Vitals creates linked NursingAssessment, critical Notification, zero-PHI WS
    with django_capture_on_commit_callbacks(execute=True):
        tri_res = env["er_nurse_client"].post(
            f"/api/v1/emergency/visits/{visit_id}/triage/",
            data={
                "triage_category": ErTriageCategory.RED,
                "temperature_c": "38.20",
                "pulse_bpm": 124,
                "respiratory_rate": 28,
                "systolic_bp_mmhg": 88,
                "diastolic_bp_mmhg": 54,
                "spo2_percent": "86.00",
                "gcs_score": 13,
                "escalation_flag": True,
                "escalation_reason": "Hypoxia SpO2 86% requiring immediate resuscitation",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"tri-{uuid.uuid4().hex}",
        )
    assert tri_res.status_code == 201
    tri_data = tri_res.json()["data"]
    assert tri_data["priority_score"] == 1
    assert tri_data["nursing_assessment_id"] is not None
    assert NursingAssessment.objects.filter(id=tri_data["nursing_assessment_id"]).exists()
    assert Notification.objects.filter(event_type="er.triage_critical", resource_id=visit_id).exists()

    ws_payloads = [c.args[1]["payload"] for c in layer.group_send.await_args_list]
    assert ws_payloads
    for p in ws_payloads:
        assert p["event_id"]
        assert "patient_id" not in p
        assert env["patient_1"].uhid not in str(p)

    # Re-triage honors custom Orange -> priority 1 mapping
    retri = env["er_nurse_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/triage/",
        data={
            "triage_category": ErTriageCategory.ORANGE,
            "is_retriage": True,
            "spo2_percent": "94.00",
            "clinical_notes": "Responding to oxygen mask",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"retri-{uuid.uuid4().hex}",
    )
    assert retri.status_code == 201
    assert retri.json()["data"]["priority_score"] == 1
    assert retri.json()["data"]["policy_source"] == "system_config:er.triage_priority_policy"

    # Clinical assessment syncs to canonical EMR ClinicalNote
    assess = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/assessments/",
        data={
            "assessment_summary": "Primary survey airway patent, O2 started, ECG ordered.",
            "treatment_given": "O2 6L/min via face mask",
            "provisional_diagnosis_text": "Acute coronary syndrome vs PE",
            "sync_to_emr": True,
        },
        format="json",
    )
    assert assess.status_code == 201
    assert ClinicalNote.objects.filter(id=assess.json()["data"]["clinical_note_id"]).exists()

    # Unclean ER bed MUST be blocked 409
    bad_bed = env["er_nurse_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/observation-bed/",
        data={"bed_id": str(env["unclean_er_bed"].id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"badbed-{uuid.uuid4().hex}",
    )
    assert bad_bed.status_code == 409

    # Clean ER trolley bed allocation succeeds
    good_bed = env["er_nurse_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/observation-bed/",
        data={"bed_id": str(env["clean_er_bed"].id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"goodbed-{uuid.uuid4().hex}",
    )
    assert good_bed.status_code == 200
    assert good_bed.json()["data"]["status"] == ErVisitStatus.UNDER_OBSERVATION


@pytest.mark.django_db
def test_er_temp_identity_billing_exception_stat_orders_and_reconciliation_merge(settings):
    env = _setup_er_env()

    # Temporary unidentified patient registration without DOB/age
    temp_res = env["rec_client"].post(
        "/api/v1/emergency/visits/",
        data={
            "temporary_patient": {
                "unknown_patient_descriptor": "Adult male ~40y trauma RTA",
                "sex": "male",
            },
            "arrival_mode": ErArrivalMode.BROUGHT_UNCONSCIOUS,
            "chief_complaint": "RTA polytrauma altered sensorium",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tmp-{uuid.uuid4().hex}",
    )
    assert temp_res.status_code == 201
    visit = EmergencyVisit.objects.get(id=temp_res.json()["data"]["id"])
    temp_pat = visit.temporary_patient
    assert temp_pat.patient_type == PatientType.TEMPORARY
    assert temp_pat.uhid.startswith("TMP-")
    assert visit.reconciliation_status == ErReconciliationStatus.PENDING_RECONCILIATION

    # Emergency billing exceptions authorize urgent care, not an inferred payer.
    payer_selection = env["billing_payer_client"].post(
        f"/api/v1/billing/encounters/{visit.encounter_id}/payer-selection/",
        {"self_pay": True},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"er-payer-{uuid.uuid4().hex}",
    )
    assert payer_selection.status_code == 200, payer_selection.content
    assert payer_selection.json()["data"]["payer_category"] == "SELF_PAY"

    # STAT Lab order without approved billing exception fails closed 409
    no_exc = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/stat-orders/",
        data={
            "order_type": ErStatOrderType.LABORATORY,
            "clinical_indication": "Rule out myocardial injury",
            "lab_department_id": str(env["lab_dept"].id),
            "test_ids": [str(env["lab_test"].id)],
            "service_code": env["lab_svc"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"noexc-{uuid.uuid4().hex}",
    )
    assert no_exc.status_code == 409
    assert no_exc.json()["error"]["code"] == "EMERGENCY_BILLING_EXCEPTION_REQUIRED"

    # Nurse (R-04) cannot approve billing exception -> 403
    assert (
        env["er_nurse_client"].post(
            f"/api/v1/emergency/visits/{visit.id}/billing-exceptions/",
            data={
                "exception_type": ErBillingExceptionType.UNIDENTIFIED_PATIENT_HOLD,
                "clinical_urgency_reason": "Unconscious patient needs STAT care",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"nur-exc-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # ER doctor approves emergency billing exception
    exc_res = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/billing-exceptions/",
        data={
            "exception_type": ErBillingExceptionType.UNIDENTIFIED_PATIENT_HOLD,
            "clinical_urgency_reason": "Unidentified polytrauma patient cleared for urgent STAT workup",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"exc-{uuid.uuid4().hex}",
    )
    assert exc_res.status_code == 201

    # STAT Laboratory order executes under approved billing exception & emits billing.charge_requested.v1
    stat_lab = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/stat-orders/",
        data={
            "order_type": ErStatOrderType.LABORATORY,
            "clinical_indication": "STAT cardiac biomarkers",
            "lab_department_id": str(env["lab_dept"].id),
            "test_ids": [str(env["lab_test"].id)],
            "service_code": env["lab_svc"].service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"statlab-{uuid.uuid4().hex}",
    )
    assert stat_lab.status_code == 201
    stat_lab_data = stat_lab.json()["data"]
    assert stat_lab_data["billing_bypass_applied"] is True
    assert stat_lab_data["billing_charge_status"] == "charge_emitted"
    assert LabOrder.objects.filter(id=stat_lab_data["lab_order_id"], priority="stat").exists()

    # Keep billing pending until the first merge attempt.
    outbox = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1", aggregate_id=stat_lab_data["id"]
    )
    blocked = env["er_doc_client"].post(
        f"/api/v1/emergency/stat-orders/{stat_lab_data['id']}/cancel/",
        {"cancellation_reason": "Duplicate order review"}, format="json",
    )
    assert blocked.status_code == 424, blocked.content
    assert blocked.json()["error"]["code"] == "BILLING_REVERSAL_REQUIRED"
    assert not LabOrder.objects.filter(pk=stat_lab_data["lab_order_id"], status="cancelled").exists()

    # STAT Radiology CT Head
    stat_rad = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/stat-orders/",
        data={
            "order_type": ErStatOrderType.RADIOLOGY,
            "clinical_indication": "Head trauma GCS assessment",
            "radiology_department_id": str(env["rad_dept"].id),
            "procedure_id": str(env["rad_proc"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"statrad-{uuid.uuid4().hex}",
    )
    assert stat_rad.status_code == 201
    assert ImagingOrder.objects.filter(id=stat_rad.json()["data"]["imaging_order_id"], priority="stat").exists()

    rad_data = stat_rad.json()["data"]
    cancelled = env["er_doc_client"].post(
        f"/api/v1/emergency/stat-orders/{rad_data['id']}/cancel/",
        {"cancellation_reason": "Duplicate imaging request"}, format="json",
    )
    assert cancelled.status_code == 200, cancelled.content
    assert ImagingOrder.objects.get(pk=rad_data["imaging_order_id"]).status == "cancelled"

    # STAT Medication checks active Allergy safety (blocked 409 when allergic)
    PatientAllergy.objects.create(
        patient=temp_pat,
        encounter=visit.encounter,
        substance="Epinephrine",
        severity="high",
        status=AllergyStatus.ACTIVE,
        recorded_by=env["er_doc_user"],
    )
    allergy_blk = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/stat-orders/",
        data={
            "order_type": ErStatOrderType.MEDICATION,
            "clinical_indication": "Anaphylactic shock",
            "items": [
                {
                    "medicine_id": str(env["med_adren"].id),
                    "dose": "0.500",
                    "dose_unit": "mg",
                    "route": "im",
                    "frequency": "STAT",
                    "duration": 1,
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rxblk-{uuid.uuid4().hex}",
    )
    assert allergy_blk.status_code == 409
    assert allergy_blk.json()["error"]["code"] == "ALLERGY_CONFLICT"

    # Non-formulary STAT medication works cleanly when formulary med unavailable
    doctor_role = env["er_doc_user"].user_roles.get()
    for action in (PermissionAction.CREATE, PermissionAction.APPROVE):
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-RX", resource_code="prescription", action=action,
        )
        RolePermission.objects.get_or_create(
            role=doctor_role.role, permission=permission, scope_type=ScopeType.DEPARTMENT,
        )
    doctor_grant = WorkspaceGrant.objects.create(
        user_role=doctor_role, workspace=Workspace.objects.get(slug="doctor"),
        valid_from=timezone.now(), approved_by=env["admin_user"],
    )
    prescriber = APIClient()
    _attach_session(prescriber, env["er_doc_user"], doctor_grant)
    stat_rx = prescriber.post(
        f"/api/v1/emergency/visits/{visit.id}/stat-orders/",
        data={
            "order_type": ErStatOrderType.MEDICATION,
            "clinical_indication": "Trauma IV analgesia",
            "non_formulary_reviewed": True,
            "items": [
                {
                    "non_formulary_medicine_name": "Fentanyl Citrate Injection",
                    "non_formulary_reason": "Emergency trauma protocol IV analgesia",
                    "strength": "50 mcg/mL",
                    "dosage_form": MedicineDosageForm.INJECTION,
                    "dose": "50.000",
                    "dose_unit": "mcg",
                    "route": "iv",
                    "frequency": "STAT",
                    "duration": 1,
                }
            ],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"statrx-{uuid.uuid4().hex}",
    )
    assert stat_rx.status_code == 201
    rx_id = stat_rx.json()["data"]["prescription_id"]
    assert Prescription.objects.filter(id=rx_id, status=PrescriptionStatus.FINALIZED).exists()

    # Segregated-duty reconciliation into existing permanent patient_2
    req_rec = env["rec_client"].post(
        f"/api/v1/emergency/visits/{visit.id}/reconcile/",
        data={
            "mode": ErReconciliationMode.MERGE_INTO_EXISTING,
            "target_patient_id": str(env["patient_2"].id),
            "verification_method": "Aadhaar + Family Identification",
            "verification_evidence": "Brother presented government photo ID matching UHID.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rec-{uuid.uuid4().hex}",
    )
    assert req_rec.status_code == 201
    rec_id = req_rec.json()["data"]["id"]

    # Requester (rec_client) cannot self-approve merge -> 403
    assert (
        env["rec_client"].post(
            f"/api/v1/emergency/reconciliations/{rec_id}/decide/",
            data={"decision": "approve", "notes": "Self-approval attempt"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"self-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    pending = env["er_doc_client"].post(
        f"/api/v1/emergency/reconciliations/{rec_id}/decide/",
        data={"decision": "approve", "notes": "Verified identity match with clinical notes"},
        format="json", HTTP_IDEMPOTENCY_KEY="er-merge-before-billing",
    )
    assert pending.status_code == 409, pending.content
    assert pending.json()["error"]["code"] == "PATIENT_BILLING_PENDING"
    visit.refresh_from_db()
    assert visit.patient_id == temp_pat.id
    assert not PatientIdentityMerge.objects.filter(source_patient=temp_pat).exists()
    from apps.billing.synthetic_contracts import release_tariffs

    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
    release_tariffs(env["lab_svc"])
    consume_res = consume_billing_charge_requested_event(outbox.payload)
    assert consume_res.status == "processed"
    assert BillingChargeRequest.objects.filter(patient_id=temp_pat.id).count() == 1

    # Distinct approver (er_doc_client or admin_client) verifies & executes merge
    dec_res = env["er_doc_client"].post(
        f"/api/v1/emergency/reconciliations/{rec_id}/decide/",
        data={"decision": "approve", "notes": "Verified identity match with clinical notes"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dec-{uuid.uuid4().hex}",
    )
    assert dec_res.status_code == 200
    assert dec_res.json()["data"]["status"] == ErReconciliationDecisionStatus.EXECUTED

    temp_pat.refresh_from_db()
    visit.refresh_from_db()
    assert temp_pat.identity_status == IdentityStatus.MERGED
    assert temp_pat.merged_into_patient_id == env["patient_2"].id
    assert visit.patient_id == env["patient_2"].id
    assert visit.temporary_patient_id == temp_pat.id
    assert visit.reconciliation_status == ErReconciliationStatus.RECONCILED_MERGED
    assert PatientIdentityMerge.objects.filter(
        source_patient=temp_pat, target_patient=env["patient_2"], merge_status=MergeStatus.EXECUTED
    ).exists()
    assert PatientIdentifier.objects.filter(
        patient=env["patient_2"], identifier_type="ER_TEMP_ID", identifier_value=temp_pat.uhid
    ).exists()
    # Clinical & financial records preserved under target permanent patient
    assert LabOrder.objects.filter(patient=env["patient_2"], id=stat_lab_data["lab_order_id"]).exists()
    assert ImagingOrder.objects.filter(patient=env["patient_2"], id=stat_rad.json()["data"]["imaging_order_id"]).exists()
    assert Prescription.objects.filter(patient=env["patient_2"], id=rx_id).exists()
    assert BillingChargeRequest.objects.filter(patient_id=env["patient_2"].id).count() >= 1
    assert consume_billing_charge_requested_event(outbox.payload).status == "idempotent"
    assert not BillingChargeRequest.objects.filter(patient_id=temp_pat.id).exists()


@pytest.mark.django_db
def test_er_promote_new_permanent_ipd_admission_disposition_and_rollback():
    env = _setup_er_env()

    # Register temp patient -> assign ER obs bed -> promote in place to permanent UHID -> admit to IPD
    reg = env["rec_client"].post(
        "/api/v1/emergency/visits/",
        data={
            "temporary_patient": {"first_name": "Ramesh", "unknown_patient_descriptor": "Walk-in unidentified"},
            "arrival_mode": ErArrivalMode.WALK_IN,
            "chief_complaint": "Acute appendicitis pain",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"promreg-{uuid.uuid4().hex}",
    )
    assert reg.status_code == 201
    visit_id = reg.json()["data"]["id"]

    # Assign clean ER holding bed
    assert (
        env["er_nurse_client"].post(
            f"/api/v1/emergency/visits/{visit_id}/observation-bed/",
            data={"bed_id": str(env["clean_er_bed"].id)},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"obs-{uuid.uuid4().hex}",
        ).status_code
        == 200
    )

    # Promote temporary identity in-place to permanent Regular UHID
    prom = env["rec_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/reconcile/",
        data={
            "mode": ErReconciliationMode.PROMOTE_NEW_PERMANENT,
            "verification_method": "Passport / Ration Card",
            "verification_evidence": "Family arrived with photo ID and DOB verification.",
            "first_name": "Ramesh",
            "last_name": "Rao",
            "date_of_birth": date(1988, 5, 14).isoformat(),
            "sex": "male",
            "phone": "9876543210",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prom-{uuid.uuid4().hex}",
    )
    assert prom.status_code == 201
    assert prom.json()["data"]["status"] == ErReconciliationDecisionStatus.EXECUTED
    visit = EmergencyVisit.objects.get(id=visit_id)
    visit.patient.refresh_from_db()
    assert visit.patient.patient_type == PatientType.REGULAR
    assert visit.patient.identity_status == IdentityStatus.VERIFIED
    assert visit.patient.uhid.startswith("NC-")
    assert visit.reconciliation_status == ErReconciliationStatus.RECONCILED_PROMOTED

    # Atomic rollback check: admitting to IPD with an UNCLEAN IPD bed must fail 409 AND NOT release ER bed!
    bad_admit = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/disposition/",
        data={
            "disposition_type": ErDispositionType.ADMIT_IPD,
            "target_department_id": str(env["opd_dept"].id),
            "bed_id": str(env["unclean_ipd_bed"].id),
            "provisional_diagnosis": "Acute appendicitis",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"badadm-{uuid.uuid4().hex}",
    )
    assert bad_admit.status_code == 409
    env["clean_er_bed"].refresh_from_db()
    assert env["clean_er_bed"].status == BedStatus.OCCUPIED

    # Valid IPD admission atomically releases ER holding bed into cleaning_required + allocates clean IPD bed
    admit = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/disposition/",
        data={
            "disposition_type": ErDispositionType.ADMIT_IPD,
            "target_department_id": str(env["opd_dept"].id),
            "bed_id": str(env["clean_ipd_bed"].id),
            "provisional_diagnosis": "Acute appendicitis",
            "clinical_summary": "Surgical admission from Emergency",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"goodadm-{uuid.uuid4().hex}",
    )
    assert admit.status_code == 200
    adm_data = admit.json()["data"]
    assert adm_data["status"] == ErVisitStatus.ADMITTED_TO_IPD
    assert adm_data["admitted_admission_id"] is not None
    admitted = IntegrationOutbox.objects.get(
        event_type="ipd.admission_changed.v1", aggregate_id=adm_data["admitted_admission_id"]
    )
    assert admitted.payload["event_id"] == str(admitted.event_id)
    assert admitted.payload["event_action"] == "admitted"

    env["clean_er_bed"].refresh_from_db()
    env["clean_ipd_bed"].refresh_from_db()
    assert env["clean_er_bed"].status == BedStatus.CLEANING_REQUIRED
    assert env["clean_er_bed"].is_clean is False
    assert env["clean_ipd_bed"].status == BedStatus.OCCUPIED
    assert get_er_visit_summary_for_admission(admission_id=uuid.UUID(adm_data["admitted_admission_id"]))["visit_id"] == visit_id

    # Duplicate / conflicting disposition blocked 409
    dup_disp = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/disposition/",
        data={"disposition_type": ErDispositionType.DISCHARGE_HOME},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dupdisp-{uuid.uuid4().hex}",
    )
    assert dup_disp.status_code == 409
    assert dup_disp.json()["error"]["code"] == "ER_DISPOSITION_ALREADY_COMPLETED"


@pytest.mark.django_db
def test_er_rbac_department_isolation_referral_discharge_and_search():
    env = _setup_er_env()

    # Patient R-14 & Billing R-10 cannot register ER visit -> 403
    assert (
        env["pat_client"].post(
            "/api/v1/emergency/visits/",
            data={"patient_id": str(env["patient_1"].id), "chief_complaint": "Pain"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pat-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )
    assert (
        env["bil_client"].post(
            "/api/v1/emergency/visits/",
            data={"patient_id": str(env["patient_1"].id), "chief_complaint": "Pain"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"bil-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # Register ER visit in EMER department
    reg = env["rec_client"].post(
        "/api/v1/emergency/visits/",
        data={
            "patient_id": str(env["patient_1"].id),
            "arrival_mode": ErArrivalMode.WALK_IN,
            "chief_complaint": "Minor laceration suture",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"eriso-{uuid.uuid4().hex}",
    )
    assert reg.status_code == 201
    visit_id = reg.json()["data"]["id"]

    # Cross-department doctor (OPD-GEN) denied 403 from EMER visit detail & triage
    assert env["opd_doc_client"].get(f"/api/v1/emergency/visits/{visit_id}/").status_code == 403
    assert (
        env["opd_doc_client"].post(
            f"/api/v1/emergency/visits/{visit_id}/triage/",
            data={"triage_category": ErTriageCategory.GREEN},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"xdept-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # Search & filter worklist
    search = env["er_doc_client"].get("/api/v1/emergency/visits/?status=active&search=laceration")
    assert search.status_code == 200
    assert any(item["id"] == visit_id for item in search.json()["data"])

    # Nurse (R-04) cannot issue final ER disposition -> 403
    assert (
        env["er_nurse_client"].post(
            f"/api/v1/emergency/visits/{visit_id}/disposition/",
            data={"disposition_type": ErDispositionType.DISCHARGE_HOME},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"nurdisp-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # Internal OPD referral disposition creates OpdReferral and completes encounter
    ref_disp = env["er_doc_client"].post(
        f"/api/v1/emergency/visits/{visit_id}/disposition/",
        data={
            "disposition_type": ErDispositionType.REFER_INTERNAL_OPD,
            "target_department_id": str(env["opd_dept"].id),
            "notes": "Plastic surgery follow-up",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"refdisp-{uuid.uuid4().hex}",
    )
    assert ref_disp.status_code == 200
    d = ref_disp.json()["data"]
    assert d["status"] == ErVisitStatus.REFERRED_OUT
    assert OpdReferral.objects.filter(id=d["opd_referral_id"]).exists()
    assert Encounter.objects.get(id=d["encounter_id"]).status == EncounterStatus.COMPLETED
    assert AuditEvent.objects.filter(module_code="FR-ER", action="er.disposition_completed").exists()


@pytest.mark.django_db(transaction=True)
def test_er_concurrent_registration_and_seed_demo_idempotency(settings):
    env = _setup_er_env()
    rec_er_grant = WorkspaceGrant.objects.get(
        user_role=env["rec_grant"].user_role,
        workspace=env["er_ws"],
        revoked_at__isnull=True,
    )
    clients = []
    for _ in range(4):
        c = APIClient()
        _attach_session(c, env["rec_user"], rec_er_grant)
        clients.append(c)
    connections.close_all()

    def _attempt(client: APIClient):
        connections.close_all()
        try:
            return client.post(
                "/api/v1/emergency/visits/",
                data={
                    "patient_id": str(env["patient_1"].id),
                    "arrival_mode": ErArrivalMode.WALK_IN,
                    "chief_complaint": "Concurrent ER arrival",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-{uuid.uuid4().hex}",
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_attempt, clients))
    connections.close_all()

    assert statuses.count(201) == 1
    assert all(s in (201, 409) for s in statuses)

    settings.DEBUG = True
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-ER").count() == 17
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-ER").count() == 17
