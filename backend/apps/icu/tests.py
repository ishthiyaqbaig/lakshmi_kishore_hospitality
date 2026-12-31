import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    SystemConfiguration,
)
from apps.appointments.models import DoctorProfile, VisitType
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.beds.contracts import allocate_bed_for_admission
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
from apps.common.realtime import validate_realtime_envelope
from apps.emergency.models import (
    EmergencyVisit,
    ErArrivalMode,
    ErVisitStatus,
)
from apps.emr.models import ClinicalNote, NoteType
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
from apps.icu.contracts import (
    get_active_icu_stay_for_admission,
    get_icu_stay_summary_for_admission,
)
from apps.icu.models import (
    IcuAcuityLevel,
    IcuAdmissionSource,
    IcuClinicalNote,
    IcuDeviceEntryMode,
    IcuDeviceMonitoringRecord,
    IcuDeviceType,
    IcuEscalationEvent,
    IcuEscalationStatus,
    IcuFlowsheetEntry,
    IcuNoteType,
    IcuStay,
    IcuStayStatus,
    OxygenDeliveryMode,
)
from apps.icu.serializers import (
    IcuAdmitSerializer,
    IcuClinicalNoteSerializer,
    IcuDeviceMonitoringRecordSerializer,
    IcuDeviceReadingCreateSerializer,
    IcuDischargeSerializer,
    IcuEscalationAcknowledgeSerializer,
    IcuEscalationCreateSerializer,
    IcuEscalationEventSerializer,
    IcuEscalationResolveSerializer,
    IcuFlowsheetCreateSerializer,
    IcuFlowsheetEntrySerializer,
    IcuNoteCreateSerializer,
    IcuStayDetailSerializer,
    IcuStaySerializer,
    IcuStayStatusUpdateSerializer,
    IcuTransferSerializer,
)
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import (
    Admission,
    AdmissionCategory,
    AdmissionProgressNote,
    AdmissionSource,
    AdmissionStatus,
    AdmissionTeamMember,
    AdmissionTeamRole,
    DischargeSummary,
    IpdProgressNoteType,
)
from apps.notifications.models import Notification
from apps.nursing.models import AssessmentType, CareSetting, NursingAssessment
from apps.opd.models import (
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
)
from apps.patients.models import Patient, PatientType


