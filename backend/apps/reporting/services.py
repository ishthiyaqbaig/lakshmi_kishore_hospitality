from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Avg, Count, DecimalField, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    QueueToken,
    QueueTokenStatus,
)
from apps.audit.models import AuditOutcome
from apps.beds.models import (
    Bed,
    BedAllocation,
    BedEventType,
    BedStatus,
    BedTransferHistory,
)
from apps.billing.access import hospital_id_for_grant
from apps.billing.models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
)
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.emergency.models import EmergencyVisit, ErVisitStatus
from apps.government_schemes.models import (
    GovClaimStatus,
    GovSchemeClaim,
    GovSchemeSettlement,
    GovSettlementFinancePostingStatus,
)
from apps.iam.models import PermissionAction, ScopeType, User
from apps.iam.role_policy import grant_bindings
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.insurance.models import (
    ClaimStatus,
    InsuranceClaim,
    InsuranceSettlement,
    SettlementFinancePostingStatus,
)
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.models import Admission, AdmissionStatus
from apps.laboratory.models import (
    LabAbnormalFlag,
    LabItemStatus,
    LabOrder,
    LabOrderItem,
    LabOrderStatus,
    LabReport,
    LabReportStatus,
    LabSample,
    LabSampleStatus,
)
from apps.opd.models import (
    Encounter,
    EncounterStatus,
    OpdAdmissionRecommendation,
    OpdReferral,
)
from apps.patients.models import (
    IdentityStatus,
    Patient,
    PatientPortalFeedback,
)
from apps.payments.models import (
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    RefundStatus,
)
from apps.prescriptions.models import (
    Medicine,
    Prescription,
    PrescriptionItem,
    PrescriptionStatus,
)
from apps.quality.models import (
    AuditChecklistStatus,
    CapaStatus,
    GrievanceStatus,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    QualityAuditRun,
    QualityCapaAction,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
)

from .exports import build_reporting_pdf, build_reporting_xlsx, format_inr
from .models import (
    ReportExportRecord,
    ReportFormat,
    ReportKey,
    ReportSourceStatus,
)

logger = logging.getLogger("nextcare.reporting")
IST_ZONE = ZoneInfo("Asia/Kolkata")
ZERO_INR = Decimal("0.00")
MAX_DATE_RANGE_DAYS = 366

REPORT_REQUIRED_VIEW_PERMISSION: dict[str, tuple[str, str, str]] = {
    ReportKey.DASHBOARD: ("FR-RPT", "dashboard", PermissionAction.VIEW),
    ReportKey.PATIENT_VOLUMES: ("FR-RPT", "patient_volume_report", PermissionAction.VIEW),
    ReportKey.CLINICAL_VOLUMES: ("FR-RPT", "clinical_volume_report", PermissionAction.VIEW),
    ReportKey.APPOINTMENTS: ("FR-RPT", "appointment_report", PermissionAction.VIEW),
    ReportKey.BED_OCCUPANCY: ("FR-RPT", "bed_occupancy_report", PermissionAction.VIEW),
    ReportKey.LAB_VOLUMES: ("FR-RPT", "lab_report", PermissionAction.VIEW),
    ReportKey.PHARMACY_STOCK: ("FR-RPT", "pharmacy_report", PermissionAction.VIEW),
    ReportKey.FINANCIAL_SUMMARY: ("FR-RPT", "financial_report", PermissionAction.VIEW),
    ReportKey.DEPARTMENT_SUMMARIES: ("FR-RPT", "department_summary", PermissionAction.VIEW),
    ReportKey.PATIENT_DRILLDOWN: ("FR-RPT", "patient_drilldown", PermissionAction.VIEW),
    ReportKey.HR_SUMMARY: ("FR-RPT", "department_summary", PermissionAction.VIEW),
    ReportKey.ATTENDANCE_SUMMARY: ("FR-RPT", "department_summary", PermissionAction.VIEW),
    ReportKey.PAYROLL_SUMMARY: ("FR-RPT", "department_summary", PermissionAction.VIEW),
    ReportKey.FINANCE_EXPENSES: ("FR-RPT", "financial_report", PermissionAction.VIEW),
    ReportKey.NURSING_MAR: ("FR-RPT", "clinical_volume_report", PermissionAction.VIEW),
    ReportKey.OT_UTILIZATION: ("FR-RPT", "clinical_volume_report", PermissionAction.VIEW),
    ReportKey.ASSET_MAINTENANCE: ("FR-RPT", "department_summary", PermissionAction.VIEW),
    ReportKey.RECONCILIATION: ("FR-RPT", "financial_report", PermissionAction.VIEW),
}

REPORT_DISPLAY_TITLES: dict[str, str] = {
    ReportKey.DASHBOARD: "Role-Scoped Management & Operations Dashboard",
    ReportKey.PATIENT_VOLUMES: "Patient Registration & Visit Volumes Report",
    ReportKey.CLINICAL_VOLUMES: "OPD / IPD / Emergency Clinical Volumes Report",
    ReportKey.APPOINTMENTS: "Appointment Status & Queue Operations Report",
    ReportKey.BED_OCCUPANCY: "Bed Occupancy & Transfer Summary Report",
    ReportKey.LAB_VOLUMES: "Laboratory Investigation Volumes & TAT Report",
    ReportKey.PHARMACY_STOCK: "Pharmacy Prescribing & Stock Status Report",
    ReportKey.FINANCIAL_SUMMARY: "Revenue, Collections, Refunds, Receivables & Expenses Report",
    ReportKey.DEPARTMENT_SUMMARIES: "Department Summaries & Quality Operational Indicators",
    ReportKey.PATIENT_DRILLDOWN: "Authorized Patient-Level Registration & Visit Drilldown",
}


@dataclass(frozen=True)
class ReportingActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    department_code: str | None
    is_hospital_scoped: bool


def _q2(val: Decimal | int | float | None) -> str:
    if val is None:
        return "0.00"
    return str(Decimal(str(val)).quantize(Decimal("0.01")))


def _pct(part: int, whole: int) -> str:
    if whole <= 0:
        return "0.00"
    return str((Decimal(part) * Decimal("100") / Decimal(whole)).quantize(Decimal("0.01")))


def _parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_hospital_for_grant(grant) -> HospitalProfile:
    dept = grant.user_role.department
    if dept is not None:
        hospital = HospitalProfile.objects.filter(id=dept.hospital_id, is_active=True).first()
    else:
        code = getattr(settings, "NEXTCARE_HOSPITAL_CODE", "LKSH")
        hospital = HospitalProfile.objects.filter(hospital_code=code, is_active=True).first()
        if hospital is None:
            # A hospital-level grant may resolve implicitly only in a single-hospital
            # installation. Never silently route it to the first active tenant.
            try:
                hospital_id = hospital_id_for_grant(grant)
            except Exception as exc:
                raise NextCareApiError(
                    code="HOSPITAL_SCOPE_UNRESOLVED",
                    message="Reporting hospital scope is not configured for this grant.",
                    status_code=403,
                ) from exc
            hospital = HospitalProfile.objects.filter(id=hospital_id, is_active=True).first()
    if hospital is None:
        raise NextCareApiError(
            code="CONFIGURATION_MISSING",
            message="Active hospital profile is not configured.",
            status_code=503,
        )
    return hospital


def resolve_reporting_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    audit_resource_type: str = "ManagementReport",
    audit_resource_id: uuid.UUID | None = None,
    require_all: bool = False,
) -> ReportingActorContext:
    user = request.user
    session = getattr(request, "auth", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and session is not None:
        grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
    if grant is None:
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    role = grant.user_role.role
    role_code = role.code
    if role_code == "R-14" or grant.workspace.audience != "staff":
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-RPT",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="staff_workspace_required",
        )
        raise PermissionDenied("FR-RPT reporting endpoints are restricted to authorized staff.")

    hospital = resolve_hospital_for_grant(grant)
    # A role may have hospital scope for one report and department scope for
    # another. The actor is hospital-wide only when every requested permission
    # explicitly carries hospital scope.
    is_hospital_scoped = bool(required_permissions) and all(
        _hospital_binding(grant, (module_code, resource_code, action))
        for module_code, resource_code, action in required_permissions
    )

    checks = [
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=grant.user_role.department_id,
        )
        for mod, res, act in required_permissions
    ]
    authorized = all(checks) if require_all else any(checks)
    if not authorized:
        perms_label = ",".join(f"{m}:{r}:{a}" for m, r, a in required_permissions)
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-RPT",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason=f"missing_reporting_permission:{perms_label}",
        )
        raise PermissionDenied("Required FR-RPT permission is not granted.")

    dept = grant.user_role.department
    return ReportingActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=dept.id if dept else None,
        department_code=dept.code if dept else None,
        is_hospital_scoped=is_hospital_scoped,
    )


def _hospital_binding(grant, perm):
    return any(
        binding.scope_type == ScopeType.HOSPITAL
        for binding in grant_bindings(
            grant, module_code=perm[0], resource_code=perm[1], action=perm[2]
        )
    )


def _has_rpt_perm(actor: ReportingActorContext, perm: tuple[str, str, str]) -> bool:
    # Dashboard access cannot broaden a section's own grant.
    if actor.is_hospital_scoped and not _hospital_binding(actor.grant, perm):
        return False
    return has_scoped_permission(
        actor.user,
        actor.grant,
        module_code=perm[0],
        resource_code=perm[1],
        action=perm[2],
        department_id=actor.department_id,
    )


def resolve_ist_date_window(
    raw_from: str | date | None,
    raw_to: str | date | None,
) -> tuple[date, date, datetime, datetime]:
    today_ist = timezone.now().astimezone(IST_ZONE).date()

    def _parse(raw_val: str | date | None, param_name: str) -> date | None:
        if raw_val is None or raw_val == "":
            return None
        if isinstance(raw_val, datetime):
            return raw_val.astimezone(IST_ZONE).date()
        if isinstance(raw_val, date):
            return raw_val
        try:
            return datetime.strptime(str(raw_val).strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"{param_name} must be YYYY-MM-DD.",
                status_code=400,
                field_errors={param_name: ["Expected YYYY-MM-DD."]},
            ) from exc

    d_from = _parse(raw_from, "date_from")
    d_to = _parse(raw_to, "date_to")
    if d_from is None and d_to is None:
        d_from = today_ist
        d_to = today_ist
    elif d_from is not None and d_to is None:
        d_to = d_from
    elif d_to is not None and d_from is None:
        d_from = d_to

    assert d_from is not None and d_to is not None
    if d_to < d_from:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="date_to must be on or after date_from.",
            status_code=400,
            field_errors={"date_to": ["Must be on or after date_from."]},
        )
    if (d_to - d_from).days > MAX_DATE_RANGE_DAYS:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Reporting date range cannot exceed {MAX_DATE_RANGE_DAYS} days.",
            status_code=400,
        )

    start_dt = datetime.combine(d_from, dt_time.min, tzinfo=IST_ZONE)
    end_dt = datetime.combine(d_to + timedelta(days=1), dt_time.min, tzinfo=IST_ZONE)
    return d_from, d_to, start_dt, end_dt


def resolve_scoped_department(
    request,
    actor: ReportingActorContext,
    raw_department_id: Any = None,
    *,
    audit_resource_type: str = "ManagementReport",
) -> Department | None:
    dept_obj: Department | None = None
    if raw_department_id not in (None, ""):
        dept_uuid = _parse_uuid_or_404(raw_department_id, "Department")
        dept_obj = Department.objects.filter(
            id=dept_uuid, hospital=actor.hospital, is_active=True
        ).first()
        if dept_obj is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Department was not found in hospital.",
                status_code=404,
            )

    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            raise PermissionDenied(
                "Department assignment is required for department-scoped reporting."
            )
        if dept_obj is not None and dept_obj.id != actor.department_id:
            record_audit_event(
                request=request,
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                action="auth.permission_denied",
                module_code="FR-RPT",
                resource_type=audit_resource_type,
                resource_id=dept_obj.id,
                outcome=AuditOutcome.DENIED,
                reason="cross_department_report_denied",
            )
            raise PermissionDenied("Cannot view or export reports for another department.")
        if dept_obj is None:
            dept_obj = Department.objects.filter(
                id=actor.department_id, hospital=actor.hospital, is_active=True
            ).first()
    return dept_obj


PATIENT_DRILLDOWN_ORDERING_ALLOWLIST: dict[str, str] = {
    "registered_at": "registered_at",
    "-registered_at": "-registered_at",
    "uhid": "uhid",
    "-uhid": "-uhid",
    "first_name": "first_name",
    "-first_name": "-first_name",
    "encounter_count_in_scope": "encounter_count_in_scope",
    "-encounter_count_in_scope": "-encounter_count_in_scope",
    "admission_count_in_scope": "admission_count_in_scope",
    "-admission_count_in_scope": "-admission_count_in_scope",
}

EXPORT_RECORD_ORDERING_ALLOWLIST: dict[str, str] = {
    "exported_at": "exported_at",
    "-exported_at": "-exported_at",
    "created_at": "exported_at",
    "-created_at": "-exported_at",
    "export_number": "export_number",
    "-export_number": "-export_number",
    "report_key": "report_key",
    "-report_key": "-report_key",
}

AGGREGATE_ORDERING_ALLOWLIST: dict[str, str] = {
    "department_name": "department_name",
    "-department_name": "-department_name",
    "ward_code": "ward_code",
    "-ward_code": "-ward_code",
    "status": "status",
    "-status": "-status",
    "count": "count",
    "-count": "-count",
    "amount_inr": "amount_inr",
    "-amount_inr": "-amount_inr",
    "net_billed_inr": "net_billed_inr",
    "-net_billed_inr": "-net_billed_inr",
}


def resolve_scoped_doctor(
    request,
    actor: ReportingActorContext,
    raw_doctor_id: Any = None,
    *,
    department: Department | None = None,
    audit_resource_type: str = "ManagementReport",
) -> DoctorProfile | None:
    if raw_doctor_id in (None, ""):
        return None
    doc_uuid = _parse_uuid_or_404(raw_doctor_id, "Doctor")
    doctor_obj = (
        DoctorProfile.objects.select_related("department", "user")
        .filter(Q(id=doc_uuid) | Q(user_id=doc_uuid), department__hospital=actor.hospital)
        .first()
    )
    if doctor_obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Doctor was not found in hospital.",
            status_code=404,
        )
    if not actor.is_hospital_scoped and (
        actor.department_id is None or doctor_obj.department_id != actor.department_id
    ):
            record_audit_event(
                request=request,
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                action="auth.permission_denied",
                module_code="FR-RPT",
                resource_type=audit_resource_type,
                resource_id=doctor_obj.id,
                outcome=AuditOutcome.DENIED,
                reason="cross_department_doctor_filter_denied",
            )
            raise PermissionDenied("Cannot filter reports for a doctor in another department.")
    if department is not None and doctor_obj.department_id != department.id:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Selected doctor does not belong to the selected department.",
            status_code=400,
        )
    return doctor_obj


def _allowed_statuses_for_report(report_key: str) -> list[str]:
    if report_key == ReportKey.APPOINTMENTS:
        return [c[0] for c in AppointmentStatus.choices]
    if report_key == ReportKey.BED_OCCUPANCY:
        return [c[0] for c in BedStatus.choices]
    if report_key == ReportKey.LAB_VOLUMES:
        return [c[0] for c in LabOrderStatus.choices]
    if report_key == ReportKey.CLINICAL_VOLUMES:
        return [c[0] for c in EncounterStatus.choices]
    if report_key == ReportKey.PATIENT_DRILLDOWN:
        return [c[0] for c in IdentityStatus.choices if c[0] != IdentityStatus.MERGED]
    if report_key == ReportKey.OT_UTILIZATION and django_apps.is_installed("apps.operation_theatre"):
        from apps.operation_theatre.models import OtSurgery

        return [c[0] for c in OtSurgery._meta.get_field("status").choices]
    if report_key == ReportKey.FINANCE_EXPENSES and django_apps.is_installed("apps.finance"):
        from apps.finance.models import FinanceExpenseDraftStatus

        return [c[0] for c in FinanceExpenseDraftStatus.choices]
    return []


def resolve_status_filter(report_key: str, raw_status: Any = None) -> str | None:
    if raw_status is None:
        return None
    status_clean = str(raw_status).strip()
    if not status_clean:
        return None
    allowed = _allowed_statuses_for_report(report_key)
    if not allowed:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Status filtering is not supported for report '{report_key}'.",
            status_code=400,
        )
    if status_clean not in allowed:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported status '{status_clean}' for report '{report_key}'. Allowed: {', '.join(allowed)}.",
            status_code=400,
        )
    return status_clean


def resolve_ordering_param(
    raw_ordering: Any,
    allowlist: dict[str, str],
    *,
    default: str | None = None,
) -> str | None:
    if raw_ordering is None:
        return default
    ordering_clean = str(raw_ordering).strip()
    if not ordering_clean:
        return default
    if ordering_clean not in allowlist:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported ordering '{ordering_clean}'. Allowed: {', '.join(sorted(allowlist.keys()))}.",
            status_code=400,
        )
    return allowlist[ordering_clean]


def _sort_dict_rows(
    rows: list[dict[str, Any]],
    ordering: str | None,
    *,
    numeric_keys: tuple[str, ...] = ("count", "amount_inr", "net_billed_inr", "total_beds"),
) -> list[dict[str, Any]]:
    if not ordering or not rows:
        return rows
    desc = ordering.startswith("-")
    key = ordering[1:] if desc else ordering
    if key not in rows[0]:
        return rows
    if key in numeric_keys:
        return sorted(rows, key=lambda r: Decimal(str(r.get(key) or 0)), reverse=desc)
    return sorted(rows, key=lambda r: str(r.get(key) or "").lower(), reverse=desc)


def _base_meta(
    *,
    report_key: str,
    actor: ReportingActorContext,
    department: Department | None,
    start_date: date,
    end_date: date,
    source_status: str = ReportSourceStatus.COMPLETE,
    includes_patient_data: bool = False,
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
    ordering: str | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "report_key": report_key,
        "hospital_id": str(actor.hospital.id),
        "hospital_code": actor.hospital.hospital_code,
        "hospital_name": actor.hospital.hospital_name,
        "department_id": str(department.id) if department else None,
        "department_code": department.code if department else None,
        "department_name": department.name if department else None,
        "timezone": "Asia/Kolkata",
        "currency": actor.hospital.currency_code or "INR",
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "source_status": source_status,
        "includes_patient_data": includes_patient_data,
    }
    if doctor is not None:
        meta["doctor_id"] = str(doctor.id)
    if status_filter is not None:
        meta["status_filter"] = status_filter
    if ordering is not None:
        meta["ordering"] = ordering
    return meta


