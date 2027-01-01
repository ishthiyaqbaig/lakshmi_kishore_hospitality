import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import Mock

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
from apps.billing.models import BillingChargeRequest
from apps.common.realtime import validate_realtime_envelope
from apps.emr.models import AllergyStatus, ClinicalNote, NoteType, PatientAllergy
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
from apps.ipd.models import (
    Admission,
    AdmissionCategory,
    AdmissionChargeRecord,
    AdmissionProgressNote,
    AdmissionSource,
    AdmissionStatus,
    AdmissionTeamMember,
    AdmissionTeamRole,
    IpdProgressNoteType,
)
from apps.notifications.models import Notification
from apps.opd.models import (
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
)
from apps.operation_theatre.contracts import (
    get_ot_surgeries_summary_for_admission,
    has_active_ot_surgery_for_patient,
)
from apps.operation_theatre.models import (
    AnaesthesiaType,
    AsaClassification,
    OtAnaesthesiaRecord,
    OtBillingTrace,
    OtConsumableUsage,
    OtLaterality,
    OtOperativeNote,
    OtPostopRecovery,
    OtPreopAssessment,
    OtRoom,
    OtRoomStatus,
    OtRoomStatusHistory,
    OtRoomType,
    OtSafetyChecklist,
    OtSterileBatchValidation,
    OtSurgery,
    OtSurgeryStatus,
    OtTeamMember,
    OtUrgency,
    PostopDisposition,
    PreopFitnessStatus,
)
from apps.operation_theatre.serializers import (
    OtAnaesthesiaCreateSerializer,
    OtAnaesthesiaRecordSerializer,
    OtBillingTraceSerializer,
    OtCancelSerializer,
    OtChargePostSerializer,
    OtCompleteProcedureSerializer,
    OtConsentVerifySerializer,
    OtConsumableConsumeSerializer,
    OtConsumableUsageSerializer,
    OtOperativeNoteCreateSerializer,
    OtOperativeNoteSerializer,
    OtPostopRecoverySerializer,
    OtPreopAssessmentCreateSerializer,
    OtPreopAssessmentSerializer,
    OtRecoveryCreateSerializer,
    OtRecoveryDischargeSerializer,
    OtRescheduleSerializer,
    OtRoomCreateSerializer,
    OtRoomSerializer,
    OtRoomUpdateSerializer,
    OtSafetyChecklistSerializer,
    OtSafetyChecklistUpdateSerializer,
    OtSterileBatchValidationSerializer,
    OtSterileBatchVerifySerializer,
    OtSurgeryCreateSerializer,
    OtSurgeryDetailSerializer,
    OtSurgerySerializer,
    OtTeamMemberInputSerializer,
    OtTeamMemberSerializer,
)
from apps.patients.models import ConsentStatus, Patient, PatientConsent, PatientType