def _grant_icu_permissions():
    perm_specs = [
        ("FR-ICU", "occupancy", PermissionAction.VIEW),
        ("FR-ICU", "stay", PermissionAction.VIEW),
        ("FR-ICU", "stay", PermissionAction.CREATE),
        ("FR-ICU", "stay", PermissionAction.UPDATE),
        ("FR-ICU", "stay", PermissionAction.TRANSFER),
        ("FR-ICU", "stay", PermissionAction.RELEASE),
        ("FR-ICU", "flowsheet", PermissionAction.VIEW),
        ("FR-ICU", "flowsheet", PermissionAction.CREATE),
        ("FR-ICU", "device_reading", PermissionAction.VIEW),
        ("FR-ICU", "device_reading", PermissionAction.CREATE),
        ("FR-ICU", "note", PermissionAction.VIEW),
        ("FR-ICU", "note", PermissionAction.CREATE),
        ("FR-ICU", "escalation", PermissionAction.VIEW),
        ("FR-ICU", "escalation", PermissionAction.CREATE),
        ("FR-ICU", "escalation", PermissionAction.APPROVE),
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
                ("occupancy", PermissionAction.VIEW),
                ("stay", PermissionAction.VIEW),
                ("flowsheet", PermissionAction.VIEW),
                ("device_reading", PermissionAction.VIEW),
                ("note", PermissionAction.VIEW),
                ("escalation", PermissionAction.VIEW),
            ],
        ),
        "R-03": (ScopeType.DEPARTMENT, list(perms.keys())),
        "R-04": (
            ScopeType.DEPARTMENT,
            [
                ("occupancy", PermissionAction.VIEW),
                ("stay", PermissionAction.VIEW),
                ("flowsheet", PermissionAction.VIEW),
                ("flowsheet", PermissionAction.CREATE),
                ("device_reading", PermissionAction.VIEW),
                ("device_reading", PermissionAction.CREATE),
                ("note", PermissionAction.VIEW),
                ("note", PermissionAction.CREATE),
                ("escalation", PermissionAction.VIEW),
                ("escalation", PermissionAction.CREATE),
            ],
        ),
        "R-10": (
            ScopeType.HOSPITAL,
            [
                ("occupancy", PermissionAction.VIEW),
                ("stay", PermissionAction.VIEW),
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


def _seed_icu_sequences():
    for doc_type, prefix in (
        ("UHID", "NC"),
        ("ENCOUNTER", "ENC"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("IPD_PROGRESS_NOTE", "IPDN"),
        ("IPD_DISCHARGE_SUMMARY", "DSUM"),
        ("NURSING_ASSESSMENT", "NUR"),
        ("ER_VISIT", "ER"),
        ("ICU_STAY", "ICU"),
        ("ICU_FLOWSHEET", "ICUF"),
        ("ICU_DEVICE_READING", "ICUD"),
        ("ICU_NOTE", "ICUN"),
        ("ICU_ESCALATION", "ICUE"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )


def _setup_icu_env():
    fx = seed_appointment_fixtures()
    _grant_icu_permissions()
    _seed_icu_sequences()
    now = timezone.now()
    hospital = fx["hospital"]
    fixture_admin = fx["rec_grant"].approved_by

    icu_dept, _ = Department.objects.get_or_create(
        code="ICU",
        defaults={
            "hospital": hospital,
            "name": "Intensive Care Unit",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )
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

    icu_ws, _ = Workspace.objects.get_or_create(
        slug="icu",
        defaults={
            "portal_index": 7,
            "name": "ICU",
            "audience": "staff",
            "accent_hex": "#4756A8",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    ipd_ws, _ = Workspace.objects.get_or_create(
        slug="ipd",
        defaults={
            "portal_index": 6,
            "name": "IPD",
            "audience": "staff",
            "accent_hex": "#2563EB",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    nursing_ws, _ = Workspace.objects.get_or_create(
        slug="nursing",
        defaults={
            "portal_index": 5,
            "name": "Nursing",
            "audience": "staff",
            "accent_hex": "#2563EB",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    doctor_ws, _ = Workspace.objects.get_or_create(
        slug="doctor",
        defaults={
            "portal_index": 3,
            "name": "Doctor",
            "audience": "staff",
            "accent_hex": "#087F80",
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
                "first_name": "ICU",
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

    admin_user, admin_grant = _mk_user("icu.admin", r01, None, icu_ws)
    icu_doc_user, icu_doc_grant = _mk_user("icu.intensivist", r03, icu_dept, icu_ws)
    icu_nurse_user, icu_nurse_grant = _mk_user("icu.nurse", r04, icu_dept, icu_ws)

    icu_doc_profile, _ = DoctorProfile.objects.get_or_create(
        user=icu_doc_user,
        defaults={
            "department": icu_dept,
            "registration_number": f"ICU-DOC-{uuid.uuid4().hex[:6].upper()}",
            "consultation_duration_minutes": 20,
            "consultation_room_label": "ICU Station 1",
            "is_available_for_booking": True,
        },
    )

    opd_doc_icu_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc1_grant"].user_role,
        workspace=icu_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    rec_icu_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["rec_grant"].user_role,
        workspace=icu_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    bil_icu_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["bil_grant"].user_role,
        workspace=icu_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    icu_ward = Ward.objects.create(
        hospital=hospital,
        department=icu_dept,
        code="MICU-01",
        name="Medical Intensive Care Unit",
        ward_type=WardType.ICU,
        floor_label="1F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    icu_room = Room.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room_number="MICU-BAY-1",
        room_type=RoomType.ICU_BAY,
        floor_label="1F",
        bed_capacity=4,
        created_by=admin_user,
    )
    icu_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room=icu_room,
        bed_code="ICU-VNT-01",
        bed_label="ICU Ventilator 01",
        bed_type=BedType.ICU_VENTILATOR,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    icu_bed_2 = Bed.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room=icu_room,
        bed_code="ICU-VNT-02",
        bed_label="ICU Ventilator 02",
        bed_type=BedType.ICU_VENTILATOR,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    unclean_icu_bed = Bed.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room=icu_room,
        bed_code="ICU-CLN-03",
        bed_label="ICU Cleaning 03",
        bed_type=BedType.ICU_VENTILATOR,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        created_by=admin_user,
    )

    gen_ward = Ward.objects.create(
        hospital=hospital,
        department=fx["opd_dept"],
        code="GEN-W-01",
        name="General Medicine Ward",
        ward_type=WardType.GENERAL,
        floor_label="2F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    gen_room = Room.objects.create(
        hospital=hospital,
        ward=gen_ward,
        room_number="201",
        room_type=RoomType.GENERAL_BAY,
        floor_label="2F",
        bed_capacity=4,
        created_by=admin_user,
    )
    gen_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=gen_ward,
        room=gen_room,
        bed_code="GEN-201-A",
        bed_label="Gen Bed A",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    gen_bed_2 = Bed.objects.create(
        hospital=hospital,
        ward=gen_ward,
        room=gen_room,
        bed_code="GEN-201-B",
        bed_label="Gen Bed B",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )

    er_ward = Ward.objects.create(
        hospital=hospital,
        department=er_dept,
        code="ER-W-01",
        name="Emergency Bay",
        ward_type=WardType.EMERGENCY,
        floor_label="GF",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    er_room = Room.objects.create(
        hospital=hospital,
        ward=er_ward,
        room_number="ER-1",
        room_type=RoomType.OBSERVATION_ER,
        floor_label="GF",
        bed_capacity=2,
        created_by=admin_user,
    )
    er_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=er_ward,
        room=er_room,
        bed_code="ER-TRL-1",
        bed_label="ER Trolley 1",
        bed_type=BedType.ER_TROLLEY,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )

    def _mk_patient(uhid_suffix: str, first: str, last: str) -> Patient:
        return Patient.objects.create(
            hospital=hospital,
            uhid=f"NC-ICU-{uhid_suffix}",
            patient_type=PatientType.REGULAR,
            first_name=first,
            last_name=last,
            sex_at_registration="male",
            date_of_birth=date(1972, 6, 15),
            mobile_primary="9848055111",
            registration_source="counter",
            created_by_id=admin_user.id,
        )

    def _client_for(user, grant) -> APIClient:
        c = APIClient()
        _attach_session(c, user, grant)
        return c

    return {
        "fx": fx,
        "hospital": hospital,
        "icu_dept": icu_dept,
        "er_dept": er_dept,
        "opd_dept": fx["opd_dept"],
        "icu_ws": icu_ws,
        "ipd_ws": ipd_ws,
        "nursing_ws": nursing_ws,
        "doctor_ws": doctor_ws,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "icu_doc_user": icu_doc_user,
        "icu_doc_grant": icu_doc_grant,
        "icu_doc_profile": icu_doc_profile,
        "icu_nurse_user": icu_nurse_user,
        "icu_nurse_grant": icu_nurse_grant,
        "opd_doc_user": fx["doc_user_1"],
        "opd_doc_profile": fx["doc_profile_1"],
        "opd_doc_icu_grant": opd_doc_icu_grant,
        "rec_user": fx["rec_user"],
        "rec_icu_grant": rec_icu_grant,
        "bil_user": fx["bil_user"],
        "bil_icu_grant": bil_icu_grant,
        "icu_ward": icu_ward,
        "icu_bed_1": icu_bed_1,
        "icu_bed_2": icu_bed_2,
        "unclean_icu_bed": unclean_icu_bed,
        "gen_bed_1": gen_bed_1,
        "gen_bed_2": gen_bed_2,
        "er_bed_1": er_bed_1,
        "mk_patient": _mk_patient,
        "client_for": _client_for,
    }


def _create_ipd_admission(env, patient: Patient, bed: Bed):
    now = timezone.now()
    with transaction.atomic():
        enc = Encounter.objects.create(
            encounter_number=f"ENC-{uuid.uuid4().hex[:6].upper()}",
            patient=patient,
            department=bed.ward.department,
            doctor=env["opd_doc_profile"],
            consultation_service=None,
            consultation_service_code=None,
            consultation_service_name=None,
            consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
            consultation_service_snapshot_at=now,
            visit_type=VisitType.URGENT,
            status=EncounterStatus.IN_PROGRESS,
            reason="Respiratory distress",
            started_at=now,
            created_by=env["admin_user"],
        )
        adm = Admission(
            id=uuid.uuid4(),
            admission_number=f"IPD-{uuid.uuid4().hex[:6].upper()}",
            hospital=env["hospital"],
            patient=patient,
            encounter=enc,
            admission_source=AdmissionSource.DIRECT_INPATIENT,
            admission_category=AdmissionCategory.MEDICAL,
            department=bed.ward.department,
            admitting_doctor=env["opd_doc_profile"],
            attending_doctor=env["opd_doc_profile"],
            provisional_diagnosis="Acute Respiratory Failure",
            status=AdmissionStatus.ADMITTED,
            admitted_at=now,
            created_by=env["admin_user"],
            updated_by=env["admin_user"],
        )
        bed_obj, alloc_obj = allocate_bed_for_admission(
            hospital_id=env["hospital"].id,
            bed_id=bed.id,
            patient=patient,
            admission_id=adm.id,
            encounter=enc,
            actor_user=env["admin_user"],
            correlation_id=uuid.uuid4(),
        )
        adm.current_bed = bed_obj
        adm.active_bed_allocation = alloc_obj
        adm.save()
        AdmissionTeamMember.objects.create(
            admission=adm,
            role_in_team=AdmissionTeamRole.PRIMARY_DOCTOR,
            doctor_profile=env["opd_doc_profile"],
            user=env["opd_doc_user"],
            is_primary=True,
            is_active=True,
            assigned_at=now,
            assigned_by=env["admin_user"],
        )
    return adm


@pytest.mark.django_db
def test_icu_models_constraints_serializers_and_realtime_contract():
    env = _setup_icu_env()
    patient = env["mk_patient"]("M01", "Ramesh", "Rao")
    adm = _create_ipd_admission(env, patient, env["gen_bed_1"])

    stay = IcuStay.objects.create(
        stay_number="ICU-2026-000001",
        hospital=env["hospital"],
        admission=adm,
        patient=patient,
        encounter=adm.encounter,
        department=env["icu_dept"],
        current_bed=env["icu_bed_1"],
        attending_intensivist=env["icu_doc_profile"],
        primary_diagnosis="Respiratory failure",
        icu_indication="Ventilator support",
        created_by=env["admin_user"],
    )
    flow = IcuFlowsheetEntry.objects.create(
        entry_number="ICUF-2026-000001",
        icu_stay=stay,
        admission=adm,
        patient=patient,
        encounter=adm.encounter,
        bed=env["icu_bed_1"],
        spo2_percent="94.50",
        recorded_by=env["icu_nurse_user"],
    )
    dev = IcuDeviceMonitoringRecord.objects.create(
        reading_number="ICUD-2026-000001",
        icu_stay=stay,
        flowsheet_entry=flow,
        device_identifier="VENT-01",
        recorded_by=env["icu_nurse_user"],
    )
    note = IcuClinicalNote.objects.create(
        note_number="ICUN-2026-000001",
        icu_stay=stay,
        admission=adm,
        patient=patient,
        encounter=adm.encounter,
        clinical_summary="Intubated cleanly",
        assessment="Stable on SIMV",
        author=env["icu_doc_user"],
    )
    esc = IcuEscalationEvent.objects.create(
        escalation_number="ICUE-2026-000001",
        icu_stay=stay,
        admission=adm,
        patient=patient,
        reason="FiO2 escalation review",
        raised_by=env["icu_nurse_user"],
    )

    for obj in (esc, note, dev, flow, stay):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            obj.__class__.objects.filter(id=obj.id).delete()

    # Duplicate active ICU stay on same Admission violates DB unique constraint (savepoint guarded)
    with pytest.raises(IntegrityError), transaction.atomic():
        IcuStay.objects.create(
            stay_number="ICU-2026-000002",
            hospital=env["hospital"],
            admission=adm,
            patient=patient,
            encounter=adm.encounter,
            department=env["icu_dept"],
            current_bed=env["icu_bed_2"],
            attending_intensivist=env["icu_doc_profile"],
            primary_diagnosis="Dup check",
            icu_indication="Dup check",
            created_by=env["admin_user"],
        )

    # Blank diagnosis or invalid SpO2 raises IntegrityError inside atomic savepoints
    with pytest.raises(IntegrityError), transaction.atomic():
        IcuFlowsheetEntry.objects.create(
            entry_number="ICUF-2026-BAD",
            icu_stay=stay,
            admission=adm,
            patient=patient,
            encounter=adm.encounter,
            spo2_percent="105.00",
            recorded_by=env["icu_nurse_user"],
        )

    # Verify all serializers instantiate & evaluate .fields cleanly
    for ser_cls in (
        IcuAdmitSerializer,
        IcuStayStatusUpdateSerializer,
        IcuFlowsheetCreateSerializer,
        IcuDeviceReadingCreateSerializer,
        IcuNoteCreateSerializer,
        IcuEscalationCreateSerializer,
        IcuEscalationAcknowledgeSerializer,
        IcuEscalationResolveSerializer,
        IcuTransferSerializer,
        IcuDischargeSerializer,
        IcuFlowsheetEntrySerializer,
        IcuDeviceMonitoringRecordSerializer,
        IcuClinicalNoteSerializer,
        IcuEscalationEventSerializer,
        IcuStaySerializer,
        IcuStayDetailSerializer,
    ):
        assert len(ser_cls().fields) > 0

    validate_realtime_envelope(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "icu.stay.updated",
            "schema_version": 1,
            "resource_type": "icu_stay",
            "resource_id": str(stay.id),
            "version": 1,
            "occurred_at": timezone.now().isoformat(),
            "correlation_id": str(uuid.uuid4()),
            "department_id": str(env["icu_dept"].id),
            "status": IcuStayStatus.ADMITTED,
        }
    )


@pytest.mark.django_db
def test_icu_admission_from_ipd_and_er_bed_occupancy_and_constraints():
    env = _setup_icu_env()
    admin_client = env["client_for"](env["admin_user"], env["admin_grant"])
    doc_client = env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])

    # 1. Existing general-ward IPD admission moved to ICU ventilator bed
    pat1 = env["mk_patient"]("A01", "Lakshmi", "Narayana")
    adm1 = _create_ipd_admission(env, pat1, env["gen_bed_1"])

    # Reject general-ward bed (via hospital-scoped R-01) & unclean ICU bed
    bad_bed_res = admin_client.post(
        "/api/v1/icu/stays/",
        {
            "admission_id": str(adm1.id),
            "bed_id": str(env["gen_bed_2"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "icu_indication": "Hypoxia requiring ICU",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-bad-{uuid.uuid4()}",
    )
    assert bad_bed_res.status_code == 409
    assert bad_bed_res.data["error"]["code"] == "INVALID_ICU_BED"

    unclean_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "admission_id": str(adm1.id),
            "bed_id": str(env["unclean_icu_bed"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "icu_indication": "Hypoxia requiring ICU",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-unclean-{uuid.uuid4()}",
    )
    assert unclean_res.status_code == 409

    # Valid ICU admission from IPD admission
    admit_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "admission_id": str(adm1.id),
            "bed_id": str(env["icu_bed_1"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "acuity_level": IcuAcuityLevel.LEVEL_3_CRITICAL,
            "ventilator_dependent": True,
            "isolation_required": False,
            "icu_indication": "Type 1 respiratory failure needing mechanical ventilation",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-adm-{uuid.uuid4()}",
    )
    assert admit_res.status_code == 201, admit_res.data
    stay_id = admit_res.data["data"]["id"]

    env["gen_bed_1"].refresh_from_db()
    env["icu_bed_1"].refresh_from_db()
    adm1.refresh_from_db()
    assert env["gen_bed_1"].status == BedStatus.CLEANING_REQUIRED
    assert env["gen_bed_1"].is_clean is False
    assert env["icu_bed_1"].status == BedStatus.OCCUPIED
    assert adm1.current_bed_id == env["icu_bed_1"].id
    assert adm1.department_id == env["icu_dept"].id

    active_contract_stay = get_active_icu_stay_for_admission(admission_id=adm1.id)
    assert active_contract_stay is not None and str(active_contract_stay.id) == stay_id

    from apps.ipd.tests import _grant_ipd_permissions

    _grant_ipd_permissions()
    grant = WorkspaceGrant.objects.create(
        user_role=env["admin_grant"].user_role, workspace=env["ipd_ws"],
        valid_from=timezone.now(), approved_by=env["admin_user"],
    )
    ward = env["client_for"](env["admin_user"], grant)
    conflict = ward.post(
        f"/api/v1/ipd/admissions/{adm1.id}/transfer-bed/",
        {"to_bed_id": str(env["gen_bed_2"].id), "reason": "Ward transfer"},
        format="json", HTTP_IDEMPOTENCY_KEY="icu-ward-conflict",
    )
    assert conflict.status_code == 409, conflict.content
    assert conflict.data["error"]["code"] == "SPECIALTY_HANDOFF_REQUIRED"
    adm1.refresh_from_db()
    assert adm1.current_bed_id == active_contract_stay.current_bed_id == env["icu_bed_1"].id
    moved = IntegrationOutbox.objects.get(
        aggregate_id=adm1.id, event_type="ipd.admission_changed.v1"
    )
    import json

    from django.conf import settings
    from jsonschema import validate

    schema = settings.REPO_ROOT / "contracts/events/ipd.admission_changed.v1.schema.json"
    validate(moved.payload, json.loads(schema.read_text(encoding="utf-8")))
    assert moved.payload["event_action"] == "bed_transferred"
    assert moved.payload["event_id"] == str(moved.event_id)

    # 2. Direct admission from EmergencyVisit with active ER observation bed
    pat2 = env["mk_patient"]("A02", "Venkat", "Reddy")
    now = timezone.now()
    er_enc = Encounter.objects.create(
        encounter_number=f"ENC-ER-{uuid.uuid4().hex[:5].upper()}",
        patient=pat2,
        department=env["er_dept"],
        doctor=env["icu_doc_profile"],
        consultation_service=None,
        consultation_service_code=None,
        consultation_service_name=None,
        consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
        consultation_service_snapshot_at=now,
        visit_type=VisitType.URGENT,
        status=EncounterStatus.IN_PROGRESS,
        reason="Polytrauma shock",
        started_at=now,
        created_by=env["admin_user"],
    )
    er_bed_obj, er_alloc = allocate_bed_for_admission(
        hospital_id=env["hospital"].id,
        bed_id=env["er_bed_1"].id,
        patient=pat2,
        encounter=er_enc,
        actor_user=env["admin_user"],
        correlation_id=uuid.uuid4(),
    )
    er_visit = EmergencyVisit.objects.create(
        visit_number=f"ER-2026-{uuid.uuid4().hex[:5].upper()}",
        hospital=env["hospital"],
        department=env["er_dept"],
        patient=pat2,
        encounter=er_enc,
        attending_doctor=env["icu_doc_profile"],
        arrival_mode=ErArrivalMode.AMBULANCE,
        chief_complaint="Septic shock",
        status=ErVisitStatus.UNDER_OBSERVATION,
        observation_bed=er_bed_obj,
        observation_bed_allocation=er_alloc,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    er_admit_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "er_visit_id": str(er_visit.id),
            "bed_id": str(env["icu_bed_2"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "source_type": IcuAdmissionSource.EMERGENCY_RESUSCITATION,
            "icu_indication": "Vasopressor & hemodynamic monitoring",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-er-{uuid.uuid4()}",
    )
    assert er_admit_res.status_code == 201, er_admit_res.data
    er_visit.refresh_from_db()
    env["er_bed_1"].refresh_from_db()
    assert er_visit.status == ErVisitStatus.ADMITTED_TO_IPD
    assert er_visit.admitted_admission_id is not None
    assert env["er_bed_1"].status == BedStatus.CLEANING_REQUIRED

    # Occupancy synced cleanly with Bed/IPD
    occ_res = doc_client.get("/api/v1/icu/occupancy/")
    assert occ_res.status_code == 200
    occ_summary = occ_res.data["data"]["summary"]
    assert occ_summary["total_beds"] == 3
    assert occ_summary["occupied_beds"] == 2
    assert occ_summary["cleaning_beds"] == 1
    assert IntegrationOutbox.objects.filter(event_type="icu.stay_changed.v1").count() >= 2
    assert Notification.objects.filter(module_code="FR-ICU").exists()


@pytest.mark.django_db
def test_icu_flowsheets_configured_escalation_device_policy_nursing_and_emr():
    env = _setup_icu_env()
    doc_client = env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])
    nurse_client = env["client_for"](env["icu_nurse_user"], env["icu_nurse_grant"])

    pat = env["mk_patient"]("F01", "Padma", "Devi")
    adm = _create_ipd_admission(env, pat, env["gen_bed_1"])
    admit_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "admission_id": str(adm.id),
            "bed_id": str(env["icu_bed_1"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "icu_indication": "Post-op sepsis monitoring",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-f1-{uuid.uuid4()}",
    )
    assert admit_res.status_code == 201
    stay_id = admit_res.data["data"]["id"]

    # 1. Flowsheet WITHOUT configured policy -> NO fabricated auto-escalation
    flow1 = nurse_client.post(
        f"/api/v1/icu/stays/{stay_id}/flowsheets/",
        {
            "temperature_c": "37.2",
            "heart_rate_bpm": 112,
            "respiratory_rate": 22,
            "systolic_bp_mmhg": 98,
            "diastolic_bp_mmhg": 62,
            "spo2_percent": "91.0",
            "gcs_eye": 4,
            "gcs_verbal": 5,
            "gcs_motor": 6,
            "oxygen_delivery_mode": OxygenDeliveryMode.HFNC,
            "fio2_percent": 40,
            "hourly_urine_output_ml": "45.00",
            "nursing_observations": "Baseline post-transfer flowsheet",
        },
        format="json",
    )
    assert flow1.status_code == 201, flow1.data
    assert flow1.data["data"]["gcs_total"] == 15
    assert flow1.data["data"]["mean_arterial_pressure"] == 74
    assert flow1.data["data"]["clinical_alert_raised"] is False
    assert IcuEscalationEvent.objects.filter(icu_stay_id=stay_id).count() == 0
    # Canonical NursingAssessment created cleanly
    assert NursingAssessment.objects.filter(
        admission=adm,
        care_context=CareSetting.ICU,
        assessment_type=AssessmentType.ICU_MONITORING,
    ).exists()

    # 2. Configure SystemConfiguration icu.escalation_policy & trigger breach
    now = timezone.now()
    SystemConfiguration.objects.update_or_create(
        config_key="icu.escalation_policy",
        defaults={
            "config_value": {
                "auto_evaluate_flowsheet": True,
                "thresholds": {"spo2_min": 90, "map_min": 65, "heart_rate_max": 130},
            },
            "effective_from": now - timedelta(hours=1),
            "effective_to": None,
        },
    )
    flow2 = nurse_client.post(
        f"/api/v1/icu/stays/{stay_id}/flowsheets/",
        {
            "heart_rate_bpm": 138,
            "systolic_bp_mmhg": 84,
            "diastolic_bp_mmhg": 50,
            "spo2_percent": "84.0",
            "nursing_observations": "Acute desaturation",
        },
        format="json",
    )
    assert flow2.status_code == 201
    assert flow2.data["data"]["clinical_alert_raised"] is True
    esc = IcuEscalationEvent.objects.filter(icu_stay_id=stay_id).first()
    assert esc is not None
    assert esc.policy_config_key == "icu.escalation_policy"
    assert len(esc.triggered_rules) >= 2

    # 3. Nurse cannot acknowledge/resolve escalation (403); Doctor can
    assert (
        nurse_client.post(
            f"/api/v1/icu/escalations/{esc.id}/acknowledge/",
            {"acknowledgement_note": "Tried"},
            format="json",
        ).status_code
        == 403
    )
    ack_res = doc_client.post(
        f"/api/v1/icu/escalations/{esc.id}/acknowledge/",
        {"acknowledgement_note": "At bedside adjusting PEEP"},
        format="json",
    )
    assert ack_res.status_code == 200
    assert ack_res.data["data"]["status"] == IcuEscalationStatus.ACKNOWLEDGED

    res_res = doc_client.post(
        f"/api/v1/icu/escalations/{esc.id}/resolve/",
        {"resolution_note": "Oxygenation restored after ventilator adjustment"},
        format="json",
    )
    assert res_res.status_code == 200
    assert res_res.data["data"]["status"] == IcuEscalationStatus.RESOLVED

    # 4. Device reading guard: automated vendor feed blocked until approved
    unapproved_dev = nurse_client.post(
        f"/api/v1/icu/stays/{stay_id}/device-readings/",
        {
            "device_type": IcuDeviceType.VENTILATOR,
            "device_identifier": "DRG-EVITA-01",
            "device_vendor": "Drager",
            "entry_mode": IcuDeviceEntryMode.AUTOMATED_VENDOR_FEED,
            "fio2_percent": 60,
        },
        format="json",
    )
    assert unapproved_dev.status_code == 409
    assert unapproved_dev.data["error"]["code"] == "DEVICE_VENDOR_SPEC_NOT_APPROVED"

    manual_dev = nurse_client.post(
        f"/api/v1/icu/stays/{stay_id}/device-readings/",
        {
            "flowsheet_entry_id": flow2.data["data"]["id"],
            "device_type": IcuDeviceType.VENTILATOR,
            "device_identifier": "DRG-EVITA-01",
            "device_vendor": "Drager",
            "entry_mode": IcuDeviceEntryMode.MANUAL_APPROVED_FIELDS,
            "ventilator_mode": "PRVC",
            "fio2_percent": 60,
            "peep_cmh2o": "8.0",
            "tidal_volume_ml": 460,
        },
        format="json",
    )
    assert manual_dev.status_code == 201

    SystemConfiguration.objects.update_or_create(
        config_key="icu.device_integration_policy",
        defaults={
            "config_value": {
                "vendor_spec_approved": True,
                "approved_vendors": ["Drager"],
            },
            "effective_from": now - timedelta(hours=1),
            "effective_to": None,
        },
    )
    approved_dev = doc_client.post(
        f"/api/v1/icu/stays/{stay_id}/device-readings/",
        {
            "device_type": IcuDeviceType.VENTILATOR,
            "device_identifier": "DRG-EVITA-01",
            "device_vendor": "Drager",
            "entry_mode": IcuDeviceEntryMode.AUTOMATED_VENDOR_FEED,
            "fio2_percent": 50,
        },
        format="json",
    )
    assert approved_dev.status_code == 201

    # 5. Clinical note syncs to AdmissionProgressNote(ICU_NOTE) & EMR ClinicalNote(PROGRESS)
    note_res = doc_client.post(
        f"/api/v1/icu/stays/{stay_id}/notes/",
        {
            "note_type": IcuNoteType.ICU_ROUNDS,
            "clinical_summary": "Improved gas exchange on PRVC",
            "assessment": "Responding to antibiotics and PEEP titration",
            "care_plan_notes": "Wean FiO2 as tolerated",
        },
        format="json",
    )
    assert note_res.status_code == 201
    assert AdmissionProgressNote.objects.filter(
        admission=adm, note_type=IpdProgressNoteType.ICU_NOTE
    ).exists()
    assert ClinicalNote.objects.filter(encounter=adm.encounter, note_type=NoteType.PROGRESS).exists()

    # 6. Unified FR-NUR snapshot
    nur_sum_res = doc_client.get(f"/api/v1/icu/stays/{stay_id}/nursing-summary/")
    assert nur_sum_res.status_code == 200
    assert nur_sum_res.data["data"]["icu_metrics"]["flowsheet_count"] == 2
    assert nur_sum_res.data["data"]["nursing_summary"]["latest_assessment_id"] is not None


@pytest.mark.django_db
def test_icu_bed_transfer_step_down_and_direct_discharge():
    env = _setup_icu_env()
    doc_client = env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])

    # Case A: Admit -> within-ICU bed transfer -> step-down transfer to general ward
    pat_a = env["mk_patient"]("T01", "Srinivas", "Kulkarni")
    adm_a = _create_ipd_admission(env, pat_a, env["gen_bed_1"])
    stay_a_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "admission_id": str(adm_a.id),
            "bed_id": str(env["icu_bed_1"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "icu_indication": "Hemodynamic monitoring",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-ta-{uuid.uuid4()}",
    )
    assert stay_a_res.status_code == 201
    stay_a_id = stay_a_res.data["data"]["id"]

    # Within-ICU transfer to icu_bed_2
    trf_res = doc_client.post(
        f"/api/v1/icu/stays/{stay_a_id}/transfer/",
        {
            "transfer_mode": "icu_bed_transfer",
            "to_bed_id": str(env["icu_bed_2"].id),
            "reason": "Moving to negative-capable ventilator bay",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-trf1-{uuid.uuid4()}",
    )
    assert trf_res.status_code == 200
    assert str(trf_res.data["data"]["current_bed"]) == str(env["icu_bed_2"].id)
    env["icu_bed_1"].refresh_from_db()
    assert env["icu_bed_1"].status == BedStatus.CLEANING_REQUIRED

    # Manual stabilization PATCH
    upd_res = doc_client.patch(
        f"/api/v1/icu/stays/{stay_a_id}/",
        {"status": IcuStayStatus.STEP_DOWN_PLANNED, "ventilator_dependent": False},
        format="json",
    )
    assert upd_res.status_code == 200
    assert upd_res.data["data"]["status"] == IcuStayStatus.STEP_DOWN_PLANNED

    # Step-down transfer to gen_bed_2
    step_res = doc_client.post(
        f"/api/v1/icu/stays/{stay_a_id}/transfer/",
        {
            "transfer_mode": "step_down_ward",
            "to_bed_id": str(env["gen_bed_2"].id),
            "reason": "Hemodynamically stable off vasopressors",
            "handoff_summary": "Continue oral antibiotics and ward vitals q4h",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-step-{uuid.uuid4()}",
    )
    assert step_res.status_code == 200
    assert step_res.data["data"]["status"] == IcuStayStatus.TRANSFERRED_TO_WARD
    assert step_res.data["data"]["current_bed"] is None
    assert str(step_res.data["data"]["step_down_bed"]) == str(env["gen_bed_2"].id)
    adm_a.refresh_from_db()
    env["icu_bed_2"].refresh_from_db()
    env["gen_bed_2"].refresh_from_db()
    assert adm_a.status == AdmissionStatus.ADMITTED
    assert adm_a.current_bed_id == env["gen_bed_2"].id
    assert env["icu_bed_2"].status == BedStatus.CLEANING_REQUIRED
    assert env["gen_bed_2"].status == BedStatus.OCCUPIED

    # Case B: Direct hospital discharge from ICU using clean bed
    env["icu_bed_1"].status = BedStatus.AVAILABLE
    env["icu_bed_1"].is_clean = True
    env["icu_bed_1"].save(update_fields=["status", "is_clean", "updated_at"])

    pat_b = env["mk_patient"]("T02", "Meera", "Iyer")
    stay_b_res = doc_client.post(
        "/api/v1/icu/stays/",
        {
            "patient_id": str(pat_b.id),
            "bed_id": str(env["icu_bed_1"].id),
            "attending_intensivist_id": str(env["icu_doc_profile"].id),
            "primary_diagnosis": "DKA resolved",
            "icu_indication": "Insulin infusion & electrolyte stabilization",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-tb-{uuid.uuid4()}",
    )
    assert stay_b_res.status_code == 201, stay_b_res.data
    stay_b_id = stay_b_res.data["data"]["id"]
    adm_b_id = stay_b_res.data["data"]["admission"]

    disch_res = doc_client.post(
        f"/api/v1/icu/stays/{stay_b_id}/discharge/",
        {
            "outcome_status": IcuStayStatus.DISCHARGED,
            "final_diagnosis": "Resolved Diabetic Ketoacidosis",
            "hospital_course": "Stabilized in ICU on insulin drip; anion gap closed.",
            "follow_up_instructions": "Endocrinology OPD in 1 week",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"icu-disch-{uuid.uuid4()}",
    )
    assert disch_res.status_code == 200, disch_res.data
    assert disch_res.data["data"]["status"] == IcuStayStatus.DISCHARGED
    adm_b = Admission.objects.get(id=adm_b_id)
    assert adm_b.status == AdmissionStatus.DISCHARGED
    assert DischargeSummary.objects.filter(admission=adm_b).exists()
    env["icu_bed_1"].refresh_from_db()
    assert env["icu_bed_1"].status == BedStatus.CLEANING_REQUIRED
    assert env["icu_bed_1"].is_clean is False
    summary = get_icu_stay_summary_for_admission(admission_id=adm_b.id)
    assert summary["status"] == IcuStayStatus.DISCHARGED


@pytest.mark.django_db
def test_icu_rbac_department_isolation_idempotency_filters_and_realtime_resilience(monkeypatch):
    env = _setup_icu_env()
    doc_client = env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])
    opd_doc_client = env["client_for"](env["opd_doc_user"], env["opd_doc_icu_grant"])
    rec_client = env["client_for"](env["rec_user"], env["rec_icu_grant"])
    bil_client = env["client_for"](env["bil_user"], env["bil_icu_grant"])
    nurse_client = env["client_for"](env["icu_nurse_user"], env["icu_nurse_grant"])

    # Realtime outage must never abort committed DB transactions
    monkeypatch.setattr(
        "apps.icu.services.emit_workspace_event",
        Mock(side_effect=RuntimeError("simulated redis outage")),
    )

    pat = env["mk_patient"]("R01", "Arjun", "Menon")
    adm = _create_ipd_admission(env, pat, env["gen_bed_1"])

    # Reception (R-05) & Billing (R-10) & Nurse (R-04) denied ICU admit (POST /stays/)
    payload = {
        "admission_id": str(adm.id),
        "bed_id": str(env["icu_bed_1"].id),
        "attending_intensivist_id": str(env["icu_doc_profile"].id),
        "icu_indication": "Critical monitoring",
    }
    assert (
        rec_client.post(
            "/api/v1/icu/stays/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-rec-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        bil_client.post(
            "/api/v1/icu/stays/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-bil-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        nurse_client.post(
            "/api/v1/icu/stays/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-nur-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    # Department-scoped OPD doctor denied admitting into ICU department
    assert (
        opd_doc_client.post(
            "/api/v1/icu/stays/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-opd-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    idem_key = f"icu-idem-{uuid.uuid4()}"
    ok_res = doc_client.post(
        "/api/v1/icu/stays/", payload, format="json", HTTP_IDEMPOTENCY_KEY=idem_key
    )
    assert ok_res.status_code == 201
    stay_id = ok_res.data["data"]["id"]

    # Idempotency replay -> 200 cached response; mismatch -> 409
    replay_res = doc_client.post(
        "/api/v1/icu/stays/", payload, format="json", HTTP_IDEMPOTENCY_KEY=idem_key
    )
    assert replay_res.status_code == 200
    assert str(replay_res.data["data"]["id"]) == str(stay_id)

    mismatch_res = doc_client.post(
        "/api/v1/icu/stays/",
        {**payload, "icu_indication": "Tampered indication"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert mismatch_res.status_code == 409

    # OPD doctor isolated from reading ICU department stay
    assert opd_doc_client.get(f"/api/v1/icu/stays/{stay_id}/").status_code == 403
    assert AuditEvent.objects.filter(module_code="FR-ICU", outcome=AuditOutcome.DENIED).exists()

    # Worklist search & filters
    list_res = doc_client.get(
        "/api/v1/icu/stays/?status=active&acuity_level=level_3_critical&search=Arjun"
    )
    assert list_res.status_code == 200
    assert len(list_res.data["data"]) == 1
    assert doc_client.get("/api/v1/icu/worklist-summary/").data["data"]["active"] == 1


@pytest.mark.django_db(transaction=True)
def test_icu_concurrent_admission_prevention_and_seed_demo_idempotency(settings):
    env = _setup_icu_env()
    pat = env["mk_patient"]("C01", "Karthik", "Nair")
    adm = _create_ipd_admission(env, pat, env["gen_bed_1"])

    clients = [
        env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])
        for _ in range(4)
    ]
    connections.close_all()

    def _admit_attempt(idx_and_client: tuple[int, APIClient]) -> int:
        idx, client = idx_and_client
        connections.close_all()
        try:
            res = client.post(
                "/api/v1/icu/stays/",
                {
                    "admission_id": str(adm.id),
                    "bed_id": str(env["icu_bed_1"].id),
                    "attending_intensivist_id": str(env["icu_doc_profile"].id),
                    "icu_indication": f"Concurrent admission {idx}",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"icu-conc-{idx}-{uuid.uuid4()}",
            )
            return res.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_admit_attempt, enumerate(clients)))
    connections.close_all()

    assert statuses.count(201) == 1
    assert all(code in (201, 409) for code in statuses)
    assert IcuStay.objects.filter(admission=adm).count() == 1

    # seed_demo idempotency & FR-ICU provisioning
    settings.DEBUG = True
    call_command("seed_demo")
    first_perm_count = Permission.objects.filter(module_code="FR-ICU").count()
    first_ward_count = Ward.objects.count()
    call_command("seed_demo")
    assert first_perm_count == 15
    assert Permission.objects.filter(module_code="FR-ICU").count() == first_perm_count
    assert Ward.objects.count() == first_ward_count

@pytest.mark.django_db
def test_icu_stay_detail_checks_department_and_hospital():
    from apps.administration.models import HospitalProfile

    env = _setup_icu_env()
    patient = env["mk_patient"]("SCOPE", "Synthetic", "Scope")
    admission = _create_ipd_admission(env, patient, env["gen_bed_1"])
    stay = IcuStay.objects.create(
        stay_number=f"ICU-SCOPE-{uuid.uuid4().hex[:12]}",
        hospital=env["hospital"], admission=admission, patient=patient,
        encounter=admission.encounter, department=env["icu_dept"],
        current_bed=env["icu_bed_1"], attending_intensivist=env["icu_doc_profile"],
        primary_diagnosis="Synthetic test", icu_indication="Synthetic test",
        created_by=env["admin_user"],
    )
    own = env["client_for"](env["icu_doc_user"], env["icu_doc_grant"])
    other_department = env["client_for"](env["opd_doc_user"], env["opd_doc_icu_grant"])
    path = f"/api/v1/icu/stays/{stay.id}/"
    assert own.get(path).status_code == 200
    assert other_department.get(path).status_code == 403
    assert other_department.patch(path, {}, format="json").status_code == 403

    hospital = HospitalProfile.objects.create(
        hospital_code="ICU-SCOPE-OTHER", hospital_name="Synthetic other hospital"
    )
    department = Department.objects.create(hospital=hospital, code="ICU-SCOPE-OTHER", name="Other")
    user = User.objects.create_user(
        username="icu.scope.other", identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE, is_active=True,
    )
    assignment = UserRole.objects.create(
        user=user, role=env["icu_doc_grant"].user_role.role, department=department,
        valid_from=timezone.now(), assigned_by=env["admin_user"], is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=assignment, workspace=env["icu_ws"], valid_from=timezone.now(),
        approved_by=env["admin_user"],
    )
    other_hospital = env["client_for"](user, grant)
    assert other_hospital.get(path).status_code in (403, 404)
    assert other_hospital.patch(path, {}, format="json").status_code in (403, 404)