def _count_map(queryset, field: str, choices) -> dict[str, int]:
    counts = {code: 0 for code, _ in choices}
    for row in queryset.values(field).annotate(c=Count("id")).order_by(field):
        key = row[field]
        if key in counts:
            counts[key] = int(row["c"])
        elif key is not None:
            counts[str(key)] = int(row["c"])
    return counts


# ---------------------------------------------------------------------------
# Req 1: Patient registration & visit volumes
# ---------------------------------------------------------------------------


def build_patient_volume_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    doctor: DoctorProfile | None = None,
) -> dict[str, Any]:
    pat_base = Patient.objects.filter(hospital=actor.hospital)
    pat_window_all = pat_base.filter(registered_at__gte=start_dt, registered_at__lt=end_dt)
    pat_window = pat_window_all.exclude(identity_status=IdentityStatus.MERGED)
    merged_excluded = pat_window_all.filter(identity_status=IdentityStatus.MERGED).count()

    enc_qs = Encounter.objects.filter(
        department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    er_qs = EmergencyVisit.objects.filter(
        hospital=actor.hospital,
        arrived_at__gte=start_dt,
        arrived_at__lt=end_dt,
    )
    appt_visited_qs = Appointment.objects.filter(
        department__hospital=actor.hospital,
        appointment_date__gte=start_date,
        appointment_date__lte=end_date,
        status__in=[
            AppointmentStatus.CHECKED_IN,
            AppointmentStatus.WAITING,
            AppointmentStatus.IN_CONSULTATION,
            AppointmentStatus.COMPLETED,
        ],
    )
    if department is not None:
        enc_qs = enc_qs.filter(department=department)
        er_qs = er_qs.filter(department=department)
        appt_visited_qs = appt_visited_qs.filter(department=department)
    if doctor is not None:
        enc_qs = enc_qs.filter(doctor=doctor)
        er_qs = er_qs.filter(attending_doctor=doctor)
        appt_visited_qs = appt_visited_qs.filter(doctor=doctor)

    def daily_counts(rows, timestamp):
        return dict(
            rows.annotate(visit_day=TruncDate(timestamp, tzinfo=IST_ZONE))
            .values("visit_day").annotate(visits=Count("pk")).order_by("visit_day")
            .values_list("visit_day", "visits")
        )

    opd_by_day = daily_counts(enc_qs, "created_at")
    er_by_day = daily_counts(er_qs, "arrived_at")
    opd_enc_count = sum(opd_by_day.values())
    er_visit_count = sum(er_by_day.values())

    data = _base_meta(
        report_key=ReportKey.PATIENT_VOLUMES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        doctor=doctor,
    )
    if actor.is_hospital_scoped:
        data["registrations"] = {
            "scope_level": "hospital",
            "department_filter_note": (
                "Patient registrations are hospital-level master records; visit counts below are filtered by the requested department."
                if department is not None
                else None
            ),
            "new_active_registrations": pat_window.count(),
            "merged_duplicates_excluded": merged_excluded,
            "verified_identity_registrations": pat_window.filter(
                identity_status=IdentityStatus.VERIFIED
            ).count(),
            "assisted_registrations": pat_window.filter(
                is_assisted_registration=True
            ).count(),
            "by_patient_type": {
                "regular": pat_window.filter(patient_type="regular").count(),
                "temporary": pat_window.filter(patient_type="temporary").count(),
            },
            "by_registration_source": dict(
                sorted(
                    (r["registration_source"], int(r["c"]))
                    for r in pat_window.values("registration_source").annotate(c=Count("id"))
                )
            ),
            "cumulative_active_patients": pat_base.exclude(
                identity_status=IdentityStatus.MERGED
            ).count(),
        }
    else:
        data["registrations"] = {"scope_level": "hospital", "available": False}

    data["daily_visits"] = [
        {
            "date": day.isoformat(),
            "opd_encounters": opd_by_day.get(day, 0),
            "emergency_visits": er_by_day.get(day, 0),
            "combined_visits": opd_by_day.get(day, 0) + er_by_day.get(day, 0),
        }
        for day in (start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1))
    ]
    data["visit_volumes"] = {
        "opd_encounters": opd_enc_count,
        "opd_visit_types": {
            "new": enc_qs.filter(visit_type="new").count(),
            "follow_up": enc_qs.filter(visit_type="follow_up").count(),
            "urgent": enc_qs.filter(visit_type="urgent").count(),
        },
        "emergency_visits": er_visit_count,
        "appointment_checkins_and_completed": appt_visited_qs.count(),
        "combined_clinical_visits_opd_plus_er": opd_enc_count + er_visit_count,
        "reconciliation_note": (
            "Checked-in OPD appointments are already represented in opd_encounters and are not double-counted in combined_clinical_visits_opd_plus_er."
        ),
    }
    return data


# ---------------------------------------------------------------------------
# Req 2: OPD / IPD / Emergency volumes
# ---------------------------------------------------------------------------


