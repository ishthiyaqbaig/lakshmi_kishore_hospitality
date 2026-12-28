import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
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
    HospitalProfile,
    ServiceCatalog,
    Tariff,
)
from apps.appointments.models import DoctorProfile
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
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
from apps.blood_bank.models import BloodRequest
from apps.common.realtime import validate_realtime_envelope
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
from apps.integration.models import IntegrationOutbox
from apps.ipd.models import (
    AdmissionCategory,
    AdmissionProgressNote,
    AdmissionStatus,
    DischargeSummary,
    DischargeType,
)
from apps.maternity.contracts import (
    FR_MAT_PENDING_DEPENDENCY_GAPS,
    get_maternity_summary_for_admission,
    get_newborn_lineage_for_patient,
)
from apps.maternity.models import (
    DeliveryMode,
    LabourDeliveryRecord,
    LabourOnsetType,
    MaternalDeliveryOutcome,
    MaternalRhStatus,
    MaternityBloodBankLink,
    MaternityBloodIndication,
    MaternityEpisode,
    MaternityEpisodeStatus,
    MaternityPostnatalCheck,
    MaternityRiskCategory,
    NewbornCareStatus,
    NewbornFeedingMethod,
    NewbornRecord,
    PostnatalSubjectType,
)
from apps.maternity.serializers import (
    LabourDeliveryRecordSerializer,
    LabourDeliveryUpsertSerializer,
    MaternityBillingTraceSerializer,
    MaternityBloodBankLinkSerializer,
    MaternityBloodIssueCheckSerializer,
    MaternityBloodRequestCreateSerializer,
    MaternityChargePostSerializer,
    MaternityDischargeSerializer,
    MaternityEpisodeCreateSerializer,
    MaternityEpisodeDetailSerializer,
    MaternityEpisodeSerializer,
    MaternityEpisodeUpdateSerializer,
    MaternityPostnatalCheckCreateSerializer,
    MaternityPostnatalCheckSerializer,
    NewbornRecordSerializer,
    NewbornRegisterSerializer,
    NewbornUpdateSerializer,
)
from apps.notifications.models import Notification
from apps.nursing.models import NursingAssessment
from apps.opd.models import EncounterStatus
from apps.patients.models import (
    BloodGroup,
    Patient,
    PatientGuardian,
    PatientType,
    SexAtRegistration,
)


