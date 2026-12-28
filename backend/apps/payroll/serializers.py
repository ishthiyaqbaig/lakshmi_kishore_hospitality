from decimal import Decimal

from rest_framework import serializers

from apps.hr.models import Employee

from .models import (
    EmployeeCompensation,
    EmployeeDeductionAdvance,
    EmployeePayrollProfile,
    PayrollAccountingBatch,
    PayrollEmployeeRecord,
    PayrollPayment,
    PayrollPaymentMode,
    PayrollPeriod,
    PayrollRun,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureComponent,
    StatutoryConfiguration,
)


class SalaryComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = [
            "id",
            "code",
            "name",
            "description",
            "component_type",
            "calculation_method",
            "default_value",
            "is_taxable",
            "is_prorated",
            "statutory_type",
            "effective_from",
            "effective_to",
            "display_order",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class SalaryStructureComponentSerializer(serializers.ModelSerializer):
    component_code = serializers.CharField(source="component.code", read_only=True)
    component_name = serializers.CharField(source="component.name", read_only=True)
    component_type = serializers.CharField(source="component.component_type", read_only=True)

    class Meta:
        model = SalaryStructureComponent
        fields = [
            "id",
            "component",
            "component_code",
            "component_name",
            "component_type",
            "calculation_method",
            "value",
            "display_order",
        ]
        read_only_fields = ["id", "component_code", "component_name", "component_type"]


class SalaryStructureSerializer(serializers.ModelSerializer):
    components = SalaryStructureComponentSerializer(many=True, read_only=True)
    designation_name = serializers.CharField(source="designation.name", read_only=True, default="")
    employment_type_name = serializers.CharField(
        source="employment_type.name", read_only=True, default=""
    )

    class Meta:
        model = SalaryStructure
        fields = [
            "id",
            "code",
            "name",
            "description",
            "designation",
            "designation_name",
            "employment_type",
            "employment_type_name",
            "effective_from",
            "effective_to",
            "version",
            "is_active",
            "components",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "designation_name",
            "employment_type_name",
            "components",
            "created_at",
            "updated_at",
        ]


class SalaryStructureComponentUpsertSerializer(serializers.Serializer):
    component_id = serializers.UUIDField()
    calculation_method = serializers.ChoiceField(
        choices=SalaryStructureComponent._meta.get_field("calculation_method").choices
    )
    value = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    display_order = serializers.IntegerField(min_value=1, max_value=999, default=10)


class StatutoryConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = StatutoryConfiguration
        fields = [
            "id",
            "code",
            "name",
            "statutory_type",
            "employee_rate_percent",
            "employer_rate_percent",
            "wage_ceiling",
            "flat_monthly_amount",
            "applies_above_gross",
            "applies_up_to_gross",
            "effective_from",
            "effective_to",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class EmployeePayrollProfileSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    department_name = serializers.CharField(
        source="employee.department.name", read_only=True, default=""
    )

    class Meta:
        model = EmployeePayrollProfile
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "department_name",
            "payroll_code",
            "is_payroll_eligible",
            "payment_mode",
            "bank_name",
            "bank_account_masked",
            "ifsc_code",
            "pf_uan",
            "esi_number",
            "tax_regime",
            "declared_monthly_tds",
            "pf_applicable",
            "esi_applicable",
            "pt_applicable",
            "overtime_hourly_rate",
            "night_shift_allowance_rate",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "employee_code",
            "employee_name",
            "department_name",
            "created_at",
            "updated_at",
        ]


class EmployeeCompensationSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    structure_code = serializers.CharField(source="salary_structure.code", read_only=True)
    structure_name = serializers.CharField(source="salary_structure.name", read_only=True)

    class Meta:
        model = EmployeeCompensation
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "salary_structure",
            "structure_code",
            "structure_name",
            "base_monthly_salary",
            "effective_from",
            "effective_to",
            "revision_reason",
            "approved_by_id",
            "approved_at",
            "is_current",
            "is_active",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "employee_code",
            "employee_name",
            "structure_code",
            "structure_name",
            "effective_to",
            "approved_by_id",
            "approved_at",
            "is_current",
            "created_at",
        ]


class AssignCompensationSerializer(serializers.Serializer):
    employee_id = serializers.PrimaryKeyRelatedField(
        queryset=Employee.objects.filter(is_active=True), source="employee"
    )
    salary_structure_id = serializers.PrimaryKeyRelatedField(
        queryset=SalaryStructure.objects.filter(is_active=True), source="salary_structure"
    )
    base_monthly_salary = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )
    effective_from = serializers.DateField()
    revision_reason = serializers.CharField(max_length=240, required=False, allow_blank=True, default="")


class EmployeeDeductionAdvanceSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)

    class Meta:
        model = EmployeeDeductionAdvance
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "reference_code",
            "deduction_type",
            "description",
            "total_amount",
            "monthly_installment",
            "recovered_amount",
            "start_date",
            "end_date",
            "status",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "employee_code", "employee_name", "recovered_amount", "created_at"]


class PayrollPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollPeriod
        fields = [
            "id",
            "code",
            "name",
            "period_year",
            "period_month",
            "start_date",
            "end_date",
            "payment_due_date",
            "standard_working_days",
            "status",
            "closed_at",
            "closed_by_id",
            "reopened_reason",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "status", "closed_at", "closed_by_id", "created_at"]


class PayrollRunSerializer(serializers.ModelSerializer):
    period_code = serializers.CharField(source="period.code", read_only=True)
    period_name = serializers.CharField(source="period.name", read_only=True)

    class Meta:
        model = PayrollRun
        fields = [
            "id",
            "run_number",
            "period",
            "period_code",
            "period_name",
            "is_adjustment_run",
            "status",
            "prepared_by_id",
            "prepared_at",
            "submitted_by_id",
            "submitted_at",
            "approved_by_id",
            "approved_at",
            "rejected_by_id",
            "rejected_at",
            "rejection_reason",
            "employee_count",
            "flagged_count",
            "total_gross",
            "total_deductions",
            "total_net_pay",
            "total_employer_contributions",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "run_number",
            "period_code",
            "period_name",
            "status",
            "prepared_by_id",
            "prepared_at",
            "submitted_by_id",
            "submitted_at",
            "approved_by_id",
            "approved_at",
            "rejected_by_id",
            "rejected_at",
            "employee_count",
            "flagged_count",
            "total_gross",
            "total_deductions",
            "total_net_pay",
            "total_employer_contributions",
            "created_at",
            "updated_at",
        ]


class PayrollRunCreateSerializer(serializers.Serializer):
    period_id = serializers.PrimaryKeyRelatedField(
        queryset=PayrollPeriod.objects.filter(is_active=True), source="period"
    )
    is_adjustment_run = serializers.BooleanField(default=False)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class PayrollRunRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=500)


class PayrollEmployeeRecordSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    department_name = serializers.CharField(
        source="employee.department.name", read_only=True, default=""
    )
    designation_name = serializers.CharField(
        source="employee.designation.name", read_only=True, default=""
    )
    period_code = serializers.CharField(source="period.code", read_only=True)
    run_number = serializers.CharField(source="payroll_run.run_number", read_only=True)
    run_status = serializers.CharField(source="payroll_run.status", read_only=True)

    class Meta:
        model = PayrollEmployeeRecord
        fields = [
            "id",
            "payroll_run",
            "run_number",
            "run_status",
            "period",
            "period_code",
            "employee",
            "employee_code",
            "employee_name",
            "department_name",
            "designation_name",
            "payslip_number",
            "working_days",
            "payable_days",
            "present_days",
            "paid_leave_days",
            "unpaid_leave_days",
            "absent_days",
            "overtime_hours",
            "night_shifts_count",
            "attendance_snapshot",
            "leave_snapshot",
            "validation_flags",
            "has_blocking_flags",
            "earnings_breakdown",
            "deductions_breakdown",
            "employer_contributions_breakdown",
            "base_salary",
            "gross_earnings",
            "statutory_deductions",
            "other_deductions",
            "total_deductions",
            "net_pay",
            "employer_contributions",
            "is_paid",
            "paid_at",
            "adjustment_reason",
            "created_at",
        ]


class PayrollPaymentSerializer(serializers.ModelSerializer):
    payslip_number = serializers.CharField(source="payroll_record.payslip_number", read_only=True)
    employee_code = serializers.CharField(
        source="payroll_record.employee.employee_code", read_only=True
    )
    employee_name = serializers.CharField(
        source="payroll_record.employee.full_name", read_only=True
    )

    class Meta:
        model = PayrollPayment
        fields = [
            "id",
            "payment_reference",
            "payroll_record",
            "payslip_number",
            "employee_code",
            "employee_name",
            "payroll_run",
            "amount",
            "payment_mode",
            "payment_date",
            "transaction_reference",
            "status",
            "paid_by_id",
            "remarks",
            "created_at",
        ]


class RecordPayrollPaymentSerializer(serializers.Serializer):
    payroll_record_id = serializers.PrimaryKeyRelatedField(
        queryset=PayrollEmployeeRecord.objects.select_related("payroll_run", "employee"),
        source="payroll_record",
    )
    payment_mode = serializers.ChoiceField(
        choices=PayrollPaymentMode.choices, default=PayrollPaymentMode.BANK_TRANSFER
    )
    payment_date = serializers.DateField(required=False, allow_null=True)
    transaction_reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class PayrollAccountingBatchSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)
    run_number = serializers.CharField(source="payroll_run.run_number", read_only=True)

    class Meta:
        model = PayrollAccountingBatch
        fields = [
            "id",
            "batch_reference",
            "hospital_id",
            "payroll_run",
            "run_number",
            "status",
            "journal_lines",
            "total_debit",
            "total_credit",
            "external_finance_reference",
            "exported_at",
            "posted_at",
            "created_at",
        ]