def build_clinical_volume_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    enc_qs = Encounter.objects.filter(
        department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    ref_qs = OpdReferral.objects.filter(
        encounter__department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    adm_rec_qs = OpdAdmissionRecommendation.objects.filter(
        encounter__department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    ipd_base = Admission.objects.filter(hospital=actor.hospital)
    er_base = EmergencyVisit.objects.filter(hospital=actor.hospital)

    if department is not None:
        enc_qs = enc_qs.filter(department=department)
        ref_qs = ref_qs.filter(
            Q(referring_department=department) | Q(target_department=department)
        )
        adm_rec_qs = adm_rec_qs.filter(
            Q(originating_department=department) | Q(recommended_department=department)
        )
        ipd_base = ipd_base.filter(department=department)
        er_base = er_base.filter(department=department)
    if doctor is not None:
        enc_qs = enc_qs.filter(doctor=doctor)
        ref_qs = ref_qs.filter(Q(referring_doctor=doctor) | Q(target_doctor=doctor))
        adm_rec_qs = adm_rec_qs.filter(encounter__doctor=doctor)
        ipd_base = ipd_base.filter(Q(admitting_doctor=doctor) | Q(attending_doctor=doctor))
        er_base = er_base.filter(attending_doctor=doctor)
    if status_filter is not None:
        enc_qs = enc_qs.filter(status=status_filter)

    ipd_admitted_qs = ipd_base.filter(
        admitted_at__gte=start_dt, admitted_at__lt=end_dt
    ).exclude(status=AdmissionStatus.CANCELLED)
    ipd_discharged_qs = ipd_base.filter(
        discharged_at__gte=start_dt,
        discharged_at__lt=end_dt,
        status=AdmissionStatus.DISCHARGED,
    )
    ipd_cancelled_count = ipd_base.filter(
        cancelled_at__gte=start_dt,
        cancelled_at__lt=end_dt,
        status=AdmissionStatus.CANCELLED,
    ).count()
    ipd_active_census = ipd_base.filter(
        status__in=[
            AdmissionStatus.ADMITTED,
            AdmissionStatus.TRANSFER_PENDING,
            AdmissionStatus.DISCHARGE_INITIATED,
        ]
    ).count()

    los_days: list[float] = []
    for row in ipd_discharged_qs.values("admitted_at", "discharged_at"):
        if row["admitted_at"] and row["discharged_at"]:
            delta = (row["discharged_at"] - row["admitted_at"]).total_seconds()
            if delta >= 0:
                los_days.append(delta / 86400.0)
    avg_los = (
        str(Decimal(str(sum(los_days) / len(los_days))).quantize(Decimal("0.01")))
        if los_days
        else None
    )

    er_period_qs = er_base.filter(arrived_at__gte=start_dt, arrived_at__lt=end_dt)
    er_active_census = er_base.exclude(
        status__in=[
            ErVisitStatus.ADMITTED_TO_IPD,
            ErVisitStatus.REFERRED_OUT,
            ErVisitStatus.DISCHARGED,
            ErVisitStatus.LAMA,
            ErVisitStatus.EXPIRED,
            ErVisitStatus.ABSCONDED,
        ]
    ).count()

    data = _base_meta(
        report_key=ReportKey.CLINICAL_VOLUMES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
    )
    data["opd"] = {
        "total_encounters": enc_qs.count(),
        "by_status": _count_map(enc_qs, "status", EncounterStatus.choices),
        "by_visit_type": {
            "new": enc_qs.filter(visit_type="new").count(),
            "follow_up": enc_qs.filter(visit_type="follow_up").count(),
            "urgent": enc_qs.filter(visit_type="urgent").count(),
        },
        "referrals_count": ref_qs.count(),
        "admission_recommendations_count": adm_rec_qs.count(),
    }
    data["ipd"] = {
        "admissions_in_period": ipd_admitted_qs.count(),
        "discharges_in_period": ipd_discharged_qs.count(),
        "cancelled_in_period": ipd_cancelled_count,
        "current_active_inpatients": ipd_active_census,
        "average_length_of_stay_days": avg_los,
        "admissions_by_category": dict(
            sorted(
                (r["admission_category"], int(r["c"]))
                for r in ipd_admitted_qs.values("admission_category").annotate(c=Count("id"))
            )
        ),
        "admissions_by_source": dict(
            sorted(
                (r["admission_source"], int(r["c"]))
                for r in ipd_admitted_qs.values("admission_source").annotate(c=Count("id"))
            )
        ),
        "discharges_by_type": dict(
            sorted(
                (r["discharge_type"] or "unspecified", int(r["c"]))
                for r in ipd_discharged_qs.values("discharge_type").annotate(c=Count("id"))
            )
        ),
    }
    data["emergency"] = {
        "visits_in_period": er_period_qs.count(),
        "current_active_er_patients": er_active_census,
        "mlc_cases_in_period": er_period_qs.filter(is_mlc=True).count(),
        "temporary_identity_visits": er_period_qs.filter(is_temporary_identity=True).count(),
        "by_triage_category": dict(
            sorted(
                (r["current_triage_category"] or "untriaged", int(r["c"]))
                for r in er_period_qs.values("current_triage_category").annotate(c=Count("id"))
            )
        ),
        "by_status": _count_map(er_period_qs, "status", ErVisitStatus.choices),
    }
    return data


# ---------------------------------------------------------------------------
# Req 3: Appointment status & queue operations
# ---------------------------------------------------------------------------


def build_appointment_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    appt_qs = Appointment.objects.filter(
        department__hospital=actor.hospital,
        appointment_date__gte=start_date,
        appointment_date__lte=end_date,
    )
    queue_qs = QueueToken.objects.filter(
        department__hospital=actor.hospital,
        queue_date__gte=start_date,
        queue_date__lte=end_date,
    )
    if department is not None:
        appt_qs = appt_qs.filter(department=department)
        queue_qs = queue_qs.filter(department=department)
    if doctor is not None:
        appt_qs = appt_qs.filter(doctor=doctor)
        queue_qs = queue_qs.filter(doctor=doctor)
    if status_filter is not None:
        appt_qs = appt_qs.filter(status=status_filter)

    by_status = _count_map(appt_qs, "status", AppointmentStatus.choices)
    total_appts = sum(by_status.values())
    completed_appts = by_status.get(AppointmentStatus.COMPLETED, 0)
    no_show_appts = by_status.get(AppointmentStatus.NO_SHOW, 0)

    data = _base_meta(
        report_key=ReportKey.APPOINTMENTS,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        doctor=doctor,
        status_filter=status_filter,
    )
    data["appointments"] = {
        "total": total_appts,
        "by_status": by_status,
        "pending_approval_count": by_status.get(AppointmentStatus.REQUESTED, 0),
        "completed_count": completed_appts,
        "no_show_count": no_show_appts,
        "cancelled_count": by_status.get(AppointmentStatus.CANCELLED, 0),
        "completion_rate_percent": _pct(completed_appts, total_appts),
        "no_show_rate_percent": _pct(no_show_appts, total_appts),
        "by_visit_type": dict(
            sorted(
                (r["visit_type"], int(r["c"]))
                for r in appt_qs.values("visit_type").annotate(c=Count("id"))
            )
        ),
        "by_booking_source": dict(
            sorted(
                (r["booking_source"], int(r["c"]))
                for r in appt_qs.values("booking_source").annotate(c=Count("id"))
            )
        ),
    }
    data["queue_tokens"] = {
        "total": queue_qs.count(),
        "by_status": _count_map(queue_qs, "status", QueueTokenStatus.choices),
        "by_priority": dict(
            sorted(
                (r["priority"], int(r["c"]))
                for r in queue_qs.values("priority").annotate(c=Count("id"))
            )
        ),
    }
    return data


# ---------------------------------------------------------------------------
# Req 4: Bed occupancy & transfers
# ---------------------------------------------------------------------------


def build_bed_occupancy_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    status_filter: str | None = None,
) -> dict[str, Any]:
    bed_qs = Bed.objects.select_related("ward", "ward__department").filter(
        hospital=actor.hospital, is_active=True
    )
    alloc_base = BedAllocation.objects.filter(hospital=actor.hospital)
    xfer_base = BedTransferHistory.objects.filter(hospital=actor.hospital)
    if department is not None:
        bed_qs = bed_qs.filter(ward__department=department)
        alloc_base = alloc_base.filter(bed__ward__department=department)
        xfer_base = xfer_base.filter(
            Q(from_bed__ward__department=department) | Q(to_bed__ward__department=department)
        )
    if status_filter is not None:
        bed_qs = bed_qs.filter(status=status_filter)

    status_counts = _count_map(bed_qs, "status", BedStatus.choices)
    total_beds = sum(status_counts.values())
    out_of_service = status_counts.get(BedStatus.OUT_OF_SERVICE, 0)
    operational_beds = max(0, total_beds - out_of_service)
    occupied = status_counts.get(BedStatus.OCCUPIED, 0)

    ward_rows_map: dict[uuid.UUID, dict[str, Any]] = {}
    for bed in bed_qs.order_by("ward__code", "bed_code"):
        w = bed.ward
        entry = ward_rows_map.setdefault(
            w.id,
            {
                "ward_id": str(w.id),
                "ward_code": w.code,
                "ward_name": w.name,
                "ward_type": w.ward_type,
                "department_id": str(w.department_id) if w.department_id else None,
                "department_code": w.department.code if w.department else None,
                "total_beds": 0,
                "occupied_beds": 0,
                "available_beds": 0,
                "reserved_beds": 0,
                "cleaning_pending_beds": 0,
                "isolation_blocked_beds": 0,
                "out_of_service_beds": 0,
            },
        )
        entry["total_beds"] += 1
        if bed.status == BedStatus.OCCUPIED:
            entry["occupied_beds"] += 1
        elif bed.status == BedStatus.AVAILABLE:
            entry["available_beds"] += 1
        elif bed.status == BedStatus.RESERVED:
            entry["reserved_beds"] += 1
        elif bed.status in (BedStatus.CLEANING_REQUIRED, BedStatus.CLEANING_IN_PROGRESS):
            entry["cleaning_pending_beds"] += 1
        elif bed.status == BedStatus.ISOLATION_BLOCKED:
            entry["isolation_blocked_beds"] += 1
        elif bed.status == BedStatus.OUT_OF_SERVICE:
            entry["out_of_service_beds"] += 1

    ward_breakdown: list[dict[str, Any]] = []
    for entry in ward_rows_map.values():
        w_op = max(0, entry["total_beds"] - entry["out_of_service_beds"])
        entry["operational_beds"] = w_op
        entry["occupancy_rate_percent"] = _pct(entry["occupied_beds"], w_op)
        ward_breakdown.append(entry)

    data = _base_meta(
        report_key=ReportKey.BED_OCCUPANCY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
    )
    data["snapshot"] = {
        "total_active_beds": total_beds,
        "operational_beds": operational_beds,
        "by_status": status_counts,
        "occupied_beds": occupied,
        "available_beds": status_counts.get(BedStatus.AVAILABLE, 0),
        "reserved_beds": status_counts.get(BedStatus.RESERVED, 0),
        "cleaning_backlog_beds": (
            status_counts.get(BedStatus.CLEANING_REQUIRED, 0)
            + status_counts.get(BedStatus.CLEANING_IN_PROGRESS, 0)
        ),
        "isolation_blocked_beds": status_counts.get(BedStatus.ISOLATION_BLOCKED, 0),
        "out_of_service_beds": out_of_service,
        "occupancy_rate_percent": _pct(occupied, operational_beds),
        "gross_occupancy_rate_percent": _pct(occupied, total_beds),
    }
    data["period_activity"] = {
        "allocations_started": alloc_base.filter(
            allocated_at__gte=start_dt, allocated_at__lt=end_dt
        ).count(),
        "allocations_released": alloc_base.filter(
            released_at__gte=start_dt, released_at__lt=end_dt
        ).count(),
        "bed_transfers_count": xfer_base.filter(
            event_type=BedEventType.TRANSFERRED,
            occurred_at__gte=start_dt,
            occurred_at__lt=end_dt,
        ).count(),
    }
    data["by_ward"] = ward_breakdown
    return data


# ---------------------------------------------------------------------------
# Req 5: Lab investigation volumes
# ---------------------------------------------------------------------------


def _apply_lab_department_filter(qs, department: Department | None, *, order_prefix: str = ""):
    if department is None:
        return qs
    if department.code == "LAB":
        return qs.filter(**{f"{order_prefix}lab_department": department})
    return qs.filter(
        Q(**{f"{order_prefix}ordering_department": department})
        | Q(**{f"{order_prefix}lab_department": department})
    )


def build_lab_volume_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    order_qs = _apply_lab_department_filter(
        LabOrder.objects.filter(
            hospital=actor.hospital, ordered_at__gte=start_dt, ordered_at__lt=end_dt
        ),
        department,
    )
    item_qs = _apply_lab_department_filter(
        LabOrderItem.objects.filter(
            order__hospital=actor.hospital,
            order__ordered_at__gte=start_dt,
            order__ordered_at__lt=end_dt,
        ),
        department,
        order_prefix="order__",
    )
    sample_qs = _apply_lab_department_filter(
        LabSample.objects.filter(hospital=actor.hospital),
        department,
        order_prefix="order_item__order__",
    )
    from apps.laboratory.models import LabResult

    result_qs = _apply_lab_department_filter(
        LabResult.objects.filter(
            order_item__order__hospital=actor.hospital,
            entered_at__gte=start_dt,
            entered_at__lt=end_dt,
        ),
        department,
        order_prefix="order_item__order__",
    )
    report_qs = _apply_lab_department_filter(
        LabReport.objects.filter(
            hospital=actor.hospital,
            status__in=[LabReportStatus.RELEASED, LabReportStatus.CORRECTED],
            released_at__gte=start_dt,
            released_at__lt=end_dt,
        ),
        department,
        order_prefix="order__",
    )
    if doctor is not None and doctor.user_id:
        order_qs = order_qs.filter(ordered_by_id=doctor.user_id)
        item_qs = item_qs.filter(order__ordered_by_id=doctor.user_id)
        sample_qs = sample_qs.filter(order_item__order__ordered_by_id=doctor.user_id)
        result_qs = result_qs.filter(order_item__order__ordered_by_id=doctor.user_id)
        report_qs = report_qs.filter(order__ordered_by_id=doctor.user_id)
    if status_filter is not None:
        order_qs = order_qs.filter(status=status_filter)
        item_qs = item_qs.filter(order__status=status_filter)
        sample_qs = sample_qs.filter(order_item__order__status=status_filter)
        result_qs = result_qs.filter(order_item__order__status=status_filter)
        report_qs = report_qs.filter(order__status=status_filter)

    tat_minutes: list[float] = []
    for rep in report_qs.select_related("order").order_by("-released_at")[:1000]:
        if rep.released_at and rep.order and rep.order.ordered_at:
            diff_min = (rep.released_at - rep.order.ordered_at).total_seconds() / 60.0
            if diff_min >= 0:
                tat_minutes.append(diff_min)

    top_tests = [
        {
            "test_code": row["test_code_snapshot"],
            "test_name": row["test_name_snapshot"],
            "investigation_count": int(row["c"]),
        }
        for row in item_qs.values("test_code_snapshot", "test_name_snapshot")
        .annotate(c=Count("id"))
        .order_by("-c", "test_code_snapshot")[:10]
    ]

    radiology_summary: dict[str, Any] | None = None
    if django_apps.is_installed("apps.radiology"):
        from apps.radiology.models import ImagingOrder, ImagingReport

        img_orders = ImagingOrder.objects.filter(
            hospital=actor.hospital, created_at__gte=start_dt, created_at__lt=end_dt
        )
        img_reports = ImagingReport.objects.filter(
            hospital=actor.hospital, released_at__gte=start_dt, released_at__lt=end_dt
        )
        if department is not None:
            if department.code == "RAD":
                img_orders = img_orders.filter(radiology_department=department)
                img_reports = img_reports.filter(order__radiology_department=department)
            else:
                img_orders = img_orders.filter(
                    Q(ordering_department=department) | Q(radiology_department=department)
                )
                img_reports = img_reports.filter(
                    Q(order__ordering_department=department)
                    | Q(order__radiology_department=department)
                )
        radiology_summary = {
            "total_imaging_orders": img_orders.count(),
            "released_imaging_reports": img_reports.count(),
        }

    data = _base_meta(
        report_key=ReportKey.LAB_VOLUMES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
    )
    data["laboratory"] = {
        "total_orders": order_qs.count(),
        "orders_by_status": _count_map(order_qs, "status", LabOrderStatus.choices),
        "orders_by_priority": dict(
            sorted(
                (r["priority"], int(r["c"]))
                for r in order_qs.values("priority").annotate(c=Count("id"))
            )
        ),
        "total_investigations_ordered": item_qs.count(),
        "investigations_by_status": _count_map(item_qs, "status", LabItemStatus.choices),
        "released_investigations": item_qs.filter(status=LabItemStatus.RELEASED).count(),
        "samples_collected": sample_qs.filter(
            collected_at__gte=start_dt, collected_at__lt=end_dt
        ).count(),
        "samples_rejected": sample_qs.filter(
            status=LabSampleStatus.REJECTED,
            rejected_at__gte=start_dt,
            rejected_at__lt=end_dt,
        ).count(),
        "results_entered": result_qs.count(),
        "critical_results": result_qs.filter(is_critical=True).count(),
        "abnormal_results": result_qs.filter(
            abnormal_flag__in=[
                LabAbnormalFlag.LOW,
                LabAbnormalFlag.HIGH,
                LabAbnormalFlag.CRITICAL,
            ]
        ).count(),
        "released_reports": report_qs.count(),
        "average_turnaround_minutes": (
            str(Decimal(str(sum(tat_minutes) / len(tat_minutes))).quantize(Decimal("0.01")))
            if tat_minutes
            else None
        ),
        "top_investigations": top_tests,
    }
    if radiology_summary is not None:
        data["radiology_supplemental"] = radiology_summary
    return data


# ---------------------------------------------------------------------------
# Req 6: Pharmacy / Stock metrics (FR-RX, FR-INV and FR-PRO snapshots)
# ---------------------------------------------------------------------------


def build_pharmacy_stock_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    rx_base = Prescription.objects.filter(department__hospital=actor.hospital)
    if actor.role_code == "R-06":
        rx_base = rx_base.filter(
            status__in=[PrescriptionStatus.FINALIZED, PrescriptionStatus.CANCELLED]
        )
    if department is not None and department.code != "PHM":
        rx_base = rx_base.filter(department=department)

    rx_created_window = rx_base.filter(created_at__gte=start_dt, created_at__lt=end_dt)
    rx_finalized_window = rx_base.filter(
        status=PrescriptionStatus.FINALIZED,
        finalized_at__gte=start_dt,
        finalized_at__lt=end_dt,
    )
    items_window = PrescriptionItem.objects.filter(prescription__in=rx_finalized_window)

    top_medicines = [
        {
            "medicine_code": r["medicine_code_snapshot"],
            "medicine_name": r["medicine_name_snapshot"],
            "prescription_line_count": int(r["line_count"]),
            "total_quantity_prescribed": _q2(r["qty_sum"]),
        }
        for r in items_window.values("medicine_code_snapshot", "medicine_name_snapshot")
        .annotate(
            line_count=Count("id"),
            qty_sum=Coalesce(
                Sum("quantity"),
                ZERO_INR,
                output_field=DecimalField(max_digits=14, decimal_places=2),
            ),
        )
        .order_by("-line_count", "medicine_code_snapshot")[:10]
    ]

    med_qs = Medicine.objects.all()
    missing_sources: list[dict[str, str]] = []
    # FR-PHM lives in apps.prescriptions. Registration alone does not make its
    # inventory-backed dispensing source operational.
    fr_phm_installed = django_apps.is_installed("apps.prescriptions")
    fr_inv_installed = django_apps.is_installed("apps.inventory")
    fr_pro_installed = django_apps.is_installed("apps.procurement")
    fr_phm_operational = False
    if fr_phm_installed and fr_inv_installed and actor.is_hospital_scoped:
        from apps.inventory.models import Store, StoreType
        from apps.prescriptions.models import PharmacyBillingServiceMapping

        fr_phm_operational = (
            Store.objects.filter(
                hospital_id=actor.hospital.id,
                store_type=StoreType.PHARMACY,
                is_active=True,
            ).exists()
            and PharmacyBillingServiceMapping.objects.filter(
                hospital_id=actor.hospital.id,
                is_active=True,
                service__is_active=True,
            ).exists()
        )
    if not fr_phm_operational:
        missing_sources.append(
            {
                "module_code": "FR-PHM",
                "app_label": "apps.prescriptions",
                "status": "unavailable",
                "reason": "An active hospital pharmacy store and medicine-to-billing service mapping are required for dispensing metrics.",
            }
        )
    stock = {}
    procurement = None
    if fr_inv_installed and actor.is_hospital_scoped and department is None:
        from apps.inventory.contracts import get_inventory_valuation_and_alert_summary

        stock = get_inventory_valuation_and_alert_summary(hospital_id=actor.hospital.id)
    else:
        missing_sources.append(
            {
                "module_code": "FR-INV",
                "app_label": "apps.inventory",
                "status": "unavailable",
                "reason": "Hospital stock totals are unavailable for this scope.",
            }
        )
    if fr_pro_installed:
        from apps.procurement.contracts import get_procurement_summary_for_reporting

        procurement = get_procurement_summary_for_reporting(
            hospital_id=actor.hospital.id, department_id=department.id if department else None
        )
    else:
        missing_sources.append(
            {
                "module_code": "FR-PRO",
                "app_label": "apps.procurement",
                "status": "unavailable",
                "reason": "Procurement & vendor GRN ledger is not installed on this branch.",
            }
        )

    dispensed_prescriptions_count = None
    if fr_phm_operational:
        from apps.inventory.models import StockMovement, StockMovementType

        dispensed_item_ids = StockMovement.objects.filter(
            store__hospital=actor.hospital,
            source_module="FR-PHM",
            movement_type=StockMovementType.ISSUE,
            reference_type="Dispensation",
            occurred_at__gte=start_dt,
            occurred_at__lt=end_dt,
        ).values_list("reference_id", flat=True)
        dispensed_items = PrescriptionItem.objects.filter(
            id__in=dispensed_item_ids,
            prescription__department__hospital=actor.hospital,
        )
        if department is not None:
            dispensed_items = dispensed_items.filter(prescription__department=department)
        dispensed_prescriptions_count = (
            dispensed_items
            .values("prescription_id")
            .distinct()
            .count()
        )

    src_status = ReportSourceStatus.PARTIAL if missing_sources else ReportSourceStatus.COMPLETE
    data = _base_meta(
        report_key=ReportKey.PHARMACY_STOCK,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=src_status,
    )
    data["medicine_catalog"] = {
        "scope_level": "platform_master",
        "total_medicines": med_qs.count(),
        "active_medicines": med_qs.filter(is_active=True).count(),
        "by_dosage_form": dict(
            sorted(
                (r["dosage_form"], int(r["c"]))
                for r in med_qs.filter(is_active=True)
                .values("dosage_form")
                .annotate(c=Count("id"))
            )
        ),
    }
    data["prescription_metrics"] = {
        "prescriptions_created_in_period": rx_created_window.count(),
        "by_status_created_in_period": _count_map(
            rx_created_window, "status", PrescriptionStatus.choices
        ),
        "finalized_prescriptions_in_period": rx_finalized_window.count(),
        "finalized_line_items_in_period": items_window.count(),
        "non_formulary_items_in_period": items_window.filter(is_non_formulary=True).count(),
        "top_prescribed_medicines": top_medicines,
    }
    data["procurement_summary"] = procurement
    stock = stock or {}
    data["stock_and_dispensing_metrics"] = {
        "status": "complete" if stock and dispensed_prescriptions_count is not None else "partial" if stock else "unavailable",
        "as_of_date": stock.get("as_of_date"),
        "total_skus_in_stock": stock.get("active_skus_in_stock"),
        "low_stock_alerts_count": stock.get("low_stock_alerts_count"),
        "near_expiry_batches_count": stock.get("near_expiry_batches_count"),
        "quarantined_batches_count": stock.get("quarantined_batches_count"),
        "dispensed_prescriptions_count": dispensed_prescriptions_count,
        "stock_valuation_inr": stock.get("valuation", {}).get("total_stock_value_inr"),
        "unavailable_sources": missing_sources,
        "note": (
            "Stock and procurement are current snapshots. Dispensing requires the pharmacy ledger."
        ),
    }
    return data


# ---------------------------------------------------------------------------
# Req 7: Revenue, Collections, Refunds, Receivables & Expenses
# ---------------------------------------------------------------------------


def pharmacy_return_summary(hospital_id, pharmacy_lines, returns):
    """Count only a single active credit matching the exact invoice line and returned issue."""
    from apps.integration.models import IntegrationOutbox
    from apps.inventory.models import ReturnSource
    from apps.payments.models import InvoiceBalanceEntry

    physical = dict(returns.filter(return_source=ReturnSource.PHARMACY).values_list(
        "return_number", "original_movement_id"))
    summary = {"return_records_to_date": len(physical), "credited_returns": 0,
               "returns_pending_review": len(physical), "approved_return_credits_inr": "0.00"}
    if not physical:
        return summary
    lines = {(str(inv), str(pk)): movement for inv, pk, movement in pharmacy_lines.filter(
        charge_request__source_record_id__in=physical.values()
    ).values_list("invoice_id", "pk", "charge_request__source_record_id")}
    approved = InvoiceBalanceEntry.objects.filter(hospital_id=hospital_id, decision="approved")
    active = approved.filter(kind="credit", invoice_id__in=pharmacy_lines.values("invoice_id")).exclude(
        pk__in=approved.filter(kind="reversal", original_id__isnull=False).values("original_id"))
    entries = {key: (str(inv), amount) for key, inv, amount in active.values_list("pk", "invoice_id", "amount")}
    events = IntegrationOutbox.objects.filter(
        aggregate_type="billing_balance_entry", aggregate_id__in=entries, event_type="billing.balance.approved.v1",
        payload__hospital_id=str(hospital_id), payload__kind="credit", payload__currency="INR",
        payload__tax_allocation__cause="return",
    )
    credits = {}
    for key, payload in events.values_list("aggregate_id", "payload").iterator():
        allocation = payload["tax_allocation"]
        ref = allocation.get("return_reference")
        inv, amount = entries[key]
        if not isinstance(ref, str) or ref not in physical:
            continue
        matched = (payload.get("invoice_id") == inv and payload.get("entry_id") == str(key)
                   and payload.get("amount") == str(amount)
                   and lines.get((inv, str(allocation.get("line_id")))) == physical[ref])
        credits[ref] = amount if matched and ref not in credits else None
    reconciled = [amount for amount in credits.values() if amount is not None]
    summary.update(credited_returns=len(reconciled), returns_pending_review=len(physical) - len(reconciled),
                   approved_return_credits_inr=_q2(sum(reconciled, ZERO_INR)))
    return summary


def build_financial_summary_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    ordering: str | None = None,
) -> dict[str, Any]:
    out_field = DecimalField(max_digits=14, decimal_places=2)
    hosp_patient_ids = Patient.objects.filter(hospital=actor.hospital).values("id")

    # A multi-department invoice has no authoritative department allocation
    # for receipts, refunds or third-party liabilities. Never expose those
    # hospital totals via a department-only report or export permission.
    if not actor.is_hospital_scoped:
        raise PermissionDenied("Hospital scope is required for consolidated financial totals.")

    active_billed_statuses = [
        InvoiceStatus.FINAL,
        InvoiceStatus.PART_PAID,
        InvoiceStatus.PAID,
        InvoiceStatus.ADJUSTED,
    ]
    billed_invoices_qs = Invoice.objects.filter(
        patient_id__in=hosp_patient_ids,
        status__in=active_billed_statuses,
        finalized_at__gte=start_dt,
        finalized_at__lt=end_dt,
    )
    rev_agg = billed_invoices_qs.aggregate(
        gross=Coalesce(Sum("gross_amount"), ZERO_INR, output_field=out_field),
        discount=Coalesce(Sum("discount_amount"), ZERO_INR, output_field=out_field),
        tax=Coalesce(Sum("tax_amount"), ZERO_INR, output_field=out_field),
        net=Coalesce(Sum("net_amount"), ZERO_INR, output_field=out_field),
        cnt=Count("id"),
    )
    cancelled_inv_qs = Invoice.objects.filter(
        patient_id__in=hosp_patient_ids,
        status=InvoiceStatus.CANCELLED,
        cancelled_at__gte=start_dt,
        cancelled_at__lt=end_dt,
    )
    draft_inv_qs = Invoice.objects.filter(
        patient_id__in=hosp_patient_ids,
        status=InvoiceStatus.DRAFT,
    )
    pending_charges_qs = BillingChargeRequest.objects.filter(
        patient_id__in=hosp_patient_ids,
        status=BillingChargeStatus.PENDING,
        is_reversed=False,
        performed_at__gte=start_dt,
        performed_at__lt=end_dt,
    )
    hold_charges_qs = BillingChargeRequest.objects.filter(
        patient_id__in=hosp_patient_ids,
        status=BillingChargeStatus.ON_HOLD_TARIFF,
        is_reversed=False,
        performed_at__gte=start_dt,
        performed_at__lt=end_dt,
    )

    inv_items_qs = InvoiceItem.objects.filter(
        invoice__in=billed_invoices_qs, is_active=True
    )
    if department is not None:
        inv_items_qs = inv_items_qs.filter(service__department=department)
    # Use the same finalized invoice cohort as revenue. Never infer sales from
    # inventory costs or subtract physical returns without an approved credit.
    from apps.inventory.models import StockMovement, StockMovementType, StockReturn

    issues = StockMovement.objects.filter(
        store__hospital=actor.hospital, source_module="FR-PHM",
        movement_type=StockMovementType.ISSUE, reference_type="Dispensation",
    ).filter(Q(hospital=actor.hospital) | Q(hospital__isnull=True))
    pharmacy_lines = inv_items_qs.filter(
        invoice__hospital=actor.hospital, invoice__currency="INR",
        charge_request__hospital=actor.hospital, charge_request__source_module="FR-PHM",
        charge_request__patient_id=F("invoice__patient_id"), charge_request__is_reversed=False,
        charge_request__status=BillingChargeStatus.INVOICED,
    )
    stock_link = Q(charge_request__source_record_id__in=issues.values("pk"))
    sales = pharmacy_lines.aggregate(
        lines=Count("pk"), matched=Count("pk", filter=stock_link),
        billed=Sum("net_amount"), linked=Sum("net_amount", filter=stock_link),
    )
    returns = StockReturn.objects.filter(
        store__hospital=actor.hospital, original_movement__in=issues,
        original_movement_id__in=pharmacy_lines.values("charge_request__source_record_id"),
    ).filter(Q(hospital=actor.hospital) | Q(hospital__isnull=True))
    dept_item_breakdown = [
        {
            "department_id": str(r["service__department_id"])
            if r["service__department_id"]
            else None,
            "department_code": r["service__department__code"] or "UNASSIGNED",
            "department_name": r["service__department__name"] or "Unassigned Department",
            "line_count": int(r["line_count"]),
            "net_billed_amount_inr": _q2(r["net_sum"]),
        }
        for r in inv_items_qs.values(
            "service__department_id",
            "service__department__code",
            "service__department__name",
        )
        .annotate(
            line_count=Count("id"),
            net_sum=Coalesce(Sum("net_amount"), ZERO_INR, output_field=out_field),
        )
        .order_by("-net_sum", "service__department__code")
    ]

    # Collections & Refunds (1:1 matching payments.services.compute_collections_summary)
    pay_qs = Payment.objects.filter(
        patient_id__in=hosp_patient_ids,
        status__in=(PaymentStatus.COMPLETED, PaymentStatus.REFUNDED),
        paid_at__gte=start_dt,
        paid_at__lt=end_dt,
    )
    pay_agg = pay_qs.aggregate(
        gross=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
        cnt=Count("id"),
        cash_amt=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CASH)),
            ZERO_INR,
            output_field=out_field,
        ),
        cash_cnt=Count("id", filter=Q(payment_method=PaymentMethod.CASH)),
        card_amt=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CARD)),
            ZERO_INR,
            output_field=out_field,
        ),
        card_cnt=Count("id", filter=Q(payment_method=PaymentMethod.CARD)),
        upi_amt=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.UPI)),
            ZERO_INR,
            output_field=out_field,
        ),
        upi_cnt=Count("id", filter=Q(payment_method=PaymentMethod.UPI)),
        bank_amt=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.BANK_TRANSFER)),
            ZERO_INR,
            output_field=out_field,
        ),
        bank_cnt=Count("id", filter=Q(payment_method=PaymentMethod.BANK_TRANSFER)),
        cheque_amt=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CHEQUE)),
            ZERO_INR,
            output_field=out_field,
        ),
        cheque_cnt=Count("id", filter=Q(payment_method=PaymentMethod.CHEQUE)),
    )

    ref_completed_qs = Refund.objects.filter(
        patient_id__in=hosp_patient_ids,
        status=RefundStatus.COMPLETED,
        completed_at__gte=start_dt,
        completed_at__lt=end_dt,
    )
    ref_agg = ref_completed_qs.aggregate(
        total=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
        cnt=Count("id"),
        cash_amt=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CASH)),
            ZERO_INR,
            output_field=out_field,
        ),
        card_amt=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CARD)),
            ZERO_INR,
            output_field=out_field,
        ),
        upi_amt=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.UPI)),
            ZERO_INR,
            output_field=out_field,
        ),
        bank_amt=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.BANK_TRANSFER)),
            ZERO_INR,
            output_field=out_field,
        ),
        cheque_amt=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CHEQUE)),
            ZERO_INR,
            output_field=out_field,
        ),
    )
    ref_pending_qs = Refund.objects.filter(
        patient_id__in=hosp_patient_ids,
        status__in=(RefundStatus.REQUESTED, RefundStatus.APPROVED),
        requested_at__gte=start_dt,
        requested_at__lt=end_dt,
    )
    ref_pending_agg = ref_pending_qs.aggregate(
        total=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
        cnt=Count("id"),
    )

    gross_collected = Decimal(pay_agg["gross"]).quantize(Decimal("0.01"))
    refunded_completed = Decimal(ref_agg["total"]).quantize(Decimal("0.01"))
    net_collected = (gross_collected - refunded_completed).quantize(Decimal("0.01"))

    # Third-party claim settlements (distinct from patient Payments)
    from apps.insurance.reversals import offsets

    def removed_settlements(source):
        return {
            uuid.UUID(str(key)): decision
            for key, decision in offsets(source, actor.hospital.pk).values_list(
                "payload__settlement", "payload__decision"
            )
        }

    removed_ins = removed_settlements("FR-INS")
    removed_gov = removed_settlements("FR-GOV")
    ins_set_qs = InsuranceSettlement.objects.filter(
        hospital=actor.hospital,
        settlement_date__gte=start_date,
        settlement_date__lte=end_date,
    )
    ins_set_agg = ins_set_qs.exclude(pk__in=list(removed_ins)).aggregate(
        cnt=Count("id"),
        settled=Coalesce(Sum("settled_amount"), ZERO_INR, output_field=out_field),
        tds=Coalesce(Sum("tds_deducted_amount"), ZERO_INR, output_field=out_field),
        disallowed=Coalesce(Sum("disallowed_amount"), ZERO_INR, output_field=out_field),
        pending_gl=Count(
            "id",
            filter=Q(
                finance_posting_status=SettlementFinancePostingStatus.PENDING_FR_FIN_POSTING
            ),
        ),
    )
    gov_set_qs = GovSchemeSettlement.objects.filter(
        hospital=actor.hospital,
        settlement_date__gte=start_date,
        settlement_date__lte=end_date,
    )
    gov_set_agg = gov_set_qs.exclude(pk__in=list(removed_gov)).aggregate(
        cnt=Count("id"),
        settled=Coalesce(Sum("settled_amount"), ZERO_INR, output_field=out_field),
        tds=Coalesce(Sum("tds_or_deduction_amount"), ZERO_INR, output_field=out_field),
        disallowed=Coalesce(Sum("disallowed_amount"), ZERO_INR, output_field=out_field),
        pending_gl=Count(
            "id",
            filter=Q(
                finance_posting_status=GovSettlementFinancePostingStatus.PENDING_FR_FIN_POSTING
            ),
        ),
    )

    # Point-in-time Receivables without INS/GOV vs Invoice double-counting
    open_invoices = list(
        Invoice.objects.filter(
            patient_id__in=hosp_patient_ids,
            status__in=(InvoiceStatus.FINAL, InvoiceStatus.PART_PAID, InvoiceStatus.ADJUSTED),
            balance_due__gt=ZERO_INR,
        ).values("id", "balance_due")
    )
    open_inv_ids = [row["id"] for row in open_invoices]

    ins_open_claims_qs = InsuranceClaim.objects.filter(
        hospital=actor.hospital, receivable_amount__gt=ZERO_INR
    )
    gov_open_claims_qs = GovSchemeClaim.objects.filter(
        hospital=actor.hospital, receivable_amount__gt=ZERO_INR
    )
    from apps.insurance.contracts import report_balances

    ins_corrected = report_balances(ins_open_claims_qs)
    gov_corrected = report_balances(gov_open_claims_qs)
    ins_receivable_total = sum(ins_corrected.values(), ZERO_INR)
    gov_receivable_total = sum(gov_corrected.values(), ZERO_INR)

    ins_covered_by_inv: dict[uuid.UUID, Decimal] = {}
    ins_settled_by_inv: dict[uuid.UUID, Decimal] = {}
    if open_inv_ids:
        for clm in InsuranceClaim.objects.filter(
            hospital=actor.hospital, invoice_id__in=open_inv_ids
        ).select_related("settlement"):
            settled_tds = ZERO_INR
            if clm.status == ClaimStatus.SETTLED:
                try:
                    if clm.settlement.pk in removed_ins:
                        if removed_ins[clm.settlement.pk] != "release_to_patient":
                            # Unresolved payer exposure must not become patient debt.
                            ins_covered_by_inv[clm.invoice_id] = (
                                ins_covered_by_inv.get(clm.invoice_id, ZERO_INR)
                                + clm.settlement.settled_amount + clm.settlement.tds_deducted_amount
                            )
                        continue
                    settled_tds = (
                        clm.settlement.settled_amount + clm.settlement.tds_deducted_amount
                    ).quantize(Decimal("0.01"))
                except InsuranceSettlement.DoesNotExist:
                    settled_tds = clm.settled_amount
            ins_settled_by_inv[clm.invoice_id] = (
                ins_settled_by_inv.get(clm.invoice_id, ZERO_INR) + settled_tds
            )
            ins_covered_by_inv[clm.invoice_id] = (
                ins_covered_by_inv.get(clm.invoice_id, ZERO_INR)
                + ins_corrected.get(clm.pk, clm.receivable_amount)
                + settled_tds
            )

    gov_covered_by_inv: dict[uuid.UUID, Decimal] = {}
    gov_settled_by_inv: dict[uuid.UUID, Decimal] = {}
    if open_inv_ids:
        for clm in GovSchemeClaim.objects.filter(
            hospital=actor.hospital, invoice_id__in=open_inv_ids
        ).select_related("settlement"):
            settled_tds = ZERO_INR
            if clm.status == GovClaimStatus.SETTLED:
                try:
                    if clm.settlement.pk in removed_gov:
                        if removed_gov[clm.settlement.pk] != "release_to_patient":
                            # Unresolved payer exposure must not become patient debt.
                            gov_covered_by_inv[clm.invoice_id] = (
                                gov_covered_by_inv.get(clm.invoice_id, ZERO_INR)
                                + clm.settlement.settled_amount + clm.settlement.tds_or_deduction_amount
                            )
                        continue
                    settled_tds = (
                        clm.settlement.settled_amount + clm.settlement.tds_or_deduction_amount
                    ).quantize(Decimal("0.01"))
                except GovSchemeSettlement.DoesNotExist:
                    settled_tds = clm.settled_amount
            gov_settled_by_inv[clm.invoice_id] = (
                gov_settled_by_inv.get(clm.invoice_id, ZERO_INR) + settled_tds
            )
            gov_covered_by_inv[clm.invoice_id] = (
                gov_covered_by_inv.get(clm.invoice_id, ZERO_INR)
                + gov_corrected.get(clm.pk, clm.receivable_amount)
                + settled_tds
            )

    invoice_gross_balance_due = ZERO_INR
    unclaimed_patient_receivables = ZERO_INR
    settled_pending_bil_reconciliation = ZERO_INR
    for inv in open_invoices:
        bal = Decimal(inv["balance_due"]).quantize(Decimal("0.01"))
        invoice_gross_balance_due += bal
        inv_id = inv["id"]
        claim_cov = ins_covered_by_inv.get(inv_id, ZERO_INR) + gov_covered_by_inv.get(
            inv_id, ZERO_INR
        )
        settled_cov = ins_settled_by_inv.get(inv_id, ZERO_INR) + gov_settled_by_inv.get(
            inv_id, ZERO_INR
        )
        settled_pending_bil_reconciliation += min(bal, settled_cov)
        unclaimed_patient_receivables += max(ZERO_INR, bal - min(bal, claim_cov))

    net_total_receivables = (
        ins_receivable_total + gov_receivable_total + unclaimed_patient_receivables
    ).quantize(Decimal("0.01"))

    fin_installed = django_apps.is_installed("apps.finance")
    pro_installed = django_apps.is_installed("apps.procurement")
    missing_fin_modules = [
        mod
        for mod, inst in (("FR-FIN", fin_installed), ("FR-PRO", pro_installed))
        if not inst
    ]

    if ordering:
        dept_item_breakdown = _sort_dict_rows(
            dept_item_breakdown,
            ordering,
            numeric_keys=("net_billed_inr", "line_count", "amount_inr"),
        )

    finance_ledger: dict[str, Any]
    gl_expense_summary: dict[str, Any]
    if fin_installed:
        from apps.finance.models import (
            AccountType,
            JournalEntry,
            JournalEntryStatus,
            JournalLine,
            PayableInvoice,
            ReceivableInvoice,
        )

        je_qs = JournalEntry.objects.filter(
            hospital=actor.hospital,
            entry_date__gte=start_date,
            entry_date__lte=end_date,
        )
        if department is not None:
            je_qs = je_qs.filter(lines__cost_centre__department=department).distinct()
        posted_je_qs = je_qs.filter(status=JournalEntryStatus.POSTED)
        posted_lines_qs = JournalLine.objects.filter(
            entry__hospital=actor.hospital,
            entry__status=JournalEntryStatus.POSTED,
            entry__entry_date__gte=start_date,
            entry__entry_date__lte=end_date,
        )
        if department is not None:
            posted_lines_qs = posted_lines_qs.filter(cost_centre__department=department)

        # Include posted history only. No inferred opening or carry-forward entries.
        account_lines = JournalLine.objects.filter(
            entry__hospital=actor.hospital, account__hospital=actor.hospital,
            entry__status=JournalEntryStatus.POSTED, entry__entry_date__lte=end_date,
        )
        if department is not None:
            account_lines = account_lines.filter(cost_centre__department=department)
        before = Q(entry__entry_date__lt=start_date)
        during = Q(entry__entry_date__gte=start_date)
        rollforward = []
        for row in account_lines.values(
            "account_id", "account__code", "account__name", "account__account_type"
        ).annotate(
            prior_dr=Sum("debit", filter=before, default=ZERO_INR),
            prior_cr=Sum("credit", filter=before, default=ZERO_INR),
            movement_dr=Sum("debit", filter=during, default=ZERO_INR),
            movement_cr=Sum("credit", filter=during, default=ZERO_INR),
        ).order_by("account__code", "account_id"):
            opening = row["prior_dr"] - row["prior_cr"]
            closing = opening + row["movement_dr"] - row["movement_cr"]
            rollforward.append({
                "account_code": row["account__code"], "account_name": row["account__name"],
                "account_type": row["account__account_type"],
                "opening_debit_inr": _q2(max(opening, ZERO_INR)),
                "opening_credit_inr": _q2(max(-opening, ZERO_INR)),
                "debit_inr": _q2(row["movement_dr"]), "credit_inr": _q2(row["movement_cr"]),
                "closing_debit_inr": _q2(max(closing, ZERO_INR)),
                "closing_credit_inr": _q2(max(-closing, ZERO_INR)),
            })

        tb_totals = posted_lines_qs.aggregate(
            debit_total=Coalesce(Sum("debit"), ZERO_INR, output_field=out_field),
            credit_total=Coalesce(Sum("credit"), ZERO_INR, output_field=out_field),
            line_count=Count("id"),
        )
        by_acct_type = {
            r["account__account_type"]: {
                "debit_inr": _q2(r["d"]),
                "credit_inr": _q2(r["c"]),
                "line_count": int(r["cnt"]),
            }
            for r in posted_lines_qs.values("account__account_type")
            .annotate(
                d=Coalesce(Sum("debit"), ZERO_INR, output_field=out_field),
                c=Coalesce(Sum("credit"), ZERO_INR, output_field=out_field),
                cnt=Count("id"),
            )
            .order_by("account__account_type")
        }
        rev_bucket = by_acct_type.get(AccountType.REVENUE, {})
        exp_bucket = by_acct_type.get(AccountType.EXPENSE, {})
        rev_gl_net = (
            Decimal(rev_bucket.get("credit_inr") or "0.00")
            - Decimal(rev_bucket.get("debit_inr") or "0.00")
        ).quantize(Decimal("0.01"))
        exp_gl_net = (
            Decimal(exp_bucket.get("debit_inr") or "0.00")
            - Decimal(exp_bucket.get("credit_inr") or "0.00")
        ).quantize(Decimal("0.01"))

        ar_qs = ReceivableInvoice.objects.filter(
            hospital=actor.hospital,
            invoice_date__gte=start_date,
            invoice_date__lte=end_date,
        )
        ap_qs = PayableInvoice.objects.filter(
            hospital=actor.hospital,
            invoice_date__gte=start_date,
            invoice_date__lte=end_date,
        )
        ar_agg = ar_qs.aggregate(
            cnt=Count("id"),
            amt=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
            unposted=Count("id", filter=Q(journal_entry__isnull=True)),
        )
        ap_agg = ap_qs.aggregate(
            cnt=Count("id"),
            amt=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
            unposted=Count("id", filter=Q(journal_entry__isnull=True)),
        )
        tb_debit = Decimal(tb_totals["debit_total"]).quantize(Decimal("0.01"))
        tb_credit = Decimal(tb_totals["credit_total"]).quantize(Decimal("0.01"))
        def column_total(key):
            return sum((Decimal(line[key]) for line in rollforward), ZERO_INR)

        finance_ledger = {
            "source_status": ReportSourceStatus.PARTIAL,
            "posted_account_balances": rollforward,
            "account_reconciliation": {
                "opening_debit_inr": _q2(column_total("opening_debit_inr")),
                "opening_credit_inr": _q2(column_total("opening_credit_inr")),
                "closing_debit_inr": _q2(column_total("closing_debit_inr")),
                "closing_credit_inr": _q2(column_total("closing_credit_inr")),
                "movement_matches_ledger": (
                    column_total("debit_inr") == tb_debit and column_total("credit_inr") == tb_credit
                ),
                "basis": "Posted history only. Opening completeness requires independent confirmation.",
            },
            "trial_balance": {
                "posted_journal_count": posted_je_qs.count(),
                "unposted_journal_count": je_qs.exclude(status=JournalEntryStatus.POSTED).count(),
                "posted_line_count": int(tb_totals["line_count"]),
                "posted_debit_total_inr": _q2(tb_debit),
                "posted_credit_total_inr": _q2(tb_credit),
                "is_balanced": tb_debit == tb_credit if department is None else None,
                "balance_scope": "hospital" if department is None else "department_lines_only",
                "by_account_type": by_acct_type,
            },
            "provisional_statements": {
                "pnl_status": "provisional",
                "balance_sheet_status": "provisional_opening_balances_unconfigured",
                "gl_revenue_net_inr": _q2(rev_gl_net),
                "gl_expense_net_inr": _q2(exp_gl_net),
                "gl_provisional_surplus_inr": _q2((rev_gl_net - exp_gl_net).quantize(Decimal("0.01"))),
                "limitation_note": (
                    "P&L and Balance Sheet figures reflect posted FR-FIN journal lines in the selected period only; opening balances, period-close carry-forwards, and unmapped source transactions remain provisional until Finance policy approval."
                ),
            },
            "accounts_receivable_subledger": {
                "invoice_count": int(ar_agg["cnt"]),
                "total_amount_inr": _q2(ar_agg["amt"]),
                "unposted_journal_count": int(ar_agg["unposted"]),
            },
            "accounts_payable_subledger": {
                "invoice_count": int(ap_agg["cnt"]),
                "total_amount_inr": _q2(ap_agg["amt"]),
                "unposted_journal_count": int(ap_agg["unposted"]),
            },
            "unmapped_exceptions": {
                "unposted_ar_invoices": int(ar_agg["unposted"]),
                "unposted_ap_invoices": int(ap_agg["unposted"]),
                "pending_claim_settlement_gl_count": int(ins_set_agg["pending_gl"]) + int(gov_set_agg["pending_gl"]),
            },
        }
        exp_line_cnt = int(exp_bucket.get("line_count") or 0)
        gl_expense_summary = {
            "status": "posted_gl_partial" if exp_line_cnt > 0 else "unmapped_or_no_posted_gl",
            "total_expenses_inr": _q2(exp_gl_net) if exp_line_cnt > 0 else None,
            "posted_expense_line_count": exp_line_cnt,
            "reason": (
                "Reflects posted FR-FIN EXPENSE journal lines only; unposted FinanceExpenseDraft records are excluded and full GL recognition requires approved Finance mappings."
            ),
        }
    else:
        finance_ledger = {
            "source_status": ReportSourceStatus.UNAVAILABLE,
            "missing_modules": ["FR-FIN"],
        }
        gl_expense_summary = {
            "status": "unavailable",
            "total_expenses_inr": None,
            "missing_modules": ["FR-FIN"],
            "reason": "FR-FIN is not installed.",
        }

    data = _base_meta(
        report_key=ReportKey.FINANCIAL_SUMMARY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.PARTIAL
        if (missing_fin_modules or fin_installed)
        else ReportSourceStatus.COMPLETE,
        ordering=ordering,
    )
    data["scope_note"] = (
        "Invoice, payment, refund, and receivables totals are authoritative hospital-level financial ledgers; department_billed_line_breakdown summarizes active InvoiceItem amounts by service department without double counting multi-department invoices."
    )
    if department is None:
        from apps.reporting.recovery import recovery_summary

        data["billing_recovery"] = recovery_summary(actor.hospital.pk, start_dt, end_dt)
    data["revenue"] = {
        "finalized_invoice_count": int(rev_agg["cnt"]),
        "gross_billed_inr": _q2(rev_agg["gross"]),
        "discount_total_inr": _q2(rev_agg["discount"]),
        "tax_total_inr": _q2(rev_agg["tax"]),
        "net_billed_inr": _q2(rev_agg["net"]),
        "pharmacy_sales": {
            "basis": "Finalized pharmacy invoice lines before later notes. Returns are counts, not credits.",
            "line_count": sales["lines"],
            "billed_inr": _q2(sales["billed"] or ZERO_INR),
            "dispense_linked_inr": _q2(sales["linked"] or ZERO_INR),
            "unmatched_lines": sales["lines"] - sales["matched"],
            **pharmacy_return_summary(actor.hospital.pk, pharmacy_lines, returns),
        },
        "by_invoice_type": [
            {
                "invoice_type": r["invoice_type"],
                "invoice_count": int(r["c"]),
                "net_billed_inr": _q2(r["s"]),
            }
            for r in billed_invoices_qs.values("invoice_type")
            .annotate(
                c=Count("id"),
                s=Coalesce(Sum("net_amount"), ZERO_INR, output_field=out_field),
            )
            .order_by("invoice_type")
        ],
        "cancelled_invoices_in_period": cancelled_inv_qs.count(),
        "draft_invoices_open_count": draft_inv_qs.count(),
        "uninvoiced_pending_charges": {
            "count": pending_charges_qs.count(),
            "net_amount_inr": _q2(
                pending_charges_qs.aggregate(
                    s=Coalesce(Sum("net_amount"), ZERO_INR, output_field=out_field)
                )["s"]
            ),
            "on_hold_tariff_count": hold_charges_qs.count(),
            "excluded_from_billed_revenue": True,
        },
        "department_billed_line_breakdown": dept_item_breakdown,
    }
    data["collections"] = {
        "payment_count": int(pay_agg["cnt"]),
        "gross_collected_inr": _q2(gross_collected),
        "methods": {
            "cash": {"count": int(pay_agg["cash_cnt"]), "amount_inr": _q2(pay_agg["cash_amt"])},
            "card": {"count": int(pay_agg["card_cnt"]), "amount_inr": _q2(pay_agg["card_amt"])},
            "upi": {"count": int(pay_agg["upi_cnt"]), "amount_inr": _q2(pay_agg["upi_amt"])},
            "bank_transfer": {"count": int(pay_agg["bank_cnt"]), "amount_inr": _q2(pay_agg["bank_amt"])},
            "cheque": {"count": int(pay_agg["cheque_cnt"]), "amount_inr": _q2(pay_agg["cheque_amt"])},
        },
    }
    data["refunds"] = {
        "completed_refund_count": int(ref_agg["cnt"]),
        "completed_refunds_total_inr": _q2(refunded_completed),
        "completed_by_method_inr": {
            "cash": _q2(ref_agg["cash_amt"]),
            "card": _q2(ref_agg["card_amt"]),
            "upi": _q2(ref_agg["upi_amt"]),
            "bank_transfer": _q2(ref_agg["bank_amt"]),
            "cheque": _q2(ref_agg["cheque_amt"]),
        },
        "pending_requested_or_approved_count": int(ref_pending_agg["cnt"]),
        "pending_requested_or_approved_inr": _q2(ref_pending_agg["total"]),
    }
    data["net_collections_inr"] = _q2(net_collected)
    data["third_party_claim_settlements"] = {
        "insurance_settlements_count": int(ins_set_agg["cnt"]),
        "insurance_settled_inr": _q2(ins_set_agg["settled"]),
        "insurance_tds_deducted_inr": _q2(ins_set_agg["tds"]),
        "insurance_disallowed_inr": _q2(ins_set_agg["disallowed"]),
        "government_scheme_settlements_count": int(gov_set_agg["cnt"]),
        "government_scheme_settled_inr": _q2(gov_set_agg["settled"]),
        "government_scheme_tds_or_deduction_inr": _q2(gov_set_agg["tds"]),
        "government_scheme_disallowed_inr": _q2(gov_set_agg["disallowed"]),
        "pending_fr_fin_posting_count": int(ins_set_agg["pending_gl"]) + int(gov_set_agg["pending_gl"]),
        "note": "Tracked separately from counter Payments until FR-FIN GL posting is active.",
    }
    data["receivables"] = {
        "snapshot_as_of": timezone.now().astimezone(IST_ZONE).isoformat(),
        "open_finalized_invoices_count": len(open_invoices),
        "invoice_gross_balance_due_inr": _q2(invoice_gross_balance_due),
        "insurer_claim_receivables_inr": _q2(ins_receivable_total),
        "government_scheme_receivables_inr": _q2(gov_receivable_total),
        "settled_claims_pending_billing_reconciliation_inr": _q2(
            settled_pending_bil_reconciliation
        ),
        "unclaimed_patient_receivables_inr": _q2(unclaimed_patient_receivables),
        "net_total_receivables_inr": _q2(net_total_receivables),
        "double_counting_prevention_note": (
            "net_total_receivables_inr = insurer_claim_receivables_inr + government_scheme_receivables_inr + unclaimed_patient_receivables_inr; covered invoice balances are never added on top of open/settled claims."
        ),
    }
    data["expenses"] = gl_expense_summary
    data["finance_ledger"] = finance_ledger
    return data