def _grant_maternity_permissions():
    perm_specs = [
        ("FR-MAT", "admission", PermissionAction.VIEW),
        ("FR-MAT", "admission", PermissionAction.CREATE),
        ("FR-MAT", "admission", PermissionAction.UPDATE),
        ("FR-MAT", "labour", PermissionAction.VIEW),
        ("FR-MAT", "labour", PermissionAction.CREATE),
        ("FR-MAT", "labour", PermissionAction.UPDATE),
        ("FR-MAT", "newborn", PermissionAction.VIEW),
        ("FR-MAT", "newborn", PermissionAction.CREATE),
        ("FR-MAT", "newborn", PermissionAction.UPDATE),
        ("FR-MAT", "postnatal", PermissionAction.VIEW),
        ("FR-MAT", "postnatal", PermissionAction.CREATE),
        ("FR-MAT", "postnatal", PermissionAction.RELEASE),
        ("FR-MAT", "charge", PermissionAction.CREATE),
        ("FR-MAT", "blood_request", PermissionAction.VIEW),
        ("FR-MAT", "blood_request", PermissionAction.CREATE),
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
                ("admission", PermissionAction.VIEW),
                ("labour", PermissionAction.VIEW),
                ("newborn", PermissionAction.VIEW),
                ("postnatal", PermissionAction.VIEW),
                ("blood_request", PermissionAction.VIEW),
            ],
        ),
        "R-03": (ScopeType.DEPARTMENT, list(perms.keys())),
        "R-04": (
            ScopeType.DEPARTMENT,
            [
                ("admission", PermissionAction.VIEW),
                ("labour", PermissionAction.VIEW),
                ("newborn", PermissionAction.VIEW),
                ("newborn", PermissionAction.UPDATE),
                ("postnatal", PermissionAction.VIEW),
                ("postnatal", PermissionAction.CREATE),
                ("blood_request", PermissionAction.VIEW),
            ],
        ),
        "R-10": (
            ScopeType.HOSPITAL,
            [
                ("admission", PermissionAction.VIEW),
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
    return perms


def _seed_maternity_sequences():
    for doc_type, prefix in (
        ("UHID", "NC"),
        ("ENCOUNTER", "ENC"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("IPD_PROGRESS_NOTE", "IPN"),
        ("IPD_DISCHARGE_SUMMARY", "DSUM"),
        ("NURSING_ASSESSMENT", "NUR"),
        ("MATERNITY_EPISODE", "MAT"),
        ("MATERNITY_DELIVERY", "MATDEL"),
        ("MATERNITY_NEWBORN", "NB"),
        ("MATERNITY_POSTNATAL", "MATPN"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )


def _setup_mat_env():
    fx = seed_appointment_fixtures()
    perms = _grant_maternity_permissions()
    _seed_maternity_sequences()
    now = timezone.now()
    hospital = fx["hospital"]
    fixture_admin = fx["rec_grant"].approved_by

    mat_dept, _ = Department.objects.get_or_create(
        code="MAT",
        defaults={
            "hospital": hospital,
            "name": "Obstetrics, Maternity & Newborn Care",
            "is_clinical": True,
            "allows_appointments": True,
            "is_active": True,
        },
    )
    mat_ws, _ = Workspace.objects.get_or_create(
        slug="maternity",
        defaults={
            "portal_index": 9,
            "name": "Maternity",
            "audience": "staff",
            "accent_hex": "#A34778",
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
                "first_name": "MAT",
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

    admin_user, admin_grant = _mk_user("mat.admin", r01, None, mat_ws)
    obgyn_user, obgyn_grant = _mk_user("mat.obgyn", r03, mat_dept, mat_ws)
    midwife_user, midwife_grant = _mk_user("mat.midwife", r04, mat_dept, mat_ws)

    obgyn_profile, _ = DoctorProfile.objects.get_or_create(
        user=obgyn_user,
        defaults={
            "department": mat_dept,
            "registration_number": f"OBG-{uuid.uuid4().hex[:6].upper()}",
            "consultation_duration_minutes": 20,
            "consultation_room_label": "Labour Suite 1",
            "is_available_for_booking": True,
        },
    )

    # Role lacking newborn permission for strict maternal vs newborn isolation tests
    maternal_only_role, _ = Role.objects.get_or_create(
        code="R-MAT-ONLY",
        defaults={"name": "Maternal Care Only", "is_system_role": False, "is_active": True},
    )
    for res, act in (
        ("admission", PermissionAction.VIEW),
        ("labour", PermissionAction.VIEW),
        ("postnatal", PermissionAction.VIEW),
        ("postnatal", PermissionAction.CREATE),
    ):
        RolePermission.objects.get_or_create(
            role=maternal_only_role,
            permission=perms[(res, act)],
            defaults={"scope_type": ScopeType.DEPARTMENT},
        )
    maternal_only_user, maternal_only_grant = _mk_user(
        "mat.maternal_only", maternal_only_role, mat_dept, mat_ws
    )

    cardio_doc_mat_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["doc2_grant"].user_role,
        workspace=mat_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )
    bil_mat_grant, _ = WorkspaceGrant.objects.get_or_create(
        user_role=fx["bil_grant"].user_role,
        workspace=mat_ws,
        revoked_at__isnull=True,
        defaults={"valid_from": now, "approved_by": fixture_admin},
    )

    # Wards & Beds
    mat_ward = Ward.objects.create(
        hospital=hospital,
        department=mat_dept,
        code="MAT-W-01",
        name="Obstetrics & Labour Ward",
        ward_type=WardType.MATERNITY,
        floor_label="3F",
        gender_policy=WardGenderPolicy.MATERNITY,
        created_by=admin_user,
    )
    mat_room = Room.objects.create(
        hospital=hospital,
        ward=mat_ward,
        room_number="MAT-301",
        room_type=RoomType.SEMI_PRIVATE,
        floor_label="3F",
        bed_capacity=6,
        created_by=admin_user,
    )
    mat_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=mat_ward,
        room=mat_room,
        bed_code="MAT-BED-01",
        bed_label="Delivery Suite 1",
        bed_type=BedType.MATERNITY,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    mat_bed_2 = Bed.objects.create(
        hospital=hospital,
        ward=mat_ward,
        room=mat_room,
        bed_code="MAT-BED-02",
        bed_label="Delivery Suite 2",
        bed_type=BedType.MATERNITY,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    crib_bed_1 = Bed.objects.create(
        hospital=hospital,
        ward=mat_ward,
        room=mat_room,
        bed_code="MAT-CRIB-01",
        bed_label="Neonatal Crib 1",
        bed_type=BedType.PEDIATRIC,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )
    unclean_crib = Bed.objects.create(
        hospital=hospital,
        ward=mat_ward,
        room=mat_room,
        bed_code="MAT-CRIB-UNCLEAN",
        bed_label="Unclean Crib",
        bed_type=BedType.PEDIATRIC,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        created_by=admin_user,
    )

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
    icu_ward = Ward.objects.create(
        hospital=hospital,
        department=icu_dept,
        code="MAT-TEST-ICU",
        name="Test ICU Ward",
        ward_type=WardType.ICU,
        floor_label="1F",
        gender_policy=WardGenderPolicy.ANY,
        created_by=admin_user,
    )
    icu_room = Room.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room_number="ICU-99",
        room_type=RoomType.ICU_BAY,
        floor_label="1F",
        bed_capacity=2,
        created_by=admin_user,
    )
    icu_bed = Bed.objects.create(
        hospital=hospital,
        ward=icu_ward,
        room=icu_room,
        bed_code="ICU-MAT-BAD",
        bed_label="ICU Bed",
        bed_type=BedType.ICU_VENTILATOR,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=admin_user,
    )

    del_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="MAT-DEL-NVD",
        defaults={
            "name": "Normal Vaginal Delivery Package",
            "service_category": "PROCEDURE",
            "department": mat_dept,
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=del_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("18000.00"),
            "effective_from": now - timedelta(days=1),
            "is_active": True,
        },
    )
    nb_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="MAT-NB-CARE",
        defaults={
            "name": "Newborn Initial Resuscitation & Care",
            "service_category": "PROCEDURE",
            "department": mat_dept,
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=nb_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("3500.00"),
            "effective_from": now - timedelta(days=1),
            "is_active": True,
        },
    )

    def _mk_patient(
        uhid_suffix: str,
        first: str,
        last: str,
        *,
        sex: str = SexAtRegistration.FEMALE,
    ) -> Patient:
        return Patient.objects.create(
            hospital=hospital,
            uhid=f"NC-MAT-{uhid_suffix}",
            patient_type=PatientType.REGULAR,
            first_name=first,
            last_name=last,
            sex_at_registration=sex,
            date_of_birth=date(1996, 4, 12),
            mobile_primary="9848077111",
            blood_group=BloodGroup.O_POS,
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
        "mat_dept": mat_dept,
        "mat_ws": mat_ws,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "obgyn_user": obgyn_user,
        "obgyn_grant": obgyn_grant,
        "obgyn_profile": obgyn_profile,
        "midwife_user": midwife_user,
        "midwife_grant": midwife_grant,
        "maternal_only_user": maternal_only_user,
        "maternal_only_grant": maternal_only_grant,
        "cardio_doc_user": fx["doc_user_2"],
        "cardio_doc_grant": cardio_doc_mat_grant,
        "bil_user": fx["bil_user"],
        "bil_grant": bil_mat_grant,
        "mat_bed_1": mat_bed_1,
        "mat_bed_2": mat_bed_2,
        "crib_bed_1": crib_bed_1,
        "unclean_crib": unclean_crib,
        "icu_bed": icu_bed,
        "mk_patient": _mk_patient,
        "client_for": _client_for,
    }


def _err_ctx(res) -> str:
    data = getattr(res, "data", None)
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        err = data["error"]
        return (
            f"status={res.status_code} code={err.get('code')} "
            f"msg={err.get('message')} fields={err.get('field_errors')}"
        )
    if isinstance(data, dict):
        return f"status={res.status_code} keys={list(data.keys())}"
    return f"status={res.status_code}"


def _data(res) -> dict:
    assert isinstance(res.data, dict) and "data" in res.data, _err_ctx(res)
    assert "meta" in res.data, _err_ctx(res)
    return res.data["data"]


@pytest.mark.django_db
def test_maternity_models_constraints_serializers_and_realtime_contract():
    env = _setup_mat_env()
    for ser_cls in (
        MaternityEpisodeCreateSerializer,
        MaternityEpisodeUpdateSerializer,
        LabourDeliveryUpsertSerializer,
        NewbornRegisterSerializer,
        NewbornUpdateSerializer,
        MaternityPostnatalCheckCreateSerializer,
        MaternityChargePostSerializer,
        MaternityBloodRequestCreateSerializer,
        MaternityBloodIssueCheckSerializer,
        MaternityDischargeSerializer,
        LabourDeliveryRecordSerializer,
        NewbornRecordSerializer,
        MaternityPostnatalCheckSerializer,
        MaternityBillingTraceSerializer,
        MaternityBloodBankLinkSerializer,
        MaternityEpisodeSerializer,
        MaternityEpisodeDetailSerializer,
    ):
        assert len(list(ser_cls().fields.keys())) > 0

    mother = env["mk_patient"]("M01", "Ananya", "Rao")
    ob_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    admit_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "gravida": 2,
            "para": 1,
            "fetus_count_expected": 1,
            "gestational_age_weeks": 39,
            "gestational_age_days": 2,
            "rh_status": MaternalRhStatus.POSITIVE,
            "risk_category": MaternityRiskCategory.LOW_RISK,
            "admission_indication": "Active term labour pains",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-ep-{uuid.uuid4()}",
    )
    assert admit_res.status_code == 201, _err_ctx(admit_res)
    ep = MaternityEpisode.objects.get(id=_data(admit_res)["id"])

    with pytest.raises(PermissionError):
        ep.delete()
    with pytest.raises(PermissionError):
        MaternityEpisode.objects.filter(id=ep.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        MaternityEpisode.objects.filter(id=ep.id).update(gestational_age_weeks=50)

    with pytest.raises(IntegrityError), transaction.atomic():
        MaternityPostnatalCheck.objects.create(
            check_number=f"MATPN-{uuid.uuid4().hex[:6]}",
            episode=ep,
            newborn=None,
            subject_type=PostnatalSubjectType.NEWBORN,
            recorded_by=env["obgyn_user"],
        )

    now_iso = timezone.now().isoformat()
    for ev_type, res_type, st in (
        ("maternity.episode.updated", "maternity_episode", "antenatal_admitted"),
        ("maternity.labour.updated", "maternity_labour", "delivered"),
        ("maternity.newborn.updated", "newborn_record", "rooming_in_stable"),
        ("maternity.postnatal.updated", "maternity_postnatal", "escalated"),
    ):
        env_ok = validate_realtime_envelope(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": ev_type,
                "schema_version": 1,
                "resource_type": res_type,
                "resource_id": str(uuid.uuid4()),
                "version": 1,
                "occurred_at": now_iso,
                "correlation_id": str(uuid.uuid4()),
                "department_id": str(env["mat_dept"].id),
                "status": st,
            }
        )
        assert env_ok["event_type"] == ev_type
    assert len(FR_MAT_PENDING_DEPENDENCY_GAPS) == 2


@pytest.mark.django_db
def test_maternal_admission_labour_emr_ipd_postnatal_and_discharge_flow():
    env = _setup_mat_env()
    ob_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    mw_client = env["client_for"](env["midwife_user"], env["midwife_grant"])

    male_pat = env["mk_patient"]("M_MALE", "Ramesh", "Verma", sex=SexAtRegistration.MALE)
    bad_sex_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(male_pat.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "admission_indication": "Invalid male maternal admission",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-male-{uuid.uuid4()}",
    )
    assert bad_sex_res.status_code == 409, _err_ctx(bad_sex_res)
    assert bad_sex_res.data["error"]["code"] == "INVALID_MATERNAL_PATIENT"

    mother = env["mk_patient"]("M02", "Kavitha", "Devi")
    bad_bed_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["icu_bed"].id),
            "admission_indication": "Term pregnancy",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-icu-{uuid.uuid4()}",
    )
    assert bad_bed_res.status_code == 409, _err_ctx(bad_bed_res)
    assert bad_bed_res.data["error"]["code"] == "INVALID_MATERNITY_BED"

    admit_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "gravida": 1,
            "para": 0,
            "fetus_count_expected": 1,
            "gestational_age_weeks": 39,
            "gestational_age_days": 5,
            "rh_status": MaternalRhStatus.NEGATIVE,
            "risk_category": MaternityRiskCategory.MODERATE_RISK,
            "high_risk_factors": "Rh negative mother - monitor anti-D",
            "admission_indication": "Spontaneous onset labour at 39+5",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-adm-{uuid.uuid4()}",
    )
    assert admit_res.status_code == 201, _err_ctx(admit_res)
    ep_id = str(_data(admit_res)["id"])
    ep = MaternityEpisode.objects.select_related("admission", "current_bed").get(id=ep_id)
    assert ep.admission.admission_category == AdmissionCategory.MATERNITY
    assert ep.current_bed.status == BedStatus.OCCUPIED
    assert IntegrationOutbox.objects.filter(
        event_type="maternity.episode.admitted.v1", aggregate_id=ep.id
    ).exists()

    # Duplicate active episode rejected
    dup_admit = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_2"].id),
            "admission_indication": "Duplicate maternal episode",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-dup-{uuid.uuid4()}",
    )
    assert dup_admit.status_code == 409, _err_ctx(dup_admit)
    assert dup_admit.data["error"]["code"] == "DUPLICATE_ACTIVE_MATERNITY_EPISODE"

    # Update antenatal context
    patch_res = ob_client.patch(
        f"/api/v1/maternity/episodes/{ep_id}/",
        {"status": MaternityEpisodeStatus.IN_LABOUR, "presentation": "Vertex"},
        format="json",
    )
    assert patch_res.status_code == 200, _err_ctx(patch_res)
    patch_data = _data(patch_res)
    assert patch_data["status"] == MaternityEpisodeStatus.IN_LABOUR
    assert patch_data["version"] == 2

    ep_list = ob_client.get(
        "/api/v1/maternity/episodes/",
        {"search": "Kavitha", "page": 1, "page_size": 10},
    )
    assert ep_list.status_code == 200, _err_ctx(ep_list)
    ep_list_items = _data(ep_list)
    assert ep_list.data["meta"]["pagination"]["count"] >= 1
    assert any(str(row["id"]) == ep_id for row in ep_list_items)

    # Record delivery completion -> syncs IPD AdmissionProgressNote + EMR ClinicalNote
    del_time = timezone.now()
    labour_res = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/",
        {
            "labour_onset_type": LabourOnsetType.SPONTANEOUS,
            "labour_started_at": (del_time - timedelta(hours=3)).isoformat(),
            "delivery_completed_at": del_time.isoformat(),
            "delivery_mode": DeliveryMode.NORMAL_VAGINAL,
            "estimated_blood_loss_ml": 250,
            "placenta_delivered_complete": True,
            "maternal_outcome": MaternalDeliveryOutcome.STABLE,
            "third_stage_notes": "Placenta and membranes complete.",
        },
        format="json",
    )
    assert labour_res.status_code == 201, _err_ctx(labour_res)
    labour = LabourDeliveryRecord.objects.get(id=_data(labour_res)["id"])
    assert labour.ipd_progress_note_id is not None
    assert labour.emr_clinical_note_id is not None
    assert AdmissionProgressNote.objects.filter(id=labour.ipd_progress_note_id).exists()
    assert ClinicalNote.objects.filter(
        id=labour.emr_clinical_note_id, note_type=NoteType.PROGRESS
    ).exists()

    # Register newborn + charge + postnatal check + escalation alert
    nb_res = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 1,
            "sex": SexAtRegistration.FEMALE,
            "birth_weight_grams": 3150,
            "apgar_1_min": 8,
            "apgar_5_min": 9,
            "vitamin_k_given": True,
            "feeding_initiated": NewbornFeedingMethod.BREASTFEEDING,
            "crib_bed_id": str(env["crib_bed_1"].id),
            "care_status": NewbornCareStatus.ROOMING_IN_STABLE,
            "service_code": "MAT-NB-CARE",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-nb-{uuid.uuid4()}",
    )
    assert nb_res.status_code == 201, _err_ctx(nb_res)
    nb_id = str(_data(nb_res)["id"])

    # Maternal & newborn postnatal checks by midwife (R-04)
    pn_mat = mw_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
        {
            "subject_type": PostnatalSubjectType.MATERNAL,
            "temperature_c": "37.10",
            "pulse_bpm": 88,
            "systolic_bp_mmhg": 124,
            "diastolic_bp_mmhg": 78,
            "fundus_status": "Firm at umbilicus",
            "lochia_status": "Lochia rubra normal",
            "escalation_needed": True,
            "clinical_observations": "Mild post-delivery tachycardia monitored",
            "sync_to_nursing": True,
        },
        format="json",
    )
    assert pn_mat.status_code == 201, _err_ctx(pn_mat)
    pn_mat_data = _data(pn_mat)
    assert NursingAssessment.objects.filter(id=pn_mat_data["nursing_assessment"]).exists()
    assert Notification.objects.filter(
        module_code="FR-MAT", resource_id=pn_mat_data["id"]
    ).exists()

    pn_nb = mw_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
        {
            "subject_type": PostnatalSubjectType.NEWBORN,
            "newborn_id": nb_id,
            "temperature_c": "36.80",
            "pulse_bpm": 138,
            "respiratory_rate": 46,
            "newborn_jaundice_checked": True,
            "newborn_cord_clean": True,
            "feeding_adequacy_notes": "Latching well every 2 hours",
            "sync_to_nursing": True,
        },
        format="json",
    )
    assert pn_nb.status_code == 201, _err_ctx(pn_nb)
    pn_nb_data = _data(pn_nb)
    assert NursingAssessment.objects.filter(
        id=pn_nb_data["nursing_assessment"], admission__isnull=True
    ).exists()

    pn_list = mw_client.get(f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/")
    assert pn_list.status_code == 200, _err_ctx(pn_list)
    assert len(_data(pn_list)["items"]) == 2

    # Post maternal delivery charge & verify idempotency + duplicate protection
    chg_key = f"mat-chg-{uuid.uuid4()}"
    chg_body = {
        "service_code": "MAT-DEL-NVD",
        "charge_key": "MAT-NVD-001",
        "quantity": "1.000",
        "description": "Normal Vaginal Delivery Fee",
    }
    c1 = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/charges/",
        chg_body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=chg_key,
    )
    assert c1.status_code == 201, _err_ctx(c1)
    c_replay = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/charges/",
        chg_body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=chg_key,
    )
    assert c_replay.status_code == 200, _err_ctx(c_replay)
    assert str(_data(c_replay)["id"]) == str(_data(c1)["id"])
    c_dup = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/charges/",
        chg_body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-chg-other-{uuid.uuid4()}",
    )
    assert c_dup.status_code == 409, _err_ctx(c_dup)
    assert c_dup.data["error"]["code"] == "DUPLICATE_MATERNITY_CHARGE"

    # Discharge mother & rooming-in newborn -> beds become CLEANING_REQUIRED, IPD DischargeSummary created
    follow_up = (timezone.localdate() + timedelta(days=7)).isoformat()
    disch = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/discharge/",
        {
            "discharge_type": DischargeType.ROUTINE,
            "final_diagnosis": "P1L1 Postpartum Normal Vaginal Delivery",
            "hospital_course": "Uneventful spontaneous delivery and postnatal recovery.",
            "follow_up_date": follow_up,
            "follow_up_instructions": "Postnatal & BCG immunization review in 1 week.",
            "discharge_notes": "Mother and baby stable for discharge.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-disch-{uuid.uuid4()}",
    )
    assert disch.status_code == 200, _err_ctx(disch)
    assert _data(disch)["status"] == MaternityEpisodeStatus.DISCHARGED
    ep.refresh_from_db()
    assert ep.admission.status == AdmissionStatus.DISCHARGED
    assert DischargeSummary.objects.filter(admission=ep.admission).exists()
    env["mat_bed_1"].refresh_from_db()
    env["crib_bed_1"].refresh_from_db()
    assert env["mat_bed_1"].status == BedStatus.CLEANING_REQUIRED
    assert env["crib_bed_1"].status == BedStatus.CLEANING_REQUIRED
    nb = NewbornRecord.objects.get(id=nb_id)
    assert nb.care_status == NewbornCareStatus.DISCHARGED
    assert nb.newborn_encounter.status == EncounterStatus.COMPLETED

    summary = get_maternity_summary_for_admission(admission_id=ep.admission_id)
    assert summary["episode_id"] == ep_id
    assert summary["newborn_count"] == 1


