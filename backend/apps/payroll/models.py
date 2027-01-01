from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from apps.administration.models import HospitalProfile
from apps.common.models import BaseUUIDModel, DecoupledAuditableModel
from apps.hr.models import Designation, Employee, EmploymentType


class ComponentType(models.TextChoices):
    EARNING = "earning", "Earning"
    DEDUCTION = "deduction", "Deduction"


class CalculationMethod(models.TextChoices):
    FIXED = "fixed", "Fixed Monthly Amount"
    PERCENT_OF_BASIC = "percent_of_basic", "Percentage of Basic"
    PERCENT_OF_GROSS = "percent_of_gross", "Percentage of Gross"
    PER_HOUR_OVERTIME = "per_hour_overtime", "Per Hour Overtime Rate"
    PER_SHIFT_NIGHT = "per_shift_night", "Per Night Shift Allowance"


class StatutoryType(models.TextChoices):
    NONE = "none", "Non-Statutory"
    PF = "pf", "Provident Fund (PF)"
    ESI = "esi", "Employee State Insurance (ESI)"
    PT = "pt", "Professional Tax (PT)"
    TDS = "tds", "Income Tax / TDS"
    OTHER_STATUTORY = "other_statutory", "Other Statutory"


class TaxRegime(models.TextChoices):
    NEW = "new", "New Tax Regime"
    OLD = "old", "Old Tax Regime"


class PayrollPaymentMode(models.TextChoices):
    BANK_TRANSFER = "bank_transfer", "Bank Transfer (NEFT/RTGS/IMPS)"
    CHEQUE = "cheque", "Cheque"
    CASH = "cash", "Cash"


class PayrollPeriodStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    IN_PROGRESS = "in_progress", "In Progress"
    UNDER_REVIEW = "under_review", "Under Review"
    APPROVED = "approved", "Approved"
    PARTIALLY_PAID = "partially_paid", "Partially Paid"
    PAID = "paid", "Paid"
    CLOSED = "closed", "Closed"
    REOPENED = "reopened", "Reopened"


class PayrollRunStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    DATA_COLLECTION = "data_collection", "Data Collection"
    CALCULATED = "calculated", "Calculated"
    UNDER_REVIEW = "under_review", "Under Review"
    REJECTED = "rejected", "Rejected"
    APPROVED = "approved", "Approved"
    PARTIALLY_PAID = "partially_paid", "Partially Paid"
    PAID = "paid", "Paid"
    CLOSED = "closed", "Closed"


class DeductionAdvanceType(models.TextChoices):
    SALARY_ADVANCE = "salary_advance", "Salary Advance"
    STAFF_LOAN = "staff_loan", "Staff Loan Recovery"
    OTHER_RECOVERY = "other_recovery", "Other Authorized Recovery"


class DeductionAdvanceStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


class PayrollPaymentStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"


class AccountingBatchStatus(models.TextChoices):
    READY_FOR_POSTING = "ready_for_posting", "Ready for Finance Posting"
    EXPORTED = "exported", "Exported for Finance"
    POSTED = "posted", "Posted to Finance GL"


class SalaryComponent(DecoupledAuditableModel):
    """Configurable earning or deduction component used across salary structures."""

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    component_type = models.CharField(
        max_length=20,
        choices=ComponentType.choices,
        default=ComponentType.EARNING,
        db_index=True,
    )
    calculation_method = models.CharField(
        max_length=32,
        choices=CalculationMethod.choices,
        default=CalculationMethod.FIXED,
    )
    default_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    is_taxable = models.BooleanField(default=True)
    is_prorated = models.BooleanField(default=True)
    statutory_type = models.CharField(
        max_length=24,
        choices=StatutoryType.choices,
        default=StatutoryType.NONE,
    )
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    display_order = models.PositiveSmallIntegerField(default=10)

    class Meta:
        db_table = "prl_salary_components"
        ordering = ["component_type", "display_order", "code"]

    def clean(self):
        super().clean()
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "Effective end date cannot precede start date."})

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class SalaryStructure(DecoupledAuditableModel):
    """Effective-dated salary structure template reusable across employee categories."""

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=140)
    description = models.TextField(blank=True, default="")
    designation = models.ForeignKey(
        Designation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="salary_structures",
    )
    employment_type = models.ForeignKey(
        EmploymentType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="salary_structures",
    )
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "prl_salary_structures"
        ordering = ["-effective_from", "code"]

    def clean(self):
        super().clean()
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "Effective end date cannot precede start date."})

    def __str__(self) -> str:
        return f"{self.code} (v{self.version})"


