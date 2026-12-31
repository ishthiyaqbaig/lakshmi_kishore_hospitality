import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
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
    HospitalProfile,
    ServiceCatalog,
    Tariff,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.beds.contracts import consume_housekeeping_cleaning_completed_event
from apps.beds.models import (
    Bed,
    BedAllocationStatus,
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
from apps.emr.models import ClinicalNote, NoteStatus, NoteType
from apps.housekeeping.models import (
    AreaType as HskAreaType,
)
from apps.housekeeping.models import (
    BedCleaningStatus,
    CleaningCategory,
    CleaningTask,
    TaskStatus,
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
from apps.integration.models import InboxStatus, IntegrationInbox, IntegrationOutbox
from apps.ipd.contracts import (
    consume_insurance_preauth_updated_event,
    get_active_admission_for_patient,
    post_external_inpatient_charge,
    validate_admission_for_specialty_handoff,
)
from apps.ipd.models import (
    ACTIVE_ADMISSION_STATUSES,
    Admission,
    AdmissionCategory,
    AdmissionChargeRecord,
    AdmissionProgressNote,
    AdmissionSource,
    AdmissionStatus,
    AdmissionTeamMember,
    AdmissionTeamRole,
    DischargeSummary,
    DischargeType,
    InpatientOrder,
    InpatientOrderCategory,
    InpatientOrderPriority,
    InpatientOrderStatus,
    InsurancePreauthStatus,
    IpdChargeType,
    IpdProgressNoteType,
)
from apps.notifications.models import Notification
from apps.opd.models import (
    AdmissionRecommendationStatus,
    AdmissionType,
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
    OpdAdmissionRecommendation,
    PreferredWardType,
)


def _grant_ipd_permissions():
    perm_specs = [
        ("admission", PermissionAction.VIEW),
        ("admission", PermissionAction.CREATE),
        ("admission", PermissionAction.UPDATE),
        ("admission", PermissionAction.TRANSFER),
        ("admission", PermissionAction.RELEASE),
        ("progress_note", PermissionAction.CREATE),
        ("order", PermissionAction.CREATE),
        ("order", PermissionAction.UPDATE),
        ("charge", PermissionAction.CREATE),
    ]
    perms = {}
    for res, act in perm_specs:
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-IPD",
            resource_code=res,
            action=act,
            defaults={"description": f"FR-IPD {res}:{act}"},
        )
        perms[(res, act)] = perm

    matrix = {
        "R-01": (ScopeType.HOSPITAL, list(perm_specs)),
        "R-02": (ScopeType.HOSPITAL, [("admission", PermissionAction.VIEW)]),
        "R-03": (ScopeType.DEPARTMENT, list(perm_specs)),
        "R-04": (
            ScopeType.DEPARTMENT,
            [
                ("admission", PermissionAction.VIEW),
                ("admission", PermissionAction.TRANSFER),
                ("progress_note", PermissionAction.CREATE),
                ("order", PermissionAction.UPDATE),
                ("charge", PermissionAction.CREATE),
            ],
        ),
        "R-05": (
            ScopeType.HOSPITAL,
            [
                ("admission", PermissionAction.VIEW),
                ("admission", PermissionAction.CREATE),
            ],
        ),
        "R-10": (ScopeType.HOSPITAL, [("admission", PermissionAction.VIEW)]),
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


def _configure_synthetic_billing_tariffs(env, settings):
    """Supply isolated test-only approval evidence for the two fixture services."""
    from copy import deepcopy

    from apps.finance.models import FinanceTaxConfiguration

    FinanceTaxConfiguration.objects.create(
        hospital=env["hospital"], tax_code="SYNTHETIC-TAX",
        tax_name="Synthetic test tax", rate_percent=Decimal("0.0000"),
        effective_from=timezone.localdate() - timedelta(days=365),
        is_active=True, is_hospital_approved=True,
        approved_by_id=env["admin_user"].id, approved_at=timezone.now(),
    )
    policy = deepcopy(settings.BILLING_POLICY)
    tariffs = policy.setdefault(str(env["hospital"].id), {}).setdefault("tariffs", {})
    for service in (env["bed_svc"], env["proc_svc"]):
        service.tax_code = "SYNTHETIC-TAX"
        service.save(update_fields=["tax_code"])
        for tariff in Tariff.objects.filter(service=service):
            tariff.effective_to = timezone.now() + timedelta(days=365)
            tariff.save(update_fields=["effective_to"])
            tariffs[str(tariff.pk)] = {
                "approved": True, "approval": "SYNTHETIC-TEST-ONLY",
                "version": "test-1", "unit": "each", "price": str(tariff.unit_price),
                "service": service.service_code, "payer": tariff.payer_category,
                "tax_code": service.tax_code, "department": str(service.department_id),
            }
    settings.BILLING_POLICY = policy


def _seed_ipd_sequences():
    for doc_type, prefix in (
        ("ENCOUNTER", "ENC"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("IPD_PROGRESS_NOTE", "IPDN"),
        ("IPD_ORDER", "IPDO"),
        ("IPD_DISCHARGE_SUMMARY", "DSUM"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )


def _setup_ipd_env():
    fx = seed_appointment_fixtures()
    _grant_ipd_permissions()
    _seed_ipd_sequences()
    now = timezone.now()
    hospital = fx["hospital"]
    fixture_admin = fx["rec_grant"].approved_by
    bil_dept = fx["bil_grant"].user_role.department

    ipd_ws, _ = Workspace.objects.get_or_create(
        slug="ipd",
        defaults={
            "portal_index": 7,
            "name": "IPD & Nursing Wards",
            "audience": "Doctors & nurses",
            "accent_hex": "#2563EB",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    admin_ws, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": 1,
            "name": "Administration",
            "audience": "Admins",
            "accent_hex": "#1B4F72",
            "requires_grant": True,
            "is_enabled": True,
        },
    )

    r01 = Role.objects.get(code="R-01")
    r04 = Role.objects.get(code="R-04")
    r10 = Role.objects.get(code="R-10")

    def _mk_user(username: str, role_obj: Role, dept, ws: Workspace):
        user, _ = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": "IPD",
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

    admin_user, admin_grant = _mk_user("ipd.admin", r01, None, admin_ws)
    nurse_user, nurse_grant = _mk_user("ipd.nurse.gen", r04, fx["opd_dept"], ipd_ws)
    bil_ipd_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["bil_grant"].user_role,
        workspace=ipd_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    # Grant existing doctors & receptionist IPD workspace access for integrated flows
    doc1_ipd_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc1_grant"].user_role,
        workspace=ipd_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    doc2_ipd_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc2_grant"].user_role,
        workspace=ipd_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    rec_ipd_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["rec_grant"].user_role,
        workspace=ipd_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    # Services & tariffs (no hardcoded tariffs)
    bed_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="BED-GEN-DAILY",
        defaults={
            "name": "General Ward Daily Bed Charge",
            "service_category": "BED",
            "department": fx["opd_dept"],
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=bed_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("1500.00"),
            "effective_from": now - timedelta(days=1),
            "is_active": True,
        },
    )
    proc_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="IPD-PROC-IV",
        defaults={
            "name": "Inpatient IV Cannulation & Fluids",
            "service_category": "PROCEDURE",
            "department": fx["opd_dept"],
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=proc_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("450.00"),
            "effective_from": now - timedelta(days=1),
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=proc_svc,
        payer_category="PMJAY",
        defaults={
            "unit_price": Decimal("325.00"),
            "effective_from": now - timedelta(days=1),
            "is_active": True,
        },
    )

    ward_gen = Ward.objects.create(
        hospital=hospital,
        department=fx["opd_dept"],
        code="IPD-W-GEN",
        name="IPD General Ward",
        ward_type=WardType.GENERAL,
        floor_label="2F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    ward_card = Ward.objects.create(
        hospital=hospital,
        department=fx["cardio_dept"],
        code="IPD-W-CARD",
        name="Cardiology Ward",
        ward_type=WardType.ICU,
        floor_label="3F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    room_gen = Room.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room_number="IPD-201",
        room_type=RoomType.GENERAL_BAY,
        floor_label="2F",
        bed_capacity=6,
        is_isolation_room=False,
        created_by=admin_user,
    )
    room_card = Room.objects.create(
        hospital=hospital,
        ward=ward_card,
        room_number="CARD-301",
        room_type=RoomType.ICU_BAY,
        floor_label="3F",
        bed_capacity=2,
        is_isolation_room=False,
        created_by=admin_user,
    )
    bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="IPD-BED-01",
        bed_label="IPD Bed 01",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        daily_charge_service=bed_svc,
        created_by=admin_user,
    )
    bed_2 = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="IPD-BED-02",
        bed_label="IPD Bed 02",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        daily_charge_service=bed_svc,
        created_by=admin_user,
    )
    bed_3 = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="IPD-BED-03",
        bed_label="IPD Bed 03",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    bed_4 = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="IPD-BED-04",
        bed_label="IPD Bed 04",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    bed_dirty = Bed.objects.create(
        hospital=hospital,
        ward=ward_gen,
        room=room_gen,
        bed_code="IPD-BED-DIRTY",
        bed_label="IPD Dirty Bed",
        bed_type=BedType.STANDARD,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        created_by=admin_user,
    )
    bed_card = Bed.objects.create(
        hospital=hospital,
        ward=ward_card,
        room=room_card,
        bed_code="CARD-BED-01",
        bed_label="Cardio Bed 01",
        bed_type=BedType.ICU_VENTILATOR,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )

    admin_client = APIClient()
    _attach_session(admin_client, admin_user, admin_grant)
    doc_client = APIClient()
    _attach_session(doc_client, fx["doc_user_1"], doc1_ipd_grant)
    doc2_client = APIClient()
    _attach_session(doc2_client, fx["doc_user_2"], doc2_ipd_grant)
    nurse_client = APIClient()
    _attach_session(nurse_client, nurse_user, nurse_grant)
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], rec_ipd_grant)
    bil_client = APIClient()
    _attach_session(bil_client, fx["bil_user"], bil_ipd_grant)

    opd_enc = Encounter.objects.create(
        encounter_number=f"ENC-2026-{uuid.uuid4().hex[:6].upper()}",
        patient=fx["patient_1"],
        department=fx["opd_dept"],
        doctor=fx["doc_profile_1"],
        consultation_service=fx["svc_gen"],
        consultation_service_code=fx["svc_gen"].service_code,
        consultation_service_name=fx["svc_gen"].name,
        consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.CAPTURED,
        consultation_service_snapshot_at=now,
        status=EncounterStatus.IN_PROGRESS,
        started_at=now,
        created_by=fx["doc_user_1"],
    )
    adm_rec = OpdAdmissionRecommendation.objects.create(
        recommendation_number=f"ADMREC-2026-{uuid.uuid4().hex[:6].upper()}",
        encounter=opd_enc,
        patient=fx["patient_1"],
        recommended_by_doctor=fx["doc_profile_1"],
        originating_department=fx["opd_dept"],
        recommended_department=fx["opd_dept"],
        preferred_ward_type=PreferredWardType.GENERAL,
        admission_type=AdmissionType.URGENT,
        provisional_diagnosis="Community acquired pneumonia",
        clinical_indication="Requires inpatient IV antibiotics and oxygen monitoring",
        created_by=fx["doc_user_1"],
    )

    return {
        **fx,
        "ipd_ws": ipd_ws,
        "bil_dept": bil_dept,
        "admin_user": admin_user,
        "nurse_user": nurse_user,
        "admin_client": admin_client,
        "doc_client": doc_client,
        "doc2_client": doc2_client,
        "nurse_client": nurse_client,
        "rec_client": rec_client,
        "bil_client": bil_client,
        "bed_svc": bed_svc,
        "proc_svc": proc_svc,
        "ward_gen": ward_gen,
        "ward_card": ward_card,
        "bed_1": bed_1,
        "bed_2": bed_2,
        "bed_3": bed_3,
        "bed_4": bed_4,
        "bed_dirty": bed_dirty,
        "bed_card": bed_card,
        "opd_enc": opd_enc,
        "adm_rec": adm_rec,
        "r10": r10,
    }


