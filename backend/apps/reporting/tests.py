from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
    ServiceCatalog,
)
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    QueueToken,
    QueueTokenStatus,
    VisitType,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.beds.models import (
    AllocationSourceContext,
    Bed,
    BedAllocation,
    BedAllocationStatus,
    BedEventType,
    BedStatus,
    BedTransferHistory,
    BedType,
    Room,
    RoomType,
    Ward,
    WardGenderPolicy,
    WardType,
)
from apps.billing.models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    InvoiceType,
)
from apps.common.exceptions import NextCareApiError
from apps.emergency.models import EmergencyVisit, ErTriageCategory, ErVisitStatus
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
from apps.insurance.models import (
    ClaimStatus,
    InsuranceClaim,
    InsuranceSettlement,
    InsurerMaster,
    InsurerType,
    PatientInsurancePolicy,
    PolicyStatus,
    SettlementFinancePostingStatus,
)
from apps.ipd.models import (
    Admission,
    AdmissionCategory,
    AdmissionSource,
    AdmissionStatus,
    DischargeType,
)
from apps.laboratory.models import (
    LabAbnormalFlag,
    LabItemStatus,
    LabOrder,
    LabOrderItem,
    LabOrderPriority,
    LabOrderStatus,
    LabReport,
    LabReportStatus,
    LabResult,
    LabResultStatus,
    LabSample,
    LabSampleStatus,
    LabTest,
    LabTestCategory,
)
from apps.opd.models import (
    AdmissionType,
    Encounter,
    EncounterStatus,
    OpdAdmissionRecommendation,
    OpdReferral,
    ReferralType,
)
from apps.patients.models import (
    IdentityStatus,
    Patient,
    PatientPortalFeedback,
    PatientType,
    PortalFeedbackCategory,
    RegistrationSource,
)
from apps.payments.models import (
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    RefundStatus,
)
from apps.payments.services import compute_collections_summary
from apps.prescriptions.models import (
    Medicine,
    MedicineDosageForm,
    Prescription,
    PrescriptionItem,
    PrescriptionStatus,
)
from apps.quality.models import (
    AuditChecklistStatus,
    CapaActionType,
    CapaStatus,
    GrievanceSourceChannel,
    GrievanceStatus,
    IncidentDomain,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    InfectionType,
    QualityAuditRun,
    QualityAuditTemplate,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
)

from .exports import sanitize_spreadsheet_cell
from .models import ReportExportRecord, ReportFormat, ReportKey, ReportSourceStatus
from .serializers import (
    PatientDrilldownRowSerializer,
    ReportExportCreateSerializer,
    ReportExportRecordSerializer,
    ReportingPayloadSerializer,
)
from .services import resolve_hospital_for_grant

IST_ZONE = ZoneInfo("Asia/Kolkata")
PASSWORD = "synthetic-dev-password-only"