@pytest.mark.django_db
def test_atomic_newborn_uhid_multiple_births_lineage_and_rollback():
    env = _setup_mat_env()
    ob_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])

    mother = env["mk_patient"]("M_TWINS", "Padma", "Lakshmi")
    ep_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "gravida": 2,
            "para": 0,
            "fetus_count_expected": 2,
            "admission_indication": "Twin gestation in labour",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"twins-ep-{uuid.uuid4()}",
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = str(_data(ep_res)["id"])

    twin1 = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 2,
            "sex": SexAtRegistration.MALE,
            "birth_weight_grams": 2450,
            "apgar_1_min": 8,
            "apgar_5_min": 9,
            "crib_bed_id": str(env["crib_bed_1"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"twin1-{uuid.uuid4()}",
    )
    assert twin1.status_code == 201, _err_ctx(twin1)
    twin2 = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 2,
            "plurality_total": 2,
            "sex": SexAtRegistration.FEMALE,
            "birth_weight_grams": 2380,
            "apgar_1_min": 8,
            "apgar_5_min": 9,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"twin2-{uuid.uuid4()}",
    )
    assert twin2.status_code == 201, _err_ctx(twin2)
    twin1_data = _data(twin1)
    twin2_data = _data(twin2)
    assert twin1_data["newborn_uhid"] != twin2_data["newborn_uhid"]
    assert twin1_data["newborn_uhid"].startswith("NC-")
    assert str(twin1_data["mother_patient"]) == str(mother.id)

    nb_list = ob_client.get(f"/api/v1/maternity/episodes/{ep_id}/newborns/")
    assert nb_list.status_code == 200, _err_ctx(nb_list)
    assert len(_data(nb_list)["items"]) == 2

    nb1_patient = Patient.objects.get(id=twin1_data["newborn_patient"])
    guardian = PatientGuardian.objects.filter(
        patient=nb1_patient, relationship="mother", is_primary=True, is_legal_guardian=True
    ).first()
    assert guardian is not None
    lineage = get_newborn_lineage_for_patient(patient_id=nb1_patient.id)
    assert lineage["mother_uhid"] == mother.uhid
    assert lineage["birth_order"] == 1
    assert lineage["plurality_total"] == 2

    # Sequential duplicate birth_order prevented
    dup_nb = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 2,
            "sex": SexAtRegistration.MALE,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"twin1-dup-{uuid.uuid4()}",
    )
    assert dup_nb.status_code == 409, _err_ctx(dup_nb)
    assert dup_nb.data["error"]["code"] == "DUPLICATE_NEWBORN_BIRTH_ORDER"

    # Rollback atomicity: unclean crib causes entire transaction rollback (no orphan Patient UHID)
    mother2 = env["mk_patient"]("M_RB", "Saroja", "Naidu")
    ep2_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother2.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_2"].id),
            "admission_indication": "Term singleton",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-ep-{uuid.uuid4()}",
    )
    assert ep2_res.status_code == 201, _err_ctx(ep2_res)
    ep2_id = str(_data(ep2_res)["id"])
    patient_count_before = Patient.objects.count()
    nb_count_before = NewbornRecord.objects.count()

    failed_nb = ob_client.post(
        f"/api/v1/maternity/episodes/{ep2_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 1,
            "sex": SexAtRegistration.FEMALE,
            "crib_bed_id": str(env["unclean_crib"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rb-nb-{uuid.uuid4()}",
    )
    assert failed_nb.status_code == 409, _err_ctx(failed_nb)
    assert Patient.objects.count() == patient_count_before
    assert NewbornRecord.objects.count() == nb_count_before


@pytest.mark.django_db
def test_separate_maternal_and_newborn_rbac_department_isolation_and_audit():
    env = _setup_mat_env()
    ob_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    mat_only_client = env["client_for"](
        env["maternal_only_user"], env["maternal_only_grant"]
    )
    bil_client = env["client_for"](env["bil_user"], env["bil_grant"])
    cardio_client = env["client_for"](env["cardio_doc_user"], env["cardio_doc_grant"])

    mother = env["mk_patient"]("M_RBAC", "Meena", "Kumari")
    ep_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "admission_indication": "RBAC separation verification",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rbac-ep-{uuid.uuid4()}",
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = str(_data(ep_res)["id"])

    nb_res = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 1,
            "sex": SexAtRegistration.MALE,
            "birth_weight_grams": 3000,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rbac-nb-{uuid.uuid4()}",
    )
    assert nb_res.status_code == 201, _err_ctx(nb_res)
    nb_id = str(_data(nb_res)["id"])

    # Maternal-only role CAN read episode & record maternal postnatal check,
    # CANNOT see newborns in episode detail OR hit newborn endpoints!
    ep_view = mat_only_client.get(f"/api/v1/maternity/episodes/{ep_id}/")
    assert ep_view.status_code == 200, _err_ctx(ep_view)
    assert _data(ep_view)["newborns"] == []

    pn_maternal = mat_only_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
        {"subject_type": PostnatalSubjectType.MATERNAL, "pulse_bpm": 82},
        format="json",
    )
    assert pn_maternal.status_code == 201, _err_ctx(pn_maternal)

    assert mat_only_client.get(f"/api/v1/maternity/episodes/{ep_id}/newborns/").status_code == 403
    assert mat_only_client.get(f"/api/v1/maternity/newborns/{nb_id}/").status_code == 403
    assert (
        mat_only_client.post(
            f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
            {
                "subject_type": PostnatalSubjectType.NEWBORN,
                "newborn_id": nb_id,
                "pulse_bpm": 130,
            },
            format="json",
        ).status_code
        == 403
    )

    # Billing R-10 can view episode and post charge, cannot write clinical labour/newborn/discharge
    assert (
        bil_client.post(
            f"/api/v1/maternity/episodes/{ep_id}/charges/",
            {
                "service_code": "MAT-DEL-NVD",
                "charge_key": "MAT-BIL-001",
                "quantity": "1.000",
                "description": "Billing desk charge",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"bil-chg-{uuid.uuid4()}",
        ).status_code
        == 201
    )
    assert (
        bil_client.post(
            f"/api/v1/maternity/episodes/{ep_id}/newborns/",
            {"birth_order": 2, "plurality_total": 2, "sex": SexAtRegistration.FEMALE},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"bil-nb-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    # Out-of-department clinician isolated
    assert cardio_client.get(f"/api/v1/maternity/episodes/{ep_id}/").status_code == 403
    assert AuditEvent.objects.filter(
        module_code="FR-MAT", outcome=AuditOutcome.DENIED
    ).exists()


@pytest.mark.django_db
def test_blood_bank_intake_and_fail_closed_fulfillment_plus_idempotency_and_realtime_resilience(
    monkeypatch,
):
    env = _setup_mat_env()
    ob_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    monkeypatch.setattr(
        "apps.maternity.services.emit_workspace_event",
        Mock(side_effect=RuntimeError("WebSocket broker offline")),
    )

    mother = env["mk_patient"]("M_BBK", "Latha", "Mangesh")
    ep_key = f"bbk-ep-{uuid.uuid4()}"
    ep_payload = {
        "patient_id": str(mother.id),
        "department_id": str(env["mat_dept"].id),
        "bed_id": str(env["mat_bed_1"].id),
        "maternal_blood_group": BloodGroup.O_POS,
        "admission_indication": "Antepartum hemorrhage standby",
    }
    ep_res = ob_client.post(
        "/api/v1/maternity/episodes/",
        ep_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=ep_key,
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = str(_data(ep_res)["id"])

    # Idempotency replay & payload mismatch
    replay_ep = ob_client.post(
        "/api/v1/maternity/episodes/",
        ep_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=ep_key,
    )
    assert replay_ep.status_code == 200, _err_ctx(replay_ep)
    assert str(_data(replay_ep)["id"]) == ep_id

    mismatch_ep = ob_client.post(
        "/api/v1/maternity/episodes/",
        {**ep_payload, "admission_indication": "Different payload"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=ep_key,
    )
    assert mismatch_ep.status_code == 409, _err_ctx(mismatch_ep)

    # FR-BBK BloodRequest intake succeeds & audits FR-BBK + FR-MAT
    sub_id = str(uuid.uuid4())
    br_key = f"mat-br-{uuid.uuid4()}"
    br_payload = {
        "component": "Packed Red Blood Cells (PRBC)",
        "quantity": 2,
        "indication_category": MaternityBloodIndication.PPH,
        "indication": "Active postpartum hemorrhage standby",
        "priority": "urgent",
        "submission_id": sub_id,
    }
    missing = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/blood-requests/", br_payload,
        format="json", HTTP_IDEMPOTENCY_KEY="mat-bbk-missing",
    )
    assert missing.status_code == 424, missing.content
    assert not BloodRequest.objects.filter(submission_id=sub_id).exists()
    user_role = env["obgyn_grant"].user_role
    permission, _ = Permission.objects.get_or_create(
        module_code="FR-OPD", resource_code="encounter", action=PermissionAction.UPDATE,
    )
    RolePermission.objects.get_or_create(
        role=user_role.role, permission=permission, scope_type=ScopeType.DEPARTMENT,
    )
    doctor_grant = WorkspaceGrant.objects.create(
        user_role=user_role, workspace=Workspace.objects.get(slug="doctor"),
        valid_from=timezone.now(), approved_by=env["admin_user"],
    )
    doctor = env["client_for"](env["obgyn_user"], doctor_grant)
    encounter_id = MaternityEpisode.objects.get(pk=ep_id).encounter_id
    intake = doctor.post(
        f"/api/v1/blood-bank/encounters/{encounter_id}/requests/",
        {k: v for k, v in br_payload.items() if k != "indication_category"}, format="json",
    )
    assert intake.status_code == 201, intake.content
    br_res = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/blood-requests/",
        br_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=br_key,
    )
    assert br_res.status_code == 201, _err_ctx(br_res)
    br_data = _data(br_res)
    assert BloodRequest.objects.filter(submission_id=sub_id).exists()
    assert MaternityBloodBankLink.objects.filter(id=br_data["id"]).exists()
    assert AuditEvent.objects.filter(module_code="FR-BBK", action="bbk.request.created").exists()

    br_list = ob_client.get(f"/api/v1/maternity/episodes/{ep_id}/blood-requests/")
    assert br_list.status_code == 200, _err_ctx(br_list)
    assert any(str(row["id"]) == str(br_data["id"]) for row in _data(br_list)["items"])

    # Duplicate submission_id with new idempotency key fails closed 409
    dup_br = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/blood-requests/",
        br_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mat-br-dup-{uuid.uuid4()}",
    )
    assert dup_br.status_code == 409, _err_ctx(dup_br)
    assert dup_br.data["error"]["code"] == "DUPLICATE_BLOOD_REQUEST"

    # Cross-match / issue fails closed with 424 BBK_FULFILLMENT_UNAVAILABLE
    issue_res = ob_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/blood-issue/",
        {
            "blood_request_id": str(br_data["blood_request"]),
            "blood_group": BloodGroup.O_POS,
            "units_requested": 1,
        },
        format="json",
    )
    assert issue_res.status_code == 424, _err_ctx(issue_res)
    assert issue_res.data["error"]["code"] == "BBK_FULFILLMENT_UNAVAILABLE"


@pytest.mark.django_db(transaction=True)
def test_concurrent_newborn_birth_order_and_maternal_admission_plus_seed_demo_idempotency(
    settings,
):
    env = _setup_mat_env()
    mother = env["mk_patient"]("M_CONC", "Kalyani", "Sastry")

    def _admit_worker(idx: int) -> tuple[int, str]:
        try:
            c = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
            res = c.post(
                "/api/v1/maternity/episodes/",
                {
                    "patient_id": str(mother.id),
                    "department_id": str(env["mat_dept"].id),
                    "bed_id": str(
                        env["mat_bed_1"].id if idx % 2 == 0 else env["mat_bed_2"].id
                    ),
                    "admission_indication": f"Concurrent admission {idx}",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-mat-{idx}-{uuid.uuid4()}",
            )
            return res.status_code, _err_ctx(res)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        admit_results = list(pool.map(_admit_worker, range(4)))
    admit_statuses = [code for code, _ in admit_results]
    assert admit_statuses.count(201) == 1, admit_results
    assert admit_statuses.count(409) == 3, admit_results
    ep = MaternityEpisode.objects.get(mother_patient=mother)

    def _newborn_worker(idx: int) -> tuple[int, str]:
        try:
            c = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
            res = c.post(
                f"/api/v1/maternity/episodes/{ep.id}/newborns/",
                {
                    "birth_order": 1,
                    "plurality_total": 1,
                    "sex": SexAtRegistration.FEMALE,
                    "birth_weight_grams": 3050,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-nb-{idx}-{uuid.uuid4()}",
            )
            return res.status_code, _err_ctx(res)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        nb_results = list(pool.map(_newborn_worker, range(4)))
    nb_statuses = [code for code, _ in nb_results]
    assert nb_statuses.count(201) == 1, nb_results
    assert nb_statuses.count(409) == 3, nb_results
    assert NewbornRecord.objects.filter(episode=ep, birth_order=1).count() == 1

    settings.DEBUG = True
    call_command("seed_demo")
    perm_count_1 = Permission.objects.filter(module_code="FR-MAT").count()
    ward_count_1 = Ward.objects.filter(code="WARD-MAT").count()
    settings.DEBUG = True
    call_command("seed_demo")
    assert Permission.objects.filter(module_code="FR-MAT").count() == perm_count_1 == 15
    assert Ward.objects.filter(code="WARD-MAT").count() == ward_count_1 == 1


@pytest.mark.django_db
def test_maternity_multi_hospital_fail_closed_and_cross_hospital_isolation():
    env = _setup_mat_env()
    mother = env["mk_patient"]("M_ISO", "Vasudha", "Rao")
    obgyn_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])

    ep_res = obgyn_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "admission_indication": "Routine term admission",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"iso-ep-{uuid.uuid4()}",
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = ep_res.data["data"]["id"]

    # Department-null admin succeeds cleanly when exactly 1 active hospital exists
    admin_client = env["client_for"](env["admin_user"], env["admin_grant"])
    ok_list = admin_client.get("/api/v1/maternity/episodes/")
    assert ok_list.status_code == 200, _err_ctx(ok_list)

    # Multi-hospital setup: department-null user must fail closed with 403 + AuditEvent
    hosp_2 = HospitalProfile.objects.create(
        hospital_code="HOSP-02",
        hospital_name="NextCare Branch II",
        is_active=True,
    )
    dept_2 = Department.objects.create(
        hospital=hosp_2,
        code="MAT-H2",
        name="Maternity Branch II",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )
    r03 = Role.objects.get(code="R-03")
    h2_user = User.objects.create(
        username="mat.h2.doc",
        first_name="Branch",
        last_name="Doc",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    h2_ur = UserRole.objects.create(
        user=h2_user,
        role=r03,
        department=dept_2,
        is_active=True,
        valid_from=timezone.now(),
        assigned_by=env["fx"]["rec_grant"].approved_by,
    )
    h2_grant = WorkspaceGrant.objects.create(
        user_role=h2_ur,
        workspace=env["mat_ws"],
        valid_from=timezone.now(),
        approved_by=env["fx"]["rec_grant"].approved_by,
    )
    h2_client = env["client_for"](h2_user, h2_grant)

    denied_ambiguous = admin_client.get("/api/v1/maternity/episodes/")
    assert denied_ambiguous.status_code == 403, _err_ctx(denied_ambiguous)
    assert AuditEvent.objects.filter(
        actor_user=env["admin_user"],
        outcome=AuditOutcome.DENIED,
        reason="ambiguous_hospital_scope_without_department",
    ).exists()

    # Branch II clinician must get 404 when reading/mutating Branch I episode
    assert h2_client.get(f"/api/v1/maternity/episodes/{ep_id}/").status_code == 404
    assert h2_client.get(f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/").status_code == 404
    assert h2_client.get(f"/api/v1/maternity/episodes/{ep_id}/charges/").status_code == 404
    assert h2_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/discharge/",
        {"discharge_type": "routine", "final_diagnosis": "x", "hospital_course": "y"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"h2-disch-{uuid.uuid4()}",
    ).status_code == 404

    # 0 active hospitals fails closed with 409 HOSPITAL_NOT_CONFIGURED
    HospitalProfile.objects.update(is_active=False)
    zero_hosp = h2_client.get("/api/v1/maternity/dashboard/")
    assert zero_hosp.status_code == 409, _err_ctx(zero_hosp)


@pytest.mark.django_db
def test_maternity_clinical_state_and_cross_hospital_doctor_guards():
    env = _setup_mat_env()
    mother = env["mk_patient"]("M_GUARD", "Priya", "Nair")
    obgyn_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])

    # Doctor from another hospital must be rejected when assigned as attending obstetrician
    hosp_2 = HospitalProfile.objects.create(
        hospital_code="HOSP-DOC2",
        hospital_name="Other Hospital",
        is_active=True,
    )
    dept_2 = Department.objects.create(
        hospital=hosp_2,
        code="OBG-H2",
        name="OBG H2",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )
    ext_doc_user = User.objects.create(
        username="ext.h2.obgyn",
        first_name="Ext",
        last_name="Doctor",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ext_doc = DoctorProfile.objects.create(
        user=ext_doc_user,
        department=dept_2,
        registration_number="REG-H2-999",
        consultation_duration_minutes=20,
        consultation_room_label="Suite H2",
        is_available_for_booking=True,
    )
    bad_doc_res = obgyn_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "attending_obstetrician_id": str(ext_doc.id),
            "admission_indication": "Cross-hospital doc check",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"bad-doc-{uuid.uuid4()}",
    )
    assert bad_doc_res.status_code == 409, _err_ctx(bad_doc_res)
    assert bad_doc_res.data["error"]["code"] == "INVALID_DOCTOR_HOSPITAL"

    # High-risk admission emits urgent notification
    notif_before = Notification.objects.count()
    ep_res = obgyn_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "risk_category": MaternityRiskCategory.HIGH_RISK,
            "admission_indication": "Twin gestation high risk",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"hr-ep-{uuid.uuid4()}",
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = ep_res.data["data"]["id"]
    assert Notification.objects.count() > notif_before

    # Labour delivery timestamps and delivery_mode validation
    now = timezone.now()
    no_mode = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/",
        {
            "labour_onset_type": LabourOnsetType.SPONTANEOUS,
            "labour_started_at": (now - timedelta(hours=3)).isoformat(),
            "delivery_completed_at": now.isoformat(),
            "placenta_delivered_complete": True,
            "maternal_outcome": MaternalDeliveryOutcome.STABLE,
        },
        format="json",
    )
    assert no_mode.status_code == 400, _err_ctx(no_mode)

    bad_chronology = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/",
        {
            "labour_onset_type": LabourOnsetType.SPONTANEOUS,
            "labour_started_at": now.isoformat(),
            "delivery_completed_at": (now - timedelta(hours=2)).isoformat(),
            "delivery_mode": DeliveryMode.NORMAL_VAGINAL,
            "placenta_delivered_complete": True,
            "maternal_outcome": MaternalDeliveryOutcome.STABLE,
        },
        format="json",
    )
    assert bad_chronology.status_code == 400, _err_ctx(bad_chronology)

    valid_del = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/",
        {
            "labour_onset_type": LabourOnsetType.SPONTANEOUS,
            "labour_started_at": (now - timedelta(hours=4)).isoformat(),
            "delivery_completed_at": now.isoformat(),
            "delivery_mode": DeliveryMode.NORMAL_VAGINAL,
            "placenta_delivered_complete": True,
            "maternal_outcome": MaternalDeliveryOutcome.STABLE,
        },
        format="json",
    )
    assert valid_del.status_code == 201, _err_ctx(valid_del)

    # Episode moved forward to delivered_postnatal; backwards transition must fail closed (409)
    back_res = obgyn_client.patch(
        f"/api/v1/maternity/episodes/{ep_id}/",
        {"status": MaternityEpisodeStatus.IN_LABOUR},
        format="json",
    )
    assert back_res.status_code == 409, _err_ctx(back_res)
    assert back_res.data["error"]["code"] == "INVALID_MATERNITY_STATE"

    # Terminal newborn status locks further clinical updates
    nb_res = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {
            "birth_order": 1,
            "plurality_total": 1,
            "sex": SexAtRegistration.MALE,
            "birth_weight_grams": 2950,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"nb-lock-{uuid.uuid4()}",
    )
    assert nb_res.status_code == 201, _err_ctx(nb_res)
    nb_id = nb_res.data["data"]["id"]

    term_res = obgyn_client.patch(
        f"/api/v1/maternity/newborns/{nb_id}/",
        {"care_status": NewbornCareStatus.DISCHARGED},
        format="json",
    )
    assert term_res.status_code == 200, _err_ctx(term_res)

    locked_res = obgyn_client.patch(
        f"/api/v1/maternity/newborns/{nb_id}/",
        {"feeding_initiated": NewbornFeedingMethod.FORMULA_MEDICALLY_INDICATED},
        format="json",
    )
    assert locked_res.status_code == 409, _err_ctx(locked_res)
    assert locked_res.data["error"]["code"] == "INVALID_NEWBORN_STATE"