def _grant_ot_permissions():
    perm_specs = [
        ("FR-OT", "room", PermissionAction.VIEW),
        ("FR-OT", "room", PermissionAction.CONFIGURE),
        ("FR-OT", "room", PermissionAction.UPDATE),
        ("FR-OT", "surgery", PermissionAction.VIEW),
        ("FR-OT", "surgery", PermissionAction.CREATE),
        ("FR-OT", "surgery", PermissionAction.UPDATE),
        ("FR-OT", "surgery", PermissionAction.CANCEL),
        ("FR-OT", "consent", PermissionAction.APPROVE),
        ("FR-OT", "preop", PermissionAction.VIEW),
        ("FR-OT", "preop", PermissionAction.CREATE),
        ("FR-OT", "sterile_batch", PermissionAction.APPROVE),
        ("FR-OT", "checklist", PermissionAction.VIEW),
        ("FR-OT", "checklist", PermissionAction.UPDATE),
        ("FR-OT", "anaesthesia", PermissionAction.VIEW),
        ("FR-OT", "anaesthesia", PermissionAction.CREATE),
        ("FR-OT", "operative_note", PermissionAction.VIEW),
        ("FR-OT", "operative_note", PermissionAction.CREATE),
        ("FR-OT", "consumable", PermissionAction.CREATE),
        ("FR-OT", "charge", PermissionAction.CREATE),
        ("FR-OT", "recovery", PermissionAction.VIEW),
        ("FR-OT", "recovery", PermissionAction.UPDATE),
        ("FR-OT", "recovery", PermissionAction.RELEASE),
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

    all_keys = list(perms.keys())
    matrix = {
        "R-01": (ScopeType.HOSPITAL, all_keys),
        "R-02": (
            ScopeType.HOSPITAL,
            [
                ("room", PermissionAction.VIEW),
                ("surgery", PermissionAction.VIEW),
                ("preop", PermissionAction.VIEW),
                ("checklist", PermissionAction.VIEW),
                ("anaesthesia", PermissionAction.VIEW),
                ("operative_note", PermissionAction.VIEW),
                ("recovery", PermissionAction.VIEW),
            ],
        ),
        "R-03": (
            ScopeType.DEPARTMENT,
            [k for k in all_keys if k not in {("room", PermissionAction.CONFIGURE)}],
        ),
        "R-04": (
            ScopeType.DEPARTMENT,
            [
                ("room", PermissionAction.VIEW),
                ("room", PermissionAction.UPDATE),
                ("surgery", PermissionAction.VIEW),
                ("consent", PermissionAction.APPROVE),
                ("preop", PermissionAction.VIEW),
                ("preop", PermissionAction.CREATE),
                ("sterile_batch", PermissionAction.APPROVE),
                ("checklist", PermissionAction.VIEW),
                ("checklist", PermissionAction.UPDATE),
                ("anaesthesia", PermissionAction.VIEW),
                ("operative_note", PermissionAction.VIEW),
                ("consumable", PermissionAction.CREATE),
                ("recovery", PermissionAction.VIEW),
                ("recovery", PermissionAction.UPDATE),
            ],
        ),
        "R-10": (
            ScopeType.HOSPITAL,
            [
                ("room", PermissionAction.VIEW),
                ("surgery", PermissionAction.VIEW),
                ("charge", PermissionAction.CREATE),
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


def _seed_ot_sequences():
    for doc_type, prefix in (
        ("UHID", "NC"),
        ("ENCOUNTER", "ENC"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("IPD_PROGRESS_NOTE", "IPDN"),
        ("OT_SURGERY", "OT"),
        ("OT_PREOP", "OTPRE"),
        ("OT_STERILE_CHECK", "OTCSS"),
        ("OT_ANAESTHESIA", "OTAN"),
        ("OT_OPERATIVE_NOTE", "OTOP"),
        ("OT_CONSUMABLE", "OTCON"),
        ("OT_RECOVERY", "OTREC"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )


def _setup_ot_env():
    fx = seed_appointment_fixtures()
    _grant_ot_permissions()
    _seed_ot_sequences()
    now = timezone.now()
    hospital = fx["hospital"]
    fixture_admin = fx["rec_grant"].approved_by

    ot_dept, _ = Department.objects.get_or_create(
        code="OT",
        defaults={
            "hospital": hospital,
            "name": "Operation Theatre & Anaesthesia",
            "is_clinical": True,
            "allows_appointments": False,
            "is_active": True,
        },
    )

    ot_ws, _ = Workspace.objects.get_or_create(
        slug="operation-theatre",
        defaults={
            "portal_index": 8,
            "name": "Operation Theatre",
            "audience": "staff",
            "accent_hex": "#52638C",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    Workspace.objects.get_or_create(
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
    Workspace.objects.get_or_create(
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

    r01 = Role.objects.get(code="R-01")
    r03 = Role.objects.get(code="R-03")
    r04 = Role.objects.get(code="R-04")

    def _mk_user(username: str, role_obj: Role, dept, ws: Workspace):
        user, _ = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": "OT",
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

    admin_user, admin_grant = _mk_user("ot.admin", r01, None, ot_ws)
    surgeon_user, surgeon_grant = _mk_user("ot.surgeon", r03, ot_dept, ot_ws)
    ana_user, ana_grant = _mk_user("ot.anaesthetist", r03, ot_dept, ot_ws)
    ot_nurse_user, ot_nurse_grant = _mk_user("ot.nurse", r04, ot_dept, ot_ws)

    surgeon_profile, _ = DoctorProfile.objects.get_or_create(
        user=surgeon_user,
        defaults={
            "department": ot_dept,
            "registration_number": f"OT-SURG-{uuid.uuid4().hex[:6].upper()}",
            "consultation_duration_minutes": 30,
            "consultation_room_label": "OT Complex 1",
            "is_available_for_booking": True,
        },
    )
    ana_profile, _ = DoctorProfile.objects.get_or_create(
        user=ana_user,
        defaults={
            "department": ot_dept,
            "registration_number": f"OT-ANA-{uuid.uuid4().hex[:6].upper()}",
            "consultation_duration_minutes": 30,
            "consultation_room_label": "OT Anaesthesia Bay",
            "is_available_for_booking": True,
        },
    )

    opd_doc_ot_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc1_grant"].user_role,
        workspace=ot_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    rec_ot_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["rec_grant"].user_role,
        workspace=ot_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    bil_ot_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["bil_grant"].user_role,
        workspace=ot_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    ot_room_1 = OtRoom.objects.create(
        hospital=hospital,
        department=ot_dept,
        room_code="OT-MAJ-01",
        name="Major Modular OT 01",
        room_type=OtRoomType.MODULAR_LAMINAR,
        floor_label="1F",
        sterile_zone_certified=True,
        status=OtRoomStatus.AVAILABLE,
        created_by=admin_user,
        updated_by=admin_user,
    )
    ot_room_2 = OtRoom.objects.create(
        hospital=hospital,
        department=ot_dept,
        room_code="OT-MAJ-02",
        name="Major Modular OT 02",
        room_type=OtRoomType.MAJOR_OT,
        floor_label="1F",
        sterile_zone_certified=True,
        status=OtRoomStatus.AVAILABLE,
        created_by=admin_user,
        updated_by=admin_user,
    )

    ward_gen = Ward.objects.create(
        hospital=hospital,
        department=fx["opd_dept"],
        code="OT-WARD-GEN",
        name="Surgical General Ward",
        ward_type=WardType.GENERAL,
        floor_label="2F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    room_gen = Room.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room_number="210",
        room_type=RoomType.GENERAL_BAY,
        floor_label="2F",
        bed_capacity=4,
        created_by=admin_user,
    )
    ward_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="SURG-210-1",
        bed_label="Surgical Bed 1",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )

    ot_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="OT-PROC-APPEND",
        defaults={
            "name": "Laparoscopic Appendectomy Package",
            "service_category": "PROCEDURE",
            "department": ot_dept,
            "is_active": True,
            "created_by_id": admin_user.id,
        },
    )
    Tariff.objects.get_or_create(
        service=ot_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("25000.00"),
            "effective_from": now - timedelta(days=1),
            "effective_to": None,
            "is_active": True,
            "created_by_id": admin_user.id,
        },
    )
    imp_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="OT-CONS-STAPLER",
        defaults={
            "name": "Surgical Endostapler Cartridge",
            "service_category": "CONSUMABLE",
            "department": ot_dept,
            "is_active": True,
            "created_by_id": admin_user.id,
        },
    )
    Tariff.objects.get_or_create(
        service=imp_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("4500.00"),
            "effective_from": now - timedelta(days=1),
            "effective_to": None,
            "is_active": True,
            "created_by_id": admin_user.id,
        },
    )

    def _mk_patient(uhid_suffix: str, first: str, last: str) -> Patient:
        return Patient.objects.create(
            hospital=hospital,
            uhid=f"NC-OT-{uhid_suffix}",
            patient_type=PatientType.REGULAR,
            first_name=first,
            last_name=last,
            sex_at_registration="male",
            date_of_birth=date(1978, 3, 20),
            mobile_primary="9848077111",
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
        "ot_dept": ot_dept,
        "opd_dept": fx["opd_dept"],
        "ot_ws": ot_ws,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "surgeon_user": surgeon_user,
        "surgeon_grant": surgeon_grant,
        "surgeon_profile": surgeon_profile,
        "ana_user": ana_user,
        "ana_grant": ana_grant,
        "ana_profile": ana_profile,
        "ot_nurse_user": ot_nurse_user,
        "ot_nurse_grant": ot_nurse_grant,
        "opd_doc_user": fx["doc_user_1"],
        "opd_doc_profile": fx["doc_profile_1"],
        "opd_doc_ot_grant": opd_doc_ot_grant,
        "rec_user": fx["rec_user"],
        "rec_ot_grant": rec_ot_grant,
        "bil_user": fx["bil_user"],
        "bil_ot_grant": bil_ot_grant,
        "ot_room_1": ot_room_1,
        "ot_room_2": ot_room_2,
        "ward_bed_1": ward_bed_1,
        "ot_svc": ot_svc,
        "imp_svc": imp_svc,
        "mk_patient": _mk_patient,
        "client_for": _client_for,
    }


def _create_cssd_release(
    env,
    *,
    batch_code: str,
    package_code: str,
    now,
    status="released",
    expiry=None,
    chemical_result=None,
):
    from apps.cssd.models import (
        AssemblyStatus,
        CssdInstrumentCategory,
        CssdInstrumentSet,
        CycleStatus,
        IndicatorResult,
        SetAssemblyPackage,
        SterileDistribution,
        SterilizationBatch,
        SterilizationEquipment,
    )

    category, _ = CssdInstrumentCategory.objects.get_or_create(
        code=f"CAT-{batch_code}", defaults={"name": "OT instruments"}
    )
    instrument_set, _ = CssdInstrumentSet.objects.get_or_create(
        set_code=f"SET-{batch_code}",
        defaults={"name": "OT instrument set", "category": category},
    )
    package = SetAssemblyPackage.objects.create(
        package_code=package_code,
        instrument_set=instrument_set,
        set_composition_snapshot=[],
        assembly_status=AssemblyStatus.STERILE_STORED,
        packaged_at=now - timedelta(hours=3),
        expiry_date=expiry,
    )
    equipment, _ = SterilizationEquipment.objects.get_or_create(
        equipment_code=f"EQ-{batch_code}", defaults={"name": "Autoclave"}
    )
    batch = SterilizationBatch.objects.create(
        batch_code=batch_code,
        equipment=equipment,
        completed_at=now - timedelta(hours=2),
        cycle_status=CycleStatus.RECALLED if status == "recalled" else CycleStatus.RELEASED,
        physical_params_ok=True,
        chemical_indicator_result=chemical_result or IndicatorResult.PASS,
        biological_indicator_result=IndicatorResult.PASS,
        released_by_id=env["admin_user"].id,
        released_at=now - timedelta(hours=1),
    )
    batch.packages.add(package)
    SterileDistribution.objects.create(
        distribution_code=f"DIST-{batch_code}",
        package=package,
        batch=batch,
        destination_department=env["ot_dept"],
        issued_at=now - timedelta(minutes=50),
        acknowledged_at=now - timedelta(minutes=40),
    )
    return batch


def _create_ipd_admission(env, patient: Patient, bed: Bed) -> Admission:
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
            reason="Acute surgical abdomen",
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
            admission_category=AdmissionCategory.SURGICAL,
            department=bed.ward.department,
            admitting_doctor=env["opd_doc_profile"],
            attending_doctor=env["opd_doc_profile"],
            provisional_diagnosis="Acute Appendicitis",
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
def test_ot_models_constraints_serializers_and_realtime_contract():
    env = _setup_ot_env()
    pat = env["mk_patient"]("M01", "Mahesh", "Babu")
    adm = _create_ipd_admission(env, pat, env["ward_bed_1"])
    now = timezone.now()
    t0 = now + timedelta(hours=2)
    t1 = t0 + timedelta(hours=2)

    surgery = OtSurgery.objects.create(
        surgery_number="OT-2026-000001",
        hospital=env["hospital"],
        patient=pat,
        admission=adm,
        encounter=adm.encounter,
        department=env["ot_dept"],
        ot_room=env["ot_room_1"],
        primary_surgeon=env["surgeon_profile"],
        anaesthetist=env["ana_profile"],
        procedure_name="Appendectomy",
        preop_diagnosis="Acute Appendicitis",
        scheduled_start_at=t0,
        scheduled_end_at=t1,
        created_by=env["admin_user"],
    )
    team = OtTeamMember.objects.create(
        surgery=surgery,
        role_in_ot="primary_surgeon",
        doctor_profile=env["surgeon_profile"],
        user=env["surgeon_user"],
        assigned_by=env["admin_user"],
    )
    preop = OtPreopAssessment.objects.create(
        assessment_number="OTPRE-2026-000001",
        surgery=surgery,
        patient=pat,
        assessed_by=env["ana_user"],
    )
    sterile = OtSterileBatchValidation.objects.create(
        validation_number="OTCSS-2026-000001",
        surgery=surgery,
        batch_number="BATCH-01",
        instrument_pack_code="PACK-LAP-01",
        validation_status="verified",
        contract_source="test",
        validated_by=env["ot_nurse_user"],
    )
    checklist = OtSafetyChecklist.objects.create(surgery=surgery)
    ana = OtAnaesthesiaRecord.objects.create(
        record_number="OTAN-2026-000001",
        surgery=surgery,
        anaesthetist=env["ana_profile"],
        recorded_by=env["ana_user"],
    )
    opnote = OtOperativeNote.objects.create(
        note_number="OTOP-2026-000001",
        surgery=surgery,
        surgeon=env["surgeon_profile"],
        preop_diagnosis="Acute Appendicitis",
        postop_diagnosis="Inflamed Appendix",
        procedure_performed="Laparoscopic appendectomy",
        operative_findings="Uncomplicated appendicitis",
        authored_by=env["surgeon_user"],
    )
    cons = OtConsumableUsage.objects.create(
        usage_number="OTCON-2026-000001",
        surgery=surgery,
        item_code="STAPLER-1",
        item_name="Stapler",
        lot_number="LOT-1",
        quantity=Decimal("1.000"),
        contract_source="test",
        recorded_by=env["ot_nurse_user"],
    )
    rec = OtPostopRecovery.objects.create(
        recovery_number="OTREC-2026-000001",
        surgery=surgery,
        aldrete_score=9,
        recorded_by=env["ot_nurse_user"],
    )
    chg = OtBillingTrace.objects.create(
        surgery=surgery,
        charge_key="ot-proc-1",
        service=env["ot_svc"],
        quantity=Decimal("1.000"),
        description="Appendectomy",
        outbox_event_id=uuid.uuid4(),
        ordered_by=env["surgeon_user"],
    )

    for obj in (chg, rec, cons, opnote, ana, checklist, sterile, preop, team, surgery, env["ot_room_1"]):
        with pytest.raises(PermissionError):
            obj.delete()
        with pytest.raises(PermissionError):
            obj.__class__.objects.filter(id=obj.id).delete()

    # ExclusionConstraint blocks overlapping active room slot even at raw ORM level
    pat2 = env["mk_patient"]("M02", "Suresh", "Kumar")
    adm2 = _create_ipd_admission(env, pat2, Bed.objects.create(
        hospital=env["hospital"],
        ward=env["ward_bed_1"].ward,
        room=env["ward_bed_1"].room,
        bed_code="SURG-210-2",
        bed_label="Surgical Bed 2",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=env["admin_user"],
    ))
    with pytest.raises(IntegrityError), transaction.atomic():
        OtSurgery.objects.create(
            surgery_number="OT-2026-000002",
            hospital=env["hospital"],
            patient=pat2,
            admission=adm2,
            encounter=adm2.encounter,
            department=env["ot_dept"],
            ot_room=env["ot_room_1"],
            primary_surgeon=env["ana_profile"],
            procedure_name="Cholecystectomy",
            preop_diagnosis="Gallstones",
            scheduled_start_at=t0 + timedelta(minutes=30),
            scheduled_end_at=t1 + timedelta(minutes=30),
            created_by=env["admin_user"],
        )

    # CheckConstraint blocks invalid time range
    with pytest.raises(IntegrityError), transaction.atomic():
        OtSurgery.objects.create(
            surgery_number="OT-2026-000003",
            hospital=env["hospital"],
            patient=pat2,
            admission=adm2,
            encounter=adm2.encounter,
            department=env["ot_dept"],
            ot_room=env["ot_room_2"],
            primary_surgeon=env["ana_profile"],
            procedure_name="Bad Window",
            preop_diagnosis="Test",
            scheduled_start_at=t1,
            scheduled_end_at=t0,
            created_by=env["admin_user"],
        )

    for ser_cls in (
        OtAnaesthesiaCreateSerializer,
        OtAnaesthesiaRecordSerializer,
        OtBillingTraceSerializer,
        OtCancelSerializer,
        OtChargePostSerializer,
        OtCompleteProcedureSerializer,
        OtConsentVerifySerializer,
        OtConsumableConsumeSerializer,
        OtConsumableUsageSerializer,
        OtOperativeNoteCreateSerializer,
        OtOperativeNoteSerializer,
        OtPostopRecoverySerializer,
        OtPreopAssessmentCreateSerializer,
        OtPreopAssessmentSerializer,
        OtRecoveryCreateSerializer,
        OtRecoveryDischargeSerializer,
        OtRescheduleSerializer,
        OtRoomCreateSerializer,
        OtRoomSerializer,
        OtRoomUpdateSerializer,
        OtSafetyChecklistSerializer,
        OtSafetyChecklistUpdateSerializer,
        OtSterileBatchValidationSerializer,
        OtSterileBatchVerifySerializer,
        OtSurgeryCreateSerializer,
        OtSurgeryDetailSerializer,
        OtSurgerySerializer,
        OtTeamMemberInputSerializer,
        OtTeamMemberSerializer,
    ):
        assert len(ser_cls().fields) > 0

    validate_realtime_envelope(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "ot.surgery.updated",
            "schema_version": 1,
            "resource_type": "ot_surgery",
            "resource_id": str(surgery.id),
            "version": 1,
            "occurred_at": now.isoformat(),
            "correlation_id": str(uuid.uuid4()),
            "department_id": str(env["ot_dept"].id),
            "status": OtSurgeryStatus.SCHEDULED,
        }
    )


@pytest.mark.django_db
def test_ot_room_scheduling_conflicts_reschedule_and_cancellation():
    env = _setup_ot_env()
    admin_client = env["client_for"](env["admin_user"], env["admin_grant"])
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])

    # Only R-01 can configure OT rooms; R-03/R-04 denied 403
    assert (
        surg_client.post(
            "/api/v1/ot/rooms/",
            {"room_code": "OT-99", "name": "Denied", "department_id": str(env["ot_dept"].id)},
            format="json",
        ).status_code
        == 403
    )
    assert (
        nurse_client.post(
            "/api/v1/ot/rooms/",
            {"room_code": "OT-99", "name": "Denied", "department_id": str(env["ot_dept"].id)},
            format="json",
        ).status_code
        == 403
    )
    new_room = admin_client.post(
        "/api/v1/ot/rooms/",
        {
            "department_id": str(env["ot_dept"].id),
            "room_code": "OT-EMER-03",
            "name": "Emergency Trauma OT",
            "room_type": OtRoomType.EMERGENCY_OT,
        },
        format="json",
    )
    assert new_room.status_code == 201, new_room.data

    pat1 = env["mk_patient"]("S01", "Raghav", "Verma")
    adm1 = _create_ipd_admission(env, pat1, env["ward_bed_1"])
    t0 = timezone.now() + timedelta(hours=3)
    t1 = t0 + timedelta(hours=2)

    s1_res = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "admission_id": str(adm1.id),
            "ot_room_id": str(env["ot_room_1"].id),
            "primary_surgeon_id": str(env["surgeon_profile"].id),
            "anaesthetist_id": str(env["ana_profile"].id),
            "service_code": env["ot_svc"].service_code,
            "procedure_name": "Laparoscopic Appendectomy",
            "urgency": OtUrgency.ELECTIVE,
            "laterality": OtLaterality.RIGHT,
            "preop_diagnosis": "Acute Appendicitis",
            "scheduled_start_at": t0.isoformat(),
            "scheduled_end_at": t1.isoformat(),
            "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-s1-{uuid.uuid4()}",
    )
    assert s1_res.status_code == 201, s1_res.data
    s1_id = s1_res.data["data"]["id"]
    assert has_active_ot_surgery_for_patient(hospital_id=env["hospital"].id, patient_id=pat1.id)

    # Availability endpoint flags overlapping window
    avail_busy = surg_client.get(
        "/api/v1/ot/availability/",
        {
            "ot_room_id": str(env["ot_room_1"].id),
            "doctor_id": str(env["surgeon_profile"].id),
            "start_at": (t0 + timedelta(minutes=15)).isoformat(),
            "end_at": (t1 - timedelta(minutes=15)).isoformat(),
        },
    )
    assert avail_busy.status_code == 200
    assert avail_busy.data["data"]["room_available"] is False
    assert avail_busy.data["data"]["surgeon_available"] is False

    pat2 = env["mk_patient"]("S02", "Kiran", "Das")
    # Room conflict rejected 409
    room_conflict = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "patient_id": str(pat2.id),
            "ot_room_id": str(env["ot_room_1"].id),
            "primary_surgeon_id": str(env["ana_profile"].id),
            "procedure_name": "Hernia Repair",
            "preop_diagnosis": "Inguinal Hernia",
            "scheduled_start_at": (t0 + timedelta(minutes=30)).isoformat(),
            "scheduled_end_at": (t1 + timedelta(minutes=30)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-rc-{uuid.uuid4()}",
    )
    assert room_conflict.status_code == 409
    assert room_conflict.data["error"]["code"] == "OT_ROOM_TIME_CONFLICT"

    # Surgeon conflict in another OT room rejected 409
    surg_conflict = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "patient_id": str(pat2.id),
            "ot_room_id": str(env["ot_room_2"].id),
            "primary_surgeon_id": str(env["surgeon_profile"].id),
            "procedure_name": "Hernia Repair",
            "preop_diagnosis": "Inguinal Hernia",
            "scheduled_start_at": (t0 + timedelta(minutes=30)).isoformat(),
            "scheduled_end_at": (t1 + timedelta(minutes=30)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-sc-{uuid.uuid4()}",
    )
    assert surg_conflict.status_code == 409
    assert surg_conflict.data["error"]["code"] == "OT_SURGEON_TIME_CONFLICT"

    # Reschedule surgery 1 to ot_room_2 & later slot -> frees ot_room_1 at t0..t1
    new_start = t1 + timedelta(hours=1)
    new_end = new_start + timedelta(hours=2)
    resch_res = surg_client.post(
        f"/api/v1/ot/surgeries/{s1_id}/reschedule/",
        {
            "ot_room_id": str(env["ot_room_2"].id),
            "scheduled_start_at": new_start.isoformat(),
            "scheduled_end_at": new_end.isoformat(),
            "reason": "Equipment calibration in OT-MAJ-01",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-resch-{uuid.uuid4()}",
    )
    assert resch_res.status_code == 200
    assert str(resch_res.data["data"]["ot_room"]) == str(env["ot_room_2"].id)

    # Cancel frees slot completely
    cancel_res = surg_client.post(
        f"/api/v1/ot/surgeries/{s1_id}/cancel/",
        {"reason": "Patient requested postponement"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-can-{uuid.uuid4()}",
    )
    assert cancel_res.status_code == 200
    assert cancel_res.data["data"]["status"] == OtSurgeryStatus.CANCELLED
    assert not has_active_ot_surgery_for_patient(hospital_id=env["hospital"].id, patient_id=pat1.id)


@pytest.mark.django_db
def test_ot_safety_gates_cssd_fail_closed_consent_preop_and_who_checklist():
    env = _setup_ot_env()
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])

    pat = env["mk_patient"]("G01", "Divya", "Sree")
    adm = _create_ipd_admission(env, pat, env["ward_bed_1"])
    PatientAllergy.objects.create(
        patient=pat,
        encounter=adm.encounter,
        substance="Penicillin",
        reaction="Anaphylaxis",
        severity="high",
        status=AllergyStatus.ACTIVE,
        recorded_by=env["opd_doc_user"],
    )

    now = timezone.now()
    s_res = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "admission_id": str(adm.id),
            "ot_room_id": str(env["ot_room_1"].id),
            "primary_surgeon_id": str(env["surgeon_profile"].id),
            "procedure_name": "Laparoscopic Cholecystectomy",
            "preop_diagnosis": "Symptomatic Cholelithiasis",
            "scheduled_start_at": (now + timedelta(hours=1)).isoformat(),
            "scheduled_end_at": (now + timedelta(hours=3)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-g1-{uuid.uuid4()}",
    )
    assert s_res.status_code == 201
    s_id = s_res.data["data"]["id"]

    # An unavailable batch is persisted as a failed validation; it never opens the safety gate.
    no_cssd = nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/verify-sterile-batch/",
        {"batch_number": "STER-100", "instrument_pack_code": "LAP-SET-1"},
        format="json",
    )
    assert no_cssd.status_code == 201
    assert OtSurgery.objects.get(id=s_id).cssd_sterile_verified is False
    failed_cssd = OtSterileBatchValidation.objects.get(surgery_id=s_id, batch_number="STER-100")
    assert failed_cssd.validation_status != "verified"

    # 2. Cannot start surgery when gates incomplete
    early_start = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/start/",
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-early-{uuid.uuid4()}",
    )
    assert early_start.status_code == 409
    assert early_start.data["error"]["code"] == "CONSENT_VERIFICATION_REQUIRED"

    # 3. Withdrawn PatientConsent rejected; granted consent verified
    withdrawn = PatientConsent.objects.create(
        patient=pat,
        consent_type="surgical_procedure",
        consent_status=ConsentStatus.WITHDRAWN,
        withdrawn_at=now,
        withdrawal_reason="Patient changed mind",
    )
    bad_consent = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/verify-consent/",
        {"consent_id": str(withdrawn.id)},
        format="json",
    )
    assert bad_consent.status_code == 409
    assert bad_consent.data["error"]["code"] == "CONSENT_NOT_VALID"

    granted = PatientConsent.objects.create(
        patient=pat,
        consent_type="surgical_procedure",
        consent_status=ConsentStatus.GRANTED,
        valid_until=now + timedelta(days=3),
    )
    ok_consent = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/verify-consent/",
        {"consent_id": str(granted.id)},
        format="json",
    )
    assert ok_consent.status_code == 200
    assert ok_consent.data["data"]["consent_verified"] is True

    # 4. Preop assessment snapshots active EMR allergies & supports unfit deferral
    unfit_preop = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/preop-assessment/",
        {
            "asa_class": AsaClassification.ASA_III,
            "npo_status_confirmed": False,
            "allergy_review_confirmed": True,
            "fitness_status": PreopFitnessStatus.UNFIT_DEFERRED,
            "clinical_notes": "Uncontrolled hypertension",
        },
        format="json",
    )
    assert unfit_preop.status_code == 201
    assert len(unfit_preop.data["data"]["active_allergy_snapshot"]) == 1
    assert OtSurgery.objects.get(id=s_id).status == OtSurgeryStatus.POSTPONED

    fit_preop = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/preop-assessment/",
        {
            "asa_class": AsaClassification.ASA_II,
            "npo_status_confirmed": True,
            "npo_hours": 8,
            "allergy_review_confirmed": True,
            "fitness_status": PreopFitnessStatus.FIT,
            "clinical_notes": "Cleared for laparoscopy",
        },
        format="json",
    )
    assert fit_preop.status_code == 201

    # Restore postponed -> scheduled via reschedule so it can progress
    surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/reschedule/",
        {
            "scheduled_start_at": (now + timedelta(hours=2)).isoformat(),
            "scheduled_end_at": (now + timedelta(hours=4)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-re-{uuid.uuid4()}",
    )

    # Every rejected verification is persisted, leaves clearance false, and blocks start.
    def assert_cssd_rejected(batch_code, pack_code, expected_status):
        response = nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/verify-sterile-batch/",
            {"batch_number": batch_code, "instrument_pack_code": pack_code},
            format="json",
        )
        assert response.status_code == 201, response.data
        validation = OtSterileBatchValidation.objects.get(id=response.data["data"]["id"])
        assert validation.validation_status == expected_status
        surgery = OtSurgery.objects.get(id=s_id)
        assert surgery.cssd_sterile_verified is False
        blocked = surg_client.post(
            f"/api/v1/ot/surgeries/{s_id}/start/",
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ot-cssd-block-{uuid.uuid4()}",
        )
        assert blocked.status_code == 409, blocked.data
        assert blocked.data["error"]["code"] == "STERILE_BATCH_VERIFICATION_REQUIRED"

    # Actual CSSD records prove release, indicators, pack identity, distribution and expiry.
    _create_cssd_release(
        env, batch_code="BATCH-RECALL", package_code="LAP-SET-1-RECALL", now=now,
        status="recalled", expiry=now.date() + timedelta(days=7),
    )
    _create_cssd_release(
        env, batch_code="BATCH-EXP", package_code="LAP-SET-1-EXP", now=now,
        expiry=now.date() - timedelta(days=1),
    )
    _create_cssd_release(
        env, batch_code="BATCH-OK", package_code="LAP-SET-1", now=now,
        expiry=now.date() + timedelta(days=7),
    )
    _create_cssd_release(
        env, batch_code="BATCH-FAIL", package_code="LAP-SET-1-FAIL", now=now,
        expiry=now.date() + timedelta(days=7), chemical_result="fail",
    )
    assert_cssd_rejected("STER-100", "LAP-SET-1", "failed")
    assert_cssd_rejected("BATCH-RECALL", "LAP-SET-1-RECALL", "recalled")
    assert_cssd_rejected("BATCH-EXP", "LAP-SET-1-EXP", "expired")
    assert_cssd_rejected("BATCH-FAIL", "LAP-SET-1-FAIL", "failed")
    ok_sterile = nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/verify-sterile-batch/",
        {"batch_number": "BATCH-OK", "instrument_pack_code": "LAP-SET-1"},
        format="json",
    )
    assert ok_sterile.status_code == 201
    sterile_val_id = ok_sterile.data["data"]["id"]

    # 6. WHO Checklist sequence (Time-Out fails without Sign-In)
    bad_timeout = nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/checklist/",
        {
            "phase": "time_out",
            "team_introduced": True,
            "procedure_site_confirmed": True,
            "antibiotic_prophylaxis_confirmed": True,
            "critical_events_reviewed": True,
            "sterile_validation_id": sterile_val_id,
        },
        format="json",
    )
    assert bad_timeout.status_code == 409
    assert bad_timeout.data["error"]["code"] == "WHO_SIGN_IN_REQUIRED"

    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/checklist/",
            {
                "phase": "sign_in",
                "identity_site_confirmed": True,
                "consent_confirmed": True,
                "allergy_airway_checked": True,
                "anaesthesia_safety_checked": True,
            },
            format="json",
        ).status_code
        == 200
    )
    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/checklist/",
            {
                "phase": "time_out",
                "team_introduced": True,
                "procedure_site_confirmed": True,
                "antibiotic_prophylaxis_confirmed": True,
                "critical_events_reviewed": True,
                "sterile_validation_id": sterile_val_id,
            },
            format="json",
        ).status_code
        == 200
    )

    # Now surgery automatically reached preop_ready and start succeeds -> room IN_USE
    start_res = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/start/",
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-start-{uuid.uuid4()}",
    )
    assert start_res.status_code == 200, start_res.data
    assert start_res.data["data"]["status"] == OtSurgeryStatus.IN_THEATRE
    env["ot_room_1"].refresh_from_db()
    assert env["ot_room_1"].status == OtRoomStatus.IN_USE


