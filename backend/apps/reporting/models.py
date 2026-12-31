from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.common.models import BaseUUIDModel


class NonDeletableReportQuerySet(models.QuerySet):
    """Block bulk physical deletion of immutable report export audit records."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-RPT)."
        )


class NonDeletableReportManager(models.Manager):
    def get_queryset(self):
        return NonDeletableReportQuerySet(self.model, using=self._db)


class ReportKey(models.TextChoices):
    DASHBOARD = "dashboard", "Role-Scoped Management Dashboard"
    PATIENT_VOLUMES = "patient_volumes", "Patient Registration & Visit Volumes"
    CLINICAL_VOLUMES = "clinical_volumes", "OPD / IPD / Emergency Volumes"
    APPOINTMENTS = "appointments", "Appointment Status & Queue"
    BED_OCCUPANCY = "bed_occupancy", "Bed Occupancy & Transfers"
    LAB_VOLUMES = "lab_volumes", "Lab Investigation Volumes"
    PHARMACY_STOCK = "pharmacy_stock", "Pharmacy & Stock Metrics"
    FINANCIAL_SUMMARY = "financial_summary", "Revenue, Collections, Refunds & Receivables"
    DEPARTMENT_SUMMARIES = "department_summaries", "Department Summaries & Operational Indicators"
    PATIENT_DRILLDOWN = "patient_drilldown", "Authorized Patient-Level Drilldown"
    HR_SUMMARY = "hr_summary", "HR Headcount, Leave, Credentials & Performance"
    ATTENDANCE_SUMMARY = "attendance_summary", "Attendance, Shifts & Overtime"
    PAYROLL_SUMMARY = "payroll_summary", "Payroll Register, Statutory & Disbursement"
    FINANCE_EXPENSES = "finance_expenses", "Finance Expenses & Cost-Centre Summary"
    NURSING_MAR = "nursing_mar", "Nursing Observations & Medication Administration"
    OT_UTILIZATION = "ot_utilization", "OT Schedule & Utilization"
    ASSET_MAINTENANCE = "asset_maintenance", "Asset Maintenance & Calibration"
    RECONCILIATION = "reconciliation", "Source-to-Report Reconciliation"


class ReportFormat(models.TextChoices):
    PDF = "pdf", "PDF"
    XLSX = "xlsx", "Excel (XLSX)"


class ReportSourceStatus(models.TextChoices):
    COMPLETE = "complete", "Complete"
    PARTIAL = "partial", "Partial"
    UNAVAILABLE = "unavailable", "Unavailable"


class ReportExportRecord(BaseUUIDModel):
    """Immutable export audit manifest without duplicating domain ledgers (`FR-RPT`)."""

    objects = NonDeletableReportManager()

    export_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="report_exports",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="report_exports",
    )
    report_key = models.CharField(max_length=40, choices=ReportKey.choices, db_index=True)
    export_format = models.CharField(max_length=10, choices=ReportFormat.choices)
    date_from = models.DateField()
    date_to = models.DateField()
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="report_exports",
    )
    actor_role_code = models.CharField(max_length=16)
    includes_patient_data = models.BooleanField(default=False)
    source_status = models.CharField(
        max_length=20,
        choices=ReportSourceStatus.choices,
        default=ReportSourceStatus.COMPLETE,
    )
    filter_snapshot = models.JSONField(default=dict, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    byte_size = models.PositiveIntegerField()
    file_sha256 = models.CharField(max_length=64)
    exported_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "rpt_export_records"
        ordering = ["-exported_at", "id"]
        indexes = [
            models.Index(
                fields=["hospital", "report_key", "exported_at"],
                name="idx_rpt_exp_hosp_key_ts",
            ),
            models.Index(
                fields=["requested_by", "exported_at"],
                name="idx_rpt_exp_user_ts",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(byte_size__gt=0),
                name="ck_rpt_export_byte_size_positive",
            ),
            models.CheckConstraint(
                condition=Q(date_to__gte=F("date_from")),
                name="ck_rpt_export_date_range_valid",
            ),
            models.CheckConstraint(
                condition=~Q(file_sha256=""),
                name="ck_rpt_export_sha256_nonblank",
            ),
            models.CheckConstraint(
                condition=~Q(report_key=ReportKey.PATIENT_DRILLDOWN)
                | Q(includes_patient_data=True),
                name="ck_rpt_export_patient_drilldown_flag",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "ReportExportRecord records cannot be hard-deleted (POL-11 / FR-RPT)."
        )

    def __str__(self) -> str:
        return f"{self.export_number} ({self.report_key}.{self.export_format})"
