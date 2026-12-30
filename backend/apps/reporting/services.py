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
from django.db.models import Avg, Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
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
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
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
        RolePermission.objects.filter(
            role_id=role.id,
            permission__module_code=module_code,
            permission__resource_code=resource_code,
            permission__action=action,
            scope_type=ScopeType.HOSPITAL,
        ).exists()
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


def _has_rpt_perm(actor: ReportingActorContext, perm: tuple[str, str, str]) -> bool:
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


def _base_meta(
    *,
    report_key: str,
    actor: ReportingActorContext,
    department: Department | None,
    start_date: date,
    end_date: date,
    source_status: str = ReportSourceStatus.COMPLETE,
    includes_patient_data: bool = False,
) -> dict[str, Any]:
    return {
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

    opd_enc_count = enc_qs.count()
    er_visit_count = er_qs.count()

    data = _base_meta(
        report_key=ReportKey.PATIENT_VOLUMES,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
    )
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


def build_financial_summary_report(
    actor: ReportingActorContext,
    *,
    department: Department | None,
    start_date: date,
    end_date: date,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    out_field = DecimalField(max_digits=14, decimal_places=2)
    hosp_patient_ids = Patient.objects.filter(hospital=actor.hospital).values("id")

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
    ins_receivable_total = Decimal(
        ins_open_claims_qs.aggregate(
            s=Coalesce(Sum("receivable_amount"), ZERO_INR, output_field=out_field)
        )["s"]
    ).quantize(Decimal("0.01"))
    gov_receivable_total = Decimal(
        gov_open_claims_qs.aggregate(
            s=Coalesce(Sum("receivable_amount"), ZERO_INR, output_field=out_field)
        )["s"]
    ).quantize(Decimal("0.01"))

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
                + clm.receivable_amount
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
                + clm.receivable_amount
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

    data = _base_meta(
        report_key=ReportKey.FINANCIAL_SUMMARY,
        actor=actor,
        department=department,
        start_date=start_date,
        end_date=end_date,
        source_status=ReportSourceStatus.PARTIAL
        if missing_fin_modules
        else ReportSourceStatus.COMPLETE,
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
        },
    }
    data["refunds"] = {
        "completed_refund_count": int(ref_agg["cnt"]),
        "completed_refunds_total_inr": _q2(refunded_completed),
        "completed_by_method_inr": {
            "cash": _q2(ref_agg["cash_amt"]),
            "card": _q2(ref_agg["card_amt"]),
            "upi": _q2(ref_agg["upi_amt"]),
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
    # FR-FIN journals do not expose an authoritative expense report contract;
    # account types alone cannot classify which posted lines represent expenses.
    data["expenses"] = {
        "status": "unavailable",
        "total_expenses_inr": None,
        "missing_modules": ["FR-FIN"],
        "reason": "An authoritative posted-expense reporting contract is not available. Procurement commitments are reported separately.",
    }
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
            can_fin,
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
):
    qs = Patient.objects.filter(hospital=actor.hospital).exclude(
        identity_status=IdentityStatus.MERGED
    )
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

    qs = qs.annotate(
        encounter_count_in_scope=Count("encounters", filter=enc_filter, distinct=True),
        admission_count_in_scope=Count("ipd_admissions", filter=adm_filter, distinct=True),
        emergency_visit_count_in_scope=Count(
            "er_visits", filter=er_filter, distinct=True
        ),
    ).order_by("-registered_at", "uhid")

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
        sections.append(
            {
                "title": "Patient Registrations & Visits",
                "headers": ["Metric", "Value"],
                "rows": [
                    ["New Active Registrations (Hospital)", reg["new_active_registrations"]],
                    ["Merged Duplicates Excluded", reg["merged_duplicates_excluded"]],
                    ["Verified Identity Registrations", reg["verified_identity_registrations"]],
                    ["Assisted Registrations", reg["assisted_registrations"]],
                    ["OPD Encounters", vis["opd_encounters"]],
                    ["Emergency Visits", vis["emergency_visits"]],
                    ["Appointment Check-Ins/Completed", vis["appointment_checkins_and_completed"]],
                    ["Combined Clinical Visits (OPD+ER)", vis["combined_clinical_visits_opd_plus_er"]],
                ],
            }
        )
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
                    ["Expenses", "Expenses Ledger", "UNAVAILABLE (FR-FIN / FR-PRO not installed)"],
                ],
            }
        )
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
    search = (data.get("search") or "").strip()

    clean_key = validate_idempotency_key(request.headers.get("Idempotency-Key"))
    payload_for_hash = {
        "hospital_id": str(actor.hospital.id),
        "department_id": str(department.id) if department else None,
        "report_key": report_key,
        "export_format": export_format,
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
) -> tuple[bytes, str, str, ReportExportRecord]:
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
    return qs.order_by("-exported_at", "id")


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