def _configure_synthetic_ot_billing_tariffs(env, settings):
    """Supply isolated test-only tariff approval evidence for FR-OT charges."""
    from copy import deepcopy

    from apps.finance.models import FinanceTaxConfiguration

    now = timezone.now()
    FinanceTaxConfiguration.objects.get_or_create(
        hospital=env["hospital"],
        tax_code="SYNTHETIC-TAX",
        defaults={
            "tax_name": "Synthetic test tax",
            "rate_percent": Decimal("0.0000"),
            "effective_from": timezone.localdate() - timedelta(days=365),
            "is_active": True,
            "is_hospital_approved": True,
            "approved_by_id": env["admin_user"].id,
            "approved_at": now,
        },
    )
    policy = deepcopy(settings.BILLING_POLICY)
    tariffs = policy.setdefault(str(env["hospital"].id), {}).setdefault("tariffs", {})
    for service in ServiceCatalog.objects.filter(
        service_code__in=("OT-PROC-APPEND", "OT-CONS-STAPLER")
    ):
        service.tax_code = "SYNTHETIC-TAX"
        service.save(update_fields=["tax_code"])
        for tariff in Tariff.objects.filter(service=service):
            tariff.effective_to = now + timedelta(days=365)
            tariff.save(update_fields=["effective_to"])
            tariffs[str(tariff.pk)] = {
                "approved": True,
                "approval": "SYNTHETIC-TEST-ONLY",
                "version": "test-1",
                "unit": "each",
                "price": str(tariff.unit_price),
                "service": service.service_code,
                "payer": tariff.payer_category,
                "tax_code": service.tax_code,
                "department": str(service.department_id),
            }
    settings.BILLING_POLICY = policy