class SalaryStructureComponent(DecoupledAuditableModel):
    """Component line item within a salary structure."""

    structure = models.ForeignKey(
        SalaryStructure,
        on_delete=models.CASCADE,
        related_name="components",
    )
    component = models.ForeignKey(
        SalaryComponent,
        on_delete=models.PROTECT,
        related_name="structure_links",
    )
    calculation_method = models.CharField(
        max_length=32,
        choices=CalculationMethod.choices,
        default=CalculationMethod.FIXED,
    )
    value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    display_order = models.PositiveSmallIntegerField(default=10)

    class Meta:
        db_table = "prl_salary_structure_components"
        ordering = ["display_order", "component__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["structure", "component"],
                name="uq_prl_structure_component",
            )
        ]


class StatutoryConfiguration(DecoupledAuditableModel):
    """Effective-dated statutory deduction & contribution parameters (never hardcoded)."""

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=140)
    statutory_type = models.CharField(
        max_length=24,
        choices=StatutoryType.choices,
        default=StatutoryType.PF,
        db_index=True,
    )
    employee_rate_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    employer_rate_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    wage_ceiling = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    flat_monthly_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    applies_above_gross = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    applies_up_to_gross = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_statutory_configs"
        ordering = ["-effective_from", "statutory_type", "code"]

    def clean(self):
        super().clean()
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "Effective end date cannot precede start date."})
        if (
            self.applies_up_to_gross is not None
            and self.applies_up_to_gross < self.applies_above_gross
        ):
            raise ValidationError(
                {"applies_up_to_gross": "Upper gross limit cannot be less than lower limit."}
            )


class EmployeePayrollProfile(DecoupledAuditableModel):
    """Payroll-specific profile referencing HR Employee without duplicating HR master fields."""

    employee = models.OneToOneField(
        Employee,
        on_delete=models.PROTECT,
        related_name="payroll_profile",
    )
    payroll_code = models.CharField(max_length=40, unique=True)
    is_payroll_eligible = models.BooleanField(default=True, db_index=True)
    payment_mode = models.CharField(
        max_length=24,
        choices=PayrollPaymentMode.choices,
        default=PayrollPaymentMode.BANK_TRANSFER,
    )
    bank_name = models.CharField(max_length=120, blank=True, default="")
    bank_account_masked = models.CharField(max_length=32, blank=True, default="")
    ifsc_code = models.CharField(max_length=20, blank=True, default="")
    pf_uan = models.CharField(max_length=32, blank=True, default="")
    esi_number = models.CharField(max_length=32, blank=True, default="")
    tax_regime = models.CharField(
        max_length=16,
        choices=TaxRegime.choices,
        default=TaxRegime.NEW,
    )
    declared_monthly_tds = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    pf_applicable = models.BooleanField(default=True)
    esi_applicable = models.BooleanField(default=False)
    pt_applicable = models.BooleanField(default=True)
    overtime_hourly_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    night_shift_allowance_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_employee_profiles"
        ordering = ["payroll_code"]


class EmployeeCompensation(DecoupledAuditableModel):
    """Effective-dated employee salary assignment & revision history."""

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="compensations",
    )
    salary_structure = models.ForeignKey(
        SalaryStructure,
        on_delete=models.PROTECT,
        related_name="employee_compensations",
    )
    base_monthly_salary = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    effective_from = models.DateField(db_index=True)
    effective_to = models.DateField(null=True, blank=True)
    revision_reason = models.CharField(max_length=240, blank=True, default="")
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    is_current = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "prl_employee_compensations"
        ordering = ["-effective_from", "-created_at"]
        indexes = [
            models.Index(
                fields=["employee", "is_current"],
                name="idx_prl_comp_emp_cur",
            )
        ]

    def clean(self):
        super().clean()
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "Effective end date cannot precede start date."})