@pytest.mark.django_db
def test_maternity_collection_dashboard_and_read_endpoints():
    env = _setup_mat_env()
    mother = env["mk_patient"]("M_READ", "Kavita", "Menon")
    obgyn_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    maternal_only_client = env["client_for"](env["maternal_only_user"], env["maternal_only_grant"])

    ep_res = obgyn_client.post(
        "/api/v1/maternity/episodes/",
        {
            "patient_id": str(mother.id),
            "department_id": str(env["mat_dept"].id),
            "bed_id": str(env["mat_bed_1"].id),
            "admission_indication": "Term induction",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"read-ep-{uuid.uuid4()}",
    )
    assert ep_res.status_code == 201, _err_ctx(ep_res)
    ep_id = ep_res.data["data"]["id"]
    enc_id = ep_res.data["data"]["encounter"]

    # GET labour-delivery returns null data before recording, then record after POST
    pre_lab = obgyn_client.get(f"/api/v1/maternity/episodes/{ep_id}/labour-delivery/")
    assert pre_lab.status_code == 200, _err_ctx(pre_lab)
    assert pre_lab.data["data"] is None

    # Register newborn + record maternal and newborn postnatal checks + charge + BBK link
    nb_res = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/newborns/",
        {"birth_order": 1, "plurality_total": 1, "sex": SexAtRegistration.FEMALE},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"read-nb-{uuid.uuid4()}",
    )
    assert nb_res.status_code == 201, _err_ctx(nb_res)
    nb_id = nb_res.data["data"]["id"]

    m_chk = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
        {"subject_type": PostnatalSubjectType.MATERNAL, "clinical_observations": "Mother vitals stable"},
        format="json",
    )
    assert m_chk.status_code == 201, _err_ctx(m_chk)

    n_chk = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/postnatal-checks/",
        {
            "subject_type": PostnatalSubjectType.NEWBORN,
            "newborn_id": nb_id,
            "newborn_cord_clean": True,
            "escalation_needed": True,
            "clinical_observations": "Mild tachypnoea check",
        },
        format="json",
    )
    assert n_chk.status_code == 201, _err_ctx(n_chk)

    sub_uuid = str(uuid.uuid4())
    BloodRequest.objects.create(
        encounter_id=enc_id,
        requested_by=env["obgyn_user"],
        component="PRBC",
        quantity=1,
        indication="Standby",
        priority="urgent",
        submission_id=sub_uuid,
    )
    link_res = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/blood-requests/",
        {
            "component": "PRBC",
            "quantity": 1,
            "indication_category": MaternityBloodIndication.SURGICAL_STANDBY,
            "indication": "Standby",
            "priority": "urgent",
            "submission_id": sub_uuid,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"read-br-{uuid.uuid4()}",
    )
    assert link_res.status_code == 201, _err_ctx(link_res)

    chg_res = obgyn_client.post(
        f"/api/v1/maternity/episodes/{ep_id}/charges/",
        {
            "service_code": "MAT-DEL-NVD",
            "charge_key": f"CHG-{uuid.uuid4().hex[:8]}",
            "quantity": "1.000",
            "description": "Delivery charge",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"read-chg-{uuid.uuid4()}",
    )
    assert chg_res.status_code == 201, _err_ctx(chg_res)

    # Dashboard aggregates
    dash = obgyn_client.get("/api/v1/maternity/dashboard/")
    assert dash.status_code == 200, _err_ctx(dash)
    assert dash.data["data"]["active_episodes_count"] >= 1
    assert dash.data["data"]["total_newborns_count"] >= 1
    assert dash.data["data"]["postnatal_escalations_count"] >= 1
    assert dash.data["data"]["blood_requests_count"] >= 1
    assert dash.data["data"]["bbk_fulfillment_available"] is False

    # Newborn collection & maternal-only separation
    nb_list = obgyn_client.get("/api/v1/maternity/newborns/?search=Kavita")
    assert nb_list.status_code == 200, _err_ctx(nb_list)
    assert len(nb_list.data["data"]) == 1
    assert maternal_only_client.get("/api/v1/maternity/newborns/").status_code == 403

    # Postnatal collection hides newborn checks from maternal-only actors
    obgyn_pn = obgyn_client.get("/api/v1/maternity/postnatal-checks/")
    assert obgyn_pn.status_code == 200, _err_ctx(obgyn_pn)
    assert len(obgyn_pn.data["data"]) == 2
    mat_only_pn = maternal_only_client.get("/api/v1/maternity/postnatal-checks/")
    assert mat_only_pn.status_code == 200, _err_ctx(mat_only_pn)
    assert all(row["subject_type"] == PostnatalSubjectType.MATERNAL for row in mat_only_pn.data["data"])

    # Blood requests collection + priority filter
    br_list = obgyn_client.get("/api/v1/maternity/blood-requests/?priority=urgent")
    assert br_list.status_code == 200, _err_ctx(br_list)
    assert len(br_list.data["data"]) == 1

    # Charges collection GET
    chg_list = obgyn_client.get(f"/api/v1/maternity/episodes/{ep_id}/charges/")
    assert chg_list.status_code == 200, _err_ctx(chg_list)
    assert len(chg_list.data["data"]["items"]) == 1


@pytest.mark.django_db
def test_maternity_portal_permission_resolves_department_scope_for_r03_and_r04():
    env = _setup_mat_env()
    now = timezone.now()
    RolePermission.objects.filter(
        role__code__in=["R-03", "R-04"],
        permission__module_code="FR-MAT",
        scope_type=ScopeType.HOSPITAL,
    ).delete()
    for role_code in ("R-03", "R-04"):
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-MAT",
            resource_code="admission",
            action=PermissionAction.VIEW,
        )
        RolePermission.objects.get_or_create(
            role=Role.objects.get(code=role_code),
            permission=perm,
            scope_type=ScopeType.DEPARTMENT,
        )

    obgyn_client = env["client_for"](env["obgyn_user"], env["obgyn_grant"])
    midwife_client = env["client_for"](env["midwife_user"], env["midwife_grant"])
    assert obgyn_client.get("/api/v1/maternity/episodes/").status_code == 200
    assert midwife_client.get("/api/v1/maternity/episodes/").status_code == 200

    # Department-less R-04 binding must fail closed under ScopeType.DEPARTMENT
    deptless_ur = UserRole.objects.create(
        user=env["midwife_user"],
        role=Role.objects.get(code="R-04"),
        department=None,
        assigned_by=env["admin_user"],
        valid_from=now - timedelta(days=1),
        is_active=True,
    )
    deptless_grant = WorkspaceGrant.objects.create(
        user_role=deptless_ur,
        workspace=env["mat_ws"],
        approved_by=env["admin_user"],
        valid_from=now - timedelta(days=1),
    )
    assert env["client_for"](env["midwife_user"], deptless_grant).get("/api/v1/maternity/episodes/").status_code == 403