@pytest.mark.django_db
def test_ot_intraop_consumables_billing_emr_recovery_and_deferred_icu(monkeypatch, settings):
    env = _setup_ot_env()
    _configure_synthetic_ot_billing_tariffs(env, settings)
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    ana_client = env["client_for"](env["ana_user"], env["ana_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])

    pat = env["mk_patient"]("E01", "Ananya", "Rao")
    adm = _create_ipd_admission(env, pat, env["ward_bed_1"])
    now = timezone.now()

    PatientConsent.objects.create(
        patient=pat,
        consent_type="surgical_procedure",
        consent_status=ConsentStatus.GRANTED,
        valid_until=now + timedelta(days=5),
    )
    _create_cssd_release(
        env, batch_code="BATCH-E01", package_code="GEN-SET", now=now,
        expiry=now.date() + timedelta(days=5),
    )

    s_id = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "admission_id": str(adm.id),
            "ot_room_id": str(env["ot_room_1"].id),
            "primary_surgeon_id": str(env["surgeon_profile"].id),
            "anaesthetist_id": str(env["ana_profile"].id),
            "service_code": env["ot_svc"].service_code,
            "procedure_name": "Laparoscopic Appendectomy",
            "preop_diagnosis": "Acute Appendicitis",
            "scheduled_start_at": (now + timedelta(hours=1)).isoformat(),
            "scheduled_end_at": (now + timedelta(hours=3)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-e01-{uuid.uuid4()}",
    ).data["data"]["id"]

    surg_client.post(f"/api/v1/ot/surgeries/{s_id}/verify-consent/", {}, format="json")
    surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/preop-assessment/",
        {
            "asa_class": AsaClassification.ASA_I,
            "npo_status_confirmed": True,
            "allergy_review_confirmed": True,
            "fitness_status": PreopFitnessStatus.FIT,
        },
        format="json",
    )
    nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/verify-sterile-batch/",
        {"batch_number": "BATCH-E01", "instrument_pack_code": "GEN-SET"},
        format="json",
    )
    nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/checklist/",
        {
            "phase": "sign_in",
            "identity_site_confirmed": True,
            "consent_confirmed": True,
            "allergy_airway_checked": True,
            "anaesthesia_safety_checked": True,
        },
        format="json",
    )
    nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/checklist/",
        {
            "phase": "time_out",
            "team_introduced": True,
            "procedure_site_confirmed": True,
            "antibiotic_prophylaxis_confirmed": True,
            "critical_events_reviewed": True,
        },
        format="json",
    )
    assert (
        surg_client.post(
            f"/api/v1/ot/surgeries/{s_id}/start/",
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ot-e01-start-{uuid.uuid4()}",
        ).status_code
        == 200
    )

    # Nurse cannot author anaesthesia or operative note (403)
    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/anaesthesia/",
            {"anaesthesia_type": AnaesthesiaType.GENERAL},
            format="json",
        ).status_code
        == 403
    )
    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/operative-note/",
            {
                "postop_diagnosis": "Acute Appendicitis",
                "procedure_performed": "Appendectomy",
                "operative_findings": "Simple",
            },
            format="json",
        ).status_code
        == 403
    )

    # Doctor records anaesthesia & operative note synced to EMR + IPD
    assert (
        ana_client.post(
            f"/api/v1/ot/surgeries/{s_id}/anaesthesia/",
            {
                "anaesthesia_type": AnaesthesiaType.GENERAL,
                "airway_device": "ETT 7.0",
                "iv_fluids_ml": 1000,
                "estimated_blood_loss_ml": 40,
            },
            format="json",
        ).status_code
        == 201
    )
    assert (
        surg_client.post(
            f"/api/v1/ot/surgeries/{s_id}/operative-note/",
            {
                "postop_diagnosis": "Suppurative Appendicitis",
                "procedure_performed": "Three-port laparoscopic appendectomy",
                "operative_findings": "Swollen appendix without perforation",
                "postop_orders": "IV fluids + analgesia",
            },
            format="json",
        ).status_code
        == 201
    )
    assert ClinicalNote.objects.filter(encounter=adm.encounter, note_type=NoteType.PROGRESS).exists()
    assert AdmissionProgressNote.objects.filter(
        admission=adm, note_type=IpdProgressNoteType.PROCEDURE_NOTE
    ).exists()

    # Fail closed even if a configuration advertises an unposted stock lot.
    no_inv = nurse_client.post(
        f"/api/v1/ot/surgeries/{s_id}/consumables/",
        {"item_code": "ENDO-STAP-60", "lot_number": "LOT-901", "quantity": "2.000"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="ot-unstocked-001",
    )
    assert no_inv.status_code == 424
    assert no_inv.data["error"]["code"] == "INVENTORY_CONTRACT_UNAVAILABLE"

    SystemConfiguration.objects.update_or_create(
        config_key="ot.approved_inventory_contract",
        defaults={
            "config_value": {
                "contract_approved": True,
                "items": {
                    "ENDO-STAP-60": {
                        "item_name": "Endostapler Reload 60mm",
                        "unit_of_measure": "cartridge",
                        "is_active": True,
                        "lots": {"LOT-901": {"available_qty": "5.000"}},
                    }
                },
            },
            "effective_from": now - timedelta(hours=1),
            "effective_to": None,
            "is_active": True,
        },
    )
    from apps.inventory.models import InventoryItem, StockBatch, StockMovement, Store

    def consume(quantity="1.000", service_code=env["imp_svc"].service_code):
        return nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/consumables/",
            {
                "item_code": "ENDO-STAP-60", "lot_number": "LOT-901",
                "quantity": quantity, "service_code": service_code,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ot-issue-{service_code}",
        )

    assert consume().status_code == 424
    store = Store.objects.create(
        hospital=env["hospital"], store_code="OT-01", name="Theatre", store_type="department"
    )
    item = InventoryItem.objects.create(
        item_code="ENDO-STAP-60", item_name="Endostapler Reload 60mm",
        unit_of_measure="cartridge", category="Surgical", reorder_level=0,
    )
    batch = StockBatch.objects.create(
        inventory_item=item, store=store, batch_number="LOT-901", received_at=now,
        unit_cost=Decimal("10"), quantity_on_hand=Decimal("5"),
    )
    movements = StockMovement.objects.filter(stock_batch=batch, source_module="FR-OT")
    assert consume(service_code="MISSING-SERVICE").status_code == 422
    batch.refresh_from_db()
    assert batch.quantity_on_hand == 5 and not movements.exists()
    first = consume()
    assert first.status_code == 201, first.content
    assert consume().data["data"] == first.data["data"]
    assert consume(quantity="2.000").status_code == 409
    batch.refresh_from_db()
    assert batch.quantity_on_hand == 4 and movements.count() == 1

    # Complete requires WHO Sign-Out first
    no_signout = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/complete/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-comp-bad-{uuid.uuid4()}",
    )
    assert no_signout.status_code == 409
    assert no_signout.data["error"]["code"] == "WHO_SIGN_OUT_REQUIRED"

    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/checklist/",
            {
                "phase": "sign_out",
                "procedure_recorded": True,
                "counts_reconciled": True,
                "specimens_labelled": True,
            },
            format="json",
        ).status_code
        == 200
    )

    comp_res = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/complete/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-comp-ok-{uuid.uuid4()}",
    )
    assert comp_res.status_code == 200, comp_res.data
    assert comp_res.data["data"]["status"] == OtSurgeryStatus.RECOVERY
    env["ot_room_1"].refresh_from_db()
    assert env["ot_room_1"].status == OtRoomStatus.CLEANING_REQUIRED
    assert AdmissionChargeRecord.objects.filter(admission=adm).count() == 2
    assert IntegrationOutbox.objects.filter(event_type="billing.charge_requested.v1").count() >= 2
    # Consume both OT-originated inpatient charges through canonical FR-BIL and
    # prove event replay cannot create a duplicate persisted charge.
    from apps.billing.tasks import consume_pending_charge_outbox

    ot_charge_events = list(
        IntegrationOutbox.objects.filter(
            event_type="billing.charge_requested.v1",
            payload__source_module="FR-IPD",
            payload__source_record_id=str(adm.id),
            payload__charge_key__startswith="ot-",
        ).order_by("occurred_at", "id")
    )
    assert len(ot_charge_events) == 2
    for event in ot_charge_events:
        assert consume_pending_charge_outbox(outbox_id=str(event.id))["processed"] == 1
        assert consume_pending_charge_outbox(outbox_id=str(event.id))["processed"] == 0
    ot_billing_charges = BillingChargeRequest.objects.filter(
        source_module="FR-IPD",
        source_record_id=adm.id,
        patient_id=pat.id,
        charge_key__startswith="ot-",
    )
    assert ot_billing_charges.count() == 2
    assert all(charge.tariff_id is not None for charge in ot_billing_charges)

    # PACU monitoring + deferred ICU handoff check + ward discharge
    assert (
        nurse_client.post(
            f"/api/v1/ot/surgeries/{s_id}/recovery/",
            {"aldrete_score": 9, "pain_score": 2, "bleeding_checked": True, "nausea_vomiting_controlled": True},
            format="json",
        ).status_code
        == 200
    )
    deferred_icu = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/recovery/discharge-to-ward/",
        {"disposition": PostopDisposition.HIGH_ACUITY_DEFERRED_ICU},
        format="json",
    )
    assert deferred_icu.status_code == 424
    assert deferred_icu.data["error"]["code"] == "ICU_HANDOFF_DEFERRED"
    assert OtSurgery.objects.get(id=s_id).status == OtSurgeryStatus.RECOVERY

    # Incomplete / unallocated ICU handoff contract response also fails closed 424 without completing surgery
    monkeypatch.setattr(
        "apps.icu.contracts.admit_from_ot_recovery_contract",
        lambda **kwargs: {"icu_stay_id": str(uuid.uuid4()), "bed_id": None},
        raising=False,
    )
    bad_handoff = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/recovery/discharge-to-ward/",
        {"disposition": PostopDisposition.HIGH_ACUITY_DEFERRED_ICU},
        format="json",
    )
    assert bad_handoff.status_code == 424
    assert bad_handoff.data["error"]["code"] == "ICU_HANDOFF_DEFERRED"
    assert OtSurgery.objects.get(id=s_id).status == OtSurgeryStatus.RECOVERY

    monkeypatch.delattr("apps.icu.contracts.admit_from_ot_recovery_contract", raising=False)

    ward_disch = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/recovery/discharge-to-ward/",
        {"disposition": PostopDisposition.WARD_RETURN, "aldrete_score": 10},
        format="json",
    )
    assert ward_disch.status_code == 200
    assert ward_disch.data["data"]["status"] == OtSurgeryStatus.COMPLETED

    # Mark OT room cleaned -> AVAILABLE
    cleaned = nurse_client.post(f"/api/v1/ot/rooms/{env['ot_room_1'].id}/mark-cleaned/", format="json")
    assert cleaned.status_code == 200
    assert cleaned.data["data"]["status"] == OtRoomStatus.AVAILABLE
    assert len(get_ot_surgeries_summary_for_admission(admission_id=adm.id)) == 1

    # Supported atomic ICU handoff contract path on a separate inpatient OT recovery case
    pat_icu = env["mk_patient"]("E02", "Kalyani", "Verma")
    adm_icu = _create_ipd_admission(
        env,
        pat_icu,
        Bed.objects.create(
            hospital=env["hospital"],
            ward=env["ward_bed_1"].ward,
            room=env["ward_bed_1"].room,
            bed_code="SURG-210-3",
            bed_label="Surgical Bed 3",
            bed_type=BedType.STANDARD,
            status=BedStatus.AVAILABLE,
            is_clean=True,
            created_by=env["admin_user"],
        ),
    )
    s_icu = OtSurgery.objects.create(
        surgery_number=f"OT-ICU-{uuid.uuid4().hex[:6].upper()}",
        hospital=env["hospital"],
        patient=pat_icu,
        admission=adm_icu,
        encounter=adm_icu.encounter,
        department=env["ot_dept"],
        ot_room=env["ot_room_2"],
        primary_surgeon=env["surgeon_profile"],
        procedure_name="Emergency Laparotomy",
        preop_diagnosis="Peritonitis",
        scheduled_start_at=now + timedelta(hours=5),
        scheduled_end_at=now + timedelta(hours=7),
        status=OtSurgeryStatus.RECOVERY,
        created_by=env["surgeon_user"],
        updated_by=env["surgeon_user"],
    )
    handoff_calls = []

    def _mock_icu_handoff(**kwargs):
        handoff_calls.append(kwargs["surgery"].id)
        return {
            "icu_stay_id": str(uuid.uuid4()),
            "admission_id": str(kwargs["surgery"].admission_id),
            "bed_id": str(uuid.uuid4()),
        }

    monkeypatch.setattr(
        "apps.icu.contracts.admit_from_ot_recovery_contract",
        _mock_icu_handoff,
        raising=False,
    )
    ok_handoff = surg_client.post(
        f"/api/v1/ot/surgeries/{s_icu.id}/recovery/discharge-to-ward/",
        {"disposition": PostopDisposition.HIGH_ACUITY_DEFERRED_ICU, "aldrete_score": 8},
        format="json",
    )
    assert ok_handoff.status_code == 200
    assert ok_handoff.data["data"]["status"] == OtSurgeryStatus.COMPLETED
    assert handoff_calls == [s_icu.id]