# ---------------------------------------------------------------------------
# Req 8: Department summaries & operational indicators (incl. FR-QLT)
# ---------------------------------------------------------------------------


def build_department_summaries_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    depts = Department.objects.filter(hospital=actor.hospital, is_active=True).order_by(
        "code"
    )
    if department is not None:
        depts = depts.filter(id=department.id)
    dept_list = list(depts)
    dept_ids = [d.id for d in dept_list]

    enc_map = {
        r["department_id"]: int(r["c"])
        for r in Encounter.objects.filter(
            department_id__in=dept_ids, created_at__gte=start_dt, created_at__lt=end_dt
        )
        .values("department_id")
        .annotate(c=Count("id"))
    }
    appt_map = {
        r["department_id"]: (int(r["total"]), int(r["completed"]))
        for r in Appointment.objects.filter(
            department_id__in=dept_ids,
            appointment_date__gte=start_date,
            appointment_date__lte=end_date,
        )
        .values("department_id")
        .annotate(
            total=Count("id"),
            completed=Count("id", filter=Q(status=AppointmentStatus.COMPLETED)),
        )
    }
    q_map = {
        r["department_id"]: int(r["c"])
        for r in QueueToken.objects.filter(
            department_id__in=dept_ids,
            queue_date__gte=start_date,
            queue_date__lte=end_date,
        )
        .values("department_id")
        .annotate(c=Count("id"))
    }
    ipd_period_map = {
        r["department_id"]: int(r["c"])
        for r in Admission.objects.filter(
            hospital=actor.hospital,
            department_id__in=dept_ids,
            admitted_at__gte=start_dt,
            admitted_at__lt=end_dt,
        )
        .exclude(status=AdmissionStatus.CANCELLED)
        .values("department_id")
        .annotate(c=Count("id"))
    }
    ipd_active_map = {
        r["department_id"]: int(r["c"])
        for r in Admission.objects.filter(
            hospital=actor.hospital,
            department_id__in=dept_ids,
            status__in=[
                AdmissionStatus.ADMITTED,
                AdmissionStatus.TRANSFER_PENDING,
                AdmissionStatus.DISCHARGE_INITIATED,
            ],
        )
        .values("department_id")
        .annotate(c=Count("id"))
    }
    er_map = {
        r["department_id"]: int(r["c"])
        for r in EmergencyVisit.objects.filter(
            hospital=actor.hospital,
            department_id__in=dept_ids,
            arrived_at__gte=start_dt,
            arrived_at__lt=end_dt,
        )
        .values("department_id")
        .annotate(c=Count("id"))
    }
    lab_map = {
        r["ordering_department_id"]: int(r["c"])
        for r in LabOrder.objects.filter(
            hospital=actor.hospital,
            ordering_department_id__in=dept_ids,
            ordered_at__gte=start_dt,
            ordered_at__lt=end_dt,
        )
        .values("ordering_department_id")
        .annotate(c=Count("id"))
    }
    rx_map = {
        r["department_id"]: int(r["c"])
        for r in Prescription.objects.filter(
            department_id__in=dept_ids,
            status=PrescriptionStatus.FINALIZED,
            finalized_at__gte=start_dt,
            finalized_at__lt=end_dt,
        )
        .values("department_id")
        .annotate(c=Count("id"))
    }
    bed_map = {
        r["ward__department_id"]: (int(r["total"]), int(r["occupied"]))
        for r in Bed.objects.filter(
            hospital=actor.hospital, is_active=True, ward__department_id__in=dept_ids
        )
        .values("ward__department_id")
        .annotate(
            total=Count("id"),
            occupied=Count("id", filter=Q(status=BedStatus.OCCUPIED)),
        )
    }

    can_view_finance = _has_rpt_perm(
        actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.FINANCIAL_SUMMARY]
    )
    rev_map: dict[uuid.UUID, Decimal] = {}
    if can_view_finance:
        out_field = DecimalField(max_digits=14, decimal_places=2)
        hosp_patient_ids = Patient.objects.filter(hospital=actor.hospital).values("id")
        rev_map = {
            r["service__department_id"]: Decimal(r["s"]).quantize(Decimal("0.01"))
            for r in InvoiceItem.objects.filter(
                is_active=True,
                service__department_id__in=dept_ids,
                invoice__patient_id__in=hosp_patient_ids,
                invoice__status__in=(
                    InvoiceStatus.FINAL,
                    InvoiceStatus.PART_PAID,
                    InvoiceStatus.PAID,
                    InvoiceStatus.ADJUSTED,
                ),
                invoice__finalized_at__gte=start_dt,
                invoice__finalized_at__lt=end_dt,
            )
            .values("service__department_id")
            .annotate(s=Coalesce(Sum("net_amount"), ZERO_INR, output_field=out_field))
        }

    # Authoritative aggregate FR-QLT operational indicators (zero confidential text or PII)
    grv_qs = QualityGrievance.objects.filter(
        hospital=actor.hospital, created_at__gte=start_dt, created_at__lt=end_dt
    )
    inc_qs = QualityIncident.objects.filter(
        hospital=actor.hospital, occurred_at__gte=start_dt, occurred_at__lt=end_dt
    )
    inf_qs = InfectionControlRecord.objects.filter(
        hospital=actor.hospital, detected_at__gte=start_dt, detected_at__lt=end_dt
    )
    run_qs = QualityAuditRun.objects.filter(
        hospital=actor.hospital, audited_at__gte=start_dt, audited_at__lt=end_dt
    )
    capa_qs = QualityCapaAction.objects.filter(
        hospital=actor.hospital, created_at__gte=start_dt, created_at__lt=end_dt
    )
    fb_qs = PatientPortalFeedback.objects.filter(
        hospital=actor.hospital, submitted_at__gte=start_dt, submitted_at__lt=end_dt
    )
    if department is not None:
        grv_qs = grv_qs.filter(Q(department=department) | Q(assigned_department=department))
        inc_qs = inc_qs.filter(department=department)
        inf_qs = inf_qs.filter(department=department)
        run_qs = run_qs.filter(department=department)
        capa_qs = capa_qs.filter(target_department=department)
        fb_qs = fb_qs.filter(encounter__department=department)

    now = timezone.now()
    today_ist = now.astimezone(IST_ZONE).date()

    dept_rows: list[dict[str, Any]] = []
    for d in dept_list:
        appt_tot, appt_comp = appt_map.get(d.id, (0, 0))
        beds_tot, beds_occ = bed_map.get(d.id, (0, 0))
        row = {
            "department_id": str(d.id),
            "department_code": d.code,
            "department_name": d.name,
            "is_clinical": d.is_clinical,
            "opd_encounters": enc_map.get(d.id, 0),
            "appointments_total": appt_tot,
            "appointments_completed": appt_comp,
            "queue_tokens": q_map.get(d.id, 0),
            "ipd_admissions_in_period": ipd_period_map.get(d.id, 0),
            "ipd_active_inpatients": ipd_active_map.get(d.id, 0),
            "emergency_visits": er_map.get(d.id, 0),
            "lab_orders_placed": lab_map.get(d.id, 0),
            "prescriptions_finalized": rx_map.get(d.id, 0),
            "active_beds": beds_tot,
            "occupied_beds": beds_occ,
            "bed_occupancy_rate_percent": _pct(beds_occ, beds_tot),
        }
        if can_view_finance:
            row["billed_service_line_revenue_inr"] = _q2(rev_map.get(d.id, ZERO_INR))
        dept_rows.append(row)

    data = _base_meta(
        report_key=ReportKey.DEPARTMENT_SUMMARIES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
    )
    data["departments"] = dept_rows
    data["quality_operational_indicators"] = {
        "grievances_total": grv_qs.count(),
        "grievances_open": grv_qs.exclude(status=GrievanceStatus.CLOSED).count(),
        "grievances_sla_breached_open": grv_qs.exclude(status=GrievanceStatus.CLOSED)
        .filter(sla_due_at__lt=now)
        .count(),
        "incidents_total": inc_qs.count(),
        "incidents_open": inc_qs.exclude(status=IncidentStatus.CLOSED).count(),
        "incidents_medication_safety": inc_qs.filter(is_medication_related=True).count(),
        "incidents_critical_sentinel": inc_qs.filter(
            severity=QualitySeverity.CRITICAL_SENTINEL
        ).count(),
        "infections_total": inf_qs.count(),
        "infections_active_cases": inf_qs.exclude(
            status=InfectionControlStatus.CLOSED
        ).count(),
        "infections_outbreak_flagged": inf_qs.filter(outbreak_flag=True).count(),
        "audit_runs_completed": run_qs.filter(
            status=AuditChecklistStatus.COMPLETED
        ).count(),
        "average_audit_score_percent": round(
            float(run_qs.aggregate(avg=Avg("score_percent"))["avg"] or 0.0), 2
        ),
        "capa_open": capa_qs.exclude(
            status__in=[CapaStatus.VERIFIED, CapaStatus.CANCELLED]
        ).count(),
        "capa_overdue_open": capa_qs.exclude(
            status__in=[CapaStatus.VERIFIED, CapaStatus.CANCELLED]
        )
        .filter(due_date__lt=today_ist)
        .count(),
        "portal_feedback_count": fb_qs.count(),
        "portal_feedback_average_rating": round(
            float(fb_qs.aggregate(avg=Avg("rating"))["avg"] or 0.0), 2
        ),
    }
    return data