@pytest.mark.django_db
def test_ipd_models_non_deletable_and_db_constraints():
    env = _setup_ipd_env()
    now = timezone.now()

    # Active admission missing both bed and approved exception violates ck_ipd_admission_bed_or_exception
    with pytest.raises(IntegrityError), transaction.atomic():
        Admission.objects.create(
            admission_number="IPD-2026-BAD001",
            hospital=env["hospital"],
            patient=env["patient_1"],
            encounter=env["opd_enc"],
            department=env["opd_dept"],
            admitting_doctor=env["doc_profile_1"],
            attending_doctor=env["doc_profile_1"],
            provisional_diagnosis="Observation",
            status=AdmissionStatus.ADMITTED,
            created_by=env["doc_user_1"],
        )

    adm = Admission.objects.create(
        admission_number="IPD-2026-000001",
        hospital=env["hospital"],
        patient=env["patient_1"],
        encounter=env["opd_enc"],
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        bed_exception_approved=True,
        bed_exception_reason="ER stabilization holding bay",
        bed_exception_approved_by=env["doc_user_1"],
        provisional_diagnosis="Pneumonia",
        status=AdmissionStatus.ADMITTED,
        created_by=env["doc_user_1"],
    )

    # Duplicate active admission for same patient blocked by uq_ipd_single_active_admission_per_patient
    with pytest.raises(IntegrityError), transaction.atomic():
        Admission.objects.create(
            admission_number="IPD-2026-000002",
            hospital=env["hospital"],
            patient=env["patient_1"],
            encounter=env["opd_enc"],
            department=env["opd_dept"],
            admitting_doctor=env["doc_profile_1"],
            attending_doctor=env["doc_profile_1"],
            bed_exception_approved=True,
            bed_exception_reason="Duplicate test",
            bed_exception_approved_by=env["doc_user_1"],
            provisional_diagnosis="Duplicate",
            status=AdmissionStatus.ADMITTED,
            created_by=env["doc_user_1"],
        )

    team = AdmissionTeamMember.objects.create(
        admission=adm,
        role_in_team=AdmissionTeamRole.PRIMARY_DOCTOR,
        doctor_profile=env["doc_profile_1"],
        user=env["doc_user_1"],
        is_primary=True,
        assigned_by=env["doc_user_1"],
    )
    note = AdmissionProgressNote.objects.create(
        note_number="IPDN-2026-000001",
        admission=adm,
        patient=env["patient_1"],
        encounter=env["opd_enc"],
        assessment="Afebrile, vitals stable",
        author=env["doc_user_1"],
    )
    order = InpatientOrder.objects.create(
        order_number="IPDO-2026-000001",
        admission=adm,
        patient=env["patient_1"],
        encounter=env["opd_enc"],
        department=env["opd_dept"],
        order_category=InpatientOrderCategory.NURSING_TASK,
        priority=InpatientOrderPriority.ROUTINE,
        title="6-hourly temperature chart",
        ordered_by=env["doc_user_1"],
    )
    today = timezone.localdate()
    chg = AdmissionChargeRecord.objects.create(
        admission=adm,
        patient=env["patient_1"],
        charge_type=IpdChargeType.BED_DAILY,
        charge_date=today,
        charge_key=f"ipd-bed:{today.isoformat()}",
        service=env["bed_svc"],
        service_code=env["bed_svc"].service_code,
        description="Daily bed charge",
        outbox_event_id=uuid.uuid4(),
        ordered_by=env["doc_user_1"],
        created_by=env["doc_user_1"],
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        AdmissionChargeRecord.objects.create(
            admission=adm,
            patient=env["patient_1"],
            charge_type=IpdChargeType.BED_DAILY,
            charge_date=today,
            charge_key=f"ipd-bed:{today.isoformat()}",
            service=env["bed_svc"],
            service_code=env["bed_svc"].service_code,
            description="Duplicate bed charge",
            outbox_event_id=uuid.uuid4(),
            ordered_by=env["doc_user_1"],
            created_by=env["doc_user_1"],
        )

    dsum = DischargeSummary.objects.create(
        summary_number="DSUM-2026-000001",
        admission=adm,
        patient=env["patient_1"],
        encounter=env["opd_enc"],
        discharge_type=DischargeType.ROUTINE,
        final_diagnosis="Resolved pneumonia",
        hospital_course="Completed IV therapy",
        approved_by=env["doc_user_1"],
        approved_at=now,
        created_by=env["doc_user_1"],
    )

    for obj in (adm, team, note, order, chg, dsum):
        with pytest.raises(PermissionError):
            obj.delete()
    with pytest.raises(PermissionError):
        Admission.objects.filter(id=adm.id).delete()


@pytest.mark.django_db
def test_ipd_recommendation_inbox_is_scoped_and_ack_is_separate_from_admission():
    env = _setup_ipd_env()
    client = env["rec_client"]

    inbox = client.get("/api/v1/ipd/recommendations/?page_size=50")
    assert inbox.status_code == 200, inbox.data
    item = inbox.json()["data"][0]
    assert item["recommendation_number"] == env["adm_rec"].recommendation_number
    assert item["patient_name"] == env["patient_1"].full_name
    assert item["originating_doctor"] == env["doc_profile_1"].display_name
    assert item["clinical_department"] == env["opd_dept"].name
    assert item["status"] == AdmissionRecommendationStatus.RECOMMENDED
    assert not Admission.objects.filter(patient=env["patient_1"]).exists()

    ack_key = f"inbox-ack-{uuid.uuid4().hex}"
    ack = client.post(
        f"/api/v1/ipd/recommendations/{env['adm_rec'].id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=ack_key,
    )
    assert ack.status_code == 200
    env["adm_rec"].refresh_from_db()
    assert env["adm_rec"].status == AdmissionRecommendationStatus.IPD_ACKNOWLEDGED
    assert not Admission.objects.filter(patient=env["patient_1"]).exists()

    opd_doctor_client = APIClient()
    _attach_session(opd_doctor_client, env["doc_user_1"], env["doc1_grant"])
    encounter_view_permission, _ = Permission.objects.get_or_create(
        module_code="FR-OPD",
        resource_code="encounter",
        action=PermissionAction.VIEW,
    )
    RolePermission.objects.get_or_create(
        role=env["doc1_grant"].user_role.role,
        permission=encounter_view_permission,
        scope_type=ScopeType.DEPARTMENT,
    )
    doctor_view = opd_doctor_client.get(
        f"/api/v1/opd/encounters/{env['opd_enc'].id}/admission-recommendation/"
    )
    assert doctor_view.status_code == 200, doctor_view.data
    assert doctor_view.json()["data"][0]["id"] == str(env["adm_rec"].id)
    assert doctor_view.json()["data"][0]["status"] == AdmissionRecommendationStatus.IPD_ACKNOWLEDGED
    other_doctor = APIClient()
    _attach_session(other_doctor, env["doc_user_2"], env["doc2_grant"])
    assert other_doctor.get(
        f"/api/v1/opd/encounters/{env['opd_enc'].id}/admission-recommendation/"
    ).status_code == 403

    replay = client.post(
        f"/api/v1/ipd/recommendations/{env['adm_rec'].id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=ack_key,
    )
    assert replay.status_code == 200
    assert replay.json()["data"] == ack.json()["data"]
    assert not Admission.objects.filter(patient=env["patient_1"]).exists()


@pytest.mark.django_db
def test_ipd_recommendation_inbox_and_ack_reject_unauthorized_and_cross_hospital_access():
    env = _setup_ipd_env()

    anonymous = APIClient()
    assert anonymous.get("/api/v1/ipd/recommendations/?page_size=50").status_code in (401, 403)
    assert anonymous.post(
        f"/api/v1/ipd/recommendations/{env['adm_rec'].id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"anon-{uuid.uuid4().hex}",
    ).status_code in (401, 403)

    # A department-scoped IPD user from another hospital cannot see or acknowledge
    # a recommendation belonging to this hospital.
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"IPD-OTHER-{uuid.uuid4().hex[:6]}",
        hospital_name="Other Synthetic Hospital",
    )
    other_dept = Department.objects.create(
        hospital=other_hospital,
        code=f"IPD-OTHER-DEPT-{uuid.uuid4().hex[:6]}",
        name="Other Synthetic Clinical Department",
        is_clinical=True,
        is_active=True,
    )
    other_user = User.objects.create_user(
        username=f"ipd.other.{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Other",
        last_name="Hospital IPD",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    other_ur = UserRole.objects.create(
        user=other_user,
        role=Role.objects.get(code="R-03"),
        department=other_dept,
        is_active=True,
        valid_from=timezone.now(),
        assigned_by=env["admin_user"],
    )
    other_grant = WorkspaceGrant.objects.create(
        user_role=other_ur,
        workspace=env["ipd_ws"],
        valid_from=timezone.now(),
        approved_by=env["admin_user"],
    )
    other_client = APIClient()
    _attach_session(other_client, other_user, other_grant)

    other_inbox = other_client.get("/api/v1/ipd/recommendations/?page_size=50")
    assert other_inbox.status_code == 200
    assert other_inbox.json()["data"] == []
    other_ack = other_client.post(
        f"/api/v1/ipd/recommendations/{env['adm_rec'].id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"other-hospital-{uuid.uuid4().hex}",
    )
    assert other_ack.status_code in (403, 404)
    env["adm_rec"].refresh_from_db()
    assert env["adm_rec"].status == AdmissionRecommendationStatus.RECOMMENDED
    assert not Admission.objects.filter(patient=env["patient_1"]).exists()


@pytest.mark.django_db
def test_opd_recommendation_to_admission_bed_enforcement_and_rbac():
    env = _setup_ipd_env()
    doc_client = env["doc_client"]
    rec_client = env["rec_client"]
    nurse_client = env["nurse_client"]

    # Acknowledge pending OPD recommendation
    ack = rec_client.post(
        f"/api/v1/ipd/recommendations/{env['adm_rec'].id}/acknowledge/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ack-{uuid.uuid4().hex}",
    )
    assert ack.status_code == 200
    assert ack.json()["data"]["status"] == AdmissionRecommendationStatus.IPD_ACKNOWLEDGED

    # Nurse R-04 denied creating admission
    deny_nurse = nurse_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
            "bed_id": str(env["bed_1"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dn-{uuid.uuid4().hex}",
    )
    assert deny_nurse.status_code == 403

    # Missing bed and missing exception fails 409 BED_REQUIRED_FOR_ADMISSION
    no_bed = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"nb-{uuid.uuid4().hex}",
    )
    assert no_bed.status_code == 409
    assert no_bed.json()["error"]["code"] == "BED_REQUIRED_FOR_ADMISSION"

    # Reception R-05 cannot grant bed exception (only R-01/R-03)
    deny_rec_exc = rec_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
            "bed_exception_approved": True,
            "bed_exception_reason": "Attempting non-clinical exception",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"re-{uuid.uuid4().hex}",
    )
    assert deny_rec_exc.status_code == 403

    # Unclean bed rejected cleanly & rolls back admission creation
    dirty_try = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
            "bed_id": str(env["bed_dirty"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"drt-{uuid.uuid4().hex}",
    )
    assert dirty_try.status_code == 409
    assert dirty_try.json()["error"]["code"] == "BED_UNCLEAN"
    assert Admission.objects.count() == 0
    env["adm_rec"].refresh_from_db()
    assert env["adm_rec"].status == AdmissionRecommendationStatus.IPD_ACKNOWLEDGED

    # Valid admission with clean bed succeeds atomically
    admit_res = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
            "bed_id": str(env["bed_1"].id),
            "admission_category": AdmissionCategory.MEDICAL,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"adm-{uuid.uuid4().hex}",
    )
    assert admit_res.status_code == 201
    adm_data = admit_res.json()["data"]
    assert adm_data["status"] == AdmissionStatus.ADMITTED
    assert adm_data["current_bed_id"] == str(env["bed_1"].id)
    assert len(adm_data["team_members"]) == 1

    env["adm_rec"].refresh_from_db()
    assert env["adm_rec"].status == AdmissionRecommendationStatus.ADMITTED
    env["bed_1"].refresh_from_db()
    assert env["bed_1"].status == BedStatus.OCCUPIED
    assert IntegrationOutbox.objects.filter(event_type="ipd.admission_changed.v1").exists()
    assert Notification.objects.filter(event_type="ipd.admitted").exists()

    # Duplicate active admission for same patient rejected 409
    dup_adm = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.DIRECT_INPATIENT,
            "patient_id": str(env["patient_1"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_2"].id),
            "provisional_diagnosis": "Duplicate admission test",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dup-{uuid.uuid4().hex}",
    )
    assert dup_adm.status_code == 409
    assert dup_adm.json()["error"]["code"] == "DUPLICATE_ACTIVE_ADMISSION"

    # Merged patient rejected 409 PATIENT_MERGED
    merged_try = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.EMERGENCY_REFERRAL,
            "er_referral_reference": "ER-2026-771",
            "patient_id": str(env["merged_patient"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_2"].id),
            "provisional_diagnosis": "Merged identity check",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mrg-{uuid.uuid4().hex}",
    )
    assert merged_try.status_code == 409
    assert merged_try.json()["error"]["code"] == "PATIENT_MERGED"


@pytest.mark.django_db
def test_atomic_ipd_bed_transfer_progress_notes_orders_and_emr_sync():
    env = _setup_ipd_env()
    doc_client = env["doc_client"]
    nurse_client = env["nurse_client"]
    doc2_client = env["doc2_client"]

    # Admit patient_2 via ER referral with clean bed_1
    adm_res = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.EMERGENCY_REFERRAL,
            "er_referral_reference": "ER-REF-9001",
            "patient_id": str(env["patient_2"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_1"].id),
            "provisional_diagnosis": "Acute gastroenteritis",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"er-{uuid.uuid4().hex}",
    )
    assert adm_res.status_code == 201
    adm_id = adm_res.json()["data"]["id"]
    enc_id = adm_res.json()["data"]["encounter_id"]

    # Cross-department doctor (Cardiology) cannot access or transfer OPD-GEN admission
    xdept = doc2_client.get(f"/api/v1/ipd/admissions/{adm_id}/")
    assert xdept.status_code == 403
    assert AuditEvent.objects.filter(
        module_code="FR-IPD", action="auth.permission_denied"
    ).exists()

    # Assign primary nurse to treating team
    team_res = doc_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/team/",
        data={
            "role_in_team": AdmissionTeamRole.PRIMARY_NURSE,
            "user_id": str(env["nurse_user"].id),
            "notes": "Morning shift ward nurse",
        },
        format="json",
    )
    assert team_res.status_code == 201

    # Transfer to dirty bed rolls back atomically
    bad_trf = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/transfer-bed/",
        data={"to_bed_id": str(env["bed_dirty"].id), "reason": "Move closer to desk"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"bt-{uuid.uuid4().hex}",
    )
    assert bad_trf.status_code == 409
    env["bed_1"].refresh_from_db()
    assert env["bed_1"].status == BedStatus.OCCUPIED

    # Valid atomic transfer bed_1 -> bed_2 moves bed_1 to cleaning_required
    good_trf = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/transfer-bed/",
        data={"to_bed_id": str(env["bed_2"].id), "reason": "Closer nursing observation"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"gt-{uuid.uuid4().hex}",
    )
    assert good_trf.status_code == 200
    assert good_trf.json()["data"]["current_bed_id"] == str(env["bed_2"].id)
    env["bed_1"].refresh_from_db()
    env["bed_2"].refresh_from_db()
    assert env["bed_1"].status == BedStatus.CLEANING_REQUIRED
    assert env["bed_1"].is_clean is False
    assert env["bed_2"].status == BedStatus.OCCUPIED

    # Doctor ward round note syncs cleanly to EMR ClinicalNote(PROGRESS, FINAL)
    note_res = doc_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/progress-notes/",
        data={
            "note_type": IpdProgressNoteType.ROUND_NOTE,
            "subjective": "Tolerating oral sips",
            "objective": "BP 118/76 mmHg, afebrile",
            "assessment": "Hydration improving",
            "plan": "Continue IV fluids and review morning electrolytes",
            "sync_to_emr": True,
        },
        format="json",
    )
    assert note_res.status_code == 201
    emr_note_id = note_res.json()["data"]["emr_clinical_note_id"]
    assert ClinicalNote.objects.filter(
        id=emr_note_id,
        encounter_id=enc_id,
        note_type=NoteType.PROGRESS,
        note_status=NoteStatus.FINAL,
    ).exists()

    for category in ("laboratory", "radiology", "medication"):
        rejected = doc_client.post(
            f"/api/v1/ipd/admissions/{adm_id}/orders/",
            {"order_category": category, "title": "Missing clinical link",
             "post_charge": True, "service_code": env["proc_svc"].service_code},
            format="json",
        )
        assert rejected.status_code == 424, rejected.content
        assert not InpatientOrder.objects.filter(admission_id=adm_id).exists()
        assert not AdmissionChargeRecord.objects.filter(admission_id=adm_id).exists()

    from apps.administration.models import Department
    from apps.laboratory.models import LabTest, LabTestCategory
    from apps.laboratory.services import cancel_lab_order, create_lab_order

    hospital = env["hospital"]
    clinician = env["doc_user_1"]
    lab = Department.objects.create(hospital=hospital, code="IPD-LAB", name="Laboratory")
    category = LabTestCategory.objects.create(
        hospital=hospital, code="WARD", name="Ward", created_by=clinician
    )
    test = LabTest.objects.create(
        hospital=hospital, category=category, test_code="WARD-01", test_name="Ward test",
        sample_type="Serum", created_by=clinician, service=env["proc_svc"],
    )
    diagnostic, _ = create_lab_order(
        hospital_id=hospital.id, actor=clinician, patient_id=env["patient_2"].id,
        encounter_id=uuid.UUID(enc_id), ordering_department_id=env["opd_dept"].id,
        lab_department_id=lab.id, test_ids=[test.id], idempotency_key="ipd-diagnostic",
    )
    orders_url = f"/api/v1/ipd/admissions/{adm_id}/orders/"
    link = {"order_category": "laboratory", "title": "Ward test",
            "linked_resource_id": str(diagnostic.pk)}
    linked = doc_client.post(orders_url, link, format="json")
    assert linked.status_code == 201, linked.content
    assert linked.data["data"]["fulfillment_status"] == diagnostic.status
    assert doc_client.post(orders_url, link, format="json").status_code == 409
    cancel_lab_order(diagnostic, actor=clinician, reason="Withdrawn")
    assert doc_client.get(orders_url).json()["data"][0]["fulfillment_status"] == "cancelled"

    # Place inpatient OT/Nursing order and advance status
    ord_res = doc_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/orders/",
        data={
            "order_category": InpatientOrderCategory.NURSING_TASK,
            "priority": InpatientOrderPriority.URGENT,
            "title": "IV Fluid Maintenance & Input-Output Chart",
            "instructions": "Record hourly urine output",
            "service_code": env["proc_svc"].service_code,
            "post_charge": True,
        },
        format="json",
    )
    assert ord_res.status_code == 201
    order_id = ord_res.json()["data"]["id"]
    upd_ord = nurse_client.patch(
        f"/api/v1/ipd/orders/{order_id}/",
        data={"status": InpatientOrderStatus.COMPLETED},
        format="json",
    )
    assert upd_ord.status_code == 200
    assert upd_ord.json()["data"]["status"] == InpatientOrderStatus.COMPLETED