class EmployeeDeductionAdvance(DecoupledAuditableModel):
    """Recurring loan/advance recovery or authorized deduction per employee."""

    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="payroll_deductions",
    )
    reference_code = models.CharField(max_length=40, unique=True)
    deduction_type = models.CharField(
        max_length=24,
        choices=DeductionAdvanceType.choices,
        default=DeductionAdvanceType.SALARY_ADVANCE,
    )
    description = models.CharField(max_length=240)
    total_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    monthly_installment = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    recovered_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=DeductionAdvanceStatus.choices,
        default=DeductionAdvanceStatus.ACTIVE,
        db_index=True,
    )

    class Meta:
        db_table = "prl_employee_deductions"
        ordering = ["-start_date", "reference_code"]

    def clean(self):
        super().clean()
        if self.monthly_installment and self.total_amount and self.monthly_installment > self.total_amount:
            raise ValidationError(
                {"monthly_installment": "Monthly installment cannot exceed total amount."}
            )
        if self.recovered_amount and self.total_amount and self.recovered_amount > self.total_amount:
            raise ValidationError(
                {"recovered_amount": "Recovered amount cannot exceed total amount."}
            )
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date cannot precede start date."})


class PayrollPeriod(DecoupledAuditableModel):
    """Null hospital denotes legacy periods requiring ownership review."""

    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT, null=True, blank=True)
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    period_year = models.PositiveIntegerField(db_index=True)
    period_month = models.PositiveSmallIntegerField(db_index=True)
    start_date = models.DateField()
    end_date = models.DateField()
    payment_due_date = models.DateField(null=True, blank=True)
    standard_working_days = models.PositiveSmallIntegerField(default=30)
    status = models.CharField(
        max_length=24,
        choices=PayrollPeriodStatus.choices,
        default=PayrollPeriodStatus.DRAFT,
        db_index=True,
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by_id = models.UUIDField(null=True, blank=True)
    reopened_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_payroll_periods"
        ordering = ["-period_year", "-period_month"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "period_year", "period_month"],
                name="uq_prl_hospital_month",
            ),
            models.UniqueConstraint(fields=["hospital", "code"], name="uq_prl_hospital_period_code"),
        ]

    def clean(self):
        super().clean()
        if self.period_month < 1 or self.period_month > 12:
            raise ValidationError({"period_month": "Period month must be between 1 and 12."})
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date cannot precede start date."})
        if self.standard_working_days < 1 or self.standard_working_days > 31:
            raise ValidationError(
                {"standard_working_days": "Standard working days must be between 1 and 31."}
            )


class PayrollRun(DecoupledAuditableModel):
    """Payroll calculation & approval batch for a PayrollPeriod (maker-checker enforced)."""

    run_number = models.CharField(max_length=40, unique=True)
    period = models.ForeignKey(
        PayrollPeriod,
        on_delete=models.PROTECT,
        related_name="runs",
    )
    is_adjustment_run = models.BooleanField(default=False)
    status = models.CharField(
        max_length=24,
        choices=PayrollRunStatus.choices,
        default=PayrollRunStatus.DRAFT,
        db_index=True,
    )
    prepared_by_id = models.UUIDField(null=True, blank=True)
    prepared_at = models.DateTimeField(null=True, blank=True)
    submitted_by_id = models.UUIDField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by_id = models.UUIDField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, default="")

    employee_count = models.PositiveIntegerField(default=0)
    flagged_count = models.PositiveIntegerField(default=0)
    total_gross = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_deductions = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_net_pay = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_employer_contributions = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_payroll_runs"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["period"],
                condition=models.Q(is_adjustment_run=False)
                & ~models.Q(status=PayrollRunStatus.REJECTED),
                name="uq_prl_active_regular_run_per_period",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Payroll runs cannot be hard-deleted; reject or record an adjustment run instead."
        )