# ---------------------------------------------------------------------------
# Req 10: Role-Scoped Dashboard + Separately Authorized Patient-Level Drilldown
# ---------------------------------------------------------------------------


def build_role_scoped_dashboard(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    can_pat = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.PATIENT_VOLUMES])
    can_clin = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.CLINICAL_VOLUMES])
    can_appt = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.APPOINTMENTS])
    can_bed = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.BED_OCCUPANCY])
    can_lab = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.LAB_VOLUMES])
    can_phm = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.PHARMACY_STOCK])
    can_fin = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.FINANCIAL_SUMMARY])
    can_dept = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.DEPARTMENT_SUMMARIES])
    can_drill = _has_rpt_perm(actor, REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.PATIENT_DRILLDOWN])

    sections: dict[str, Any] = {}
    restricted_sections: list[str] = []
    partial_sources = False

    for enabled, sec_key, builder in (
        (
            can_pat,
            "patient_volumes",
            lambda: build_patient_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_clin,
            "clinical_volumes",
            lambda: build_clinical_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_appt,
            "appointments",
            lambda: build_appointment_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
            ),
        ),
        (
            can_bed,
            "bed_occupancy",
            lambda: build_bed_occupancy_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_lab,
            "lab_volumes",
            lambda: build_lab_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_phm,
            "pharmacy_stock",
            lambda: build_pharmacy_stock_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_fin and actor.is_hospital_scoped,
            "financial_summary",
            lambda: build_financial_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_dept,
            "department_summaries",
            lambda: build_department_summaries_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_dept,
            "attendance_summary",
            lambda: build_attendance_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_dept,
            "asset_maintenance",
            lambda: build_asset_maintenance_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
        (
            can_fin,
            "finance_expenses",
            lambda: build_finance_expenses_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
        ),
    ):
        if enabled:
            res = builder()
            if res.get("source_status") == ReportSourceStatus.PARTIAL:
                partial_sources = True
            sections[sec_key] = res
        else:
            restricted_sections.append(sec_key)

    unavailable_dependencies = [
        {"module_code": mod, "app_label": app_lbl, "status": "unavailable"}
        for mod, app_lbl in (
            ("FR-FIN", "apps.finance"),
            ("FR-PHM", "apps.prescriptions"),
            ("FR-INV", "apps.inventory"),
            ("FR-PRO", "apps.procurement"),
            ("FR-HR", "apps.hr"),
            ("FR-ATT", "apps.attendance"),
            ("FR-PRL", "apps.payroll"),
        )
        if not django_apps.is_installed(app_lbl)
    ]

    data = _base_meta(
        report_key=ReportKey.DASHBOARD,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.PARTIAL
        if (partial_sources or unavailable_dependencies)
        else ReportSourceStatus.COMPLETE,
        includes_patient_data=False,
    )
    data["role_scope"] = {
        "role_code": actor.role_code,
        "workspace_slug": actor.workspace_slug,
        "scope_level": "hospital" if actor.is_hospital_scoped else "department",
        "aggregate_only": True,
        "patient_drilldown_authorized": can_drill,
        "restricted_sections": restricted_sections,
        "privacy_note": (
            "Management and operational dashboards strictly return aggregate metrics without patient PII. Separate FR-RPT:patient_drilldown:view authorization is required for patient-level records."
        ),
    }
    data["sections"] = sections
    data["unavailable_dependencies"] = unavailable_dependencies
    return data