@pytest.mark.django_db
def test_daily_bed_charges_idempotency_and_billing_consumer_integration(settings):
    env = _setup_ipd_env()
    _configure_synthetic_billing_tariffs(env, settings)
    doc_client = env["doc_client"]
    nurse_client = env["nurse_client"]

    # Admit patient on bed_3 (which has NO daily_charge_service configured)
    adm_res = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.DIRECT_INPATIENT,
            "patient_id": str(env["patient_2"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_3"].id),
            "provisional_diagnosis": "Uncontrolled hypertension",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"adm-b3-{uuid.uuid4().hex}",
    )
    assert adm_res.status_code == 201
    adm_id = adm_res.json()["data"]["id"]

    # Without bed daily_charge_service or explicit service_code -> fail closed 422
    no_svc = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/daily-bed-charge/",
        data={"charge_date": "2026-12-11"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"nsvc-{uuid.uuid4().hex}",
    )
    assert no_svc.status_code == 422
    assert no_svc.json()["error"]["code"] == "SERVICE_NOT_CONFIGURED"

    # Transfer to bed_1 (with BED-GEN-DAILY tariff = 1500.00 INR)
    assert (
        nurse_client.post(
            f"/api/v1/ipd/admissions/{adm_id}/transfer-bed/",
            data={"to_bed_id": str(env["bed_1"].id), "reason": "Move to standard tariff bed"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"t-b1-{uuid.uuid4().hex}",
        ).status_code
        == 200
    )

    idem_key = f"chg-{uuid.uuid4().hex}"
    chg1 = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/daily-bed-charge/",
        data={"charge_date": "2026-12-11"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert chg1.status_code == 201
    outbox_id = chg1.json()["data"]["outbox_event_id"]

    # Replay with exact Idempotency-Key returns 200 idempotently
    replay = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/daily-bed-charge/",
        data={"charge_date": "2026-12-11"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == chg1.json()["data"]["id"]

    # Different Idempotency-Key for same admission + charge_date strictly blocked 409
    dup = nurse_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/daily-bed-charge/",
        data={"charge_date": "2026-12-11"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dup-chg-{uuid.uuid4().hex}",
    )
    assert dup.status_code == 409
    assert AdmissionChargeRecord.objects.filter(admission_id=adm_id).count() == 1

    # Verify FR-BIL consumer ingests IPD billing.charge_requested.v1 with authoritative tariff
    outbox_row = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1",
        payload__event_id=outbox_id,
    )
    bil_res = consume_billing_charge_requested_event(outbox_row.payload)
    assert bil_res.status == "processed"
    assert BillingChargeRequest.objects.filter(
        admission_id=adm_id,
        source_module="FR-IPD",
        unit_price=Decimal("1500.00"),
    ).exists()


@pytest.mark.django_db
def test_authorized_discharge_pdf_emr_bridge_and_bed_cleaning_cycle():
    env = _setup_ipd_env()
    doc_client = env["doc_client"]
    nurse_client = env["nurse_client"]
    rec_client = env["rec_client"]

    adm_res = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.OPD_RECOMMENDATION,
            "admission_recommendation_id": str(env["adm_rec"].id),
            "bed_id": str(env["bed_1"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dis-adm-{uuid.uuid4().hex}",
    )
    assert adm_res.status_code == 201
    adm_id = adm_res.json()["data"]["id"]
    enc_id = adm_res.json()["data"]["encounter_id"]

    # Pre-discharge draft PDF renders with watermark
    draft_pdf = nurse_client.get(f"/api/v1/ipd/admissions/{adm_id}/discharge-summary/pdf/")
    assert draft_pdf.status_code == 200
    assert draft_pdf["Content-Type"] == "application/pdf"
    assert draft_pdf.content.startswith(b"%PDF-")

    # Nurse & Reception denied initiating or completing discharge (R-01 / R-03 only)
    assert (
        nurse_client.post(
            f"/api/v1/ipd/admissions/{adm_id}/initiate-discharge/",
            data={},
            format="json",
        ).status_code
        == 403
    )
    assert (
        nurse_client.post(
            f"/api/v1/ipd/admissions/{adm_id}/discharge/",
            data={
                "discharge_type": DischargeType.ROUTINE,
                "final_diagnosis": "Resolved pneumonia",
                "hospital_course": "Recovered cleanly",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"nd-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )
    assert (
        rec_client.post(
            f"/api/v1/ipd/admissions/{adm_id}/discharge/",
            data={
                "discharge_type": DischargeType.ROUTINE,
                "final_diagnosis": "Resolved pneumonia",
                "hospital_course": "Recovered cleanly",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rd-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # Doctor initiates and completes discharge -> bed enters cleaning_required (unclean)
    init_res = doc_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/initiate-discharge/",
        data={"discharge_notes": "Final vitals stable for morning discharge"},
        format="json",
    )
    assert init_res.status_code == 200
    assert init_res.json()["data"]["status"] == AdmissionStatus.DISCHARGE_INITIATED

    dis_res = doc_client.post(
        f"/api/v1/ipd/admissions/{adm_id}/discharge/",
        data={
            "discharge_type": DischargeType.ROUTINE,
            "final_diagnosis": "Resolved community acquired pneumonia",
            "hospital_course": "5-day inpatient IV antibiotics and supportive oxygenation",
            "discharge_medications_note": "Oral Amoxicillin-Clavulanate 5 days",
            "follow_up_instructions": "OPD review after 7 days",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dis-{uuid.uuid4().hex}",
    )
    assert dis_res.status_code == 200
    dis_data = dis_res.json()["data"]
    assert dis_data["status"] == AdmissionStatus.DISCHARGED
    assert dis_data["current_bed_id"] is None
    assert dis_data["discharge_summary"]["summary_number"].startswith("DSUM-")

    # EMR ClinicalNote(DISCHARGE, FINAL) and Encounter completion verified
    assert ClinicalNote.objects.filter(
        encounter_id=enc_id, note_type=NoteType.DISCHARGE, note_status=NoteStatus.FINAL
    ).exists()
    env["opd_enc"].refresh_from_db()
    assert env["opd_enc"].status == EncounterStatus.COMPLETED

    # Bed is now cleaning_required (unclean) and cannot be allocated until FR-HSK completes cleaning
    env["bed_1"].refresh_from_db()
    assert env["bed_1"].status == BedStatus.CLEANING_REQUIRED
    assert env["bed_1"].is_clean is False
    assert IntegrationOutbox.objects.filter(event_type="ipd.discharge_completed.v1").exists()
    assert IntegrationOutbox.objects.filter(event_type="bed.cleaning_requested.v1").exists()
    assert (
        env["bed_1"]
        .allocations.filter(allocation_status=BedAllocationStatus.RELEASED)
        .exists()
    )

    re_adm_dirty = doc_client.post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.DIRECT_INPATIENT,
            "patient_id": str(env["patient_2"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_1"].id),
            "provisional_diagnosis": "Observe",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rd2-{uuid.uuid4().hex}",
    )
    assert re_adm_dirty.status_code == 409

    # Complete FR-HSK cleaning -> bed_1 becomes clean available again -> patient_2 can admit
    verified_at = timezone.now()
    cleaning_request_event_id = uuid.uuid4()
    env["bed_1"].cleaning_request_event_id = cleaning_request_event_id
    env["bed_1"].save(update_fields=["cleaning_request_event_id"])
    hsk_category, _ = CleaningCategory.objects.get_or_create(
        code="IPD-BED-CLEANING-TEST", defaults={"name": "Bed cleaning"}
    )
    hsk_task = CleaningTask.objects.create(
        task_code=f"HSK-{uuid.uuid4().hex[:12]}",
        category=hsk_category,
        department=env["bed_1"].ward.department,
        area_type=HskAreaType.BED,
        location_label=env["bed_1"].bed_code,
        external_bed_id=env["bed_1"].id,
        source_event_id=str(cleaning_request_event_id),
        scheduled_at=verified_at,
        status=TaskStatus.VERIFIED,
        bed_readiness_status=BedCleaningStatus.CLEANING_VERIFIED,
        verified_at=verified_at,
        verified_by_id=env["nurse_user"].id,
        created_by_id=env["nurse_user"].id,
        updated_by_id=env["nurse_user"].id,
    )
    hsk_res = consume_housekeeping_cleaning_completed_event(
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "hsk.bed_cleaning_completed.v1",
            "source_module": "FR-HSK",
            "cleaning_task_id": str(hsk_task.id),
            "cleaning_request_event_id": str(cleaning_request_event_id),
            "bed_id": str(env["bed_1"].id),
            "verified_at": verified_at.isoformat(),
        },
        actor_user=env["nurse_user"],
    )
    assert hsk_res["outcome"] == "processed"
    env["bed_1"].refresh_from_db()
    assert env["bed_1"].status == BedStatus.AVAILABLE
    assert env["bed_1"].is_clean is True

    # Finalized discharge PDF renders cleanly
    final_pdf = doc_client.get(f"/api/v1/ipd/admissions/{adm_id}/discharge-summary/pdf/?download=1")
    assert final_pdf.status_code == 200
    assert final_pdf["Content-Type"] == "application/pdf"
    assert final_pdf.content.startswith(b"%PDF-")


@pytest.mark.django_db(transaction=True)
def test_concurrent_admission_and_daily_charge_concurrency_safety():
    env = _setup_ipd_env()
    bed_ids = [env["bed_1"].id, env["bed_2"].id, env["bed_3"].id, env["bed_4"].id]

    def _admit_attempt(bed_uuid: uuid.UUID):
        try:
            client = APIClient()
            grant = WorkspaceGrant.objects.filter(
                user_role__user=env["doc_user_1"],
                workspace=env["ipd_ws"],
                revoked_at__isnull=True,
            ).first()
            _attach_session(client, env["doc_user_1"], grant)
            res = client.post(
                "/api/v1/ipd/admissions/",
                data={
                    "admission_source": AdmissionSource.DIRECT_INPATIENT,
                    "patient_id": str(env["patient_2"].id),
                    "department_id": str(env["opd_dept"].id),
                    "attending_doctor_id": str(env["doc_profile_1"].id),
                    "bed_id": str(bed_uuid),
                    "provisional_diagnosis": "Concurrent admission race check",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"cc-adm-{uuid.uuid4().hex}",
            )
            return res.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        adm_statuses = list(pool.map(_admit_attempt, bed_ids))

    assert adm_statuses.count(201) == 1
    assert adm_statuses.count(409) == 3
    adm = Admission.objects.get(patient=env["patient_2"], status__in=list(ACTIVE_ADMISSION_STATUSES))

    # Concurrent daily bed charges for the same date -> strictly 1 succeeds
    if adm.current_bed_id != env["bed_1"].id:
        env["nurse_client"].post(
            f"/api/v1/ipd/admissions/{adm.id}/transfer-bed/",
            data={"to_bed_id": str(env["bed_1"].id), "reason": "Move to bed with daily tariff"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"cc-trf-{uuid.uuid4().hex}",
        )

    def _charge_attempt(idx: int):
        try:
            client = APIClient()
            grant = WorkspaceGrant.objects.filter(
                user_role__user=env["nurse_user"],
                workspace=env["ipd_ws"],
                revoked_at__isnull=True,
            ).first()
            _attach_session(client, env["nurse_user"], grant)
            res = client.post(
                f"/api/v1/ipd/admissions/{adm.id}/daily-bed-charge/",
                data={"charge_date": "2026-12-11"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"cc-chg-{idx}-{uuid.uuid4().hex}",
            )
            return res.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        chg_statuses = list(pool.map(_charge_attempt, range(4)))

    assert chg_statuses.count(201) == 1
    assert chg_statuses.count(409) == 3
    assert AdmissionChargeRecord.objects.filter(admission=adm).count() == 1


@pytest.mark.django_db
def test_specialty_contracts_insurance_inbox_and_zero_phi_realtime(
    monkeypatch, django_capture_on_commit_callbacks, settings
):
    env = _setup_ipd_env()
    _configure_synthetic_billing_tariffs(env, settings)
    layer = Mock()
    layer.group_send = AsyncMock()
    monkeypatch.setattr("apps.common.realtime.get_channel_layer", lambda: layer)

    with django_capture_on_commit_callbacks(execute=True):
        adm_res = env["doc_client"].post(
            "/api/v1/ipd/admissions/",
            data={
                "admission_source": AdmissionSource.OPD_RECOMMENDATION,
                "admission_recommendation_id": str(env["adm_rec"].id),
                "bed_id": str(env["bed_1"].id),
                "insurance_payer_category": "PMJAY",
                "insurance_preauth_reference": "PREAUTH-7788",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"sp-{uuid.uuid4().hex}",
        )
    assert adm_res.status_code == 201
    adm_id = uuid.UUID(adm_res.json()["data"]["id"])

    # Verify zero-PHI realtime payload emitted with event_id
    rt_events = [
        call.args[1]["payload"]
        for call in layer.group_send.await_args_list
        if call.args[1].get("payload", {}).get("resource_type") == "ipd_admission"
    ]
    assert rt_events
    for ev in rt_events:
        assert ev["event_id"]
        assert "patient_id" not in ev
        assert env["patient_1"].first_name not in str(ev)
        assert env["patient_1"].uhid not in str(ev)

    # Specialty handoff contract checks (ICU/OT/Maternity) & external inpatient charge
    active = get_active_admission_for_patient(
        hospital_id=env["hospital"].id, patient_id=env["patient_1"].id
    )
    assert active is not None and active.id == adm_id
    validated = validate_admission_for_specialty_handoff(
        admission_id=adm_id, hospital_id=env["hospital"].id
    )
    assert validated.id == adm_id

    chg = post_external_inpatient_charge(
        admission_id=adm_id,
        service_code=env["proc_svc"].service_code,
        charge_key="ot-proc-01",
        quantity=Decimal("1.000"),
        description="Specialty bedside intervention",
        actor_user=env["doc_user_1"],
    )
    assert chg.service_code == env["proc_svc"].service_code
    charge_event = IntegrationOutbox.objects.get(event_id=chg.outbox_event_id)
    assert charge_event.payload["payer_category"] == "PMJAY"
    consumed = consume_billing_charge_requested_event(charge_event.payload)
    assert consumed.status == "processed"
    assert consumed.charge_request.payer_category == "PMJAY"
    assert consumed.charge_request.unit_price == Decimal("325.00")

    # Insurance preauth IntegrationInbox idempotent consumption
    ins_event_id = str(uuid.uuid4())
    ins_res = consume_insurance_preauth_updated_event(
        payload={
            "event_id": ins_event_id,
            "admission_id": str(adm_id),
            "preauth_status": InsurancePreauthStatus.APPROVED,
            "preauth_reference": "PREAUTH-7788-OK",
        }
    )
    assert ins_res["outcome"] == "processed"
    assert ins_res["insurance_preauth_status"] == InsurancePreauthStatus.APPROVED
    assert IntegrationInbox.objects.filter(
        event_id=ins_event_id, status=InboxStatus.PROCESSED
    ).exists()

    ins_replay = consume_insurance_preauth_updated_event(
        payload={
            "event_id": ins_event_id,
            "admission_id": str(adm_id),
            "preauth_status": InsurancePreauthStatus.APPROVED,
        }
    )
    assert ins_replay["outcome"] == "already_processed"


@pytest.mark.django_db
def test_seed_demo_provisions_fr_ipd_idempotently(settings):
    settings.DEBUG = True
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-IPD").count() == 9
    for seq_type in (
        "IPD_ADMISSION",
        "IPD_PROGRESS_NOTE",
        "IPD_ORDER",
        "IPD_DISCHARGE_SUMMARY",
    ):
        assert DocumentNumberSequence.objects.filter(document_type=seq_type).exists()
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-IPD").count() == 9

@pytest.mark.django_db
def test_ipd_department_permission_targets_are_bound_to_admission_and_list():
    env = _setup_ipd_env()
    response = env["doc_client"].post(
        "/api/v1/ipd/admissions/",
        data={
            "admission_source": AdmissionSource.EMERGENCY_REFERRAL,
            "er_referral_reference": "SYNTHETIC-SCOPE-TEST",
            "patient_id": str(env["patient_2"].id),
            "department_id": str(env["opd_dept"].id),
            "attending_doctor_id": str(env["doc_profile_1"].id),
            "bed_id": str(env["bed_1"].id),
            "provisional_diagnosis": "Synthetic scope verification",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"scope-{uuid.uuid4().hex}",
    )
    assert response.status_code == 201, response.data
    admission_id = response.json()["data"]["id"]
    detail = f"/api/v1/ipd/admissions/{admission_id}/"
    assert env["doc_client"].get(detail).status_code == 200
    assert env["doc2_client"].get(detail).status_code == 403
    assert env["doc2_client"].get(
        "/api/v1/ipd/admissions/", {"department_id": str(env["opd_dept"].id)}
    ).status_code == 403
    own = env["doc_client"].get("/api/v1/ipd/admissions/")
    assert own.status_code == 200
    other = env["doc2_client"].get("/api/v1/ipd/admissions/")
    assert other.status_code == 200
    assert admission_id not in {row["id"] for row in other.json()["data"]}