def _err_ctx(resp) -> str:
    body = getattr(resp, "data", None)
    if body is None:
        raw = getattr(resp, "content", b"") or b""
        return (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    return str(body)[:400]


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


def _setup_rpt_env():
    fx = seed_appointment_fixtures()
    now = timezone.now()
    hosp = fx["hospital"]

    for doc_type, prefix in (
        ("RPT_EXPORT", "RPTEXP"),
        ("UHID", "NC"),
        ("ENCOUNTER", "ENC"),
        ("BED_ALLOCATION", "BED"),
        ("BED_TRANSFER", "TRF"),
        ("IPD_ADMISSION", "IPD"),
        ("LAB_ORDER", "LAB"),
        ("PRESCRIPTION", "RX"),
        ("INVOICE", "INV"),
        ("PAYMENT", "PAY"),
        ("RECEIPT", "RCP"),
        ("REFUND", "RFD"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )

    roles = {}
    for code, name in (
        ("R-01", "Hospital Administrator"),
        ("R-02", "Hospital Director"),
        ("R-03", "Doctor"),
        ("R-04", "Nurse"),
        ("R-05", "Receptionist"),
        ("R-06", "Pharmacist"),
        ("R-08", "Laboratory Approver"),
        ("R-10", "Billing Executive"),
        ("R-11", "Accountant"),
        ("R-15", "Auditor"),
        ("R-16", "IT Administrator"),
    ):
        roles[code], _ = Role.objects.get_or_create(
            code=code, defaults={"name": name, "is_system_role": True}
        )

    for res in (
        "dashboard",
        "patient_volume_report",
        "clinical_volume_report",
        "appointment_report",
        "bed_occupancy_report",
        "lab_report",
        "pharmacy_report",
        "financial_report",
        "department_summary",
    ):
        _grant_perm(roles["R-01"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.HOSPITAL)
        _grant_perm(roles["R-02"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.HOSPITAL)
        _grant_perm(roles["R-15"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.HOSPITAL)
    for rc in ("R-01", "R-02", "R-15"):
        _grant_perm(roles[rc], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.HOSPITAL)

    for res in (
        "dashboard",
        "clinical_volume_report",
        "appointment_report",
        "bed_occupancy_report",
        "lab_report",
        "department_summary",
        "patient_drilldown",
    ):
        _grant_perm(roles["R-03"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.DEPARTMENT)
    _grant_perm(roles["R-03"], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.DEPARTMENT)

    for res in (
        "dashboard",
        "clinical_volume_report",
        "bed_occupancy_report",
        "department_summary",
    ):
        _grant_perm(roles["R-04"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.DEPARTMENT)

    for res in ("dashboard", "patient_volume_report", "appointment_report", "bed_occupancy_report"):
        _grant_perm(roles["R-05"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.HOSPITAL)
    _grant_perm(roles["R-05"], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.HOSPITAL)

    for res in ("dashboard", "pharmacy_report"):
        _grant_perm(roles["R-06"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.DEPARTMENT)
    _grant_perm(roles["R-06"], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.DEPARTMENT)

    for res in ("dashboard", "lab_report"):
        _grant_perm(roles["R-08"], "FR-RPT", res, PermissionAction.VIEW, ScopeType.DEPARTMENT)
    _grant_perm(roles["R-08"], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.DEPARTMENT)

    for rc in ("R-10", "R-11"):
        _grant_perm(roles[rc], "FR-RPT", "dashboard", PermissionAction.VIEW, ScopeType.HOSPITAL)
        _grant_perm(
            roles[rc], "FR-RPT", "financial_report", PermissionAction.VIEW, ScopeType.HOSPITAL
        )
        _grant_perm(roles[rc], "FR-RPT", "report", PermissionAction.EXPORT, ScopeType.HOSPITAL)

    bil_dept = Department.objects.filter(hospital=hosp, code="BIL").first() or Department.objects.create(
        hospital=hosp, code="BIL", name="Billing & Accounts", is_clinical=False, allows_appointments=False
    )
    lab_dept, _ = Department.objects.get_or_create(
        code="LAB",
        defaults={"hospital": hosp, "name": "Laboratory Services", "is_clinical": True, "allows_appointments": False},
    )
    phm_dept, _ = Department.objects.get_or_create(
        code="PHM",
        defaults={"hospital": hosp, "name": "Hospital Pharmacy", "is_clinical": False, "allows_appointments": False},
    )
    er_dept, _ = Department.objects.get_or_create(
        code="EMER",
        defaults={"hospital": hosp, "name": "Emergency & Casualty", "is_clinical": True, "allows_appointments": False},
    )

    admin_user = User.objects.filter(username__startswith="admin").first() or fx["doc_user_1"]

    def _mk_staff(prefix: str, role_code: str, dept, ws_slug: str):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            password=PASSWORD,
            first_name=prefix.title(),
            last_name="Tester",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        ur = UserRole.objects.create(
            user=u,
            role=roles[role_code],
            department=dept,
            valid_from=now,
            assigned_by=admin_user,
            is_active=True,
        )
        gr = WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=_get_portal_ws(ws_slug),
            valid_from=now,
            approved_by=admin_user,
        )
        return u, gr

    dir_user, dir_grant = _mk_staff("dir", "R-02", None, "management")
    adm_user, adm_grant = _mk_staff("adm", "R-01", None, "administration")
    fin_user, fin_grant = _mk_staff("fin", "R-11", bil_dept, "finance")
    nur1_user, nur1_grant = _mk_staff("nur", "R-04", fx["opd_dept"], "nursing")
    phm_user, phm_grant = _mk_staff("phm", "R-06", phm_dept, "pharmacy")
    lab_user, lab_grant = _mk_staff("lab", "R-08", lab_dept, "laboratory")
    aud_user, aud_grant = _mk_staff("aud", "R-15", None, "management")
    it_user, it_grant = _mk_staff("it", "R-16", None, "administration")

    def _client_for(u, g):
        c = APIClient()
        _attach_session(c, u, g)
        return c

    return {
        **fx,
        "roles": roles,
        "bil_dept": bil_dept,
        "lab_dept": lab_dept,
        "phm_dept": phm_dept,
        "er_dept": er_dept,
        "admin_user": admin_user,
        "dir_user": dir_user,
        "dir_grant": dir_grant,
        "adm_user": adm_user,
        "adm_grant": adm_grant,
        "fin_user": fin_user,
        "fin_grant": fin_grant,
        "nur1_user": nur1_user,
        "nur1_grant": nur1_grant,
        "phm_user": phm_user,
        "phm_grant": phm_grant,
        "lab_user": lab_user,
        "lab_grant": lab_grant,
        "aud_user": aud_user,
        "aud_grant": aud_grant,
        "it_user": it_user,
        "it_grant": it_grant,
        "client_for": _client_for,
    }


@pytest.mark.django_db
def test_rpt_models_constraints_serializers_and_non_deletable():
    env = _setup_rpt_env()

    # CheckConstraints reject invalid records
    with pytest.raises(IntegrityError), transaction.atomic():
        ReportExportRecord.objects.create(
            export_number=f"RPTEXP-BAD1-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            report_key=ReportKey.DASHBOARD,
            export_format=ReportFormat.PDF,
            date_from=date(2026, 12, 12),
            date_to=date(2026, 12, 12),
            requested_by=env["dir_user"],
            actor_role_code="R-02",
            byte_size=0,
            file_sha256="a" * 64,
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        ReportExportRecord.objects.create(
            export_number=f"RPTEXP-BAD2-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            report_key=ReportKey.DASHBOARD,
            export_format=ReportFormat.PDF,
            date_from=date(2026, 12, 13),
            date_to=date(2026, 12, 12),
            requested_by=env["dir_user"],
            actor_role_code="R-02",
            byte_size=128,
            file_sha256="b" * 64,
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        ReportExportRecord.objects.create(
            export_number=f"RPTEXP-BAD3-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            report_key=ReportKey.DASHBOARD,
            export_format=ReportFormat.PDF,
            date_from=date(2026, 12, 12),
            date_to=date(2026, 12, 12),
            requested_by=env["dir_user"],
            actor_role_code="R-02",
            byte_size=128,
            file_sha256="",
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        ReportExportRecord.objects.create(
            export_number=f"RPTEXP-BAD4-{uuid.uuid4().hex[:6]}",
            hospital=env["hospital"],
            report_key=ReportKey.PATIENT_DRILLDOWN,
            export_format=ReportFormat.PDF,
            date_from=date(2026, 12, 12),
            date_to=date(2026, 12, 12),
            requested_by=env["dir_user"],
            actor_role_code="R-02",
            includes_patient_data=False,
            byte_size=128,
            file_sha256="c" * 64,
        )

    valid_rec = ReportExportRecord.objects.create(
        export_number=f"RPTEXP-OK-{uuid.uuid4().hex[:6]}",
        hospital=env["hospital"],
        report_key=ReportKey.DASHBOARD,
        export_format=ReportFormat.PDF,
        date_from=date(2026, 12, 12),
        date_to=date(2026, 12, 12),
        requested_by=env["dir_user"],
        actor_role_code="R-02",
        byte_size=256,
        file_sha256="d" * 64,
    )
    with pytest.raises(PermissionError):
        valid_rec.delete()
    with pytest.raises(PermissionError):
        ReportExportRecord.objects.filter(id=valid_rec.id).delete()

    for ser_cls in (
        ReportExportCreateSerializer,
        ReportExportRecordSerializer,
        PatientDrilldownRowSerializer,
        ReportingPayloadSerializer,
    ):
        assert len(ser_cls().fields) > 0

    # Spreadsheet formula injection neutralization
    assert sanitize_spreadsheet_cell("=CMD|'/C calc'!A0").startswith("'")
    assert sanitize_spreadsheet_cell("+1+1").startswith("'")
    assert sanitize_spreadsheet_cell("-SUM(A1:A2)").startswith("'")
    assert sanitize_spreadsheet_cell("@SUM(1,2)").startswith("'")
    assert sanitize_spreadsheet_cell("\t=1").startswith("'")
    assert sanitize_spreadsheet_cell(" \n+1").startswith("'")
    assert sanitize_spreadsheet_cell("Normal Ward Name") == "Normal Ward Name"
    assert sanitize_spreadsheet_cell(Decimal("1250.50")) == Decimal("1250.50")


@pytest.mark.django_db
def test_rpt_source_reconciliation_ist_filters_and_clinical_modules():
    env = _setup_rpt_env()
    hosp = env["hospital"]
    dir_client = env["client_for"](env["dir_user"], env["dir_grant"])

    # IST date target: 2026-12-10
    # 2026-12-10 10:00 IST == 2026-12-10 04:30 UTC (in target window)
    # 2026-12-10 19:00 UTC == 2026-12-11 00:30 IST (NEXT IST day -> excluded from 2026-12-10!)
    target_d = date(2026, 12, 10)
    next_d = date(2026, 12, 11)
    in_win_dt = datetime(2026, 12, 10, 10, 0, tzinfo=IST_ZONE)
    next_ist_dt = datetime(2026, 12, 10, 19, 0, tzinfo=UTC)  # 00:30 IST on Dec 11

    p1 = env["patient_1"]
    p2 = env["patient_2"]
    p_rural = Patient.objects.create(
        hospital=hosp,
        uhid=f"NC-2026-R{uuid.uuid4().hex[:5].upper()}",
        patient_type=PatientType.REGULAR,
        first_name="Suresh",
        last_name="Rural",
        age_years_estimate=39,
        identity_status=IdentityStatus.VERIFIED,
        registration_source=RegistrationSource.RURAL,
        is_assisted_registration=True,
        registered_at=in_win_dt,
    )
    p_next_ist = Patient.objects.create(
        hospital=hosp,
        uhid=f"NC-2026-N{uuid.uuid4().hex[:5].upper()}",
        patient_type=PatientType.TEMPORARY,
        first_name="LateNight",
        last_name="Boundary",
        age_years_estimate=28,
        identity_status=IdentityStatus.UNVERIFIED,
        registration_source=RegistrationSource.ER,
        registered_at=next_ist_dt,
    )
    Patient.objects.filter(id=p1.id).update(registered_at=in_win_dt)
    Patient.objects.filter(id=p2.id).update(registered_at=in_win_dt)
    Patient.objects.filter(id=env["merged_patient"].id).update(registered_at=in_win_dt)

    # OPD encounters + referral + admission rec
    enc1 = Encounter.objects.create(
        encounter_number=f"ENC-RPT-{uuid.uuid4().hex[:6]}",
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        visit_type=VisitType.NEW,
        status=EncounterStatus.COMPLETED,
        started_at=in_win_dt,
        completed_at=in_win_dt + timedelta(minutes=20),
        created_by=env["doc_user_1"],
    )
    Encounter.objects.filter(id=enc1.id).update(created_at=in_win_dt)

    enc2 = Encounter.objects.create(
        encounter_number=f"ENC-RPT-{uuid.uuid4().hex[:6]}",
        patient=p2,
        doctor=env["doc_profile_2"],
        department=env["cardio_dept"],
        visit_type=VisitType.FOLLOW_UP,
        status=EncounterStatus.IN_PROGRESS,
        started_at=in_win_dt,
        created_by=env["doc_user_2"],
    )
    Encounter.objects.filter(id=enc2.id).update(created_at=in_win_dt)

    ref1 = OpdReferral.objects.create(
        referral_number=f"REF-RPT-{uuid.uuid4().hex[:6]}",
        encounter=enc1,
        patient=p1,
        referring_doctor=env["doc_profile_1"],
        referring_department=env["opd_dept"],
        referral_type=ReferralType.INTERNAL_DEPARTMENT,
        target_department=env["cardio_dept"],
        reason="Cardiac evaluation",
        created_by=env["doc_user_1"],
    )
    OpdReferral.objects.filter(id=ref1.id).update(created_at=in_win_dt)

    adm_rec = OpdAdmissionRecommendation.objects.create(
        recommendation_number=f"ADMREC-RPT-{uuid.uuid4().hex[:6]}",
        encounter=enc1,
        patient=p1,
        recommended_by_doctor=env["doc_profile_1"],
        originating_department=env["opd_dept"],
        recommended_department=env["opd_dept"],
        admission_type=AdmissionType.ELECTIVE,
        provisional_diagnosis="Observation",
        clinical_indication="Inpatient monitoring",
        created_by=env["doc_user_1"],
    )
    OpdAdmissionRecommendation.objects.filter(id=adm_rec.id).update(created_at=in_win_dt)

    # Wards, Rooms, Beds (1 occupied, 1 available, 1 cleaning_required, 1 out_of_service)
    ward_gen = Ward.objects.create(
        hospital=hosp,
        department=env["opd_dept"],
        code="W-RPT-GEN",
        name="RPT General Ward",
        ward_type=WardType.GENERAL,
        gender_policy=WardGenderPolicy.ANY,
        created_by=env["admin_user"],
    )
    room_gen = Room.objects.create(
        hospital=hosp,
        ward=ward_gen,
        room_number="101",
        room_type=RoomType.GENERAL_BAY,
        bed_capacity=4,
        created_by=env["admin_user"],
    )
    bed_occ = Bed.objects.create(
        hospital=hosp,
        ward=ward_gen,
        room=room_gen,
        bed_code="B-OCC-1",
        bed_label="Occupied Bed 1",
        bed_type=BedType.STANDARD,
        status=BedStatus.OCCUPIED,
        is_clean=True,
        created_by=env["admin_user"],
    )
    Bed.objects.create(
        hospital=hosp,
        ward=ward_gen,
        room=room_gen,
        bed_code="B-AVL-1",
        bed_label="Available Bed 1",
        bed_type=BedType.STANDARD,
        status=BedStatus.AVAILABLE,
        is_clean=True,
        created_by=env["admin_user"],
    )
    Bed.objects.create(
        hospital=hosp,
        ward=ward_gen,
        room=room_gen,
        bed_code="B-CLN-1",
        bed_label="Dirty Bed 1",
        bed_type=BedType.STANDARD,
        status=BedStatus.CLEANING_REQUIRED,
        is_clean=False,
        created_by=env["admin_user"],
    )
    Bed.objects.create(
        hospital=hosp,
        ward=ward_gen,
        room=room_gen,
        bed_code="B-OOS-1",
        bed_label="Maint Bed 1",
        bed_type=BedType.STANDARD,
        status=BedStatus.OUT_OF_SERVICE,
        is_clean=False,
        created_by=env["admin_user"],
    )

    alloc_active = BedAllocation.objects.create(
        allocation_number=f"BED-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        bed=bed_occ,
        patient=p1,
        encounter=enc1,
        source_context=AllocationSourceContext.IPD_ADMISSION,
        allocation_status=BedAllocationStatus.ACTIVE,
        allocated_at=in_win_dt,
        allocated_by=env["admin_user"],
        created_by=env["admin_user"],
    )
    BedTransferHistory.objects.create(
        transfer_number=f"TRF-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        to_allocation=alloc_active,
        to_bed=bed_occ,
        event_type=BedEventType.TRANSFERRED,
        from_status=BedStatus.AVAILABLE,
        to_status=BedStatus.OCCUPIED,
        performed_by=env["admin_user"],
        occurred_at=in_win_dt,
    )

    Admission.objects.create(
        admission_number=f"IPD-RPT-1-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        encounter=enc1,
        admission_recommendation=adm_rec,
        admission_source=AdmissionSource.OPD_RECOMMENDATION,
        admission_category=AdmissionCategory.MEDICAL,
        department=env["opd_dept"],
        admitting_doctor=env["doc_profile_1"],
        attending_doctor=env["doc_profile_1"],
        current_bed=bed_occ,
        active_bed_allocation=alloc_active,
        provisional_diagnosis="Fever under evaluation",
        status=AdmissionStatus.ADMITTED,
        admitted_at=in_win_dt,
        created_by=env["admin_user"],
    )
    # Discharged admission (2.0 days LOS) in same period
    Admission.objects.create(
        admission_number=f"IPD-RPT-2-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p2,
        encounter=enc2,
        admission_source=AdmissionSource.DIRECT_INPATIENT,
        admission_category=AdmissionCategory.SURGICAL,
        department=env["cardio_dept"],
        admitting_doctor=env["doc_profile_2"],
        attending_doctor=env["doc_profile_2"],
        provisional_diagnosis="Chest pain observation",
        status=AdmissionStatus.DISCHARGED,
        admitted_at=in_win_dt - timedelta(days=2),
        discharged_at=in_win_dt,
        discharged_by=env["doc_user_2"],
        discharge_type=DischargeType.ROUTINE,
        created_by=env["admin_user"],
    )

    # Emergency Visit
    EmergencyVisit.objects.create(
        visit_number=f"ER-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        department=env["er_dept"],
        patient=p_rural,
        encounter=enc1,
        chief_complaint="Acute chest tightness",
        arrived_at=in_win_dt,
        is_mlc=True,
        mlc_reference="MLC-2026-01",
        current_triage_category=ErTriageCategory.RED,
        current_priority_score=1,
        status=ErVisitStatus.IN_TREATMENT,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )

    # Appointments & QueueToken
    appt1 = Appointment.objects.create(
        appointment_number=f"APT-RPT-1-{uuid.uuid4().hex[:6]}",
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        schedule=env["sched_1"],
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        appointment_date=target_d,
        start_at=in_win_dt,
        end_at=in_win_dt + timedelta(minutes=15),
        visit_type=VisitType.NEW,
        booking_source=BookingSource.COUNTER,
        status=AppointmentStatus.COMPLETED,
    )
    Appointment.objects.create(
        appointment_number=f"APT-RPT-2-{uuid.uuid4().hex[:6]}",
        patient=p2,
        doctor=env["doc_profile_2"],
        department=env["cardio_dept"],
        schedule=env["sched_2"],
        service=env["svc_card"],
        service_code=env["svc_card"].service_code,
        appointment_date=target_d,
        start_at=in_win_dt + timedelta(minutes=15),
        end_at=in_win_dt + timedelta(minutes=30),
        visit_type=VisitType.FOLLOW_UP,
        booking_source=BookingSource.PORTAL,
        status=AppointmentStatus.NO_SHOW,
    )
    QueueToken.objects.create(
        token_number="Q-001",
        sequence_number=1,
        queue_date=target_d,
        department=env["opd_dept"],
        doctor=env["doc_profile_1"],
        patient=p1,
        appointment=appt1,
        encounter=enc1,
        status=QueueTokenStatus.COMPLETED,
        created_by=env["rec_user"],
    )

    # Lab Orders, Samples, Critical Results, Released Report (30 min TAT)
    lab_cat = LabTestCategory.objects.create(
        hospital=hosp, code="HEMA", name="Hematology", created_by=env["lab_user"]
    )
    svc_lab = ServiceCatalog.objects.create(
        service_code="LAB-CBC-RPT",
        name="CBC RPT",
        service_category="LABORATORY",
        department=env["lab_dept"],
    )
    lab_test = LabTest.objects.create(
        hospital=hosp,
        category=lab_cat,
        service=svc_lab,
        test_code="CBC",
        test_name="Complete Blood Count",
        sample_type="EDTA Blood",
        turnaround_minutes=60,
        created_by=env["lab_user"],
    )
    lab_order = LabOrder.objects.create(
        hospital=hosp,
        order_number=f"LAB-RPT-{uuid.uuid4().hex[:6]}",
        patient=p1,
        encounter=enc1,
        ordered_by=env["doc_user_1"],
        ordering_department=env["opd_dept"],
        lab_department=env["lab_dept"],
        priority=LabOrderPriority.STAT,
        status=LabOrderStatus.RELEASED,
        ordered_at=in_win_dt,
        idempotency_key=f"lab-{uuid.uuid4()}",
        created_by=env["doc_user_1"],
    )
    lab_item = LabOrderItem.objects.create(
        order=lab_order,
        test=lab_test,
        sequence=1,
        status=LabItemStatus.RELEASED,
        test_code_snapshot="CBC",
        test_name_snapshot="Complete Blood Count",
        sample_type_snapshot="EDTA Blood",
        service_code_snapshot=svc_lab.service_code,
    )
    lab_sample = LabSample.objects.create(
        hospital=hosp,
        order_item=lab_item,
        sample_number=f"SMP-{uuid.uuid4().hex[:6]}",
        barcode=f"BC-{uuid.uuid4().hex[:8]}",
        specimen_type="EDTA Blood",
        status=LabSampleStatus.COMPLETED,
        collected_at=in_win_dt + timedelta(minutes=5),
    )
    LabResult.objects.create(
        order_item=lab_item,
        sample=lab_sample,
        result_value="22.5",
        abnormal_flag=LabAbnormalFlag.CRITICAL,
        is_critical=True,
        status=LabResultStatus.RELEASED,
        entered_by=env["lab_user"],
        entered_at=in_win_dt + timedelta(minutes=20),
    )
    LabReport.objects.create(
        hospital=hosp,
        order=lab_order,
        report_number=f"LABR-{uuid.uuid4().hex[:6]}",
        status=LabReportStatus.RELEASED,
        created_by=env["lab_user"],
        approved_by=env["lab_user"],
        approved_at=in_win_dt + timedelta(minutes=25),
        released_by=env["lab_user"],
        released_at=in_win_dt + timedelta(minutes=30),
    )

    # Prescription & Medicine
    med = Medicine.objects.create(
        medicine_code=f"PARA-{uuid.uuid4().hex[:4].upper()}",
        generic_name="Paracetamol",
        strength="500mg",
        dosage_form=MedicineDosageForm.TABLET,
        is_active=True,
        created_by=env["admin_user"],
    )
    rx = Prescription.objects.create(
        prescription_number=f"RX-RPT-{uuid.uuid4().hex[:6]}",
        encounter=enc1,
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        prescribed_by=env["doc_user_1"],
        status=PrescriptionStatus.DRAFT,
    )
    PrescriptionItem.objects.create(
        prescription=rx,
        line_number=1,
        medicine=med,
        medicine_code_snapshot=med.medicine_code,
        medicine_name_snapshot="Paracetamol 500mg",
        dosage_form_snapshot=MedicineDosageForm.TABLET,
        dose=Decimal("500.00"),
        dose_unit="mg",
        route="oral",
        frequency="BD",
        duration=5,
        quantity=Decimal("10.00"),
    )
    rx.status = PrescriptionStatus.FINALIZED
    rx.finalized_by = env["doc_user_1"]
    rx.finalized_at = in_win_dt
    rx.save(update_fields=["status", "finalized_by", "finalized_at", "updated_at"])
    Prescription.objects.filter(id=rx.id).update(created_at=in_win_dt)

    # FR-QLT records (including confidential incident text that MUST NEVER leak!)
    q_inc_cat = QualityCategoryConfig.objects.create(
        hospital=hosp,
        domain_type=QualityDomainType.INCIDENT,
        category_code="RPT_TEST_MED",
        name="Medication Error",
        default_severity=QualitySeverity.MAJOR,
        sla_target_hours=24,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    q_grv_cat = QualityCategoryConfig.objects.create(
        hospital=hosp,
        domain_type=QualityDomainType.COMPLAINT,
        category_code="RPT_TEST_GRV",
        name="Waiting Time",
        default_severity=QualitySeverity.MODERATE,
        sla_target_hours=24,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    q_inf_cat = QualityCategoryConfig.objects.create(
        hospital=hosp,
        domain_type=QualityDomainType.INFECTION_CONTROL,
        category_code="RPT_TEST_INF",
        name="HAI Monitoring",
        default_severity=QualitySeverity.MODERATE,
        sla_target_hours=24,
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    grv = QualityGrievance.objects.create(
        grievance_number=f"GRV-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        category_config=q_grv_cat,
        source_channel=GrievanceSourceChannel.FRONT_DESK,
        department=env["opd_dept"],
        subject="Delay complaint",
        description="Wait > 45m",
        status=GrievanceStatus.REGISTERED,
        sla_due_at=in_win_dt + timedelta(hours=12),
        submitted_by=env["rec_user"],
    )
    QualityGrievance.objects.filter(id=grv.id).update(created_at=in_win_dt)
    QualityIncident.objects.create(
        incident_number=f"INC-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        category_config=q_inc_cat,
        incident_domain=IncidentDomain.MEDICATION_SAFETY,
        severity=QualitySeverity.CRITICAL_SENTINEL,
        status=IncidentStatus.REPORTED,
        is_confidential=True,
        occurred_at=in_win_dt,
        department=env["opd_dept"],
        title="SECRET_CONFIDENTIAL_INCIDENT_TITLE",
        description="SECRET_CONFIDENTIAL_PATIENT_DETAILS",
        is_medication_related=True,
        reported_by=env["nur1_user"],
    )
    InfectionControlRecord.objects.create(
        surveillance_number=f"INF-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        category_config=q_inf_cat,
        infection_type=InfectionType.SSI,
        severity=QualitySeverity.MODERATE,
        status=InfectionControlStatus.DETECTED,
        department=env["opd_dept"],
        organism_or_exposure="MRSA",
        clinical_or_unit_notes="Isolated",
        outbreak_flag=False,
        detected_at=in_win_dt,
        reported_by=env["nur1_user"],
    )
    tpl = QualityAuditTemplate.objects.create(
        hospital=hosp,
        checklist_code="RPT_WHO_CHECK",
        title="Surgical Audit",
        audit_domain="ot_safety",
        items=[{"item_code": "A1", "question": "Check", "weight": 100, "is_critical": True}],
        created_by=env["admin_user"],
        updated_by=env["admin_user"],
    )
    audit_run = QualityAuditRun.objects.create(
        audit_run_number=f"QAUD-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        template=tpl,
        department=env["opd_dept"],
        responses=[{"item_code": "A1", "compliant": True}],
        score_percent=Decimal("100.00"),
        status=AuditChecklistStatus.COMPLETED,
        audited_by=env["nur1_user"],
        audited_at=in_win_dt,
    )
    overdue_due_date = date(2026, 12, 9)
    capa = QualityCapaAction.objects.create(
        capa_number=f"CAPA-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        audit_run=audit_run,
        action_type=CapaActionType.CORRECTIVE,
        title="Fix workflow",
        action_plan="Double check",
        owner_user=env["nur1_user"],
        target_department=env["opd_dept"],
        due_date=overdue_due_date,
        status=CapaStatus.OPEN,
        created_by=env["admin_user"],
    )
    capa_verified = QualityCapaAction.objects.create(
        capa_number=f"CAPA-VER-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        audit_run=audit_run,
        action_type=CapaActionType.PREVENTIVE,
        title="Verified CAPA excluded",
        action_plan="Already verified",
        owner_user=env["nur1_user"],
        target_department=env["opd_dept"],
        due_date=overdue_due_date,
        status=CapaStatus.VERIFIED,
        implemented_at=in_win_dt,
        verified_by=env["admin_user"],
        verified_at=in_win_dt,
        created_by=env["admin_user"],
    )
    capa_cancelled = QualityCapaAction.objects.create(
        capa_number=f"CAPA-CAN-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        audit_run=audit_run,
        action_type=CapaActionType.PREVENTIVE,
        title="Cancelled CAPA excluded",
        action_plan="Superseded action",
        owner_user=env["nur1_user"],
        target_department=env["opd_dept"],
        due_date=overdue_due_date,
        status=CapaStatus.CANCELLED,
        created_by=env["admin_user"],
    )
    QualityCapaAction.objects.filter(
        id__in=[capa.id, capa_verified.id, capa_cancelled.id]
    ).update(created_at=in_win_dt)
    fb = PatientPortalFeedback.objects.create(
        feedback_number=f"PFBK-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        encounter=enc1,
        rating=4,
        category=PortalFeedbackCategory.CONSULTATION,
        comments="Helpful doctor.",
        submitted_by=env["pat_user"],
    )
    PatientPortalFeedback.objects.filter(id=fb.id).update(submitted_at=in_win_dt)

    # 1. Patient volumes & IST boundary check
    r_pat = dir_client.get(
        f"/api/v1/reports/patient-volumes/?date_from={target_d}&date_to={target_d}"
    )
    assert r_pat.status_code == 200, _err_ctx(r_pat)
    d_pat = _data(r_pat)
    assert d_pat["registrations"]["new_active_registrations"] == 3  # p1, p2, p_rural (p_next_ist & merged excluded!)
    assert d_pat["registrations"]["merged_duplicates_excluded"] == 1
    assert d_pat["registrations"]["assisted_registrations"] == 1
    assert d_pat["visit_volumes"]["opd_encounters"] == 2
    assert d_pat["visit_volumes"]["emergency_visits"] == 1
    assert d_pat["visit_volumes"]["combined_clinical_visits_opd_plus_er"] == 3

    # Verify next IST day captures p_next_ist cleanly (19:00 UTC == 00:30 IST next day)
    r_pat_next = dir_client.get(
        f"/api/v1/reports/patient-volumes/?date_from={next_d}&date_to={next_d}"
    )
    assert r_pat_next.status_code == 200, _err_ctx(r_pat_next)
    assert _data(r_pat_next)["registrations"]["new_active_registrations"] == 1
    assert p_next_ist.patient_type == PatientType.TEMPORARY
    two_days = _data(dir_client.get(
        f"/api/v1/reports/patient-volumes/?date_from={target_d}&date_to={next_d}"
    ))
    assert two_days["registrations"]["cumulative_active_patients"] == Patient.objects.filter(
        hospital=env["hospital"]
    ).exclude(identity_status=IdentityStatus.MERGED).count()
    assert two_days["daily_visits"] == [
        {"date": str(target_d), "opd_encounters": 2, "emergency_visits": 1, "combined_visits": 3},
        {"date": str(next_d), "opd_encounters": 0, "emergency_visits": 0, "combined_visits": 0},
    ]

    from apps.reporting.services import _report_to_export_tables

    sections, _, _ = _report_to_export_tables(report_key=ReportKey.PATIENT_VOLUMES, payload=two_days)
    assert sections[-1]["rows"] == [[str(target_d), 2, 1, 3], [str(next_d), 0, 0, 0]]

    # 2. Clinical volumes
    r_clin = dir_client.get(
        f"/api/v1/reports/clinical-volumes/?date_from={target_d}&date_to={target_d}"
    )
    assert r_clin.status_code == 200, _err_ctx(r_clin)
    d_clin = _data(r_clin)
    assert d_clin["opd"]["total_encounters"] == 2
    assert d_clin["opd"]["referrals_count"] == 1
    assert d_clin["opd"]["admission_recommendations_count"] == 1
    assert d_clin["ipd"]["admissions_in_period"] == 1
    assert d_clin["ipd"]["discharges_in_period"] == 1
    assert d_clin["ipd"]["current_active_inpatients"] == 1
    assert d_clin["ipd"]["average_length_of_stay_days"] == "2.00"
    assert d_clin["emergency"]["visits_in_period"] == 1
    assert d_clin["emergency"]["mlc_cases_in_period"] == 1

    # 3. Appointment status
    r_appt = dir_client.get(
        f"/api/v1/reports/appointments/?date_from={target_d}&date_to={target_d}"
    )
    assert r_appt.status_code == 200, _err_ctx(r_appt)
    d_appt = _data(r_appt)
    assert d_appt["appointments"]["total"] == 2
    assert d_appt["appointments"]["completed_count"] == 1
    assert d_appt["appointments"]["no_show_count"] == 1
    assert d_appt["appointments"]["completion_rate_percent"] == "50.00"
    assert d_appt["queue_tokens"]["total"] == 1

    # 4. Bed occupancy (1 occupied out of 3 operational beds = 33.33%; 4 total active = 25.00%)
    r_bed = dir_client.get(
        f"/api/v1/reports/bed-occupancy/?date_from={target_d}&date_to={target_d}"
    )
    assert r_bed.status_code == 200, _err_ctx(r_bed)
    d_bed = _data(r_bed)
    assert d_bed["snapshot"]["total_active_beds"] == 4
    assert d_bed["snapshot"]["operational_beds"] == 3
    assert d_bed["snapshot"]["occupied_beds"] == 1
    assert d_bed["snapshot"]["occupancy_rate_percent"] == "33.33"
    assert d_bed["snapshot"]["gross_occupancy_rate_percent"] == "25.00"
    assert d_bed["period_activity"]["bed_transfers_count"] == 1

    # 5. Lab volumes
    r_lab = dir_client.get(
        f"/api/v1/reports/lab-volumes/?date_from={target_d}&date_to={target_d}"
    )
    assert r_lab.status_code == 200, _err_ctx(r_lab)
    d_lab = _data(r_lab)["laboratory"]
    assert d_lab["total_orders"] == 1
    assert d_lab["total_investigations_ordered"] == 1
    assert d_lab["critical_results"] == 1
    assert d_lab["released_reports"] == 1
    assert d_lab["average_turnaround_minutes"] == "30.00"

    # 6. A configured pharmacy store plus billing mapping makes an empty dispense
    # ledger an authoritative zero rather than an unavailable source.
    from apps.inventory.models import Store, StoreType
    from apps.prescriptions.models import PharmacyBillingServiceMapping

    Store.objects.create(
        hospital=hosp,
        department=env["phm_dept"],
        store_code="RPT-PHM-OPERATIONAL",
        name="Operational Reporting Pharmacy",
        store_type=StoreType.PHARMACY,
        is_active=True,
    )
    PharmacyBillingServiceMapping.objects.create(
        hospital=hosp,
        medicine=med,
        service=env["svc_gen"],
        is_active=True,
        configured_by_id=env["admin_user"].id,
    )
    r_phm = dir_client.get(
        f"/api/v1/reports/pharmacy-stock/?date_from={target_d}&date_to={target_d}"
    )
    assert r_phm.status_code == 200, _err_ctx(r_phm)
    d_phm = _data(r_phm)
    assert d_phm["source_status"] == ReportSourceStatus.COMPLETE
    assert d_phm["medicine_catalog"]["active_medicines"] >= 1
    assert d_phm["prescription_metrics"]["finalized_prescriptions_in_period"] == 1
    assert d_phm["stock_and_dispensing_metrics"]["status"] == "complete"
    assert d_phm["stock_and_dispensing_metrics"]["dispensed_prescriptions_count"] == 0
    assert d_phm["stock_and_dispensing_metrics"]["total_skus_in_stock"] == 0
    assert d_phm["procurement_summary"]["purchase_orders_count"] == 0

    # 8. Department summaries & FR-QLT indicators without confidential incident text leakage
    r_dept = dir_client.get(
        f"/api/v1/reports/department-summaries/?date_from={target_d}&date_to={target_d}"
    )
    assert r_dept.status_code == 200, _err_ctx(r_dept)
    raw_dept = r_dept.content.decode("utf-8")
    assert "SECRET_CONFIDENTIAL_INCIDENT_TITLE" not in raw_dept
    assert "SECRET_CONFIDENTIAL_PATIENT_DETAILS" not in raw_dept
    qi = _data(r_dept)["quality_operational_indicators"]
    assert qi["grievances_total"] == 1
    assert qi["incidents_medication_safety"] == 1
    assert qi["incidents_critical_sentinel"] == 1
    assert qi["infections_total"] == 1
    assert qi["audit_runs_completed"] == 1
    assert qi["average_audit_score_percent"] == 100.0
    assert qi["capa_open"] == 1
    assert qi["capa_overdue_open"] == 1
    assert qi["portal_feedback_count"] == 1

    # Invalid date range rejected
    assert (
        dir_client.get(
            f"/api/v1/reports/appointments/?date_from={next_d}&date_to={target_d}"
        ).status_code
        == 400
    )


@pytest.mark.django_db
def test_rpt_financial_reconciliation_and_double_counting_prevention(settings):
    env = _setup_rpt_env()
    hosp = env["hospital"]
    fin_client = env["client_for"](env["fin_user"], env["fin_grant"])

    target_d = date(2026, 12, 11)
    in_dt = datetime(2026, 12, 11, 11, 30, tzinfo=IST_ZONE)
    p1 = env["patient_1"]
    p2 = env["patient_2"]

    # Second hospital isolation check: must NOT leak into env["hospital"] totals
    other_hosp = HospitalProfile.objects.create(
        hospital_code="OTHR", hospital_name="Other Hospital", is_active=True
    )
    other_pat = Patient.objects.create(
        hospital=other_hosp,
        uhid=f"OTHR-2026-{uuid.uuid4().hex[:6].upper()}",
        patient_type=PatientType.REGULAR,
        first_name="Other",
        last_name="Hospital",
        age_years_estimate=30,
    )
    Invoice.objects.create(
        invoice_number=f"INV-OTHR-{uuid.uuid4().hex[:6]}",
        patient_id=other_pat.id,
        invoice_type=InvoiceType.OPD,
        gross_amount=Decimal("9999.00"),
        net_amount=Decimal("9999.00"),
        balance_due=Decimal("9999.00"),
        status=InvoiceStatus.FINAL,
        finalized_at=in_dt,
        created_by=env["fin_user"],
    )

    # Uninvoiced pending charge (INR 250.00) -> NOT double-counted in billed revenue!
    BillingChargeRequest.objects.create(
        patient_id=p1.id,
        source_module="FR-OPD",
        source_record_id=uuid.uuid4(),
        charge_key="opd-pending-1",
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        description="Pending OPD charge",
        quantity=Decimal("1.000"),
        unit_price=Decimal("250.00"),
        net_amount=Decimal("250.00"),
        status=BillingChargeStatus.PENDING,
        performed_at=in_dt,
        ordered_by_user_id=env["doc_user_1"].id,
    )

    # Invoice 1: net 1000, paid 200 (UPI), balance_due 800, open InsuranceClaim receivable 800
    inv1 = Invoice.objects.create(
        invoice_number=f"INV-RPT-1-{uuid.uuid4().hex[:6]}",
        patient_id=p1.id,
        invoice_type=InvoiceType.OPD,
        gross_amount=Decimal("1000.00"),
        net_amount=Decimal("1000.00"),
        balance_due=Decimal("800.00"),
        status=InvoiceStatus.PART_PAID,
        finalized_by=env["fin_user"],
        finalized_at=in_dt,
        created_by=env["fin_user"],
    )
    InvoiceItem.objects.create(
        invoice=inv1,
        line_number=1,
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        description="OPD Consultation",
        quantity=Decimal("2.000"),
        unit_price=Decimal("500.00"),
        net_amount=Decimal("1000.00"),
    )

    pay1 = Payment.objects.create(
        payment_number=f"PAY-RPT-1-{uuid.uuid4().hex[:6]}",
        receipt_number=f"RCP-RPT-1-{uuid.uuid4().hex[:6]}",
        invoice=inv1,
        patient_id=p1.id,
        payment_method=PaymentMethod.UPI,
        amount=Decimal("200.00"),
        transaction_reference="UPI-REF-1001",
        status=PaymentStatus.COMPLETED,
        invoice_net_amount_snapshot=Decimal("1000.00"),
        invoice_balance_before=Decimal("1000.00"),
        invoice_balance_after=Decimal("800.00"),
        recorded_by=env["fin_user"],
        paid_at=in_dt,
    )
    # Completed refund 50.00 + Requested (pending) refund 30.00
    Refund.objects.create(
        refund_number=f"RFD-RPT-1-{uuid.uuid4().hex[:6]}",
        payment=pay1,
        invoice=inv1,
        patient_id=p1.id,
        amount=Decimal("50.00"),
        reason="Overcharged line correction",
        status=RefundStatus.COMPLETED,
        requested_by=env["rec_user"],
        requested_at=in_dt,
        approved_by=env["fin_user"],
        approved_at=in_dt,
        completed_by=env["fin_user"],
        completed_at=in_dt,
        refund_method=PaymentMethod.UPI,
        transaction_reference="RFD-UPI-01",
        completion_confirmed=True,
    )
    Refund.objects.create(
        refund_number=f"RFD-RPT-2-{uuid.uuid4().hex[:6]}",
        payment=pay1,
        invoice=inv1,
        patient_id=p1.id,
        amount=Decimal("30.00"),
        reason="Pending discount review",
        status=RefundStatus.REQUESTED,
        requested_by=env["rec_user"],
        requested_at=in_dt,
    )

    # Invoice 2: Self-pay open invoice net 600, balance_due 600
    inv2 = Invoice.objects.create(
        hospital=hosp,
        invoice_number=f"INV-RPT-2-{uuid.uuid4().hex[:6]}",
        patient_id=p2.id,
        invoice_type=InvoiceType.OTHER,
        gross_amount=Decimal("600.00"),
        net_amount=Decimal("600.00"),
        balance_due=Decimal("600.00"),
        status=InvoiceStatus.FINAL,
        finalized_by=env["fin_user"],
        finalized_at=in_dt,
        created_by=env["fin_user"],
    )
    charge = BillingChargeRequest.objects.create(
        hospital=hosp, patient_id=p2.pk, source_module="FR-PHM", source_record_id=uuid.uuid4(),
        charge_key="phm-dispense", service=env["svc_card"], service_code=env["svc_card"].service_code,
        description="Synthetic unmatched pharmacy line", quantity=1, unit_price=600, net_amount=600,
        status=BillingChargeStatus.INVOICED, performed_at=in_dt, ordered_by_user_id=env["fin_user"].pk,
    )
    InvoiceItem.objects.create(
        invoice=inv2, charge_request=charge,
        line_number=1,
        service=env["svc_card"],
        service_code=env["svc_card"].service_code,
        description="Cardio Review",
        quantity=Decimal("1.000"),
        unit_price=Decimal("600.00"),
        net_amount=Decimal("600.00"),
    )

    # Invoice 3: Covered by SETTLED InsuranceClaim (450 settled + 50 TDS = 500, balance_due still 500 pending FR-FIN/BIL)
    inv3 = Invoice.objects.create(
        invoice_number=f"INV-RPT-3-{uuid.uuid4().hex[:6]}",
        patient_id=p1.id,
        invoice_type=InvoiceType.OTHER,
        gross_amount=Decimal("500.00"),
        net_amount=Decimal("500.00"),
        balance_due=Decimal("500.00"),
        status=InvoiceStatus.FINAL,
        finalized_by=env["fin_user"],
        finalized_at=in_dt,
        created_by=env["fin_user"],
    )

    insurer = InsurerMaster.objects.create(
        hospital=hosp,
        insurer_code="INS-RPT",
        name="Test Health Insurer",
        insurer_type=InsurerType.PRIVATE_INSURER,
        created_by=env["fin_user"],
        updated_by=env["fin_user"],
    )
    policy = PatientInsurancePolicy.objects.create(
        policy_record_number=f"POL-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        insurer=insurer,
        policy_number="POL-12345",
        sum_insured=Decimal("500000.00"),
        valid_from=date(2026, 1, 1),
        valid_to=date(2027, 1, 1),
        status=PolicyStatus.ACTIVE,
        created_by=env["fin_user"],
        updated_by=env["fin_user"],
    )
    InsuranceClaim.objects.create(
        claim_number=f"CLM-RPT-1-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        policy=policy,
        insurer=insurer,
        invoice=inv1,
        claimed_amount=Decimal("800.00"),
        approved_amount=Decimal("800.00"),
        receivable_amount=Decimal("800.00"),
        status=ClaimStatus.APPROVED,
        created_by=env["fin_user"],
        updated_by=env["fin_user"],
    )
    clm3 = InsuranceClaim.objects.create(
        claim_number=f"CLM-RPT-3-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        patient=p1,
        policy=policy,
        insurer=insurer,
        invoice=inv3,
        claimed_amount=Decimal("500.00"),
        approved_amount=Decimal("500.00"),
        settled_amount=Decimal("450.00"),
        receivable_amount=Decimal("0.00"),
        status=ClaimStatus.SETTLED,
        settled_at=in_dt,
        created_by=env["fin_user"],
        updated_by=env["fin_user"],
    )
    InsuranceSettlement.objects.create(
        settlement_number=f"INSSET-RPT-{uuid.uuid4().hex[:6]}",
        hospital=hosp,
        claim=clm3,
        invoice=inv3,
        insurer=insurer,
        approved_amount_snapshot=Decimal("500.00"),
        settled_amount=Decimal("450.00"),
        tds_deducted_amount=Decimal("50.00"),
        payment_reference="NEFT-INS-01",
        settlement_date=target_d,
        finance_posting_status=SettlementFinancePostingStatus.PENDING_FR_FIN_POSTING,
        outbox_event_id=uuid.uuid4(),
        settled_by=env["fin_user"],
    )

    resp = fin_client.get(
        f"/api/v1/reports/financial-summary/?date_from={target_d}&date_to={target_d}"
    )
    assert resp.status_code == 200, _err_ctx(resp)
    d = _data(resp)
    assert d["source_status"] == ReportSourceStatus.PARTIAL
    assert d["finance_ledger"]["provisional_statements"]["pnl_status"] == "provisional"
    assert d["revenue"]["finalized_invoice_count"] == 3
    assert d["revenue"]["net_billed_inr"] == "2100.00"
    sales = d["revenue"]["pharmacy_sales"]
    assert sales["billed_inr"] == "600.00"
    assert sales["dispense_linked_inr"] == "0.00"
    assert sales["line_count"] == sales["unmatched_lines"] == 1
    assert sales["return_records_to_date"] == 0
    assert d["revenue"]["uninvoiced_pending_charges"]["net_amount_inr"] == "250.00"
    assert d["revenue"]["uninvoiced_pending_charges"]["excluded_from_billed_revenue"] is True

    # Collections & refunds match payments.services.compute_collections_summary 1:1
    pay_svc_summary = compute_collections_summary(from_date=target_d, to_date=target_d)
    assert d["collections"]["gross_collected_inr"] == "200.00"
    assert d["refunds"]["completed_refunds_total_inr"] == "50.00"
    assert d["refunds"]["pending_requested_or_approved_inr"] == "30.00"
    assert d["net_collections_inr"] == pay_svc_summary["net_collected"] == "150.00"

    # Third-party claim settlement tracked separately, not mixed into counter collections
    assert d["third_party_claim_settlements"]["insurance_settled_inr"] == "450.00"
    assert d["third_party_claim_settlements"]["insurance_tds_deducted_inr"] == "50.00"
    assert d["third_party_claim_settlements"]["pending_fr_fin_posting_count"] == 1

    # Receivables prevent double-counting Invoice 1 (800 ins claim) and Invoice 3 (500 settled pending FR-FIN/BIL)
    rcv = d["receivables"]
    assert rcv["invoice_gross_balance_due_inr"] == "1900.00"
    assert rcv["insurer_claim_receivables_inr"] == "800.00"
    assert rcv["settled_claims_pending_billing_reconciliation_inr"] == "500.00"
    assert rcv["unclaimed_patient_receivables_inr"] == "600.00"
    assert rcv["net_total_receivables_inr"] == "1400.00"
    reconciliation = fin_client.get(
        f"/api/v1/reports/reconciliation/?date_from={target_d}&date_to={target_d}"
    )
    assert reconciliation.status_code == 200, _err_ctx(reconciliation)
    totals = _data(reconciliation)["source_totals"]
    assert totals["billing_finalized_invoices"] == 3
    assert totals["billing_net_billed_inr"] == "2100.00"
    assert totals["payments_gross_collected_inr"] == "200.00"
    assert totals["payments_net_collected_inr"] == pay_svc_summary["net_collected"]
    assert totals["receivables_net_total_inr"] == "1400.00"
    assert totals["pending_fr_fin_settlement_postings"] == 1
    assert _data(reconciliation)["discrepancies"]

    # Installed Finance with no posted expense lines must not imply zero spend.
    assert d["expenses"]["status"] == "unmapped_or_no_posted_gl"
    assert d["expenses"]["total_expenses_inr"] is None
    assert d["expenses"]["posted_expense_line_count"] == 0

    from apps.billing.entries import emit_balance_entry
    from apps.billing.note_tax import allocation
    from apps.inventory.contracts import reverse_pharmacy_issue_contract
    from apps.inventory.models import (
        InventoryItem,
        StockBatch,
        StockMovement,
        StockReturn,
        Store,
    )
    from apps.payments.models import InvoiceBalanceEntry

    store = Store.objects.create(hospital=hosp, store_code="SYN-PHM", name="Synthetic", store_type="pharmacy")
    sku = InventoryItem.objects.create(item_code="SYN", item_name="Synthetic", category="Medicine",
                                       unit_of_measure="unit", reorder_level=0)
    batch = StockBatch.objects.create(store=store, inventory_item=sku, batch_number="SYN-01",
                                      received_at=in_dt, unit_cost=1, quantity_on_hand=1)
    issue = StockMovement.objects.create(
        pk=charge.source_record_id, movement_number="ISS-SYN", hospital=hosp, store=store,
        inventory_item=sku, stock_batch=batch, movement_type="issue", quantity_delta=-1,
        quantity_on_hand_after=1, reserved_quantity_after=0, unit_cost=1, total_value=1,
        source_module="FR-PHM", reference_type="Dispensation", reference_id=uuid.uuid4(),
        performed_by=env["admin_user"], correlation_id=uuid.uuid4(),
    )
    reverse_pharmacy_issue_contract(original_movement_id=issue.pk, idempotency_key="synthetic-return",
                                    quantity=Decimal("1"), disposition="restock", reason="synthetic",
                                    actor_user_id=env["admin_user"].pk, correlation_id=uuid.uuid4())
    returned = StockReturn.objects.get(original_movement=issue)

    def sales_report():
        result = fin_client.get(f"/api/v1/reports/financial-summary/?date_from={target_d}&date_to={target_d}")
        assert result.status_code == 200, _err_ctx(result)
        return _data(result)["revenue"]["pharmacy_sales"]

    pending = sales_report()
    assert pending["returns_pending_review"] == 1
    assert pending["dispense_linked_inr"] == "600.00"
    assert pending["approved_return_credits_inr"] == "0.00"
    line = str(inv2.items.get().pk)
    inv2.pricing_snapshot = {"lines": {line: {"net": "600.00", "tax": "0.00", "components": {},
                                              "policy_id": "fixture", "treatment": "exempt"}}}
    settings.BILLING_NOTE_ALLOCATIONS = {str(hosp.pk): {"SYN-RETURN": {
        "approved": True, "approval_reference": "fixture", "invoice_id": str(inv2.pk),
        "kind": "credit", "currency": "INR", "particulars": {"change": "synthetic"},
        "evidence": "fixture", "cause": "return", "return_reference": returned.return_number,
        "line_id": line, "policy_id": "fixture", "base": "100.00", "components": {},
    }}}
    common = dict(invoice=inv2, hospital=hosp, maker=env["admin_user"], reviewer=env["fin_user"],
                  decision="approved", decided_at=timezone.now(), amount=Decimal("100.00"), reason="synthetic")
    credit = InvoiceBalanceEntry(**common, reference="SYN-RETURN", kind="credit")
    proof = allocation(inv2, credit)
    credit.save()
    emit_balance_entry(inv2, credit, inv2.balance_due, proof)
    reconciled = sales_report()
    assert reconciled["credited_returns"] == 1
    assert reconciled["returns_pending_review"] == 0
    assert reconciled["approved_return_credits_inr"] == "100.00"
    from rest_framework.exceptions import ValidationError

    with pytest.raises(ValidationError, match="already credited"):
        allocation(inv2, credit)
    undo = InvoiceBalanceEntry(**common, reference="SYN-UNDO", kind="reversal", original=credit)
    proof = allocation(inv2, undo)
    undo.save()
    emit_balance_entry(inv2, undo, inv2.balance_due, proof)
    assert sales_report() == pending
    # A reversal releases the reference for a new independent review, never a second active credit.
    assert allocation(inv2, credit)["return_reference"] == returned.return_number


@pytest.mark.django_db
def test_rpt_role_scoped_dashboards_dept_isolation_and_patient_drilldown():
    env = _setup_rpt_env()
    dir_client = env["client_for"](env["dir_user"], env["dir_grant"])
    doc_client = env["client_for"](env["doc_user_1"], env["doc1_grant"])
    nur_client = env["client_for"](env["nur1_user"], env["nur1_grant"])
    phm_client = env["client_for"](env["phm_user"], env["phm_grant"])
    lab_client = env["client_for"](env["lab_user"], env["lab_grant"])
    fin_client = env["client_for"](env["fin_user"], env["fin_grant"])
    rec_client = env["client_for"](env["rec_user"], env["rec_grant"])
    it_client = env["client_for"](env["it_user"], env["it_grant"])
    pat_client = env["client_for"](env["pat_user"], env["pat_grant"])

    today_ist = timezone.now().astimezone(IST_ZONE).date()
    in_dt = datetime.combine(today_ist, dt_time(11, 0), tzinfo=IST_ZONE)
    p1 = env["patient_1"]
    p2 = env["patient_2"]
    enc_opd = Encounter.objects.create(
        encounter_number=f"ENC-OPD-{uuid.uuid4().hex[:6]}",
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        visit_type=VisitType.NEW,
        status=EncounterStatus.IN_PROGRESS,
        created_by=env["doc_user_1"],
    )
    Encounter.objects.filter(id=enc_opd.id).update(created_at=in_dt)
    enc_card = Encounter.objects.create(
        encounter_number=f"ENC-CRD-{uuid.uuid4().hex[:6]}",
        patient=p2,
        doctor=env["doc_profile_2"],
        department=env["cardio_dept"],
        visit_type=VisitType.NEW,
        status=EncounterStatus.IN_PROGRESS,
        created_by=env["doc_user_2"],
    )
    Encounter.objects.filter(id=enc_card.id).update(created_at=in_dt)

    # Management (R-02): aggregate dashboard 200, NO patient PII, patient-drilldown 403 until separately authorized
    r_dir_dash = dir_client.get(f"/api/v1/reports/dashboard/?date_from={today_ist}&date_to={today_ist}")
    assert r_dir_dash.status_code == 200, _err_ctx(r_dir_dash)
    dash_body = _data(r_dir_dash)
    assert dash_body["role_scope"]["aggregate_only"] is True
    assert dash_body["role_scope"]["patient_drilldown_authorized"] is False
    assert p1.uhid not in r_dir_dash.content.decode("utf-8")

    r_dir_drill_denied = dir_client.get(
        f"/api/v1/reports/patient-drilldown/?date_from={today_ist}&date_to={today_ist}"
    )
    assert r_dir_drill_denied.status_code == 403, _err_ctx(r_dir_drill_denied)

    # Separately authorize R-02 for patient_drilldown
    _grant_perm(
        env["roles"]["R-02"], "FR-RPT", "patient_drilldown", PermissionAction.VIEW, ScopeType.HOSPITAL
    )
    r_dir_drill_ok = dir_client.get(
        f"/api/v1/reports/patient-drilldown/?date_from={today_ist}&date_to={today_ist}"
    )
    assert r_dir_drill_ok.status_code == 200, _err_ctx(r_dir_drill_ok)
    uhids_dir = {row["uhid"] for row in _data(r_dir_drill_ok)}
    assert {p1.uhid, p2.uhid}.issubset(uhids_dir)
    assert AuditEvent.objects.filter(
        action="rpt.patient_drilldown.viewed", actor_user=env["dir_user"]
    ).exists()

    from apps.reporting.services import _report_to_export_tables

    _grant_perm(env["roles"]["R-03"], "FR-RPT", "patient_volume_report",
                PermissionAction.VIEW, ScopeType.DEPARTMENT)
    visits = _data(doc_client.get(f"/api/v1/reports/patient-volumes/?date_from={today_ist}"))
    assert visits["registrations"] == {"scope_level": "hospital", "available": False}
    assert visits["daily_visits"][0]["opd_encounters"] == 1
    sections, _, _ = _report_to_export_tables(report_key=ReportKey.PATIENT_VOLUMES, payload=visits)
    assert all("Registration" not in row[0] for row in sections[0]["rows"])

    # R-03 Doctor: department-scoped dashboard, cross-dept 403, finance 403, own-dept drilldown only
    r_doc_dash = doc_client.get(f"/api/v1/reports/dashboard/?date_from={today_ist}&date_to={today_ist}")
    assert r_doc_dash.status_code == 200, _err_ctx(r_doc_dash)
    doc_dash = _data(r_doc_dash)
    assert doc_dash["role_scope"]["scope_level"] == "department"
    assert "financial_summary" in doc_dash["role_scope"]["restricted_sections"]
    assert "billed_service_line_revenue_inr" not in doc_dash["sections"]["department_summaries"]["departments"][0]

    assert doc_client.get("/api/v1/reports/financial-summary/").status_code == 403
    assert (
        doc_client.get(
            f"/api/v1/reports/clinical-volumes/?department_id={env['cardio_dept'].id}"
        ).status_code
        == 403
    )
    r_doc_drill = doc_client.get(
        f"/api/v1/reports/patient-drilldown/?date_from={today_ist}&date_to={today_ist}"
    )
    assert r_doc_drill.status_code == 200, _err_ctx(r_doc_drill)
    doc_uhids = {row["uhid"] for row in _data(r_doc_drill)}
    assert p1.uhid in doc_uhids
    assert p2.uhid not in doc_uhids

    url = f"/api/v1/reports/patient-drilldown/?date_from={today_ist}&date_to={today_ist}"
    for client, expected in ((dir_client, [p2.uhid]), (doc_client, [])):
        response = client.get(f"{url}&search={p2.uhid.lower()}")
        assert response.status_code == 200, _err_ctx(response)
        assert [row["uhid"] for row in _data(response)] == expected

    first_two = [row["uhid"] for row in _data(r_dir_drill_ok)[:2]]
    for page, expected_id in enumerate(first_two, start=1):
        response = dir_client.get(f"{url}&page_size=1&page={page}")
        assert response.status_code == 200, _err_ctx(response)
        assert [row["uhid"] for row in _data(response)] == [expected_id]

    # Specialty role boundaries & denied portals
    assert nur_client.get("/api/v1/reports/dashboard/").status_code == 200
    assert nur_client.get("/api/v1/reports/patient-drilldown/").status_code == 403
    assert phm_client.get("/api/v1/reports/pharmacy-stock/").status_code == 200
    assert phm_client.get("/api/v1/reports/financial-summary/").status_code == 403
    assert lab_client.get("/api/v1/reports/lab-volumes/").status_code == 200
    assert lab_client.get("/api/v1/reports/pharmacy-stock/").status_code == 403
    assert fin_client.get("/api/v1/reports/financial-summary/").status_code == 200
    assert fin_client.get("/api/v1/reports/lab-volumes/").status_code == 403
    assert rec_client.get("/api/v1/reports/appointments/").status_code == 200
    assert rec_client.get("/api/v1/reports/financial-summary/").status_code == 403
    assert it_client.get("/api/v1/reports/dashboard/").status_code == 403
    assert pat_client.get("/api/v1/reports/dashboard/").status_code == 403


@pytest.mark.django_db
def test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization():
    env = _setup_rpt_env()
    dir_client = env["client_for"](env["dir_user"], env["dir_grant"])
    fin_client = env["client_for"](env["fin_user"], env["fin_grant"])
    phm_client = env["client_for"](env["phm_user"], env["phm_grant"])
    nur_client = env["client_for"](env["nur1_user"], env["nur1_grant"])
    rec_client = env["client_for"](env["rec_user"], env["rec_grant"])

    # Create department with formula-injection payload in name to prove openpyxl neutralizes it
    Department.objects.create(
        hospital=env["hospital"],
        code="INJ",
        name="=1+1",
        is_clinical=False,
        allows_appointments=False,
    )

    today_ist = timezone.now().astimezone(IST_ZONE).date()

    # 1. Finance PDF direct export -> valid %PDF bytes + AuditEvent + ReportExportRecord
    r_pdf = fin_client.get(
        f"/api/v1/reports/export/?report_key=financial_summary&export_format=pdf&date_from={today_ist}&date_to={today_ist}"
    )
    assert r_pdf.status_code == 200, _err_ctx(r_pdf)
    assert r_pdf["Content-Type"] == "application/pdf"
    assert r_pdf["X-Content-Type-Options"] == "nosniff"
    assert r_pdf.content.startswith(b"%PDF-")
    assert AuditEvent.objects.filter(
        action="rpt.report.exported", actor_user=env["fin_user"]
    ).exists()

    # 2. XLSX export with malicious "=1+1" cell -> neutralized with leading apostrophe & string cell type
    r_xlsx = dir_client.get(
        f"/api/v1/reports/export/?report_key=department_summaries&export_format=xlsx&date_from={today_ist}&date_to={today_ist}"
    )
    assert r_xlsx.status_code == 200, _err_ctx(r_xlsx)
    assert (
        r_xlsx["Content-Type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert r_xlsx.content.startswith(b"PK")
    wb = load_workbook(BytesIO(r_xlsx.content), data_only=False)
    dept_sheet = wb["Department Operational Summa"]
    found_escaped = False
    for row in dept_sheet.iter_rows(min_row=2, values_only=False):
        for cell in row:
            if cell.value == "'=1+1":
                assert cell.data_type == "s"
                found_escaped = True
    assert found_escaped, "Expected injected '=1+1' department name to be apostrophe-escaped"

    # 3. Export RBAC parity: same permissions enforced as UI
    # Management without patient_drilldown permission cannot export patient_drilldown
    assert (
        dir_client.get(
            f"/api/v1/reports/export/?report_key=patient_drilldown&export_format=pdf&date_from={today_ist}&date_to={today_ist}"
        ).status_code
        == 403
    )
    # Pharmacist can export pharmacy_stock but NOT financial_summary
    assert (
        phm_client.get(
            f"/api/v1/reports/export/?report_key=pharmacy_stock&export_format=xlsx&date_from={today_ist}&date_to={today_ist}"
        ).status_code
        == 200
    )
    assert (
        phm_client.get(
            f"/api/v1/reports/export/?report_key=financial_summary&export_format=pdf&date_from={today_ist}&date_to={today_ist}"
        ).status_code
        == 403
    )
    # Nurse has NO EXPORT permission
    assert (
        nur_client.get(
            f"/api/v1/reports/export/?report_key=bed_occupancy&export_format=pdf&date_from={today_ist}&date_to={today_ist}"
        ).status_code
        == 403
    )

    # 4. Re-download of existing financial export by Receptionist (has EXPORT, lacks financial_report) -> 403
    exp_create = fin_client.post(
        "/api/v1/reports/exports/",
        {
            "report_key": ReportKey.FINANCIAL_SUMMARY,
            "export_format": ReportFormat.PDF,
            "date_from": today_ist.isoformat(),
            "date_to": today_ist.isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"exp-rbac-{uuid.uuid4()}",
    )
    assert exp_create.status_code == 201, _err_ctx(exp_create)
    exp_id = _data(exp_create)["id"]
    assert rec_client.get(f"/api/v1/reports/exports/{exp_id}/download/").status_code == 403
    r_dl = fin_client.get(f"/api/v1/reports/exports/{exp_id}/download/")
    assert r_dl.status_code == 200, _err_ctx(r_dl)
    assert r_dl.content.startswith(b"%PDF-")


@pytest.mark.django_db(transaction=True)
def test_rpt_idempotency_concurrency_rollback_and_seed_demo():
    env = _setup_rpt_env()
    dir_client = env["client_for"](env["dir_user"], env["dir_grant"])
    today_ist = timezone.now().astimezone(IST_ZONE).date()

    # 1. Missing Idempotency-Key -> 400
    r_missing = dir_client.post(
        "/api/v1/reports/exports/",
        {
            "report_key": ReportKey.BED_OCCUPANCY,
            "export_format": ReportFormat.PDF,
            "date_from": today_ist.isoformat(),
            "date_to": today_ist.isoformat(),
        },
        format="json",
    )
    assert r_missing.status_code == 400, _err_ctx(r_missing)

    # 2. Create -> Replay -> Mismatch 409
    idem_key = f"rpt-exp-{uuid.uuid4()}"
    payload = {
        "report_key": ReportKey.BED_OCCUPANCY,
        "export_format": ReportFormat.PDF,
        "date_from": today_ist.isoformat(),
        "date_to": today_ist.isoformat(),
    }
    r1 = dir_client.post(
        "/api/v1/reports/exports/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert r1.status_code == 201, _err_ctx(r1)
    assert r1.data["links"]["replayed"] is False

    r2 = dir_client.post(
        "/api/v1/reports/exports/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert r2.status_code == 201, _err_ctx(r2)
    assert r2.data["links"]["replayed"] is True
    assert _data(r2)["id"] == _data(r1)["id"]
    assert ReportExportRecord.objects.filter(export_number=_data(r1)["export_number"]).count() == 1

    r_mismatch = dir_client.post(
        "/api/v1/reports/exports/",
        {**payload, "export_format": ReportFormat.XLSX},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert r_mismatch.status_code == 409, _err_ctx(r_mismatch)

    # 3. Rollback on injected outbox failure (verify failure path was actually reached)
    before_exp_count = ReportExportRecord.objects.count()
    before_audit_count = AuditEvent.objects.filter(action="rpt.report.exported").count()
    before_seq_val = DocumentNumberSequence.objects.get(
        document_type="RPT_EXPORT", financial_year="2026-27"
    ).current_value
    rb_key = f"rpt-rb-{uuid.uuid4()}"
    with patch(
        "apps.reporting.services.IntegrationOutbox.objects.create",
        side_effect=RuntimeError("simulated_outbox_crash"),
    ) as mock_outbox:
        r_rb = dir_client.post(
            "/api/v1/reports/exports/",
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
        assert r_rb.status_code == 500, _err_ctx(r_rb)
        mock_outbox.assert_called_once()
    assert ReportExportRecord.objects.count() == before_exp_count
    assert AuditEvent.objects.filter(action="rpt.report.exported").count() == before_audit_count
    assert (
        DocumentNumberSequence.objects.get(
            document_type="RPT_EXPORT", financial_year="2026-27"
        ).current_value
        == before_seq_val
    )

    # Same key succeeds after rollback recovery
    r_recov = dir_client.post(
        "/api/v1/reports/exports/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert r_recov.status_code == 201, _err_ctx(r_recov)
    assert ReportExportRecord.objects.count() == before_exp_count + 1

    # 4. Concurrent idempotent export race (connections closed per worker)
    conc_key = f"rpt-conc-{uuid.uuid4()}"
    before_conc = ReportExportRecord.objects.count()

    def _worker(_idx: int):
        try:
            c = env["client_for"](env["dir_user"], env["dir_grant"])
            resp = c.post(
                "/api/v1/reports/exports/",
                {
                    "report_key": ReportKey.APPOINTMENTS,
                    "export_format": ReportFormat.XLSX,
                    "date_from": today_ist.isoformat(),
                    "date_to": today_ist.isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=conc_key,
            )
            return resp.status_code, (_data(resp)["id"] if resp.status_code == 201 else None)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(4)))
    assert all(code == 201 for code, _ in results), results
    assert len({eid for _, eid in results}) == 1
    assert ReportExportRecord.objects.count() == before_conc + 1

    # 5. seed_demo idempotency and R-03 department-only scope invariant
    with override_settings(DEBUG=True):
        call_command("seed_demo")
        seq_val = DocumentNumberSequence.objects.get(
            document_type="RPT_EXPORT", financial_year="2026-27"
        ).current_value
        call_command("seed_demo")

    assert (
        DocumentNumberSequence.objects.get(
            document_type="RPT_EXPORT", financial_year="2026-27"
        ).current_value
        == seq_val
    )
    r03_scopes = list(
        RolePermission.objects.filter(role__code="R-03").values_list("scope_type", flat=True)
    )
    assert r03_scopes and all(s == ScopeType.DEPARTMENT for s in r03_scopes)
    assert not RolePermission.objects.filter(
        role__code="R-02",
        permission__module_code="FR-RPT",
        permission__resource_code="patient_drilldown",
    ).exists()


@pytest.mark.django_db
def test_stock_report_reconciles_posted_grn_without_pharmacy():
    from apps.inventory.contracts import (
        get_inventory_valuation_and_alert_summary,
        receive_grn_stock_contract,
    )
    from apps.inventory.models import InventoryItem, Store

    env = _setup_rpt_env()
    hospital = env["hospital"]
    store = Store.objects.create(
        hospital=hospital, store_code="RPT", name="Central", store_type="central"
    )
    item = InventoryItem.objects.create(
        item_code="RPT-GLOVE",
        item_name="Gloves",
        category="PPE",
        unit_of_measure="box",
        reorder_level=Decimal("1"),
        is_batch_tracked=True,
        is_expiry_tracked=True,
    )
    receive_grn_stock_contract(
        hospital_id=hospital.id,
        store_id=store.id,
        item_code=item.item_code,
        batch_number="RPT-01",
        expiry_date=timezone.localdate() + timedelta(days=10),
        unit_cost=Decimal("4.00"),
        quantity=Decimal("3"),
        grn_reference="GRN-RPT-01",
        vendor_reference="SUP-RPT",
        actor_user_id=env["admin_user"].id,
        correlation_id=uuid.uuid4(),
    )
    ledger = get_inventory_valuation_and_alert_summary(hospital_id=hospital.id)
    client = env["client_for"](env["dir_user"], env["dir_grant"])
    response = client.get("/api/v1/reports/pharmacy-stock/")
    assert response.status_code == 200, response.content
    stock = _data(response)["stock_and_dispensing_metrics"]
    assert stock["total_skus_in_stock"] == ledger["active_skus_in_stock"] == 1
    assert (
        stock["near_expiry_batches_count"] == ledger["near_expiry_batches_count"] == 1
    )
    assert (
        Decimal(stock["stock_valuation_inr"])
        == Decimal(ledger["valuation"]["total_stock_value_inr"])
        == Decimal("12.00")
    )
    assert stock["dispensed_prescriptions_count"] is None


@pytest.mark.django_db
@override_settings(NEXTCARE_HOSPITAL_CODE="NO-MATCHING-HOSPITAL")
def test_rpt_hospital_resolution_fails_closed_when_unscoped_grant_is_ambiguous():
    first = HospitalProfile.objects.create(
        hospital_code="RPT-SCOPE-1",
        hospital_name="First Scope Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    second = HospitalProfile.objects.create(
        hospital_code="RPT-SCOPE-2",
        hospital_name="Second Scope Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    grant = SimpleNamespace(user_role=SimpleNamespace(department=None))

    with pytest.raises(NextCareApiError) as error:
        resolve_hospital_for_grant(grant)
    assert error.value.code == "HOSPITAL_SCOPE_UNRESOLVED"
    assert error.value.status_code == 403

    department = Department.objects.create(
        hospital=second,
        code="RPT-SCOPE-DEPT",
        name="Second Hospital Department",
        is_clinical=False,
        allows_appointments=False,
    )
    grant.user_role.department = department
    assert resolve_hospital_for_grant(grant).id == second.id
    assert resolve_hospital_for_grant(grant).id != first.id


@pytest.mark.django_db
def test_regional_report_export_uses_hospital_template_for_pdf_and_xlsx():
    from unittest.mock import patch

    from apps.administration.presentation_models import DocumentPresentationVersion
    from apps.common.regional_pdf import render_regional_pdf
    env = _setup_rpt_env()
    client = env["client_for"](env["fin_user"], env["fin_grant"])
    DocumentPresentationVersion.objects.create(hospital=env["hospital"], kind="report",
        language="hi", version=1, header="Synthetic {document_number}", footer="Synthetic footer",
        reason="Synthetic test", created_by=env["fin_user"])
    today = timezone.now().astimezone(IST_ZONE).date().isoformat()
    base = f"/api/v1/reports/export/?report_key=financial_summary&language=hi&date_from={today}&date_to={today}"
    with patch("apps.common.regional_pdf.render_regional_pdf", wraps=render_regional_pdf) as renderer:
        pdf = client.get(base + "&export_format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    presentation = renderer.call_args.kwargs["presentation"]
    assert presentation["language"] == "hi" and presentation["header"].startswith("Synthetic ")
    xlsx = client.get(base + "&export_format=xlsx")
    assert xlsx.status_code == 200
    sheet = load_workbook(BytesIO(xlsx.content)).active
    assert sheet.oddHeader.center.text.startswith("Synthetic ")
    assert sheet.oddFooter.center.text == "Synthetic footer"


@pytest.mark.django_db
def test_rpt_doctor_status_and_ordering_filters_and_validation():
    env = _setup_rpt_env()
    doc1, doc2 = env["doc_profile_1"], env["doc_profile_2"]
    p1, p2 = env["patient_1"], env["patient_2"]
    target_d = date(2026, 6, 15)
    in_win_dt = timezone.make_aware(datetime(2026, 6, 15, 10))
    Appointment.objects.create(
        appointment_number=f"APT-RPT-1-{uuid.uuid4().hex[:6]}",
        patient=p1,
        doctor=env["doc_profile_1"],
        department=env["opd_dept"],
        schedule=env["sched_1"],
        service=env["svc_gen"],
        service_code=env["svc_gen"].service_code,
        appointment_date=target_d,
        start_at=in_win_dt,
        end_at=in_win_dt + timedelta(minutes=15),
        visit_type=VisitType.NEW,
        booking_source=BookingSource.COUNTER,
        status=AppointmentStatus.COMPLETED,
    )
    Appointment.objects.create(
        appointment_number=f"APT-RPT-2-{uuid.uuid4().hex[:6]}",
        patient=p2,
        doctor=env["doc_profile_2"],
        department=env["cardio_dept"],
        schedule=env["sched_2"],
        service=env["svc_card"],
        service_code=env["svc_card"].service_code,
        appointment_date=target_d,
        start_at=in_win_dt + timedelta(minutes=15),
        end_at=in_win_dt + timedelta(minutes=30),
        visit_type=VisitType.FOLLOW_UP,
        booking_source=BookingSource.PORTAL,
        status=AppointmentStatus.CANCELLED,
    )
    c_admin = env["client_for"](env["adm_user"], env["adm_grant"])
    # RPT-038: doctor_id filters before aggregation
    r_doc1 = c_admin.get(
        f"/api/v1/reports/appointments/?date_from=2026-06-15&date_to=2026-06-15&doctor_id={doc1.id}"
    )
    assert r_doc1.status_code == 200
    assert _data(r_doc1)["appointments"]["total"] == 1

    # RPT-039: status filters before aggregation & rejects unsupported values
    r_st = c_admin.get(
        "/api/v1/reports/appointments/?date_from=2026-06-15&date_to=2026-06-15&status=completed"
    )
    assert r_st.status_code == 200
    assert _data(r_st)["appointments"]["total"] == 1

    r_bad_st = c_admin.get(
        "/api/v1/reports/appointments/?date_from=2026-06-15&date_to=2026-06-15&status=not_a_real_status"
    )
    assert r_bad_st.status_code == 400

    # RPT-041: allowlisted ordering & rejection of arbitrary ORM traversal
    _grant_perm(env["roles"]["R-02"], "FR-RPT", "patient_drilldown", PermissionAction.VIEW)
    authorized = env["client_for"](env["dir_user"], env["dir_grant"])
    r_ord = authorized.get(
        "/api/v1/reports/patient-drilldown/?date_from=2026-06-01&date_to=2026-06-30&ordering=uhid"
    )
    assert r_ord.status_code == 200
    r_bad_ord = authorized.get(
        "/api/v1/reports/patient-drilldown/?date_from=2026-06-01&date_to=2026-06-30&ordering=hospital__id"
    )
    assert r_bad_ord.status_code == 400

    # RPT-038: department-scoped user denied cross-department doctor_id
    c_dept = env["client_for"](env["nur1_user"], env["nur1_grant"])
    r_cross_dept = c_dept.get(
        f"/api/v1/reports/appointments/?date_from=2026-06-15&date_to=2026-06-15&doctor_id={doc2.id}"
    )
    assert r_cross_dept.status_code == 403


@pytest.mark.django_db
def test_rpt_expense_lifecycle_and_finance_ledger_reporting():
    from apps.finance.models import (
        AccountNormalBalance,
        AccountType,
        FinanceAccount,
        FinanceExpenseDraft,
        FinanceExpenseDraftStatus,
        FinancialPeriod,
        FiscalYear,
        JournalEntry,
        JournalEntryStatus,
        JournalLine,
    )

    env = _setup_rpt_env()
    hosp = env["hospital"]
    c_fin = env["client_for"](env["fin_user"], env["fin_grant"])

    FinanceExpenseDraft.objects.create(
        hospital=hosp,
        expense_date=date(2026, 6, 15),
        payee_name="Synthetic Vendor",
        description="Draft supplies",
        amount=Decimal("500.00"),
        status=FinanceExpenseDraftStatus.DRAFT,
    )

    fy = FiscalYear.objects.create(
        hospital=hosp,
        name="FY 2026",
        starts_on=date(2026, 4, 1),
        ends_on=date(2027, 3, 31),
    )
    fp = FinancialPeriod.objects.create(
        hospital=hosp,
        fiscal_year=fy,
        name="June 2026",
        starts_on=date(2026, 6, 1),
        ends_on=date(2026, 6, 30),
    )
    exp_acct = FinanceAccount.objects.create(
        hospital=hosp,
        code="5001",
        name="Medical Supplies Expense",
        account_type=AccountType.EXPENSE,
        normal_balance=AccountNormalBalance.DEBIT,
    )
    cash_acct = FinanceAccount.objects.create(
        hospital=hosp,
        code="1001",
        name="Cash",
        account_type=AccountType.ASSET,
        normal_balance=AccountNormalBalance.DEBIT,
    )
    je = JournalEntry.objects.create(
        hospital=hosp,
        entry_number="JE-RPT-001",
        period=fp,
        entry_date=date(2026, 6, 15),
        description="Posted expense entry",
        status=JournalEntryStatus.DRAFT,
        created_by_id=env["fin_user"].id,
        total_debit=Decimal("1200.00"),
        total_credit=Decimal("1200.00"),
    )
    JournalLine.objects.create(entry=je, account=exp_acct, debit=Decimal("1200.00"), credit=Decimal("0.00"))
    JournalLine.objects.create(entry=je, account=cash_acct, debit=Decimal("0.00"), credit=Decimal("1200.00"))

    from apps.finance.services import (
        approve_journal_entry,
        post_journal_entry,
        submit_journal_entry,
    )

    args = {"hospital_id": hosp.pk, "entry_id": je.pk, "request": None}
    submit_journal_entry(**args, actor=env["fin_user"])
    approve_journal_entry(**args, actor=env["dir_user"])
    post_journal_entry(**args, actor=env["fin_user"])

    r_exp = c_fin.get("/api/v1/reports/finance-expenses/?date_from=2026-06-01&date_to=2026-06-30")
    assert r_exp.status_code == 200
    exp_data = _data(r_exp)
    assert exp_data["expense_drafts"]["is_gl_recognized"] is False
    assert exp_data["lifecycle_summary"]["draft_or_submitted_count"] == 1
    assert exp_data["lifecycle_summary"]["gl_recognized_amount_inr"] == "1200.00"

    r_fin = c_fin.get("/api/v1/reports/financial-summary/?date_from=2026-06-01&date_to=2026-06-30")
    assert r_fin.status_code == 200
    fin_data = _data(r_fin)
    tb = fin_data["finance_ledger"]["trial_balance"]
    assert tb["posted_journal_count"] == 1
    assert tb["is_balanced"] is True
    assert tb["posted_debit_total_inr"] == "1200.00"
    from apps.reporting.services import _report_to_export_tables

    ledger = fin_data["finance_ledger"]
    assert ledger["account_reconciliation"]["movement_matches_ledger"]
    assert ledger["account_reconciliation"]["closing_debit_inr"] == "1200.00"
    assert ledger["account_reconciliation"]["closing_credit_inr"] == "1200.00"
    sections, _, _ = _report_to_export_tables(report_key=ReportKey.FINANCIAL_SUMMARY, payload=fin_data)
    assert ["Expenses", "Posted net expense (INR)", "1200.00"] in sections[0]["rows"]
    assert ["Provisional surplus", "-1200.00"] in sections[1]["rows"]
    assert len(sections[2]["rows"]) == 2
    later = _data(c_fin.get("/api/v1/reports/financial-summary/?date_from=2026-06-16&date_to=2026-06-30"))
    carried = later["finance_ledger"]["account_reconciliation"]
    assert carried["opening_credit_inr"] == carried["closing_credit_inr"] == "1200.00"
    assert carried["opening_debit_inr"] == carried["closing_debit_inr"] == "1200.00"
    assert later["finance_ledger"]["trial_balance"]["posted_line_count"] == 0
    assert later["expenses"]["total_expenses_inr"] is None
    url = "/api/v1/reports/reconciliation/?date_from=2026-06-01&date_to=2026-06-30"
    full = _data(c_fin.get(url))["source_totals"]
    assert full["finance_posted_journals_in_period"] == 1
    assert full["finance_posted_debits_inr"] == full["finance_posted_credits_inr"] == "1200.00"
    scoped = _data(c_fin.get(f"{url}&department_id={env['cardio_dept'].id}"))["source_totals"]
    assert scoped["finance_posted_journals_in_period"] == 0
    assert scoped["finance_balance_scope"] == "department_lines_only"
    assert fin_data["finance_ledger"]["provisional_statements"]["pnl_status"] == "provisional"
    assert RolePermission.objects.filter(
        role=env["fin_grant"].user_role.role,
        permission__module_code="FR-RPT",
        permission__resource_code="financial_report",
        permission__action=PermissionAction.VIEW,
    ).update(scope_type=ScopeType.DEPARTMENT)
    assert c_fin.get(url).status_code == 403
    assert c_fin.get(url.replace("reconciliation", "financial-summary")).status_code == 403
    dashboard = _data(c_fin.get(url.replace("reconciliation", "dashboard")))
    assert "financial_summary" not in dashboard["sections"]
    assert "finance_expenses" not in dashboard["sections"]


@pytest.mark.django_db
def test_rpt_scoped_maintenance_room_and_medication_sources():
    from types import SimpleNamespace

    from apps.assets.models import Asset, AssetCategory, MaintenancePlan
    from apps.operation_theatre.models import OtRoom
    from apps.reporting.services import (
        build_asset_maintenance_report,
        build_nursing_mar_report,
        build_ot_utilization_report,
    )

    env = _setup_rpt_env()
    hospital = env["hospital"]
    today = timezone.now().astimezone(IST_ZONE).date()
    start = datetime.combine(today, dt_time.min, tzinfo=IST_ZONE)
    options = dict(actor=SimpleNamespace(hospital=hospital), department=env["opd_dept"],
                   start_date=today, end_date=today, start_dt=start, end_dt=start + timedelta(days=1))
    category = AssetCategory.objects.create(code="RPT-FIX", name="Report equipment")
    for index, department in enumerate((env["opd_dept"], env["cardio_dept"])):
        key = f"FIX-{index}"
        asset = Asset.objects.create(category=category, name=key, asset_tag_number=key,
                                     asset_code=key, current_department=department)
        for offset in (-1, 0, 7, 8):
            MaintenancePlan.objects.create(
                asset=asset, plan_code=f"{key}-{offset}", title=key,
                next_due_date=today + timedelta(days=offset),
            )
        OtRoom.objects.create(
            hospital=hospital, department=department, room_code=key, name=key,
            created_by=env["admin_user"], updated_by=env["admin_user"],
        )
    alerts = build_asset_maintenance_report(**options)
    assert alerts["assets"]["total_assets"] == 1
    assert alerts["maintenance_alerts"]["overdue_maintenance_plans"] == 1
    assert alerts["maintenance_alerts"]["upcoming_maintenance_plans_7d"] == 2
    assert build_ot_utilization_report(**options)["ot_rooms"]["active_rooms"] == 1
    assert build_nursing_mar_report(**options)["medication_administration"] == {"total": 0, "by_status": {}}