def get_authorized_patient_drilldown_queryset(
    request,
    *,
    actor: ReportingActorContext,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    search: str = "",
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
    ordering: str | None = None,
):
    qs = Patient.objects.filter(hospital=actor.hospital).exclude(
        identity_status=IdentityStatus.MERGED
    )
    if status_filter is not None:
        qs = qs.filter(identity_status=status_filter)
    if department is not None:
        qs = qs.filter(
            Q(
                encounters__department=department,
                encounters__created_at__gte=start_dt,
                encounters__created_at__lt=end_dt,
            )
            | Q(
                ipd_admissions__hospital=actor.hospital,
                ipd_admissions__department=department,
                ipd_admissions__admitted_at__gte=start_dt,
                ipd_admissions__admitted_at__lt=end_dt,
            )
            | Q(
                er_visits__hospital=actor.hospital,
                er_visits__department=department,
                er_visits__arrived_at__gte=start_dt,
                er_visits__arrived_at__lt=end_dt,
            )
            | Q(
                appointments__department=department,
                appointments__appointment_date__gte=start_date,
                appointments__appointment_date__lte=end_date,
            )
        ).distinct()
    else:
        qs = qs.filter(
            Q(registered_at__gte=start_dt, registered_at__lt=end_dt)
            | Q(
                encounters__created_at__gte=start_dt,
                encounters__created_at__lt=end_dt,
            )
            | Q(
                ipd_admissions__admitted_at__gte=start_dt,
                ipd_admissions__admitted_at__lt=end_dt,
            )
            | Q(
                er_visits__arrived_at__gte=start_dt,
                er_visits__arrived_at__lt=end_dt,
            )
        ).distinct()

    if doctor is not None:
        qs = qs.filter(
            Q(
                encounters__doctor=doctor,
                encounters__created_at__gte=start_dt,
                encounters__created_at__lt=end_dt,
            )
            | Q(
                ipd_admissions__hospital=actor.hospital,
                ipd_admissions__admitting_doctor=doctor,
                ipd_admissions__admitted_at__gte=start_dt,
                ipd_admissions__admitted_at__lt=end_dt,
            )
            | Q(
                ipd_admissions__hospital=actor.hospital,
                ipd_admissions__attending_doctor=doctor,
                ipd_admissions__admitted_at__gte=start_dt,
                ipd_admissions__admitted_at__lt=end_dt,
            )
            | Q(
                er_visits__hospital=actor.hospital,
                er_visits__attending_doctor=doctor,
                er_visits__arrived_at__gte=start_dt,
                er_visits__arrived_at__lt=end_dt,
            )
            | Q(
                appointments__doctor=doctor,
                appointments__appointment_date__gte=start_date,
                appointments__appointment_date__lte=end_date,
            )
        ).distinct()

    if search_clean := (search or "").strip():
        qs = qs.filter(
            Q(uhid__icontains=search_clean)
            | Q(first_name__icontains=search_clean)
            | Q(last_name__icontains=search_clean)
        )

    enc_filter = Q(
        encounters__created_at__gte=start_dt,
        encounters__created_at__lt=end_dt,
    )
    adm_filter = Q(
        ipd_admissions__admitted_at__gte=start_dt,
        ipd_admissions__admitted_at__lt=end_dt,
    )
    er_filter = Q(
        er_visits__arrived_at__gte=start_dt,
        er_visits__arrived_at__lt=end_dt,
    )
    if department is not None:
        enc_filter &= Q(encounters__department=department)
        adm_filter &= Q(ipd_admissions__department=department)
        er_filter &= Q(er_visits__department=department)
    if doctor is not None:
        enc_filter &= Q(encounters__doctor=doctor)
        adm_filter &= Q(
            Q(ipd_admissions__admitting_doctor=doctor)
            | Q(ipd_admissions__attending_doctor=doctor)
        )
        er_filter &= Q(er_visits__attending_doctor=doctor)

    order_expr = ordering or "-registered_at"
    order_fields = (order_expr, "uhid") if order_expr not in ("uhid", "-uhid") else (order_expr,)
    qs = qs.annotate(
        encounter_count_in_scope=Count("encounters", filter=enc_filter, distinct=True),
        admission_count_in_scope=Count("ipd_admissions", filter=adm_filter, distinct=True),
        emergency_visit_count_in_scope=Count(
            "er_visits", filter=er_filter, distinct=True
        ),
    ).order_by(*order_fields)

    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="rpt.patient_drilldown.viewed",
        module_code="FR-RPT",
        resource_type="PatientDrilldown",
        resource_id=department.id if department else actor.hospital.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "date_from": start_date.isoformat(),
            "date_to": end_date.isoformat(),
            "department_id": str(department.id) if department else None,
            "result_count": qs.count(),
        },
    )
    return qs


# ---------------------------------------------------------------------------
# Req 9: Approved Exports to PDF / Excel (Same Permission Gates + Export Audit)
# ---------------------------------------------------------------------------


def _report_to_export_tables(
    *,
    report_key: str,
    payload: dict[str, Any],
    drilldown_rows: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[str], int]:
    """Flatten structured report payloads into tabular sections for PDF & XLSX."""
    sections: list[dict[str, Any]] = []
    notes: list[str] = []

    if report_key == ReportKey.PATIENT_VOLUMES:
        reg = payload["registrations"]
        vis = payload["visit_volumes"]
        registrations = [] if reg.get("available") is False else [
            ["Current non-merged patients (hospital)", reg["cumulative_active_patients"]],
            ["New Active Registrations (Hospital)", reg["new_active_registrations"]],
            ["Merged Duplicates Excluded", reg["merged_duplicates_excluded"]],
            ["Verified Identity Registrations", reg["verified_identity_registrations"]],
            ["Assisted Registrations", reg["assisted_registrations"]],
        ]
        sections.append(
            {
                "title": "Patient Registrations & Visits",
                "headers": ["Metric", "Value"],
                "rows": [
                    *registrations,
                    ["OPD Encounters", vis["opd_encounters"]],
                    ["Emergency Visits", vis["emergency_visits"]],
                    ["Appointment Check-Ins/Completed", vis["appointment_checkins_and_completed"]],
                    ["Combined Clinical Visits (OPD+ER)", vis["combined_clinical_visits_opd_plus_er"]],
                ],
            }
        )
        sections.append({
            "title": "Daily visits (IST)",
            "headers": ["Date", "OPD", "Emergency", "Combined"],
            "rows": [
                [r["date"], r["opd_encounters"], r["emergency_visits"], r["combined_visits"]]
                for r in payload["daily_visits"]
            ],
        })
    elif report_key == ReportKey.CLINICAL_VOLUMES:
        opd, ipd, er = payload["opd"], payload["ipd"], payload["emergency"]
        sections.append(
            {
                "title": "OPD, IPD & Emergency Volumes",
                "headers": ["Domain", "Metric", "Value"],
                "rows": [
                    ["OPD", "Total Encounters", opd["total_encounters"]],
                    ["OPD", "Referrals", opd["referrals_count"]],
                    ["OPD", "Admission Recommendations", opd["admission_recommendations_count"]],
                    ["IPD", "Admissions in Period", ipd["admissions_in_period"]],
                    ["IPD", "Discharges in Period", ipd["discharges_in_period"]],
                    ["IPD", "Current Active Inpatients", ipd["current_active_inpatients"]],
                    ["IPD", "Average Length of Stay (Days)", ipd["average_length_of_stay_days"] or "N/A"],
                    ["Emergency", "Visits in Period", er["visits_in_period"]],
                    ["Emergency", "Current Active ER Patients", er["current_active_er_patients"]],
                    ["Emergency", "MLC Cases", er["mlc_cases_in_period"]],
                ],
            }
        )
    elif report_key == ReportKey.APPOINTMENTS:
        ap, qt = payload["appointments"], payload["queue_tokens"]
        rows = [[status_k, cnt] for status_k, cnt in ap["by_status"].items()]
        rows.append(["Completion Rate (%)", ap["completion_rate_percent"]])
        rows.append(["No-Show Rate (%)", ap["no_show_rate_percent"]])
        rows.append(["Queue Tokens Total", qt["total"]])
        sections.append(
            {
                "title": "Appointment Status & Queue Summary",
                "headers": ["Status / Indicator", "Value"],
                "rows": rows,
            }
        )
    elif report_key == ReportKey.BED_OCCUPANCY:
        snap = payload["snapshot"]
        sections.append(
            {
                "title": "Hospital / Department Bed Snapshot",
                "headers": ["Metric", "Value"],
                "rows": [
                    ["Total Active Beds", snap["total_active_beds"]],
                    ["Operational Beds", snap["operational_beds"]],
                    ["Occupied Beds", snap["occupied_beds"]],
                    ["Available Beds", snap["available_beds"]],
                    ["Reserved Beds", snap["reserved_beds"]],
                    ["Cleaning Backlog Beds", snap["cleaning_backlog_beds"]],
                    ["Isolation Blocked Beds", snap["isolation_blocked_beds"]],
                    ["Out of Service Beds", snap["out_of_service_beds"]],
                    ["Operational Occupancy Rate (%)", snap["occupancy_rate_percent"]],
                ],
            }
        )
        sections.append(
            {
                "title": "Ward Occupancy Breakdown",
                "headers": [
                    "Ward Code",
                    "Ward Name",
                    "Department",
                    "Total",
                    "Occupied",
                    "Available",
                    "Occupancy %",
                ],
                "rows": [
                    [
                        w["ward_code"],
                        w["ward_name"],
                        w["department_code"] or "—",
                        w["total_beds"],
                        w["occupied_beds"],
                        w["available_beds"],
                        w["occupancy_rate_percent"],
                    ]
                    for w in payload["by_ward"]
                ],
            }
        )
    elif report_key == ReportKey.LAB_VOLUMES:
        lab = payload["laboratory"]
        sections.append(
            {
                "title": "Laboratory Investigation Summary",
                "headers": ["Metric", "Value"],
                "rows": [
                    ["Total Lab Orders", lab["total_orders"]],
                    ["Total Investigation Items", lab["total_investigations_ordered"]],
                    ["Released Investigation Items", lab["released_investigations"]],
                    ["Samples Collected", lab["samples_collected"]],
                    ["Samples Rejected", lab["samples_rejected"]],
                    ["Critical Results", lab["critical_results"]],
                    ["Abnormal Results", lab["abnormal_results"]],
                    ["Released Lab Reports", lab["released_reports"]],
                    ["Average TAT (Minutes)", lab["average_turnaround_minutes"] or "N/A"],
                ],
            }
        )
        if lab["top_investigations"]:
            sections.append(
                {
                    "title": "Top Ordered Investigations",
                    "headers": ["Test Code", "Test Name", "Count"],
                    "rows": [
                        [t["test_code"], t["test_name"], t["investigation_count"]]
                        for t in lab["top_investigations"]
                    ],
                }
            )
    elif report_key == ReportKey.PHARMACY_STOCK:
        cat = payload["medicine_catalog"]
        rx = payload["prescription_metrics"]
        stk = payload["stock_and_dispensing_metrics"]
        sections.append(
            {
                "title": "Pharmacy & Stock Summary",
                "headers": ["Metric", "Value"],
                "rows": [
                    ["Active Catalog Medicines", cat["active_medicines"]],
                    ["Prescriptions Created", rx["prescriptions_created_in_period"]],
                    ["Finalized Prescriptions", rx["finalized_prescriptions_in_period"]],
                    ["Finalized Prescription Lines", rx["finalized_line_items_in_period"]],
                    ["Non-Formulary Items", rx["non_formulary_items_in_period"]],
                    ["Stock & Dispensing Ledger Status", stk["status"]],
                ],
            }
        )
        rows = sections[-1]["rows"]
        for label, key in (
            ("Stock SKUs", "total_skus_in_stock"),
            ("Low stock alerts", "low_stock_alerts_count"),
            ("Near expiry batches", "near_expiry_batches_count"),
            ("Quarantined batches", "quarantined_batches_count"),
            ("Stock valuation (INR)", "stock_valuation_inr"),
        ):
            if stk.get(key) is not None:
                rows.append([label, stk[key]])
        procurement = payload.get("procurement_summary")
        if procurement:
            rows.extend([
                ["Purchase orders", procurement["purchase_orders_count"]],
                ["Inventory posted lines", procurement["inventory_posted_lines"]],
                ["Supplier invoices (INR)", procurement["invoiced_amount_inr"]],
            ])
        notes.append(stk["note"])
        for u in stk.get("unavailable_sources", []):
            notes.append(f"{u['module_code']} ({u['app_label']}): {u['reason']}")
    elif report_key == ReportKey.FINANCIAL_SUMMARY:
        rev, col, ref, rcv = (
            payload["revenue"],
            payload["collections"],
            payload["refunds"],
            payload["receivables"],
        )
        sections.append(
            {
                "title": "Financial Summary (INR)",
                "headers": ["Category", "Metric", "Amount / Count"],
                "rows": [
                    ["Revenue", "Finalized Invoices", rev["finalized_invoice_count"]],
                    ["Revenue", "Gross Billed", format_inr(rev["gross_billed_inr"])],
                    ["Revenue", "Discounts", format_inr(rev["discount_total_inr"])],
                    ["Revenue", "Tax", format_inr(rev["tax_total_inr"])],
                    ["Revenue", "Net Billed Revenue", format_inr(rev["net_billed_inr"])],
                    [
                        "Uninvoiced",
                        "Pending Billable Charges",
                        format_inr(rev["uninvoiced_pending_charges"]["net_amount_inr"]),
                    ],
                    ["Collections", "Gross Patient Collections", format_inr(col["gross_collected_inr"])],
                    ["Refunds", "Completed Refunds", format_inr(ref["completed_refunds_total_inr"])],
                    ["Collections", "Net Counter Collections", format_inr(payload["net_collections_inr"])],
                    ["Receivables", "Gross Invoice Balance Due", format_inr(rcv["invoice_gross_balance_due_inr"])],
                    ["Receivables", "Insurer Claim Receivables", format_inr(rcv["insurer_claim_receivables_inr"])],
                    ["Receivables", "Gov Scheme Receivables", format_inr(rcv["government_scheme_receivables_inr"])],
                    ["Receivables", "Unclaimed Patient Receivables", format_inr(rcv["unclaimed_patient_receivables_inr"])],
                    ["Receivables", "Net Total Receivables", format_inr(rcv["net_total_receivables_inr"])],
                    ["Expenses", "Posted net expense (INR)",
                     payload["expenses"]["total_expenses_inr"] or payload["expenses"]["status"]],
                ],
            }
        )
        ledger = payload["finance_ledger"]
        if "trial_balance" in ledger:
            trial = ledger["trial_balance"]
            statements = ledger["provisional_statements"]
            sections.append({
                "title": "Posted ledger and provisional results (INR)",
                "headers": ["Measure", "Value"],
                "rows": [
                    ["Scope", trial["balance_scope"]],
                    ["Posted debits", trial["posted_debit_total_inr"]],
                    ["Posted credits", trial["posted_credit_total_inr"]],
                    ["Posted revenue", statements["gl_revenue_net_inr"]],
                    ["Posted expenses", statements["gl_expense_net_inr"]],
                    ["Provisional surplus", statements["gl_provisional_surplus_inr"]],
                    ["AR invoice amount (hospital)", ledger["accounts_receivable_subledger"]["total_amount_inr"]],
                    ["AP invoice amount (hospital)", ledger["accounts_payable_subledger"]["total_amount_inr"]],
                ],
            })
            sections.append({
                "title": "Posted account movements (INR)",
                "headers": ["Account", "Opening Dr", "Opening Cr", "Debit", "Credit", "Closing Dr", "Closing Cr"],
                "rows": [[r["account_code"], r["opening_debit_inr"], r["opening_credit_inr"],
                          r["debit_inr"], r["credit_inr"], r["closing_debit_inr"], r["closing_credit_inr"]]
                         for r in ledger["posted_account_balances"]],
            })
            notes.extend([ledger["account_reconciliation"]["basis"], statements["limitation_note"]])
        if rev["department_billed_line_breakdown"]:
            sections.append(
                {
                    "title": "Billed Service Lines by Department",
                    "headers": ["Dept Code", "Department Name", "Lines", "Net Billed (INR)"],
                    "rows": [
                        [
                            d["department_code"],
                            d["department_name"],
                            d["line_count"],
                            format_inr(d["net_billed_amount_inr"]),
                        ]
                        for d in rev["department_billed_line_breakdown"]
                    ],
                }
            )
        if payload["expenses"]["reason"]:
            notes.append(payload["expenses"]["reason"])
    elif report_key == ReportKey.DEPARTMENT_SUMMARIES:
        sections.append(
            {
                "title": "Department Operational Summary",
                "headers": [
                    "Dept Code",
                    "Department",
                    "OPD Enc",
                    "Appts",
                    "IPD Adm",
                    "ER Visits",
                    "Lab Orders",
                    "Occ %",
                ],
                "rows": [
                    [
                        d["department_code"],
                        d["department_name"],
                        d["opd_encounters"],
                        d["appointments_total"],
                        d["ipd_admissions_in_period"],
                        d["emergency_visits"],
                        d["lab_orders_placed"],
                        d["bed_occupancy_rate_percent"],
                    ]
                    for d in payload["departments"]
                ],
            }
        )
        qi = payload["quality_operational_indicators"]
        sections.append(
            {
                "title": "FR-QLT Operational & Safety Indicators",
                "headers": ["Indicator", "Value"],
                "rows": [[k, v] for k, v in qi.items()],
            }
        )
    elif report_key == ReportKey.PATIENT_DRILLDOWN:
        rows = [
            [
                r["uhid"],
                r["full_name"],
                r["patient_type"],
                r["identity_status"],
                r["registration_source"],
                r["encounter_count_in_scope"],
                r["admission_count_in_scope"],
                r["emergency_visit_count_in_scope"],
            ]
            for r in (drilldown_rows or [])
        ]
        sections.append(
            {
                "title": "Authorized Patient Drilldown",
                "headers": [
                    "UHID",
                    "Patient Name",
                    "Type",
                    "Identity",
                    "Source",
                    "OPD",
                    "IPD",
                    "ER",
                ],
                "rows": rows,
            }
        )
    else:
        # Dashboard flattened KPI overview
        kpi_rows: list[list[Any]] = []
        for sec_name, sec_body in payload.get("sections", {}).items():
            kpi_rows.append([sec_name, sec_body.get("source_status", "complete"), "Authorized"])
        for sec_name in payload.get("role_scope", {}).get("restricted_sections", []):
            kpi_rows.append([sec_name, "restricted", "Role permission not granted"])
        sections.append(
            {
                "title": "Dashboard Role-Scoped Coverage",
                "headers": ["Section", "Status", "Scope"],
                "rows": kpi_rows,
            }
        )
        for u in payload.get("unavailable_dependencies", []):
            notes.append(f"{u['module_code']} ({u['app_label']}): unavailable")

    total_rows = sum(len(s["rows"]) for s in sections)
    return sections, notes, total_rows