@pytest.mark.django_db
def test_ot_rbac_department_isolation_idempotency_filters_and_realtime_resilience(monkeypatch):
    env = _setup_ot_env()
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    opd_doc_client = env["client_for"](env["opd_doc_user"], env["opd_doc_ot_grant"])
    rec_client = env["client_for"](env["rec_user"], env["rec_ot_grant"])
    bil_client = env["client_for"](env["bil_user"], env["bil_ot_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])

    monkeypatch.setattr(
        "apps.operation_theatre.services.emit_workspace_event",
        Mock(side_effect=RuntimeError("simulated redis failure")),
    )

    pat = env["mk_patient"]("R01", "Vikram", "Joshi")
    now = timezone.now()
    payload = {
        "patient_id": str(pat.id),
        "ot_room_id": str(env["ot_room_1"].id),
        "primary_surgeon_id": str(env["surgeon_profile"].id),
        "service_code": env["ot_svc"].service_code,
        "procedure_name": "Hernioplasty",
        "preop_diagnosis": "Ventral Hernia",
        "scheduled_start_at": (now + timedelta(hours=2)).isoformat(),
        "scheduled_end_at": (now + timedelta(hours=4)).isoformat(),
    }

    assert (
        rec_client.post(
            "/api/v1/ot/surgeries/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-rec-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        bil_client.post(
            "/api/v1/ot/surgeries/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-bil-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        nurse_client.post(
            "/api/v1/ot/surgeries/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-nur-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        opd_doc_client.post(
            "/api/v1/ot/surgeries/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"deny-opd-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    idem = f"ot-idem-{uuid.uuid4()}"
    ok_res = surg_client.post("/api/v1/ot/surgeries/", payload, format="json", HTTP_IDEMPOTENCY_KEY=idem)
    assert ok_res.status_code == 201
    s_id = ok_res.data["data"]["id"]

    replay = surg_client.post("/api/v1/ot/surgeries/", payload, format="json", HTTP_IDEMPOTENCY_KEY=idem)
    assert replay.status_code == 200
    assert str(replay.data["data"]["id"]) == str(s_id)

    mismatch = surg_client.post(
        "/api/v1/ot/surgeries/",
        {**payload, "procedure_name": "Different"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem,
    )
    assert mismatch.status_code == 409

    # OPD doctor isolated from reading OT dept surgery -> 403 + AuditEvent(DENIED)
    assert opd_doc_client.get(f"/api/v1/ot/surgeries/{s_id}/").status_code == 403
    assert AuditEvent.objects.filter(module_code="FR-OT", outcome=AuditOutcome.DENIED).exists()

    # Outpatient / day-care OT charge emits schema-valid billing.charge_requested.v1
    chg_res = bil_client.post(
        f"/api/v1/ot/surgeries/{s_id}/charges/",
        {
            "service_code": env["ot_svc"].service_code,
            "charge_key": "ot-daycare-1",
            "quantity": "1.000",
            "description": "Day-care Hernioplasty",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-chg-{uuid.uuid4()}",
    )
    assert chg_res.status_code == 201
    assert Notification.objects.filter(module_code="FR-OT").exists()

    # Worklist search & filters
    search_res = surg_client.get("/api/v1/ot/surgeries/?status=active&urgency=elective&search=Vikram")
    assert search_res.status_code == 200
    assert len(search_res.data["data"]) == 1


@pytest.mark.django_db(transaction=True)
def test_ot_concurrent_room_booking_and_seed_demo_idempotency(settings):
    env = _setup_ot_env()
    t0 = timezone.now() + timedelta(hours=4)
    t1 = t0 + timedelta(hours=2)
    patients = [env["mk_patient"](f"C{i}", f"Pat{i}", "Concurrent") for i in range(4)]
    clients = [env["client_for"](env["surgeon_user"], env["surgeon_grant"]) for _ in range(4)]
    connections.close_all()

    def _book_slot(idx_pat_client: tuple[int, Patient, APIClient]) -> int:
        idx, pat, client = idx_pat_client
        connections.close_all()
        try:
            res = client.post(
                "/api/v1/ot/surgeries/",
                {
                    "patient_id": str(pat.id),
                    "ot_room_id": str(env["ot_room_1"].id),
                    "primary_surgeon_id": str(env["surgeon_profile"].id),
                    "procedure_name": f"Concurrent Case {idx}",
                    "preop_diagnosis": "Urgent check",
                    "scheduled_start_at": t0.isoformat(),
                    "scheduled_end_at": t1.isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"ot-conc-{idx}-{uuid.uuid4()}",
            )
            return res.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_book_slot, [(i, patients[i], clients[i]) for i in range(4)]))
    connections.close_all()

    assert statuses.count(201) == 1
    assert all(s in (201, 409) for s in statuses)
    assert OtSurgery.objects.filter(ot_room=env["ot_room_1"]).count() == 1

    settings.DEBUG = True
    call_command("seed_demo")
    first_perm_count = Permission.objects.filter(module_code="FR-OT").count()
    first_room_count = OtRoom.objects.count()
    call_command("seed_demo")
    assert first_perm_count == 22
    assert Permission.objects.filter(module_code="FR-OT").count() == first_perm_count
    assert OtRoom.objects.count() == first_room_count


def _create_second_hospital_ot_env(suffix: str = "H2"):
    from apps.administration.models import HospitalProfile

    now = timezone.now()
    hosp2 = HospitalProfile.objects.create(
        hospital_code=f"HOSP-{suffix}",
        hospital_name=f"Second Hospital {suffix}",
        is_active=True,
    )
    dept2 = Department.objects.create(
        hospital=hosp2,
        code=f"OT-{suffix}",
        name=f"OT {suffix}",
        is_clinical=True,
        allows_appointments=False,
        is_active=True,
    )
    ot_ws = Workspace.objects.get(slug="operation-theatre")
    r01 = Role.objects.get(code="R-01")
    r03 = Role.objects.get(code="R-03")
    r04 = Role.objects.get(code="R-04")

    admin2 = User.objects.create(
        username=f"h2.admin.{suffix.lower()}",
        first_name="H2",
        last_name="Admin",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur_a2 = UserRole.objects.create(
        user=admin2, role=r01, department=dept2, is_active=True, valid_from=now, assigned_by=admin2
    )
    g_a2 = WorkspaceGrant.objects.create(
        user_role=ur_a2, workspace=ot_ws, valid_from=now, approved_by=admin2
    )

    doc2_u = User.objects.create(
        username=f"h2.surg.{suffix.lower()}",
        first_name="H2",
        last_name="Surgeon",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur_d2 = UserRole.objects.create(
        user=doc2_u, role=r03, department=dept2, is_active=True, valid_from=now, assigned_by=admin2
    )
    g_d2 = WorkspaceGrant.objects.create(
        user_role=ur_d2, workspace=ot_ws, valid_from=now, approved_by=admin2
    )
    doc2 = DoctorProfile.objects.create(
        user=doc2_u,
        department=dept2,
        registration_number=f"REG-{suffix}",
        consultation_duration_minutes=30,
        consultation_room_label="OT-H2",
        is_available_for_booking=True,
    )

    nurse2_u = User.objects.create(
        username=f"h2.nurse.{suffix.lower()}",
        first_name="H2",
        last_name="Nurse",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur_n2 = UserRole.objects.create(
        user=nurse2_u, role=r04, department=dept2, is_active=True, valid_from=now, assigned_by=admin2
    )
    g_n2 = WorkspaceGrant.objects.create(
        user_role=ur_n2, workspace=ot_ws, valid_from=now, approved_by=admin2
    )
    room2 = OtRoom.objects.create(
        hospital=hosp2,
        department=dept2,
        room_code=f"OT-{suffix}-1",
        name=f"Hospital 2 OT {suffix}",
        room_type=OtRoomType.MAJOR_OT,
        sterile_zone_certified=True,
        status=OtRoomStatus.AVAILABLE,
        created_by=admin2,
        updated_by=admin2,
    )
    return {
        "hospital": hosp2,
        "dept": dept2,
        "admin": admin2,
        "admin_grant": g_a2,
        "doc_user": doc2_u,
        "doc_grant": g_d2,
        "doc_profile": doc2,
        "nurse_user": nurse2_u,
        "nurse_grant": g_n2,
        "room": room2,
    }


@pytest.mark.django_db
def test_ot_hospital_isolation_and_team_member_validation():
    from apps.administration.models import HospitalProfile

    env = _setup_ot_env()
    h2 = _create_second_hospital_ot_env("ISO")
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    opd_client = env["client_for"](env["opd_doc_user"], env["opd_doc_ot_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])
    h2_admin_client = env["client_for"](h2["admin"], h2["admin_grant"])
    h2_doc_client = env["client_for"](h2["doc_user"], h2["doc_grant"])

    # Same hospital GET / PATCH / mark-cleaned obey department isolation cleanly
    assert nurse_client.get(f"/api/v1/ot/rooms/{env['ot_room_1'].id}/").status_code == 200
    assert opd_client.get(f"/api/v1/ot/rooms/{env['ot_room_1'].id}/").status_code == 403
    assert nurse_client.post(f"/api/v1/ot/rooms/{env['ot_room_1'].id}/mark-cleaned/", format="json").status_code == 200

    # Cross-hospital room GET / PATCH / mark-cleaned / availability return safe 404 (no 500 or leak)
    assert h2_admin_client.get(f"/api/v1/ot/rooms/{env['ot_room_1'].id}/").status_code == 404
    assert h2_admin_client.patch(
        f"/api/v1/ot/rooms/{env['ot_room_1'].id}/",
        {"status": OtRoomStatus.OUT_OF_SERVICE, "status_reason": "cross"},
        format="json",
    ).status_code == 404
    assert h2_admin_client.post(
        f"/api/v1/ot/rooms/{env['ot_room_1'].id}/mark-cleaned/", format="json"
    ).status_code == 404
    assert h2_doc_client.get(
        "/api/v1/ot/availability/",
        {
            "start_at": (timezone.now() + timedelta(hours=1)).isoformat(),
            "end_at": (timezone.now() + timedelta(hours=2)).isoformat(),
            "ot_room_id": str(env["ot_room_1"].id),
        },
    ).status_code == 404

    # Deactivate extra hospital so single-hospital team checks remain cleanly scoped
    HospitalProfile.objects.filter(id=h2["hospital"].id).update(is_active=False)

    pat = env["mk_patient"]("TM1", "Neha", "Kapoor")
    now = timezone.now()
    base_payload = {
        "patient_id": str(pat.id),
        "ot_room_id": str(env["ot_room_1"].id),
        "primary_surgeon_id": str(env["surgeon_profile"].id),
        "procedure_name": "Team Validation Surgery",
        "preop_diagnosis": "Test",
        "scheduled_start_at": (now + timedelta(hours=2)).isoformat(),
        "scheduled_end_at": (now + timedelta(hours=3)).isoformat(),
    }

    # Cross-hospital team member rejected (404)
    assert surg_client.post(
        "/api/v1/ot/surgeries/",
        {**base_payload, "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(h2["nurse_user"].id)}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-h2-{uuid.uuid4()}",
    ).status_code == 404

    # Unauthorized role team member (receptionist R-05) rejected (403)
    assert surg_client.post(
        "/api/v1/ot/surgeries/",
        {**base_payload, "team_members": [{"role_in_ot": "ot_technician", "user_id": str(env["rec_user"].id)}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-rec-{uuid.uuid4()}",
    ).status_code == 403

    # Out-of-department doctor team member rejected (403)
    assert surg_client.post(
        "/api/v1/ot/surgeries/",
        {**base_payload, "team_members": [{"role_in_ot": "assistant_surgeon", "user_id": str(env["opd_doc_user"].id)}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-opd-{uuid.uuid4()}",
    ).status_code == 403

    # Inactive team member rejected (403)
    inactive_user = User.objects.create(
        username="ot.inactive.nurse",
        first_name="Inactive",
        last_name="Nurse",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=False,
    )
    assert surg_client.post(
        "/api/v1/ot/surgeries/",
        {**base_payload, "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(inactive_user.id)}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-inact-{uuid.uuid4()}",
    ).status_code == 403

    # Valid same-hospital/department active OT nurse succeeds (201)
    ok = surg_client.post(
        "/api/v1/ot/surgeries/",
        {**base_payload, "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-ok-{uuid.uuid4()}",
    )
    assert ok.status_code == 201


@pytest.mark.django_db(transaction=True)
def test_ot_anaesthetist_team_conflicts_concurrent_reschedule_and_idempotency():
    env = _setup_ot_env()
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    ot_ws = Workspace.objects.get(slug="operation-theatre")
    r03 = Role.objects.get(code="R-03")
    now = timezone.now()

    doc3_u = User.objects.create(
        username="ot.surgeon3",
        first_name="Third",
        last_name="Surgeon",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur3 = UserRole.objects.create(
        user=doc3_u, role=r03, department=env["ot_dept"], is_active=True, valid_from=now, assigned_by=env["admin_user"]
    )
    g3 = WorkspaceGrant.objects.create(user_role=ur3, workspace=ot_ws, valid_from=now, approved_by=env["admin_user"])
    doc3_prof = DoctorProfile.objects.create(
        user=doc3_u, department=env["ot_dept"], registration_number="OT-DOC-3", is_available_for_booking=True
    )
    doc3_client = env["client_for"](doc3_u, g3)

    t0 = now + timedelta(hours=10)
    t1 = t0 + timedelta(hours=2)
    pat1 = env["mk_patient"]("C10", "Priya", "Nair")
    pat2 = env["mk_patient"]("C11", "Karthik", "Menon")

    idem1 = f"ana-idem-{uuid.uuid4()}"
    p1 = {
        "patient_id": str(pat1.id),
        "ot_room_id": str(env["ot_room_1"].id),
        "primary_surgeon_id": str(env["surgeon_profile"].id),
        "anaesthetist_id": str(env["ana_profile"].id),
        "urgency": OtUrgency.ELECTIVE,
        "procedure_name": "Anaesthetist Case 1",
        "preop_diagnosis": "Test Dx",
        "scheduled_start_at": t0.isoformat(),
        "scheduled_end_at": t1.isoformat(),
        "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}],
    }
    res1 = surg_client.post("/api/v1/ot/surgeries/", p1, format="json", HTTP_IDEMPOTENCY_KEY=idem1)
    assert res1.status_code == 201
    s1_id = res1.data["data"]["id"]

    # Idempotency: exact replay returns 200; changed optional field (urgency/notes) with same key -> 409
    assert surg_client.post("/api/v1/ot/surgeries/", p1, format="json", HTTP_IDEMPOTENCY_KEY=idem1).status_code == 200
    assert surg_client.post(
        "/api/v1/ot/surgeries/", {**p1, "urgency": OtUrgency.URGENT}, format="json", HTTP_IDEMPOTENCY_KEY=idem1
    ).status_code == 409

    # Anaesthetist conflict in second OT room -> 409
    ana_conf = doc3_client.post(
        "/api/v1/ot/surgeries/",
        {
            "patient_id": str(pat2.id),
            "ot_room_id": str(env["ot_room_2"].id),
            "primary_surgeon_id": str(doc3_prof.id),
            "anaesthetist_id": str(env["ana_profile"].id),
            "procedure_name": "Anaesthetist Conflict",
            "preop_diagnosis": "Test Dx",
            "scheduled_start_at": (t0 + timedelta(minutes=30)).isoformat(),
            "scheduled_end_at": (t1 + timedelta(minutes=30)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ana-conf-{uuid.uuid4()}",
    )
    assert ana_conf.status_code == 409
    assert ana_conf.data["error"]["code"] == "OT_ANAESTHETIST_TIME_CONFLICT"

    # Team-member conflict (ot.nurse already booked on s1) -> 409
    tm_conf = doc3_client.post(
        "/api/v1/ot/surgeries/",
        {
            "patient_id": str(pat2.id),
            "ot_room_id": str(env["ot_room_2"].id),
            "primary_surgeon_id": str(doc3_prof.id),
            "procedure_name": "Nurse Conflict",
            "preop_diagnosis": "Test Dx",
            "scheduled_start_at": (t0 + timedelta(minutes=30)).isoformat(),
            "scheduled_end_at": (t1 + timedelta(minutes=30)).isoformat(),
            "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tm-conf-{uuid.uuid4()}",
    )
    assert tm_conf.status_code == 409
    assert tm_conf.data["error"]["code"] == "OT_TEAM_MEMBER_TIME_CONFLICT"

    # Non-overlapping window succeeds cleanly
    t2 = t1 + timedelta(minutes=15)
    t3 = t2 + timedelta(hours=1)
    non_ov = doc3_client.post(
        "/api/v1/ot/surgeries/",
        {
            "patient_id": str(pat2.id),
            "ot_room_id": str(env["ot_room_2"].id),
            "primary_surgeon_id": str(doc3_prof.id),
            "anaesthetist_id": str(env["ana_profile"].id),
            "procedure_name": "Non-overlapping Case",
            "preop_diagnosis": "Test Dx",
            "scheduled_start_at": t2.isoformat(),
            "scheduled_end_at": t3.isoformat(),
            "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"non-ov-{uuid.uuid4()}",
    )
    assert non_ov.status_code == 201
    s2_id = non_ov.data["data"]["id"]

    # Rescheduling s2 onto s1's window fails due to anaesthetist/team conflict (409)
    assert doc3_client.post(
        f"/api/v1/ot/surgeries/{s2_id}/reschedule/",
        {"scheduled_start_at": t0.isoformat(), "scheduled_end_at": t1.isoformat()},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"re-conf-{uuid.uuid4()}",
    ).status_code == 409

    # Cancelling s1 releases anaesthetist and team -> reschedule succeeds
    assert surg_client.post(
        f"/api/v1/ot/surgeries/{s1_id}/cancel/",
        {"reason": "Cancelled"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"can-s1-{uuid.uuid4()}",
    ).status_code == 200
    assert doc3_client.post(
        f"/api/v1/ot/surgeries/{s2_id}/reschedule/",
        {"scheduled_start_at": t0.isoformat(), "scheduled_end_at": t1.isoformat()},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"re-ok-{uuid.uuid4()}",
    ).status_code == 200


@pytest.mark.django_db
def test_ot_hospital_context_resolution_zero_one_multi_hospital():
    from apps.administration.models import HospitalProfile

    env = _setup_ot_env()
    admin_client = env["client_for"](env["admin_user"], env["admin_grant"])
    # 1 active hospital: department-null admin succeeds (200)
    assert admin_client.get("/api/v1/ot/rooms/").status_code == 200

    # Multiple active hospitals: department-null admin fails closed (403), while dept-bound user succeeds
    h2 = _create_second_hospital_ot_env("MULTI")
    assert admin_client.get("/api/v1/ot/rooms/").status_code == 403
    h2_admin_client = env["client_for"](h2["admin"], h2["admin_grant"])
    h2_rooms = h2_admin_client.get("/api/v1/ot/rooms/")
    assert h2_rooms.status_code == 200
    assert [r["room_code"] for r in h2_rooms.data["data"]] == [h2["room"].room_code]

    # Zero active hospitals: fails closed (409)
    HospitalProfile.objects.update(is_active=False)
    assert admin_client.get("/api/v1/ot/rooms/").status_code == 409


@pytest.mark.django_db
def test_ot_utilization_reporting_and_reassignment_lifecycle():
    env = _setup_ot_env()
    surg_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])
    rec_client = env["client_for"](env["rec_user"], env["rec_ot_grant"])
    opd_client = env["client_for"](env["opd_doc_user"], env["opd_doc_ot_grant"])

    # Empty utilization report returns 0s without PII
    empty_rpt = surg_client.get("/api/v1/ot/utilization/")
    assert empty_rpt.status_code == 200
    assert empty_rpt.data["data"]["summary"]["total_surgeries"] == 0
    assert empty_rpt.data["data"]["summary"]["utilization_rate_percent"] is None

    # Invalid date range rejected 400; unauthorized role R-05 rejected 403
    assert surg_client.get("/api/v1/ot/utilization/?date_from=2026-12-20&date_to=2026-12-10").status_code == 400
    assert rec_client.get("/api/v1/ot/utilization/").status_code == 403

    now = timezone.now()
    pat1 = env["mk_patient"]("U01", "Asha", "Devi")
    adm1 = _create_ipd_admission(env, pat1, env["ward_bed_1"])

    # Scheduled surgery -> record_anaesthesia blocked in SCHEDULED state (409)
    s_res = surg_client.post(
        "/api/v1/ot/surgeries/",
        {
            "admission_id": str(adm1.id),
            "ot_room_id": str(env["ot_room_1"].id),
            "primary_surgeon_id": str(env["surgeon_profile"].id),
            "procedure_name": "Reassign & Utilization Test",
            "preop_diagnosis": "Dx",
            "scheduled_start_at": (now + timedelta(hours=1)).isoformat(),
            "scheduled_end_at": (now + timedelta(hours=3)).isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ot-u1-{uuid.uuid4()}",
    )
    assert s_res.status_code == 201
    s_id = s_res.data["data"]["id"]

    assert surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/anaesthesia/",
        {"anaesthesia_type": AnaesthesiaType.GENERAL},
        format="json",
    ).status_code == 409

    # Reassign anaesthetist & team member in SCHEDULED state -> audited + idempotent
    re_idem = f"ot-reas-{uuid.uuid4()}"
    re_res = surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/reassign/",
        {
            "anaesthetist_id": str(env["ana_profile"].id),
            "team_members": [{"role_in_ot": "scrub_nurse", "user_id": str(env["ot_nurse_user"].id)}],
            "reason": "Assign dedicated OT anaesthetist & scrub nurse",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=re_idem,
    )
    assert re_res.status_code == 200
    assert str(re_res.data["data"]["anaesthetist"]) == str(env["ana_profile"].id)
    assert AuditEvent.objects.filter(action="ot.surgery_reassigned", module_code="FR-OT").exists()
    assert opd_client.get("/api/v1/ot/utilization/?ot_room_id=" + str(env["ot_room_1"].id)).status_code == 403

    # Create a completed surgery with actual timestamps + a cancelled surgery and verify utilization math
    OtSurgery.objects.create(
        surgery_number="OT-UTIL-COMP",
        hospital=env["hospital"],
        patient=pat1,
        encounter=adm1.encounter,
        department=env["ot_dept"],
        ot_room=env["ot_room_2"],
        primary_surgeon=env["surgeon_profile"],
        procedure_name="Completed Proc",
        preop_diagnosis="Dx",
        scheduled_start_at=now - timedelta(hours=4),
        scheduled_end_at=now - timedelta(hours=2),
        actual_start_at=now - timedelta(hours=4),
        actual_end_at=now - timedelta(hours=2, minutes=30),
        status=OtSurgeryStatus.COMPLETED,
        created_by=env["surgeon_user"],
        updated_by=env["surgeon_user"],
    )
    OtSurgery.objects.create(
        surgery_number="OT-UTIL-CANC",
        hospital=env["hospital"],
        patient=pat1,
        encounter=adm1.encounter,
        department=env["ot_dept"],
        ot_room=env["ot_room_2"],
        primary_surgeon=env["surgeon_profile"],
        procedure_name="Cancelled Proc",
        preop_diagnosis="Dx",
        scheduled_start_at=now + timedelta(hours=5),
        scheduled_end_at=now + timedelta(hours=6),
        status=OtSurgeryStatus.CANCELLED,
        cancellation_reason="Test cancel",
        created_by=env["surgeon_user"],
        updated_by=env["surgeon_user"],
    )

    rpt = surg_client.get("/api/v1/ot/utilization/")
    assert rpt.status_code == 200
    summary = rpt.data["data"]["summary"]
    assert summary["total_surgeries"] == 3
    assert summary["completed_count"] == 1
    assert summary["cancelled_count"] == 1
    assert summary["total_scheduled_minutes"] == 240
    assert summary["total_actual_theatre_minutes"] == 90
    assert summary["utilization_rate_percent"] == 37.5
    assert "patient" not in str(rpt.data["data"]).lower()

    # Duplicate completion and post-completion reassignment are both blocked (409)
    assert OtSterileBatchValidation.__name__ == "OtSterileBatchValidation"
    assert surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/complete/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"comp-dup-{uuid.uuid4()}",
    ).status_code == 409
    OtSurgery.objects.filter(id=s_id).update(status=OtSurgeryStatus.COMPLETED)
    assert surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/complete/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"comp-dup2-{uuid.uuid4()}",
    ).status_code == 409
    assert surg_client.post(
        f"/api/v1/ot/surgeries/{s_id}/reassign/",
        {"anaesthetist_id": None, "reason": "Too late"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"re-late-{uuid.uuid4()}",
    ).status_code == 409
    assert nurse_client.get("/api/v1/ot/utilization/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_ot_room_status_history_lifecycle_concurrency_and_duration_math():
    env = _setup_ot_env()
    admin_client = env["client_for"](env["admin_user"], env["admin_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])
    opd_client = env["client_for"](env["opd_doc_user"], env["opd_doc_ot_grant"])

    # 1. Room creation records initial room_created transition (previous_status=None -> available)
    created = admin_client.post(
        "/api/v1/ot/rooms/",
        {
            "department_id": str(env["ot_dept"].id),
            "room_code": "OT-HIST-01",
            "name": "History Audited OT",
            "room_type": OtRoomType.MAJOR_OT,
            "sterile_zone_certified": True,
        },
        format="json",
    )
    assert created.status_code == 201
    room_id = created.data["data"]["id"]
    assert OtRoomStatusHistory.objects.filter(ot_room_id=room_id).count() == 1
    first_hist = OtRoomStatusHistory.objects.get(ot_room_id=room_id)
    assert first_hist.previous_status is None
    assert first_hist.new_status == OtRoomStatus.AVAILABLE
    assert first_hist.source_action == "room_created"

    # 2. Missing status_reason for out_of_service fails 400; valid transition + idempotent replay avoids duplicates
    assert admin_client.patch(
        f"/api/v1/ot/rooms/{room_id}/",
        {"status": OtRoomStatus.OUT_OF_SERVICE, "status_reason": "  "},
        format="json",
    ).status_code == 400

    patch_key = f"room-oos-{uuid.uuid4()}"
    for _ in range(2):
        oos = admin_client.patch(
            f"/api/v1/ot/rooms/{room_id}/",
            {"status": OtRoomStatus.OUT_OF_SERVICE, "status_reason": "HEPA filter service"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=patch_key,
        )
        assert oos.status_code == 200
        assert oos.data["data"]["status"] == OtRoomStatus.OUT_OF_SERVICE
    assert OtRoomStatusHistory.objects.filter(ot_room_id=room_id).count() == 2

    # 3. Mark cleaned records room_cleaned transition; idempotent replay creates no extra row
    clean_key = f"room-clean-{uuid.uuid4()}"
    for _ in range(2):
        cleaned = nurse_client.post(
            f"/api/v1/ot/rooms/{room_id}/mark-cleaned/",
            format="json",
            HTTP_IDEMPOTENCY_KEY=clean_key,
        )
        assert cleaned.status_code == 200
        assert cleaned.data["data"]["status"] == OtRoomStatus.AVAILABLE
    assert OtRoomStatusHistory.objects.filter(ot_room_id=room_id).count() == 3

    # Non-deletable POL-11 enforcement
    with pytest.raises(PermissionError):
        first_hist.delete()
    with pytest.raises(PermissionError):
        OtRoomStatusHistory.objects.filter(id=first_hist.id).delete()

    # 4. Concurrent room PATCH updates serialize cleanly without 500 or partial state
    def _flip_room(idx: int):
        connections.close_all()
        c = env["client_for"](env["admin_user"], env["admin_grant"])
        st = OtRoomStatus.CLEANING_REQUIRED if idx % 2 == 0 else OtRoomStatus.OUT_OF_SERVICE
        r = c.patch(
            f"/api/v1/ot/rooms/{room_id}/",
            {"status": st, "status_reason": f"Concurrent check {idx}"},
            format="json",
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(_flip_room, [1, 2]))
    assert all(sc in (200, 409) for sc in statuses)
    assert nurse_client.post(f"/api/v1/ot/rooms/{room_id}/mark-cleaned/", format="json").status_code == 200

    # 5. Room history endpoints: pagination, filters, department & hospital isolation
    hist_page1 = nurse_client.get(f"/api/v1/ot/rooms/{room_id}/history/?page=1&page_size=2")
    assert hist_page1.status_code == 200
    assert len(hist_page1.data["data"]) == 2
    assert hist_page1.data["meta"]["pagination"]["count"] >= 4
    assert hist_page1.data["meta"]["pagination"]["next"] is not None

    assert nurse_client.get(f"/api/v1/ot/rooms/{room_id}/history/?status=bad_status").status_code == 400
    assert nurse_client.get(
        f"/api/v1/ot/rooms/{room_id}/history/?date_from=2026-12-10&date_to=2026-12-01"
    ).status_code == 400
    assert opd_client.get(f"/api/v1/ot/rooms/{room_id}/history/").status_code == 403
    assert admin_client.get(f"/api/v1/ot/room-history/?ot_room_id={room_id}").status_code == 200

    h2 = _create_second_hospital_ot_env("HIST")
    h2_client = env["client_for"](h2["admin"], h2["admin_grant"])
    assert h2_client.get(f"/api/v1/ot/rooms/{room_id}/history/").status_code == 404

    # 6. Historical duration & coverage math without fabrication:
    # Rebuild exact timeline on OT-HIST-01 inside a past 120-minute window [base, base+120m):
    # - 30 min available, 45 min in_use, 15 min cleaning_required, 30 min available => 120m complete!
    OtRoomStatusHistory._meta.base_manager.filter(ot_room_id=room_id).delete()
    target_day = (timezone.now() - timedelta(days=2)).date()
    tz = timezone.get_current_timezone()
    day_start = timezone.make_aware(datetime.combine(target_day, time.min), tz)
    room_obj = OtRoom.objects.get(id=room_id)
    OtRoom.objects.filter(id=room_id).update(created_at=day_start)

    # Window for single day target_day = 1440 mins total:
    # Create transitions at +0m (available), +30m (in_use), +75m (cleaning_required), +90m (available)
    OtRoomStatusHistory.objects.create(
        ot_room=room_obj,
        hospital=env["hospital"],
        previous_status=None,
        new_status=OtRoomStatus.AVAILABLE,
        source_action="room_created",
        reason="Day start baseline",
        changed_by=env["admin_user"],
        recorded_at=day_start,
    )
    OtRoomStatusHistory.objects.create(
        ot_room=room_obj,
        hospital=env["hospital"],
        previous_status=OtRoomStatus.AVAILABLE,
        new_status=OtRoomStatus.IN_USE,
        source_action="surgery_started",
        reason="Case started",
        changed_by=env["surgeon_user"],
        recorded_at=day_start + timedelta(minutes=30),
    )
    OtRoomStatusHistory.objects.create(
        ot_room=room_obj,
        hospital=env["hospital"],
        previous_status=OtRoomStatus.IN_USE,
        new_status=OtRoomStatus.CLEANING_REQUIRED,
        source_action="surgery_completed",
        reason="Turnover cleaning",
        changed_by=env["surgeon_user"],
        recorded_at=day_start + timedelta(minutes=75),
    )
    OtRoomStatusHistory.objects.create(
        ot_room=room_obj,
        hospital=env["hospital"],
        previous_status=OtRoomStatus.CLEANING_REQUIRED,
        new_status=OtRoomStatus.AVAILABLE,
        source_action="room_cleaned",
        reason="Terminal clean",
        changed_by=env["ot_nurse_user"],
        recorded_at=day_start + timedelta(minutes=90),
    )

    rpt_complete = nurse_client.get(
        f"/api/v1/ot/utilization/?ot_room_id={room_id}&date_from={target_day.isoformat()}&date_to={target_day.isoformat()}"
    )
    assert rpt_complete.status_code == 200
    comp_row = rpt_complete.data["data"]["rooms"][0]
    assert comp_row["history_coverage_status"] == "complete"
    assert comp_row["unrecorded_minutes"] == 0.0
    assert comp_row["verified_occupied_minutes"] == 45.0
    assert comp_row["verified_cleaning_minutes"] == 15.0
    assert comp_row["verified_available_minutes"] == 1380.0
    assert comp_row["verified_out_of_service_minutes"] == 0.0
    assert comp_row["history_utilization_rate_percent"] == round((45.0 / 1425.0) * 100.0, 2)

    # Pre-history gap on ot_room_1 (no history for that window -> "unavailable", zero fabricated time)
    rpt_unavail = nurse_client.get(
        f"/api/v1/ot/utilization/?ot_room_id={env['ot_room_1'].id}&date_from={target_day.isoformat()}&date_to={target_day.isoformat()}"
    )
    assert rpt_unavail.status_code == 200
    unavail_row = rpt_unavail.data["data"]["rooms"][0]
    assert unavail_row["history_coverage_status"] == "unavailable"
    assert unavail_row["verified_available_minutes"] == 0.0
    assert unavail_row["verified_occupied_minutes"] == 0.0
    assert unavail_row["unrecorded_minutes"] == 1440.0
    assert unavail_row["history_utilization_rate_percent"] is None

    # Partial history: create a room without initial baseline on target_day and add one transition at +600m
    OtRoomStatusHistory.objects.create(
        ot_room=env["ot_room_1"],
        hospital=env["hospital"],
        previous_status=OtRoomStatus.AVAILABLE,
        new_status=OtRoomStatus.OUT_OF_SERVICE,
        source_action="room_updated",
        reason="Midday maintenance",
        changed_by=env["admin_user"],
        recorded_at=day_start + timedelta(minutes=600),
    )
    rpt_partial = nurse_client.get(
        f"/api/v1/ot/utilization/?ot_room_id={env['ot_room_1'].id}&date_from={target_day.isoformat()}&date_to={target_day.isoformat()}"
    )
    assert rpt_partial.status_code == 200
    part_row = rpt_partial.data["data"]["rooms"][0]
    assert part_row["history_coverage_status"] == "partial"
    assert part_row["unrecorded_minutes"] == 600.0
    assert part_row["verified_out_of_service_minutes"] == 840.0
    assert part_row["verified_available_minutes"] == 0.0


@pytest.mark.django_db
def test_ot_portal_permission_resolves_department_scope_for_r03_and_r04():
    env = _setup_ot_env()
    now = timezone.now()
    RolePermission.objects.filter(
        role__code__in=["R-03", "R-04"],
        permission__module_code="FR-OT",
        scope_type=ScopeType.HOSPITAL,
    ).delete()
    for role_code, resource, action in [
        ("R-03", "surgery", PermissionAction.VIEW),
        ("R-03", "room", PermissionAction.VIEW),
        ("R-04", "room", PermissionAction.VIEW),
        ("R-04", "surgery", PermissionAction.VIEW),
    ]:
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-OT",
            resource_code=resource,
            action=action,
        )
        RolePermission.objects.get_or_create(
            role=Role.objects.get(code=role_code),
            permission=perm,
            scope_type=ScopeType.DEPARTMENT,
        )

    surgeon_client = env["client_for"](env["surgeon_user"], env["surgeon_grant"])
    nurse_client = env["client_for"](env["ot_nurse_user"], env["ot_nurse_grant"])
    assert surgeon_client.get("/api/v1/ot/surgeries/").status_code == 200
    assert surgeon_client.get("/api/v1/ot/rooms/").status_code == 200
    assert nurse_client.get("/api/v1/ot/rooms/").status_code == 200
    assert nurse_client.get("/api/v1/ot/surgeries/").status_code == 200

    # Department-less R-04 binding must fail closed under ScopeType.DEPARTMENT
    deptless_ur = UserRole.objects.create(
        user=env["ot_nurse_user"],
        role=Role.objects.get(code="R-04"),
        department=None,
        assigned_by=env["admin_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    deptless_grant = WorkspaceGrant.objects.create(
        user_role=deptless_ur,
        workspace=env["ot_ws"],
        approved_by=env["admin_user"],
        valid_from=now - timedelta(days=1),
    )
    assert env["client_for"](env["ot_nurse_user"], deptless_grant).get("/api/v1/ot/rooms/").status_code == 403