class PayrollEmployeeRecord(BaseUUIDModel):
    """Immutable-after-approval employee payslip & attendance/leave snapshot inside a PayrollRun."""

    payroll_run = models.ForeignKey(
        PayrollRun,
        on_delete=models.PROTECT,
        related_name="employee_records",
    )
    period = models.ForeignKey(
        PayrollPeriod,
        on_delete=models.PROTECT,
        related_name="employee_records",
    )
    employee = models.ForeignKey(
        Employee,
        on_delete=models.PROTECT,
        related_name="payroll_records",
    )
    payslip_number = models.CharField(max_length=48, unique=True)
    compensation = models.ForeignKey(
        EmployeeCompensation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payroll_records",
    )

    # Attendance, leave, and overtime snapshots captured from FR-ATT & FR-HR at calculation time
    working_days = models.PositiveSmallIntegerField(default=30)
    payable_days = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    present_days = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    paid_leave_days = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    unpaid_leave_days = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    absent_days = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    overtime_hours = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0.00"))
    night_shifts_count = models.PositiveSmallIntegerField(default=0)

    attendance_snapshot = models.JSONField(default=dict)

    @property
    def recorded_department_name(self):
        # Older records lack evidence of the department at calculation time.
        return self.attendance_snapshot.get("department_name", "")

    leave_snapshot = models.JSONField(default=dict)
    validation_flags = models.JSONField(default=list)
    has_blocking_flags = models.BooleanField(default=False, db_index=True)

    # Calculated monetary breakdown (Decimal precision)
    earnings_breakdown = models.JSONField(default=dict)
    deductions_breakdown = models.JSONField(default=dict)
    employer_contributions_breakdown = models.JSONField(default=dict)

    base_salary = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    gross_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    statutory_deductions = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    other_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    net_pay = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    employer_contributions = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )

    is_paid = models.BooleanField(default=False, db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    adjustment_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_payroll_employee_records"
        ordering = ["employee__employee_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_run", "employee"],
                name="uq_prl_run_employee",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Employee payroll records and payslips cannot be hard-deleted."
        )


class PayrollPayment(DecoupledAuditableModel):
    """Disbursement / payment record preventing duplicate payments for a payslip."""

    payment_reference = models.CharField(max_length=48, unique=True)
    payroll_record = models.OneToOneField(
        PayrollEmployeeRecord,
        on_delete=models.PROTECT,
        related_name="payment",
    )
    payroll_run = models.ForeignKey(
        PayrollRun,
        on_delete=models.PROTECT,
        related_name="payments",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_mode = models.CharField(
        max_length=24,
        choices=PayrollPaymentMode.choices,
        default=PayrollPaymentMode.BANK_TRANSFER,
    )
    payment_date = models.DateField()
    transaction_reference = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=PayrollPaymentStatus.choices,
        default=PayrollPaymentStatus.COMPLETED,
    )
    paid_by_id = models.UUIDField(null=True, blank=True)
    remarks = models.TextField(blank=True, default="")

    class Meta:
        db_table = "prl_payroll_payments"
        ordering = ["-payment_date", "-created_at"]

    def delete(self, *args, **kwargs):
        raise PermissionError("Payroll payment records cannot be hard-deleted.")


class PayrollAccountingBatch(DecoupledAuditableModel):
    """Hospital-scoped Finance summary for an approved PayrollRun."""

    batch_reference = models.CharField(max_length=48, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payroll_accounting_batches",
    )
    payroll_run = models.ForeignKey(
        PayrollRun,
        on_delete=models.PROTECT,
        related_name="accounting_batches",
    )
    status = models.CharField(
        max_length=24,
        choices=AccountingBatchStatus.choices,
        default=AccountingBatchStatus.READY_FOR_POSTING,
    )
    journal_lines = models.JSONField(default=list)
    total_debit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_credit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    external_finance_reference = models.CharField(max_length=120, blank=True, default="")
    exported_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "prl_accounting_batches"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_run", "hospital"],
                name="uq_prl_batch_run_hospital",
            )
        ]