def execute_report_by_key(
    request,
    *,
    actor: ReportingActorContext,
    report_key: str,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    search: str = "",
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
    ordering: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
    if report_key == ReportKey.DASHBOARD:
        return (
            build_role_scoped_dashboard(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.PATIENT_VOLUMES:
        return (
            build_patient_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                doctor=doctor,
            ),
            None,
        )
    if report_key == ReportKey.CLINICAL_VOLUMES:
        return (
            build_clinical_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                doctor=doctor,
                status_filter=status_filter,
            ),
            None,
        )
    if report_key == ReportKey.APPOINTMENTS:
        return (
            build_appointment_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                doctor=doctor,
                status_filter=status_filter,
            ),
            None,
        )
    if report_key == ReportKey.BED_OCCUPANCY:
        return (
            build_bed_occupancy_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                status_filter=status_filter,
            ),
            None,
        )
    if report_key == ReportKey.LAB_VOLUMES:
        return (
            build_lab_volume_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                doctor=doctor,
                status_filter=status_filter,
            ),
            None,
        )
    if report_key == ReportKey.PHARMACY_STOCK:
        return (
            build_pharmacy_stock_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.FINANCIAL_SUMMARY:
        return (
            build_financial_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                ordering=ordering,
            ),
            None,
        )
    if report_key == ReportKey.DEPARTMENT_SUMMARIES:
        return (
            build_department_summaries_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.HR_SUMMARY:
        return (
            build_hr_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.ATTENDANCE_SUMMARY:
        return (
            build_attendance_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.PAYROLL_SUMMARY:
        return (
            build_payroll_summary_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.FINANCE_EXPENSES:
        return (
            build_finance_expenses_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                status_filter=status_filter,
                ordering=ordering,
            ),
            None,
        )
    if report_key == ReportKey.NURSING_MAR:
        return (
            build_nursing_mar_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.OT_UTILIZATION:
        return (
            build_ot_utilization_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
                doctor=doctor,
                status_filter=status_filter,
            ),
            None,
        )
    if report_key == ReportKey.ASSET_MAINTENANCE:
        return (
            build_asset_maintenance_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.RECONCILIATION:
        return (
            build_source_reconciliation_report(
                actor,
                department=department,
                start_date=start_date,
                end_date=end_date,
                start_dt=start_dt,
                end_dt=end_dt,
            ),
            None,
        )
    if report_key == ReportKey.PATIENT_DRILLDOWN:
        qs = get_authorized_patient_drilldown_queryset(
            request,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            start_dt=start_dt,
            end_dt=end_dt,
            search=search,
            doctor=doctor,
            status_filter=status_filter,
            ordering=ordering,
        )[:1000]
        rows = [
            {
                "uhid": p.uhid,
                "full_name": " ".join(
                    part.strip()
                    for part in (p.first_name or "", p.middle_name or "", p.last_name or "")
                    if part and part.strip()
                ),
                "patient_type": p.patient_type,
                "identity_status": p.identity_status,
                "registration_source": p.registration_source,
                "encounter_count_in_scope": int(getattr(p, "encounter_count_in_scope", 0)),
                "admission_count_in_scope": int(getattr(p, "admission_count_in_scope", 0)),
                "emergency_visit_count_in_scope": int(
                    getattr(p, "emergency_visit_count_in_scope", 0)
                ),
            }
            for p in qs
        ]
        meta = _base_meta(
            report_key=ReportKey.PATIENT_DRILLDOWN,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            includes_patient_data=True,
        )
        return meta, rows

    raise NextCareApiError(
        code="VALIDATION_ERROR",
        message=f"Unsupported report_key '{report_key}'.",
        status_code=400,
    )


def _render_export_bytes(
    *,
    actor: ReportingActorContext,
    report_key: str,
    export_format: str,
    export_number: str,
    department: Department | None,
    start_date: date,
    end_date: date,
    payload: dict[str, Any],
    drilldown_rows: list[dict[str, Any]] | None,
    presentation_at=None,
    language="en",
) -> tuple[bytes, int]:
    sections, notes, total_rows = _report_to_export_tables(
        report_key=report_key, payload=payload, drilldown_rows=drilldown_rows
    )
    title = REPORT_DISPLAY_TITLES.get(report_key, report_key)
    includes_patient = report_key == ReportKey.PATIENT_DRILLDOWN
    privacy_notice = (
        "AUTHORIZED PATIENT-LEVEL DRILLDOWN — HANDLE PER CLINICAL PRIVACY POLICY."
        if includes_patient
        else "AGGREGATE MANAGEMENT / OPERATIONAL REPORT — NO PATIENT IDENTIFIABLE DATA."
    )
    metadata_rows = [
        ("Export Reference", export_number),
        ("Report Key", report_key),
        ("IST Date Window", f"{start_date.isoformat()} to {end_date.isoformat()} (Asia/Kolkata)"),
        ("Department Scope", f"{department.code} - {department.name}" if department else "Hospital-Wide"),
        ("Requested By", f"{actor.user.username} ({actor.role_code})"),
        ("Source Status", str(payload.get("source_status", ReportSourceStatus.COMPLETE)).upper()),
    ]
    hospital_lines = [
        f"Code: {actor.hospital.hospital_code} • Currency: {actor.hospital.currency_code} • TZ: Asia/Kolkata",
        actor.hospital.address_line or "",
    ]
    from apps.administration.presentation import resolve_presentation
    presentation = resolve_presentation(actor.hospital, "report", language=language, at=presentation_at,
        title=title, number=export_number)
    if export_format == ReportFormat.PDF:
        content = build_reporting_pdf(
            hospital_name=actor.hospital.hospital_name,
            hospital_lines=hospital_lines,
            report_title=title,
            export_reference=export_number,
            metadata_rows=metadata_rows,
            sections=sections,
            unavailable_notes=notes,
            privacy_notice=privacy_notice,
            presentation=presentation,
        )
    elif export_format == ReportFormat.XLSX:
        content = build_reporting_xlsx(
            hospital_name=actor.hospital.hospital_name,
            report_title=title,
            export_reference=export_number,
            metadata_rows=metadata_rows,
            sections=sections,
            unavailable_notes=notes,
            privacy_notice=privacy_notice,
            presentation=presentation,
        )
    else:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="export_format must be 'pdf' or 'xlsx'.",
            status_code=400,
        )
    return content, total_rows


def _emit_rpt_outbox(
    *,
    event_type: str,
    export_rec: ReportExportRecord,
    correlation_id: uuid.UUID,
) -> IntegrationOutbox:
    now = timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_type=event_type,
        aggregate_type="ReportExportRecord",
        aggregate_id=export_rec.id,
        payload={
            "export_id": str(export_rec.id),
            "export_number": export_rec.export_number,
            "report_key": export_rec.report_key,
            "export_format": export_rec.export_format,
            "hospital_id": str(export_rec.hospital_id),
            "department_id": str(export_rec.department_id)
            if export_rec.department_id
            else None,
            "source_status": export_rec.source_status,
            "byte_size": export_rec.byte_size,
            "file_sha256": export_rec.file_sha256,
        },
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def create_idempotent_report_export(
    request,
    data: dict[str, Any],
) -> tuple[ReportExportRecord, bool]:
    report_key = data["report_key"]
    export_format = data["export_format"]
    language = data.get("language", "en")
    view_perm = REPORT_REQUIRED_VIEW_PERMISSION.get(report_key)
    if view_perm is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported report_key '{report_key}'.",
            status_code=400,
        )

    actor = resolve_reporting_actor_context(
        request,
        required_permissions=[
            ("FR-RPT", "report", PermissionAction.EXPORT),
            view_perm,
        ],
        audit_resource_type="ReportExportRecord",
        require_all=True,
    )
    start_date, end_date, start_dt, end_dt = resolve_ist_date_window(
        data.get("date_from"), data.get("date_to")
    )
    department = resolve_scoped_department(
        request,
        actor,
        data.get("department_id"),
        audit_resource_type="ReportExportRecord",
    )
    doctor = resolve_scoped_doctor(
        request,
        actor,
        data.get("doctor_id"),
        department=department,
        audit_resource_type="ReportExportRecord",
    )
    status_filter = resolve_status_filter(report_key, data.get("status"))
    ordering_allowlist = (
        PATIENT_DRILLDOWN_ORDERING_ALLOWLIST
        if report_key == ReportKey.PATIENT_DRILLDOWN
        else AGGREGATE_ORDERING_ALLOWLIST
    )
    ordering = resolve_ordering_param(data.get("ordering"), ordering_allowlist)
    search = (data.get("search") or "").strip()

    clean_key = validate_idempotency_key(request.headers.get("Idempotency-Key"))
    payload_for_hash = {
        "hospital_id": str(actor.hospital.id),
        "department_id": str(department.id) if department else None,
        "doctor_id": str(doctor.id) if doctor else None,
        "status": status_filter,
        "ordering": ordering,
        "report_key": report_key,
        "export_format": export_format,
        "language": language,
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "search": search,
    }

    def _verify_grant_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    def _work() -> tuple[int, dict[str, Any]]:
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        payload, drilldown_rows = execute_report_by_key(
            request,
            actor=actor,
            report_key=report_key,
            department=department,
            start_date=start_date,
            end_date=end_date,
            start_dt=start_dt,
            end_dt=end_dt,
            search=search,
            doctor=doctor,
            status_filter=status_filter,
            ordering=ordering,
        )
        export_num, _, _ = allocate_sequence_number(
            "RPT_EXPORT", default_prefix="RPTEXP", default_padding=6
        )
        content_bytes, row_count = _render_export_bytes(
            actor=actor,
            report_key=report_key,
            export_format=export_format,
            export_number=export_num,
            department=department,
            start_date=start_date,
            end_date=end_date,
            payload=payload,
            drilldown_rows=drilldown_rows,
            language=language,
        )
        sha256 = hashlib.sha256(content_bytes).hexdigest()
        rec = ReportExportRecord.objects.create(
            export_number=export_num,
            hospital=actor.hospital,
            department=department,
            report_key=report_key,
            export_format=export_format,
            date_from=start_date,
            date_to=end_date,
            requested_by=actor.user,
            actor_role_code=actor.role_code,
            includes_patient_data=(report_key == ReportKey.PATIENT_DRILLDOWN),
            source_status=str(payload.get("source_status", ReportSourceStatus.COMPLETE)),
            filter_snapshot={
                "language": language,
                "date_from": start_date.isoformat(),
                "date_to": end_date.isoformat(),
                "department_id": str(department.id) if department else None,
                "search": search,
            },
            row_count=row_count,
            byte_size=len(content_bytes),
            file_sha256=sha256,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rpt.report.exported",
            module_code="FR-RPT",
            resource_type="ReportExportRecord",
            resource_id=rec.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "export_number": rec.export_number,
                "report_key": rec.report_key,
                "export_format": rec.export_format,
                "includes_patient_data": rec.includes_patient_data,
                "source_status": rec.source_status,
                "byte_size": rec.byte_size,
                "file_sha256": rec.file_sha256,
            },
        )
        _emit_rpt_outbox(
            event_type="rpt.report.exported.v1",
            export_rec=rec,
            correlation_id=corr_id,
        )
        return 201, {"export_id": str(rec.id)}

    lock_key = _idempotency_lock_key("FR-RPT:export:create", actor.user.id, clean_key)
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        _, body, replayed = execute_idempotent_operation(
            scope="FR-RPT:export:create",
            actor_user=actor.user,
            raw_idempotency_key=clean_key,
            payload=payload_for_hash,
            work_fn=_work,
            pre_replay_check=_verify_grant_active,
        )

    rec = ReportExportRecord.objects.select_related(
        "department", "requested_by", "hospital"
    ).get(id=body["export_id"])
    return rec, replayed


def stream_direct_report_export(
    request,
    *,
    report_key: str,
    export_format: str,
    raw_date_from: str | None,
    raw_date_to: str | None,
    raw_department_id: str | None,
    search: str = "",
    language: str = "en",
    raw_doctor_id: str | None = None,
    raw_status: str | None = None,
    raw_ordering: str | None = None,
) -> tuple[bytes, str, str, ReportExportRecord]:
    if language not in ("en", "te", "hi", "ur"):
        raise NextCareApiError(code="VALIDATION_ERROR", message="Unsupported document language.", status_code=400)
    if report_key not in REPORT_REQUIRED_VIEW_PERMISSION:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported report_key '{report_key}'.",
            status_code=400,
        )
    if export_format not in (ReportFormat.PDF, ReportFormat.XLSX):
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="export_format must be 'pdf' or 'xlsx'.",
            status_code=400,
        )

    view_perm = REPORT_REQUIRED_VIEW_PERMISSION[report_key]
    actor = resolve_reporting_actor_context(
        request,
        required_permissions=[
            ("FR-RPT", "report", PermissionAction.EXPORT),
            view_perm,
        ],
        audit_resource_type="ReportExportRecord",
        require_all=True,
    )
    start_date, end_date, start_dt, end_dt = resolve_ist_date_window(
        raw_date_from, raw_date_to
    )
    department = resolve_scoped_department(
        request,
        actor,
        raw_department_id,
        audit_resource_type="ReportExportRecord",
    )
    doctor = resolve_scoped_doctor(
        request,
        actor,
        raw_doctor_id,
        department=department,
        audit_resource_type="ReportExportRecord",
    )
    status_filter = resolve_status_filter(report_key, raw_status)
    ordering_allowlist = (
        PATIENT_DRILLDOWN_ORDERING_ALLOWLIST
        if report_key == ReportKey.PATIENT_DRILLDOWN
        else AGGREGATE_ORDERING_ALLOWLIST
    )
    ordering = resolve_ordering_param(raw_ordering, ordering_allowlist)

    with transaction.atomic():
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        payload, drilldown_rows = execute_report_by_key(
            request,
            actor=actor,
            report_key=report_key,
            department=department,
            start_date=start_date,
            end_date=end_date,
            start_dt=start_dt,
            end_dt=end_dt,
            search=search,
            doctor=doctor,
            status_filter=status_filter,
            ordering=ordering,
        )
        export_num, _, _ = allocate_sequence_number(
            "RPT_EXPORT", default_prefix="RPTEXP", default_padding=6
        )
        content_bytes, row_count = _render_export_bytes(
            actor=actor,
            report_key=report_key,
            export_format=export_format,
            export_number=export_num,
            department=department,
            start_date=start_date,
            end_date=end_date,
            payload=payload,
            drilldown_rows=drilldown_rows,
            language=language,
        )
        sha256 = hashlib.sha256(content_bytes).hexdigest()
        rec = ReportExportRecord.objects.create(
            export_number=export_num,
            hospital=actor.hospital,
            department=department,
            report_key=report_key,
            export_format=export_format,
            date_from=start_date,
            date_to=end_date,
            requested_by=actor.user,
            actor_role_code=actor.role_code,
            includes_patient_data=(report_key == ReportKey.PATIENT_DRILLDOWN),
            source_status=str(payload.get("source_status", ReportSourceStatus.COMPLETE)),
            filter_snapshot={
                "language": language,
                "date_from": start_date.isoformat(),
                "date_to": end_date.isoformat(),
                "department_id": str(department.id) if department else None,
                "search": search,
            },
            row_count=row_count,
            byte_size=len(content_bytes),
            file_sha256=sha256,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="rpt.report.exported",
            module_code="FR-RPT",
            resource_type="ReportExportRecord",
            resource_id=rec.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "export_number": rec.export_number,
                "report_key": rec.report_key,
                "export_format": rec.export_format,
                "includes_patient_data": rec.includes_patient_data,
                "byte_size": rec.byte_size,
                "file_sha256": rec.file_sha256,
            },
        )
        _emit_rpt_outbox(
            event_type="rpt.report.exported.v1",
            export_rec=rec,
            correlation_id=corr_id,
        )

    filename = f"{rec.export_number}-{report_key}.{export_format}"
    content_type = (
        "application/pdf"
        if export_format == ReportFormat.PDF
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return content_bytes, content_type, filename, rec


def list_export_records_queryset(request):
    actor = resolve_reporting_actor_context(
        request,
        required_permissions=[("FR-RPT", "report", PermissionAction.EXPORT)],
        audit_resource_type="ReportExportRecord",
    )
    qs = ReportExportRecord.objects.select_related(
        "department", "requested_by", "hospital"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            raise PermissionDenied("Department assignment required.")
        qs = qs.filter(department_id=actor.department_id)
    if raw_rk := (request.query_params.get("report_key") or "").strip():
        qs = qs.filter(report_key=raw_rk)
    ordering = resolve_ordering_param(
        request.query_params.get("ordering"),
        EXPORT_RECORD_ORDERING_ALLOWLIST,
        default="-exported_at",
    )
    return qs.order_by(ordering or "-exported_at", "id")


def download_existing_export_record(
    request, export_id_raw: str
) -> tuple[bytes, str, str, ReportExportRecord]:
    exp_id = _parse_uuid_or_404(export_id_raw, "ReportExportRecord")
    actor_pre = resolve_reporting_actor_context(
        request,
        required_permissions=[("FR-RPT", "report", PermissionAction.EXPORT)],
        audit_resource_type="ReportExportRecord",
        audit_resource_id=exp_id,
    )
    rec = (
        ReportExportRecord.objects.select_related("department", "hospital")
        .filter(id=exp_id, hospital=actor_pre.hospital)
        .first()
    )
    if rec is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="ReportExportRecord was not found.",
            status_code=404,
        )

    view_perm = REPORT_REQUIRED_VIEW_PERMISSION[rec.report_key]
    actor = resolve_reporting_actor_context(
        request,
        required_permissions=[
            ("FR-RPT", "report", PermissionAction.EXPORT),
            view_perm,
        ],
        audit_resource_type="ReportExportRecord",
        audit_resource_id=rec.id,
        require_all=True,
    )
    department = resolve_scoped_department(
        request,
        actor,
        str(rec.department_id) if rec.department_id else None,
        audit_resource_type="ReportExportRecord",
    )
    start_date, end_date, start_dt, end_dt = resolve_ist_date_window(
        rec.date_from, rec.date_to
    )
    search = str((rec.filter_snapshot or {}).get("search") or "")
    payload, drilldown_rows = execute_report_by_key(
        request,
        actor=actor,
        report_key=rec.report_key,
        department=department,
        start_date=start_date,
        end_date=end_date,
        start_dt=start_dt,
        end_dt=end_dt,
        search=search,
    )
    content_bytes, _ = _render_export_bytes(
        actor=actor,
        report_key=rec.report_key,
        export_format=rec.export_format,
        export_number=rec.export_number,
        department=department,
        start_date=start_date,
        end_date=end_date,
        payload=payload,
        drilldown_rows=drilldown_rows,
        presentation_at=rec.exported_at,
        language=(rec.filter_snapshot or {}).get("language", "en"),
    )
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="rpt.report.export_downloaded",
        module_code="FR-RPT",
        resource_type="ReportExportRecord",
        resource_id=rec.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "export_number": rec.export_number,
            "report_key": rec.report_key,
            "export_format": rec.export_format,
        },
    )
    filename = f"{rec.export_number}-{rec.report_key}.{rec.export_format}"
    content_type = (
        "application/pdf"
        if rec.export_format == ReportFormat.PDF
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return content_bytes, content_type, filename, rec



# ---------------------------------------------------------------------------
# Req 34-47: HR, Attendance, Payroll & Finance Expense Reports
# ---------------------------------------------------------------------------


def build_hr_summary_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.hr"):
        data = _base_meta(
            report_key=ReportKey.HR_SUMMARY,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
        )
        data["note"] = "FR-HR is not installed."
        return data

    from apps.hr.models import (
        Employee,
        EmployeeLeaveRecord,
        EmployeePerformanceReview,
        EmployeeTrainingRecord,
        ProfessionalCredential,
    )

    emp_qs = Employee.objects.filter(department__hospital=actor.hospital)
    leave_qs = EmployeeLeaveRecord.objects.filter(
        employee__department__hospital=actor.hospital,
        start_date__lte=end_date,
        end_date__gte=start_date,
    )
    cred_qs = ProfessionalCredential.objects.filter(
        employee__department__hospital=actor.hospital
    )
    train_qs = EmployeeTrainingRecord.objects.filter(
        employee__department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    perf_qs = EmployeePerformanceReview.objects.filter(
        employee__department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    if department is not None:
        emp_qs = emp_qs.filter(department=department)
        leave_qs = leave_qs.filter(employee__department=department)
        cred_qs = cred_qs.filter(employee__department=department)
        train_qs = train_qs.filter(employee__department=department)
        perf_qs = perf_qs.filter(employee__department=department)

    data = _base_meta(
        report_key=ReportKey.HR_SUMMARY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
    )
    data["headcount"] = {
        "total_employees": emp_qs.count(),
        "by_status": dict(
            (r["employment_status"], int(r["c"]))
            for r in emp_qs.values("employment_status").annotate(c=Count("id"))
        ),
        "by_department": [
            {
                "department_code": r["department__code"],
                "department_name": r["department__name"],
                "count": int(r["c"]),
            }
            for r in emp_qs.values("department__code", "department__name")
            .annotate(c=Count("id"))
            .order_by("department__code")
        ],
    }
    data["leave_summary"] = {
        "total_records": leave_qs.count(),
        "by_status": dict(
            (r["status"], int(r["c"]))
            for r in leave_qs.values("status").annotate(c=Count("id"))
        ),
    }
    data["credentials"] = {
        "total_credentials": cred_qs.count(),
        "expiring_within_30_days": cred_qs.filter(
            expiry_date__isnull=False,
            expiry_date__gte=end_date,
            expiry_date__lte=end_date + timedelta(days=30),
        ).count(),
        "expired": cred_qs.filter(
            expiry_date__isnull=False, expiry_date__lt=end_date
        ).count(),
    }
    data["training_and_performance"] = {
        "training_records_in_period": train_qs.count(),
        "performance_reviews_in_period": perf_qs.count(),
    }
    return data


def build_attendance_summary_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.attendance"):
        data = _base_meta(
            report_key=ReportKey.ATTENDANCE_SUMMARY,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
        )
        data["note"] = "FR-ATT is not installed."
        return data

    from apps.attendance.models import (
        AttendanceCorrection,
        AttendanceRecord,
        ShiftAssignment,
    )

    att_qs = AttendanceRecord.objects.filter(
        employee__department__hospital=actor.hospital,
        attendance_date__gte=start_date,
        attendance_date__lte=end_date,
    )
    shift_qs = ShiftAssignment.objects.filter(
        employee__department__hospital=actor.hospital,
        status="active",
        effective_from__lte=end_date,
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start_date))
    corr_qs = AttendanceCorrection.objects.filter(
        attendance_record__employee__department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    if department is not None:
        att_qs = att_qs.filter(employee__department=department)
        shift_qs = shift_qs.filter(department=department)
        corr_qs = corr_qs.filter(attendance_record__employee__department=department)

    agg = att_qs.aggregate(
        total_records=Count("id"),
        total_worked_minutes=Coalesce(Sum("worked_minutes"), 0),
        total_overtime_minutes=Coalesce(Sum("overtime_minutes"), 0),
    )
    data = _base_meta(
        report_key=ReportKey.ATTENDANCE_SUMMARY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
    )
    data["attendance"] = {
        "total_records": int(agg["total_records"]),
        "total_worked_hours": str((Decimal(agg["total_worked_minutes"]) / Decimal("60")).quantize(Decimal("0.01"))),
        "total_overtime_hours": str((Decimal(agg["total_overtime_minutes"]) / Decimal("60")).quantize(Decimal("0.01"))),
        "by_status": dict(
            (r["status"], int(r["c"]))
            for r in att_qs.values("status").annotate(c=Count("id"))
        ),
    }
    data["shifts_and_corrections"] = {
        "active_shift_assignments": shift_qs.count(),
        "correction_requests_in_period": corr_qs.count(),
        "corrections_by_status": dict(
            (r["status"], int(r["c"]))
            for r in corr_qs.values("status").annotate(c=Count("id"))
        ),
    }
    return data


def build_payroll_summary_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.payroll"):
        data = _base_meta(
            report_key=ReportKey.PAYROLL_SUMMARY,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
        )
        data["note"] = "FR-PRL is not installed."
        return data

    from apps.payroll.models import (
        PayrollAccountingBatch,
        PayrollEmployeeRecord,
        PayrollPayment,
        PayrollPaymentStatus,
        PayrollRunStatus,
    )

    out_field = DecimalField(max_digits=14, decimal_places=2)
    rec_qs = PayrollEmployeeRecord.objects.filter(
        period__hospital=actor.hospital,
        payroll_run__period_id=F("period_id"),
        payroll_run__status__in=(
            PayrollRunStatus.APPROVED,
            PayrollRunStatus.PARTIALLY_PAID,
            PayrollRunStatus.PAID,
            PayrollRunStatus.CLOSED,
        ),
        employee__department__hospital=actor.hospital,
        period__start_date__lte=end_date,
        period__end_date__gte=start_date,
    )
    pay_qs = PayrollPayment.objects.filter(
        payroll_record__period__hospital=actor.hospital,
        payroll_run_id=F("payroll_record__payroll_run_id"),
        payroll_record__payroll_run__period_id=F("payroll_record__period_id"),
        payroll_record__employee__department__hospital=actor.hospital,
        payment_date__range=(start_date, end_date),
        status=PayrollPaymentStatus.COMPLETED,
    )
    batch_qs = PayrollAccountingBatch.objects.filter(
        hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    if department is not None:
        rec_qs = rec_qs.filter(employee__department=department)
        pay_qs = pay_qs.filter(payroll_record__employee__department=department)
        batch_qs = batch_qs.filter(
            payroll_run__employee_records__employee__department=department
        ).distinct()

    rec_agg = rec_qs.aggregate(
        record_count=Count("id"),
        gross_earnings=Coalesce(Sum("gross_earnings"), ZERO_INR, output_field=out_field),
        total_deductions=Coalesce(Sum("total_deductions"), ZERO_INR, output_field=out_field),
        net_payable=Coalesce(Sum("net_pay"), ZERO_INR, output_field=out_field),
    )
    pay_agg = pay_qs.aggregate(
        payment_count=Count("id"),
        total_disbursed=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
    )
    data = _base_meta(
        report_key=ReportKey.PAYROLL_SUMMARY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
    )
    data["payroll_register"] = {
        "employee_record_count": int(rec_agg["record_count"]),
        "gross_earnings_inr": _q2(rec_agg["gross_earnings"]),
        "total_deductions_inr": _q2(rec_agg["total_deductions"]),
        "net_payable_inr": _q2(rec_agg["net_payable"]),
    }
    data["disbursements"] = {
        "payment_count": int(pay_agg["payment_count"]),
        "total_disbursed_inr": _q2(pay_agg["total_disbursed"]),
        "accounting_batches_count": batch_qs.count(),
    }
    return data


def build_finance_expenses_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    status_filter: str | None = None,
    ordering: str | None = None,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.finance"):
        data = _base_meta(
            report_key=ReportKey.FINANCE_EXPENSES,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
            status_filter=status_filter,
            ordering=ordering,
        )
        data["note"] = "FR-FIN is not installed."
        return data

    from apps.finance.models import (
        AccountType,
        FinanceCostCentre,
        FinanceExpenseDraft,
        FinanceExpenseDraftStatus,
        FinanceExpensePayout,
        FinanceExpensePayoutStatus,
        JournalEntryStatus,
        JournalLine,
    )

    out_field = DecimalField(max_digits=14, decimal_places=2)
    exp_qs = FinanceExpenseDraft.objects.filter(
        hospital=actor.hospital,
        expense_date__gte=start_date,
        expense_date__lte=end_date,
    )
    payout_qs = FinanceExpensePayout.objects.filter(
        hospital=actor.hospital,
        expense__expense_date__gte=start_date,
        expense__expense_date__lte=end_date,
    )
    gl_exp_lines_qs = JournalLine.objects.filter(
        entry__hospital=actor.hospital,
        entry__status=JournalEntryStatus.POSTED,
        entry__entry_date__gte=start_date,
        entry__entry_date__lte=end_date,
        account__account_type=AccountType.EXPENSE,
    )
    cc_qs = FinanceCostCentre.objects.filter(hospital=actor.hospital, is_active=True)
    if department is not None:
        exp_qs = exp_qs.filter(cost_centre__department=department)
        payout_qs = payout_qs.filter(expense__cost_centre__department=department)
        gl_exp_lines_qs = gl_exp_lines_qs.filter(cost_centre__department=department)
        cc_qs = cc_qs.filter(department=department)
    if status_filter is not None:
        exp_qs = exp_qs.filter(status=status_filter)
        payout_qs = payout_qs.filter(expense__status=status_filter)

    agg = exp_qs.aggregate(
        total_count=Count("id"),
        total_amount=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
    )
    draft_by_status = [
        {"status": r["status"], "count": int(r["c"]), "amount_inr": _q2(r["s"])}
        for r in exp_qs.values("status")
        .annotate(c=Count("id"), s=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field))
        .order_by("status")
    ]
    if ordering:
        draft_by_status = _sort_dict_rows(draft_by_status, ordering, numeric_keys=("count", "amount_inr"))

    payout_by_status = [
        {"status": r["status"], "count": int(r["c"]), "amount_inr": _q2(r["s"])}
        for r in payout_qs.values("status")
        .annotate(c=Count("id"), s=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field))
        .order_by("status")
    ]
    released_agg = payout_qs.filter(
        status__in=[FinanceExpensePayoutStatus.PAID, FinanceExpensePayoutStatus.RECONCILED]
    ).aggregate(
        c=Count("id"),
        s=Coalesce(Sum("amount"), ZERO_INR, output_field=out_field),
    )
    gl_agg = gl_exp_lines_qs.aggregate(
        line_count=Count("id"),
        debit_total=Coalesce(Sum("debit"), ZERO_INR, output_field=out_field),
        credit_total=Coalesce(Sum("credit"), ZERO_INR, output_field=out_field),
    )
    gl_recognized_inr = (
        Decimal(gl_agg["debit_total"]) - Decimal(gl_agg["credit_total"])
    ).quantize(Decimal("0.01"))
    gl_line_count = int(gl_agg["line_count"])

    status_lookup = {row["status"]: row for row in draft_by_status}
    draft_submitted_count = (
        status_lookup.get(FinanceExpenseDraftStatus.DRAFT, {}).get("count", 0)
        + status_lookup.get(FinanceExpenseDraftStatus.SUBMITTED, {}).get("count", 0)
        + status_lookup.get(FinanceExpenseDraftStatus.DEPARTMENT_APPROVED, {}).get("count", 0)
    )
    approved_count = status_lookup.get(FinanceExpenseDraftStatus.APPROVED, {}).get("count", 0)
    rejected_count = status_lookup.get(FinanceExpenseDraftStatus.REJECTED, {}).get("count", 0)

    data = _base_meta(
        report_key=ReportKey.FINANCE_EXPENSES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.PARTIAL,
        status_filter=status_filter,
        ordering=ordering,
    )
    data["lifecycle_summary"] = {
        "draft_or_submitted_count": draft_submitted_count,
        "approved_count": approved_count,
        "rejected_count": rejected_count,
        "released_or_paid_count": int(released_agg["c"]),
        "released_or_paid_amount_inr": _q2(released_agg["s"]),
        "gl_recognized_line_count": gl_line_count,
        "gl_recognized_amount_inr": _q2(gl_recognized_inr) if gl_line_count > 0 else None,
        "gl_recognition_status": (
            "posted_gl_available" if gl_line_count > 0 else "unmapped_or_no_posted_gl"
        ),
    }
    data["expense_drafts"] = {
        "total_count": int(agg["total_count"]),
        "total_amount_inr": _q2(agg["total_amount"]),
        "by_status": draft_by_status,
        "is_gl_recognized": False,
    }
    data["expense_payouts"] = {
        "by_status": payout_by_status,
    }
    data["active_cost_centres_count"] = cc_qs.count()
    data["note"] = (
        "Distinguishes FinanceExpenseDraft lifecycle, FinanceExpensePayout releases, and posted GL EXPENSE journal lines; FinanceExpenseDraft is not GL-recognized expenditure until posted via approved FR-FIN mappings."
    )
    return data



def build_nursing_mar_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.nursing"):
        data = _base_meta(
            report_key=ReportKey.NURSING_MAR,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
        )
        data["note"] = "FR-NUR is not installed."
        return data

    from apps.nursing.models import (
        MedicationAdministrationRecord,
        NursingAssessment,
        NursingCarePlan,
    )

    assess_qs = NursingAssessment.objects.filter(
        department__hospital=actor.hospital,
        recorded_at__gte=start_dt,
        recorded_at__lt=end_dt,
    )
    mar_qs = MedicationAdministrationRecord.objects.filter(
        department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    plan_qs = NursingCarePlan.objects.filter(
        department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    if department is not None:
        assess_qs = assess_qs.filter(department=department)
        mar_qs = mar_qs.filter(department=department)
        plan_qs = plan_qs.filter(department=department)

    data = _base_meta(
        report_key=ReportKey.NURSING_MAR,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
    )
    data["nursing_assessments"] = {
        "total": assess_qs.count(),
        "by_status": dict((r["status"], int(r["c"])) for r in assess_qs.values("status").annotate(c=Count("id"))),
    }
    data["medication_administration"] = {
        "total": mar_qs.count(),
        "by_status": {
            row["administration_status"]: row["count"]
            for row in mar_qs.values("administration_status").annotate(count=Count("id"))
        },
    }
    data["care_plans_created"] = plan_qs.count()
    return data


def build_ot_utilization_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
    doctor: DoctorProfile | None = None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.operation_theatre"):
        data = _base_meta(
            report_key=ReportKey.OT_UTILIZATION,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
            doctor=doctor,
            status_filter=status_filter,
        )
        data["note"] = "FR-OT is not installed."
        return data

    from apps.operation_theatre.models import OtRoom, OtSurgery

    surg_qs = OtSurgery.objects.filter(
        hospital=actor.hospital,
        scheduled_start_at__gte=start_dt,
        scheduled_start_at__lt=end_dt,
    )
    room_qs = OtRoom.objects.filter(hospital=actor.hospital, is_active=True)
    if department is not None:
        surg_qs = surg_qs.filter(department=department)
        room_qs = room_qs.filter(department=department)
    if doctor is not None:
        surg_qs = surg_qs.filter(primary_surgeon=doctor)
    if status_filter is not None:
        surg_qs = surg_qs.filter(status=status_filter)

    data = _base_meta(
        report_key=ReportKey.OT_UTILIZATION,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
        doctor=doctor,
        status_filter=status_filter,
    )
    data["surgeries"] = {
        "total_scheduled": surg_qs.count(),
        "by_status": dict((r["status"], int(r["c"])) for r in surg_qs.values("status").annotate(c=Count("id"))),
        "by_urgency": dict((r["urgency"], int(r["c"])) for r in surg_qs.values("urgency").annotate(c=Count("id"))),
    }
    data["ot_rooms"] = {
        "active_rooms": room_qs.count(),
        "by_status": dict((r["status"], int(r["c"])) for r in room_qs.values("status").annotate(c=Count("id"))),
    }
    return data


def build_asset_maintenance_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    if not django_apps.is_installed("apps.assets"):
        data = _base_meta(
            report_key=ReportKey.ASSET_MAINTENANCE,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            source_status=ReportSourceStatus.UNAVAILABLE,
        )
        data["note"] = "FR-AST is not installed."
        return data

    from apps.assets.models import (
        Asset,
        BreakdownRecord,
        CalibrationRecord,
        MaintenancePlan,
        MaintenanceWorkOrder,
    )

    today_ist = timezone.now().astimezone(IST_ZONE).date()
    asset_qs = Asset.objects.filter(current_department__hospital=actor.hospital)
    plan_qs = MaintenancePlan.objects.filter(asset__current_department__hospital=actor.hospital, is_active=True)
    wo_qs = MaintenanceWorkOrder.objects.filter(
        asset__current_department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    bd_qs = BreakdownRecord.objects.filter(
        department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    cal_qs = CalibrationRecord.objects.filter(
        asset__current_department__hospital=actor.hospital,
        created_at__gte=start_dt,
        created_at__lt=end_dt,
    )
    if department is not None:
        asset_qs = asset_qs.filter(current_department=department)
        plan_qs = plan_qs.filter(asset__current_department=department)
        wo_qs = wo_qs.filter(asset__current_department=department)
        bd_qs = bd_qs.filter(department=department)
        cal_qs = cal_qs.filter(asset__current_department=department)

    data = _base_meta(
        report_key=ReportKey.ASSET_MAINTENANCE,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.COMPLETE,
    )
    data["assets"] = {
        "total_assets": asset_qs.count(),
        "by_operational_status": dict(
            (r["operational_status"], int(r["c"])) for r in asset_qs.values("operational_status").annotate(c=Count("id"))
        ),
    }
    data["maintenance_alerts"] = {
        "overdue_maintenance_plans": plan_qs.filter(next_due_date__lt=today_ist).count(),
        "upcoming_maintenance_plans_7d": plan_qs.filter(
            next_due_date__gte=today_ist, next_due_date__lte=today_ist + timedelta(days=7)
        ).count(),
        "work_orders_in_period": wo_qs.count(),
        "breakdowns_in_period": bd_qs.count(),
        "calibrations_in_period": cal_qs.count(),
    }
    return data


def build_source_reconciliation_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    """Reconcile report totals against underlying BIL, PAY, INS, GOV & FIN source records (RPT-046)."""
    fin = build_financial_summary_report(
        actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        start_dt=start_dt,
        end_dt=end_dt,
    )
    # Reuse exactly the same scope and totals as the financial summary.
    trial = fin["finance_ledger"].get("trial_balance") or {}

    data = _base_meta(
        report_key=ReportKey.RECONCILIATION,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=fin["source_status"],
    )
    data["source_totals"] = {
        "billing_finalized_invoices": fin["revenue"]["finalized_invoice_count"],
        "billing_net_billed_inr": fin["revenue"]["net_billed_inr"],
        "payments_gross_collected_inr": fin["collections"]["gross_collected_inr"],
        "payments_net_collected_inr": fin["net_collections_inr"],
        "receivables_net_total_inr": fin["receivables"]["net_total_receivables_inr"],
        "pending_fr_fin_settlement_postings": fin["third_party_claim_settlements"]["pending_fr_fin_posting_count"],
        "finance_posted_journals_in_period": trial.get("posted_journal_count"),
        "finance_posted_debits_inr": trial.get("posted_debit_total_inr"),
        "finance_posted_credits_inr": trial.get("posted_credit_total_inr"),
        "finance_balance_scope": trial.get("balance_scope", "unavailable"),
    }
    data["discrepancies"] = [
        *(["Account movements differ from posted ledger totals."]
          if fin["finance_ledger"].get("account_reconciliation", {}).get("movement_matches_ledger") is False else []),
        *(["Posted hospital journal lines do not balance."] if trial.get("is_balanced") is False else []),
        *(["Finance ledger unavailable."] if not trial else []),
        *(
            ["Pending INS/GOV claim settlements awaiting approved FR-FIN GL mappings."]
            if fin["third_party_claim_settlements"]["pending_fr_fin_posting_count"] > 0
            else []
        ),
    ]
    return data
