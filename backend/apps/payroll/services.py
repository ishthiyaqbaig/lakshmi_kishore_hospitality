import csv
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from io import StringIO
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError as DrfValidationError

from apps.administration.services import allocate_sequence_number
from apps.attendance.models import (
    AttendanceCorrection,
    AttendanceRecord,
    AttendanceStatus,
    CorrectionStatus,
    ShiftAssignment,
    ShiftAssignmentStatus,
)
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.hr.models import (
    Employee,
    EmployeeLeaveRecord,
    EmploymentStatus,
    LeaveRecordStatus,
    LeaveType,
)

from .models import (
    AccountingBatchStatus,
    CalculationMethod,
    ComponentType,
    DeductionAdvanceStatus,
    EmployeeCompensation,
    EmployeeDeductionAdvance,
    EmployeePayrollProfile,
    PayrollAccountingBatch,
    PayrollEmployeeRecord,
    PayrollPayment,
    PayrollPaymentMode,
    PayrollPaymentStatus,
    PayrollPeriod,
    PayrollPeriodStatus,
    PayrollRun,
    PayrollRunStatus,
    StatutoryConfiguration,
    StatutoryType,
)

TWO_PLACES = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def full_clean_drf(instance) -> None:
    """Convert Django model ValidationError into DRF ValidationError."""
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            raise DrfValidationError(exc.message_dict) from exc
        raise DrfValidationError(exc.messages) from exc


@transaction.atomic
def assign_employee_compensation(
    *,
    employee: Employee,
    salary_structure,
    base_monthly_salary: Decimal,
    effective_from,
    revision_reason: str = "",
    actor_user=None,
    request=None,
) -> EmployeeCompensation:
    """Assign or revise an employee's salary structure while preserving revision history."""
    previous = (
        EmployeeCompensation.objects.select_for_update()
        .filter(employee=employee, is_current=True)
        .order_by("-effective_from")
        .first()
    )
    if previous:
        if effective_from <= previous.effective_from:
            raise NextCareApiError(
                code="invalid_effective_date",
                message="New compensation effective_from must be after the current compensation effective_from.",
                status_code=400,
            )
        previous.effective_to = effective_from - timedelta(days=1)
        previous.is_current = False
        previous.updated_by_id = getattr(actor_user, "id", None)
        previous.save(update_fields=["effective_to", "is_current", "updated_by_id", "updated_at"])

    comp = EmployeeCompensation(
        employee=employee,
        salary_structure=salary_structure,
        base_monthly_salary=_q2(Decimal(base_monthly_salary)),
        effective_from=effective_from,
        revision_reason=revision_reason,
        approved_by_id=getattr(actor_user, "id", None),
        approved_at=timezone.now() if actor_user else None,
        is_current=True,
        created_by_id=getattr(actor_user, "id", None),
        updated_by_id=getattr(actor_user, "id", None),
    )
    full_clean_drf(comp)
    comp.save()

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_COMPENSATION_ASSIGNED",
        module_code="FR-PRL",
        resource_type="EmployeeCompensation",
        resource_id=str(comp.id),
        outcome=AuditOutcome.SUCCESS,
        reason=revision_reason or "Compensation assigned",
        after_snapshot={
            "employee_code": employee.employee_code,
            "structure_code": salary_structure.code,
            "base_monthly_salary": str(comp.base_monthly_salary),
            "effective_from": str(comp.effective_from),
        },
    )
    return comp


def collect_employee_attendance_and_leave_snapshot(
    *,
    employee: Employee,
    period: PayrollPeriod,
) -> dict[str, Any]:
    """Read FR-ATT attendance & FR-HR leave records into a deterministic payroll snapshot."""
    att_qs = AttendanceRecord.objects.filter(
        employee=employee,
        attendance_date__gte=period.start_date,
        attendance_date__lte=period.end_date,
    )
    present_days = Decimal(
        att_qs.filter(
            status__in=[
                AttendanceStatus.PRESENT,
                AttendanceStatus.LATE,
                AttendanceStatus.ON_DUTY,
            ]
        ).count()
    )
    half_days = Decimal(att_qs.filter(status=AttendanceStatus.HALF_DAY).count()) * Decimal("0.5")
    holiday_days = Decimal(att_qs.filter(status=AttendanceStatus.HOLIDAY).count())
    week_off_days = Decimal(att_qs.filter(status=AttendanceStatus.WEEK_OFF).count())
    absent_days = Decimal(att_qs.filter(status=AttendanceStatus.ABSENT).count())
    on_leave_att_days = Decimal(att_qs.filter(status=AttendanceStatus.ON_LEAVE).count())

    overtime_minutes = att_qs.aggregate(total=Sum("overtime_minutes"))["total"] or 0
    overtime_hours = _q2(Decimal(overtime_minutes) / Decimal("60"))

    night_shifts_count = (
        ShiftAssignment.objects.select_related("shift")
        .filter(
            employee=employee,
            effective_from__lte=period.end_date,
            status=ShiftAssignmentStatus.ACTIVE,
            shift__is_overnight=True,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=period.start_date))
        .count()
    )

    pending_corrections = AttendanceCorrection.objects.filter(
        attendance_record__employee=employee,
        attendance_record__attendance_date__gte=period.start_date,
        attendance_record__attendance_date__lte=period.end_date,
        status=CorrectionStatus.PENDING,
    ).count()

    leave_qs = EmployeeLeaveRecord.objects.filter(
        employee=employee,
        start_date__lte=period.end_date,
        end_date__gte=period.start_date,
    )
    pending_leave_records = leave_qs.filter(status=LeaveRecordStatus.RECORDED).count()
    approved_leaves = leave_qs.filter(
        status__in=[LeaveRecordStatus.APPROVED, LeaveRecordStatus.COMPLETED]
    )

    paid_leave_days = Decimal("0.0")
    unpaid_leave_days = Decimal("0.0")
    for lv in approved_leaves:
        overlap_start = max(lv.start_date, period.start_date)
        overlap_end = min(lv.end_date, period.end_date)
        overlap_days = Decimal((overlap_end - overlap_start).days + 1)
        effective_days = min(Decimal(lv.days_count), overlap_days)
        if lv.leave_type == LeaveType.UNPAID:
            unpaid_leave_days += effective_days
        else:
            paid_leave_days += effective_days

    if paid_leave_days == Decimal("0.0") and on_leave_att_days > Decimal("0.0"):
        paid_leave_days = on_leave_att_days

    flags: list[dict[str, str]] = []
    if att_qs.count() == 0:
        flags.append(
            {
                "code": "MISSING_ATTENDANCE_RECORDS",
                "severity": "warning",
                "message": "No attendance records found in FR-ATT for this payroll period.",
            }
        )
    if pending_corrections > 0:
        flags.append(
            {
                "code": "PENDING_ATTENDANCE_CORRECTIONS",
                "severity": "blocking",
                "message": f"{pending_corrections} attendance correction(s) pending review.",
            }
        )
    if pending_leave_records > 0:
        flags.append(
            {
                "code": "UNAPPROVED_LEAVE_RECORDS",
                "severity": "blocking",
                "message": f"{pending_leave_records} leave record(s) not yet approved.",
            }
        )

    standard_days = Decimal(period.standard_working_days)
    raw_payable = present_days + half_days + holiday_days + week_off_days + paid_leave_days
    if att_qs.count() == 0:
        # Fallback when attendance records haven't been synced yet, still flagged above.
        payable_days = max(Decimal("0.00"), standard_days - unpaid_leave_days)
    else:
        payable_days = min(standard_days, max(Decimal("0.00"), raw_payable - unpaid_leave_days))

    return {
        "working_days": period.standard_working_days,
        "payable_days": _q2(payable_days),
        "present_days": _q2(present_days + half_days),
        "paid_leave_days": _q2(paid_leave_days),
        "unpaid_leave_days": _q2(unpaid_leave_days),
        "absent_days": _q2(absent_days),
        "overtime_hours": overtime_hours,
        "night_shifts_count": night_shifts_count,
        "attendance_snapshot": {
            "department_id": str(employee.department_id),
            "department_name": employee.department.name,
            "records_count": att_qs.count(),
            "present_days": str(_q2(present_days + half_days)),
            "holiday_days": str(_q2(holiday_days)),
            "week_off_days": str(_q2(week_off_days)),
            "absent_days": str(_q2(absent_days)),
            "overtime_minutes": overtime_minutes,
            "night_shifts_count": night_shifts_count,
            "pending_corrections": pending_corrections,
        },
        "leave_snapshot": {
            "paid_leave_days": str(_q2(paid_leave_days)),
            "unpaid_leave_days": str(_q2(unpaid_leave_days)),
            "pending_leave_records": pending_leave_records,
        },
        "flags": flags,
    }


def _evaluate_statutory_configs(
    *,
    profile: EmployeePayrollProfile,
    gross_earnings: Decimal,
    basic_amount: Decimal,
    configs: list[StatutoryConfiguration],
) -> tuple[dict[str, str], dict[str, str], Decimal, Decimal]:
    """Calculate statutory employee deductions & employer contributions from configured rules."""
    deductions: dict[str, str] = {}
    employer_contribs: dict[str, str] = {}
    total_emp_stat = Decimal("0.00")
    total_empr_stat = Decimal("0.00")

    for cfg in configs:
        if cfg.statutory_type == StatutoryType.PF and not profile.pf_applicable:
            continue
        if cfg.statutory_type == StatutoryType.ESI and not profile.esi_applicable:
            continue
        if cfg.statutory_type == StatutoryType.PT and not profile.pt_applicable:
            continue
        if gross_earnings < cfg.applies_above_gross:
            continue
        if cfg.applies_up_to_gross is not None and gross_earnings > cfg.applies_up_to_gross:
            continue

        base = basic_amount if cfg.statutory_type == StatutoryType.PF else gross_earnings
        if cfg.wage_ceiling is not None and base > cfg.wage_ceiling:
            base = cfg.wage_ceiling

        if cfg.flat_monthly_amount > Decimal("0.00"):
            emp_amt = _q2(cfg.flat_monthly_amount)
            empr_amt = Decimal("0.00")
        else:
            emp_amt = _q2(base * cfg.employee_rate_percent / Decimal("100"))
            empr_amt = _q2(base * cfg.employer_rate_percent / Decimal("100"))

        if emp_amt > Decimal("0.00"):
            deductions[cfg.code] = str(emp_amt)
            total_emp_stat += emp_amt
        if empr_amt > Decimal("0.00"):
            employer_contribs[cfg.code] = str(empr_amt)
            total_empr_stat += empr_amt

    if profile.declared_monthly_tds > Decimal("0.00"):
        tds_amt = _q2(profile.declared_monthly_tds)
        deductions["TDS_DECLARED"] = str(tds_amt)
        total_emp_stat += tds_amt

    return deductions, employer_contribs, _q2(total_emp_stat), _q2(total_empr_stat)


@transaction.atomic
def calculate_payroll_run(
    *,
    payroll_run: PayrollRun,
    employee_ids: list[str] | None = None,
    actor_user=None,
    request=None,
) -> PayrollRun:
    """Calculate earnings, statutory deductions, advances, and net pay for a PayrollRun."""
    run = PayrollRun.objects.select_for_update(of=("self",)).select_related("period").get(
        pk=payroll_run.pk
    )
    if run.status not in {
        PayrollRunStatus.DRAFT,
        PayrollRunStatus.DATA_COLLECTION,
        PayrollRunStatus.CALCULATED,
        PayrollRunStatus.REJECTED,
    }:
        raise NextCareApiError(
            code="invalid_run_state",
            message=f"Payroll run in status '{run.status}' cannot be recalculated.",
            status_code=409,
        )

    period = run.period
    active_stat_configs = list(
        StatutoryConfiguration.objects.filter(
            is_active=True,
            effective_from__lte=period.end_date,
        ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=period.start_date))
    )

    emp_qs = (
        Employee.objects.select_related("payroll_profile", "department", "designation")
        .filter(
            is_active=True,
            employment_status__in=[
                EmploymentStatus.ACTIVE,
                EmploymentStatus.ON_LEAVE,
                EmploymentStatus.PROBATION,
            ],
            joining_date__lte=period.end_date,
            payroll_profile__is_payroll_eligible=True,
        )
        .filter(Q(separation_date__isnull=True) | Q(separation_date__gte=period.start_date))
    )
    if period.hospital_id is None:
        raise NextCareApiError(code="payroll_hospital_scope_unresolved", status_code=409,
                               message="Resolve the payroll period hospital before calculation.")
    emp_qs = emp_qs.filter(department__hospital_id=period.hospital_id)
    if employee_ids is not None:
        emp_qs = emp_qs.filter(id__in=employee_ids)
    if run.employee_records.exclude(employee_id__in=emp_qs.values("pk")).exists():
        raise NextCareApiError(code="payroll_roster_changed", status_code=409,
                               message="Resolve changed payroll membership before recalculation.")

    total_gross = Decimal("0.00")
    total_deductions = Decimal("0.00")
    total_net_pay = Decimal("0.00")
    total_empr = Decimal("0.00")
    flagged_count = 0
    processed_count = 0

    for employee in emp_qs:
        profile: EmployeePayrollProfile = employee.payroll_profile
        snapshot = collect_employee_attendance_and_leave_snapshot(
            employee=employee, period=period
        )
        flags = list(snapshot["flags"])

        compensation = (
            EmployeeCompensation.objects.select_related("salary_structure")
            .prefetch_related("salary_structure__components__component")
            .filter(
                employee=employee,
                is_active=True,
                effective_from__lte=period.end_date,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=period.start_date))
            .order_by("-effective_from")
            .first()
        )

        earnings_breakdown: dict[str, str] = {}
        deductions_breakdown: dict[str, str] = {}
        basic_amount = Decimal("0.00")
        gross_earnings = Decimal("0.00")
        other_deductions = Decimal("0.00")

        if compensation is None:
            flags.append(
                {
                    "code": "MISSING_COMPENSATION",
                    "severity": "blocking",
                    "message": "No active salary structure / compensation found for this period.",
                }
            )
            base_salary = Decimal("0.00")
        else:
            base_salary = compensation.base_monthly_salary
            proration_factor = (
                snapshot["payable_days"] / Decimal(period.standard_working_days)
                if period.standard_working_days > 0
                else Decimal("1.0")
            )
            structure_lines = list(compensation.salary_structure.components.all())

            # Pass 1: FIXED earnings (including BASIC)
            for line in structure_lines:
                comp = line.component
                if comp.component_type != ComponentType.EARNING:
                    continue
                if line.calculation_method == CalculationMethod.FIXED:
                    raw = line.value if line.value > 0 else base_salary
                    amt = _q2(raw * proration_factor) if comp.is_prorated else _q2(raw)
                    earnings_breakdown[comp.code] = str(amt)
                    gross_earnings += amt
                    if comp.code.upper() == "BASIC":
                        basic_amount = amt

            if basic_amount == Decimal("0.00"):
                basic_amount = _q2(base_salary * proration_factor)
                if "BASIC" not in earnings_breakdown and not structure_lines:
                    earnings_breakdown["BASIC"] = str(basic_amount)
                    gross_earnings += basic_amount

            # Pass 2: Percentage & overtime/night-shift earnings
            for line in structure_lines:
                comp = line.component
                if comp.component_type != ComponentType.EARNING:
                    continue
                if line.calculation_method == CalculationMethod.PERCENT_OF_BASIC:
                    amt = _q2(basic_amount * line.value / Decimal("100"))
                elif line.calculation_method == CalculationMethod.PERCENT_OF_GROSS:
                    amt = _q2(gross_earnings * line.value / Decimal("100"))
                elif line.calculation_method == CalculationMethod.PER_HOUR_OVERTIME:
                    rate = profile.overtime_hourly_rate or line.value
                    amt = _q2(snapshot["overtime_hours"] * rate)
                elif line.calculation_method == CalculationMethod.PER_SHIFT_NIGHT:
                    rate = profile.night_shift_allowance_rate or line.value
                    amt = _q2(Decimal(snapshot["night_shifts_count"]) * rate)
                else:
                    continue
                if amt > Decimal("0.00"):
                    earnings_breakdown[comp.code] = str(amt)
                    gross_earnings += amt

            # Pass 3: Structure-level non-statutory fixed deductions
            for line in structure_lines:
                comp = line.component
                if comp.component_type != ComponentType.DEDUCTION:
                    continue
                if line.calculation_method == CalculationMethod.FIXED:
                    amt = _q2(line.value)
                elif line.calculation_method == CalculationMethod.PERCENT_OF_BASIC:
                    amt = _q2(basic_amount * line.value / Decimal("100"))
                elif line.calculation_method == CalculationMethod.PERCENT_OF_GROSS:
                    amt = _q2(gross_earnings * line.value / Decimal("100"))
                else:
                    amt = Decimal("0.00")
                if amt > Decimal("0.00"):
                    deductions_breakdown[comp.code] = str(amt)
                    other_deductions += amt

        gross_earnings = _q2(gross_earnings)

        # Active loan / salary advance recoveries
        advances = EmployeeDeductionAdvance.objects.filter(
            employee=employee,
            status=DeductionAdvanceStatus.ACTIVE,
            start_date__lte=period.end_date,
        ).filter(Q(end_date__isnull=True) | Q(end_date__gte=period.start_date))

        for adv in advances:
            remaining = adv.total_amount - adv.recovered_amount
            if remaining <= Decimal("0.00"):
                continue
            installment = _q2(min(adv.monthly_installment, remaining))
            deductions_breakdown[adv.reference_code] = str(installment)
            other_deductions += installment

        stat_ded_map, empr_map, stat_ded_total, empr_total = _evaluate_statutory_configs(
            profile=profile,
            gross_earnings=gross_earnings,
            basic_amount=basic_amount,
            configs=active_stat_configs,
        )
        deductions_breakdown.update(stat_ded_map)

        emp_total_deductions = _q2(stat_ded_total + other_deductions)
        net_pay = _q2(max(Decimal("0.00"), gross_earnings - emp_total_deductions))
        has_blocking = any(f.get("severity") == "blocking" for f in flags)
        if flags:
            flagged_count += 1

        existing = PayrollEmployeeRecord.objects.filter(payroll_run=run, employee=employee).first()
        payslip_number = (
            existing.payslip_number
            if existing
            else allocate_sequence_number("PAYSLIP", default_prefix="PS", default_padding=6)[0]
        )

        PayrollEmployeeRecord.objects.update_or_create(
            payroll_run=run,
            employee=employee,
            defaults={
                "period": period,
                "payslip_number": payslip_number,
                "compensation": compensation,
                "working_days": snapshot["working_days"],
                "payable_days": snapshot["payable_days"],
                "present_days": snapshot["present_days"],
                "paid_leave_days": snapshot["paid_leave_days"],
                "unpaid_leave_days": snapshot["unpaid_leave_days"],
                "absent_days": snapshot["absent_days"],
                "overtime_hours": snapshot["overtime_hours"],
                "night_shifts_count": snapshot["night_shifts_count"],
                "attendance_snapshot": snapshot["attendance_snapshot"],
                "leave_snapshot": snapshot["leave_snapshot"],
                "validation_flags": flags,
                "has_blocking_flags": has_blocking,
                "earnings_breakdown": earnings_breakdown,
                "deductions_breakdown": deductions_breakdown,
                "employer_contributions_breakdown": empr_map,
                "base_salary": base_salary,
                "gross_earnings": gross_earnings,
                "statutory_deductions": stat_ded_total,
                "other_deductions": _q2(other_deductions),
                "total_deductions": emp_total_deductions,
                "net_pay": net_pay,
                "employer_contributions": empr_total,
            },
        )
        processed_count += 1
        total_gross += gross_earnings
        total_deductions += emp_total_deductions
        total_net_pay += net_pay
        total_empr += empr_total

    run.employee_count = processed_count
    run.flagged_count = flagged_count
    run.total_gross = _q2(total_gross)
    run.total_deductions = _q2(total_deductions)
    run.total_net_pay = _q2(total_net_pay)
    run.total_employer_contributions = _q2(total_empr)
    run.status = PayrollRunStatus.CALCULATED
    run.prepared_by_id = getattr(actor_user, "id", run.prepared_by_id)
    run.prepared_at = timezone.now()
    run.updated_by_id = getattr(actor_user, "id", None)
    run.save()

    period.status = PayrollPeriodStatus.IN_PROGRESS
    period.save(update_fields=["status", "updated_at"])

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_RUN_CALCULATED",
        module_code="FR-PRL",
        resource_type="PayrollRun",
        resource_id=str(run.id),
        outcome=AuditOutcome.SUCCESS,
        reason=f"Calculated payroll for {processed_count} employee(s)",
        after_snapshot={
            "run_number": run.run_number,
            "employee_count": processed_count,
            "flagged_count": flagged_count,
            "total_gross": str(run.total_gross),
            "total_net_pay": str(run.total_net_pay),
        },
    )
    return run


@transaction.atomic
def submit_payroll_run(*, payroll_run: PayrollRun, actor_user, request=None) -> PayrollRun:
    run = PayrollRun.objects.select_for_update(of=("self",)).select_related("period").get(
        pk=payroll_run.pk
    )
    if run.status != PayrollRunStatus.CALCULATED:
        raise NextCareApiError(
            code="invalid_run_state",
            message="Only calculated payroll runs can be submitted for review.",
            status_code=409,
        )
    if run.employee_count == 0:
        raise NextCareApiError(
            code="empty_payroll_run",
            message="Cannot submit a payroll run with zero employee records.",
            status_code=400,
        )
    if PayrollEmployeeRecord.objects.filter(payroll_run=run, has_blocking_flags=True).exists():
        raise NextCareApiError(
            code="blocking_validation_flags",
            message="Resolve blocking attendance, leave, or compensation flags before submitting.",
            status_code=400,
        )

    run.status = PayrollRunStatus.UNDER_REVIEW
    run.submitted_by_id = getattr(actor_user, "id", None)
    run.submitted_at = timezone.now()
    run.updated_by_id = getattr(actor_user, "id", None)
    run.save()

    run.period.status = PayrollPeriodStatus.UNDER_REVIEW
    run.period.save(update_fields=["status", "updated_at"])

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_RUN_SUBMITTED",
        module_code="FR-PRL",
        resource_type="PayrollRun",
        resource_id=str(run.id),
        outcome=AuditOutcome.SUCCESS,
        reason="Submitted payroll run for approval",
    )
    return run


def _payroll_accounting_totals_by_hospital(employee_records):
    """Aggregate approved employee payroll records using department hospital scope."""
    totals = defaultdict(
        lambda: {
            "gross": Decimal("0.00"),
            "deductions": Decimal("0.00"),
            "net_pay": Decimal("0.00"),
            "employer_contributions": Decimal("0.00"),
        }
    )
    for record in employee_records:
        hospital_id = record.employee.department.hospital_id
        if hospital_id is None:
            raise NextCareApiError(
                code="payroll_hospital_scope_unresolved",
                message="A payroll employee record has no hospital scope.",
                status_code=409,
            )
        totals[hospital_id]["gross"] += record.gross_earnings
        totals[hospital_id]["deductions"] += record.total_deductions
        totals[hospital_id]["net_pay"] += record.net_pay
        totals[hospital_id]["employer_contributions"] += record.employer_contributions

    if not totals:
        raise NextCareApiError(
            code="payroll_hospital_scope_unresolved",
            message="An approved payroll run has no hospital-scoped employee records.",
            status_code=409,
        )

    batches = []
    for hospital_id in sorted(totals, key=str):
        row = {key: _q2(value) for key, value in totals[hospital_id].items()}
        journal_lines = []
        components = (
            ("gross_expense", row["gross"], Decimal("0.00")),
            (
                "employer_contribution_expense",
                row["employer_contributions"],
                Decimal("0.00"),
            ),
            ("salary_payable", Decimal("0.00"), row["net_pay"]),
            (
                "statutory_payable",
                Decimal("0.00"),
                _q2(row["deductions"] + row["employer_contributions"]),
            ),
        )
        for mapping_key, debit, credit in components:
            if debit or credit:
                journal_lines.append(
                    {
                        "mapping_key": mapping_key,
                        "debit": str(debit),
                        "credit": str(credit),
                    }
                )
        row["hospital_id"] = hospital_id
        row["journal_lines"] = journal_lines
        row["total_debit"] = _q2(row["gross"] + row["employer_contributions"])
        row["total_credit"] = _q2(
            row["net_pay"] + row["deductions"] + row["employer_contributions"]
        )
        if len(journal_lines) < 2 or row["total_debit"] != row["total_credit"]:
            raise NextCareApiError(
                code="payroll_batch_unbalanced",
                message="Hospital payroll totals do not form a balanced accounting batch.",
                status_code=409,
            )
        batches.append(row)
    return batches


@transaction.atomic
def approve_payroll_run(*, payroll_run: PayrollRun, actor_user, request=None) -> PayrollRun:
    """Maker-checker approval: preparer/submitter cannot approve their own payroll run."""
    run = PayrollRun.objects.select_for_update(of=("self",)).select_related("period").get(
        pk=payroll_run.pk
    )
    if run.status != PayrollRunStatus.UNDER_REVIEW:
        raise NextCareApiError(
            code="invalid_run_state",
            message="Only payroll runs under review can be approved.",
            status_code=409,
        )

    actor_id = getattr(actor_user, "id", None)
    if actor_id and actor_id in {run.prepared_by_id, run.submitted_by_id}:
        record_audit_event(
            request=request,
            actor_user=actor_user,
            action="PAYROLL_RUN_APPROVAL_DENIED_SOD",
            module_code="FR-PRL",
            resource_type="PayrollRun",
            resource_id=str(run.id),
            outcome=AuditOutcome.DENIED,
            reason="Maker-checker separation of duties violated.",
        )
        raise NextCareApiError(
            code="maker_checker_violation",
            message="Maker-checker policy forbids the preparer or submitter from approving this payroll run.",
            status_code=403,
        )

    if run.period.hospital_id and (
        run.employee_records.count() != run.employee_count
        or not run.employee_count
        or run.employee_records.exclude(
            period_id=run.period_id,
            employee__department__hospital_id=run.period.hospital_id,
        ).exists()
    ):
        raise NextCareApiError(
            code="payroll_roster_changed",
            message="The payroll roster or hospital has changed. Review before approval.",
            status_code=409,
        )

    run.status = PayrollRunStatus.APPROVED
    run.approved_by_id = actor_id
    run.approved_at = timezone.now()
    run.updated_by_id = actor_id
    run.save()

    run.period.status = PayrollPeriodStatus.APPROVED
    run.period.save(update_fields=["status", "updated_at"])

    # Update loan/advance recovery balances for approved records
    for rec in run.employee_records.select_related("employee").all():
        advances = EmployeeDeductionAdvance.objects.select_for_update().filter(
            employee=rec.employee,
            status=DeductionAdvanceStatus.ACTIVE,
        )
        for adv in advances:
            applied_str = rec.deductions_breakdown.get(adv.reference_code)
            if applied_str:
                applied = Decimal(applied_str)
                adv.recovered_amount = _q2(min(adv.total_amount, adv.recovered_amount + applied))
                if adv.recovered_amount >= adv.total_amount:
                    adv.status = DeductionAdvanceStatus.COMPLETED
                adv.save(update_fields=["recovered_amount", "status", "updated_at"])

    # Produce independently scoped Finance batches; payroll runs themselves remain global.
    employee_records = list(
        run.employee_records.select_related("employee__department").all()
    )
    hospital_batches = _payroll_accounting_totals_by_hospital(employee_records)
    summarized = {
        "gross": _q2(sum((row["gross"] for row in hospital_batches), Decimal("0.00"))),
        "deductions": _q2(sum((row["deductions"] for row in hospital_batches), Decimal("0.00"))),
        "net_pay": _q2(sum((row["net_pay"] for row in hospital_batches), Decimal("0.00"))),
        "employer_contributions": _q2(
            sum(
                (row["employer_contributions"] for row in hospital_batches),
                Decimal("0.00"),
            )
        ),
    }
    expected = {
        "gross": _q2(run.total_gross),
        "deductions": _q2(run.total_deductions),
        "net_pay": _q2(run.total_net_pay),
        "employer_contributions": _q2(run.total_employer_contributions),
    }
    if summarized != expected:
        raise NextCareApiError(
            code="payroll_accounting_totals_mismatch",
            message="Hospital payroll batches do not reconcile to the approved payroll run.",
            status_code=409,
        )

    batch_references = []
    for hospital_batch in hospital_batches:
        batch_ref, _, _ = allocate_sequence_number(
            "PRL_GL", default_prefix="PRLGL", default_padding=6
        )
        PayrollAccountingBatch.objects.create(
            batch_reference=batch_ref,
            hospital_id=hospital_batch["hospital_id"],
            payroll_run=run,
            status=AccountingBatchStatus.READY_FOR_POSTING,
            journal_lines=hospital_batch["journal_lines"],
            total_debit=hospital_batch["total_debit"],
            total_credit=hospital_batch["total_credit"],
            created_by_id=actor_id,
            updated_by_id=actor_id,
        )
        batch_references.append(
            {
                "hospital_id": str(hospital_batch["hospital_id"]),
                "batch_reference": batch_ref,
            }
        )

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_RUN_APPROVED",
        module_code="FR-PRL",
        resource_type="PayrollRun",
        resource_id=str(run.id),
        outcome=AuditOutcome.SUCCESS,
        reason="Payroll run approved and Finance accounting batch generated",
        after_snapshot={
            "run_number": run.run_number,
            "total_net_pay": str(run.total_net_pay),
            "accounting_batches": batch_references,
        },
    )
    return run


@transaction.atomic
def reject_payroll_run(
    *, payroll_run: PayrollRun, reason: str, actor_user, request=None
) -> PayrollRun:
    run = PayrollRun.objects.select_for_update(of=("self",)).select_related("period").get(
        pk=payroll_run.pk
    )
    if run.status != PayrollRunStatus.UNDER_REVIEW:
        raise NextCareApiError(
            code="invalid_run_state",
            message="Only payroll runs under review can be rejected.",
            status_code=409,
        )
    run.status = PayrollRunStatus.REJECTED
    run.rejected_by_id = getattr(actor_user, "id", None)
    run.rejected_at = timezone.now()
    run.rejection_reason = reason
    run.updated_by_id = getattr(actor_user, "id", None)
    run.save()

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_RUN_REJECTED",
        module_code="FR-PRL",
        resource_type="PayrollRun",
        resource_id=str(run.id),
        outcome=AuditOutcome.SUCCESS,
        reason=reason,
    )
    return run


@transaction.atomic
def record_payroll_payment(
    *,
    payroll_record: PayrollEmployeeRecord,
    payment_mode: str = PayrollPaymentMode.BANK_TRANSFER,
    payment_date=None,
    transaction_reference: str = "",
    remarks: str = "",
    actor_user=None,
    request=None,
) -> PayrollPayment:
    """Record salary disbursement and enforce strict duplicate-payment prevention."""
    # Serialize different employees' payouts before counting the remaining unpaid records.
    run = PayrollRun.objects.select_for_update().select_related("period").get(
        pk=payroll_record.payroll_run_id
    )
    rec = (
        PayrollEmployeeRecord.objects.select_for_update(of=("self", "employee"))
        .select_related("employee", "employee__department")
        .get(pk=payroll_record.pk)
    )
    if (
        not run.period.hospital_id
        or rec.period_id != run.period_id
        or rec.payroll_run_id != run.pk
        or rec.employee.department.hospital_id != run.period.hospital_id
    ):
        raise NextCareApiError(
            code="payroll_scope_changed", message="Payroll ownership requires review.", status_code=409
        )
    if run.status not in {PayrollRunStatus.APPROVED, PayrollRunStatus.PARTIALLY_PAID}:
        raise NextCareApiError(
            code="run_not_approved",
            message="Payments can only be recorded for approved payroll runs.",
            status_code=409,
        )
    if rec.is_paid or PayrollPayment.objects.filter(payroll_record=rec).exists():
        raise NextCareApiError(
            code="duplicate_payment",
            message="Payment has already been recorded for this employee payslip.",
            status_code=409,
        )

    pay_ref, _, _ = allocate_sequence_number("PRL_PAY", default_prefix="PRLPAY", default_padding=6)
    payment = PayrollPayment.objects.create(
        payment_reference=pay_ref,
        payroll_record=rec,
        payroll_run=run,
        amount=rec.net_pay,
        payment_mode=payment_mode,
        payment_date=payment_date or timezone.localdate(),
        transaction_reference=transaction_reference,
        status=PayrollPaymentStatus.COMPLETED,
        paid_by_id=getattr(actor_user, "id", None),
        remarks=remarks,
        created_by_id=getattr(actor_user, "id", None),
        updated_by_id=getattr(actor_user, "id", None),
    )

    now = timezone.now()
    rec.is_paid = True
    rec.paid_at = now
    rec.save(update_fields=["is_paid", "paid_at", "updated_at"])

    unpaid_remaining = PayrollEmployeeRecord.objects.filter(
        payroll_run=run, is_paid=False
    ).exists()
    run.status = PayrollRunStatus.PARTIALLY_PAID if unpaid_remaining else PayrollRunStatus.PAID
    run.save(update_fields=["status", "updated_at"])

    run.period.status = (
        PayrollPeriodStatus.PARTIALLY_PAID if unpaid_remaining else PayrollPeriodStatus.PAID
    )
    run.period.save(update_fields=["status", "updated_at"])

    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="PAYROLL_PAYMENT_RECORDED",
        module_code="FR-PRL",
        resource_type="PayrollPayment",
        resource_id=str(payment.id),
        outcome=AuditOutcome.SUCCESS,
        reason=f"Recorded salary disbursement for {rec.employee.employee_code}",
        after_snapshot={
            "payment_reference": pay_ref,
            "payslip_number": rec.payslip_number,
            "amount": str(payment.amount),
        },
    )
    return payment


def build_payroll_dashboard_summary(hospital_id) -> dict[str, Any]:
    latest_period = PayrollPeriod.objects.filter(hospital_id=hospital_id).order_by("-period_year", "-period_month").first()
    runs = PayrollRun.objects.filter(period__hospital_id=hospital_id)
    latest_run = runs.select_related("period").order_by("-created_at").first()
    eligible_employees = EmployeePayrollProfile.objects.filter(
        employee__department__hospital_id=hospital_id, is_active=True, is_payroll_eligible=True
    ).count()
    active_advances = EmployeeDeductionAdvance.objects.filter(
        employee__department__hospital_id=hospital_id, status=DeductionAdvanceStatus.ACTIVE
    ).count()
    pending_approvals = runs.filter(status=PayrollRunStatus.UNDER_REVIEW).count()

    return {
        "eligible_employees_count": eligible_employees,
        "active_advances_count": active_advances,
        "pending_approvals_count": pending_approvals,
        "latest_period": {
            "id": str(latest_period.id),
            "code": latest_period.code,
            "name": latest_period.name,
            "status": latest_period.status,
        }
        if latest_period
        else None,
        "latest_run": {
            "id": str(latest_run.id),
            "run_number": latest_run.run_number,
            "status": latest_run.status,
            "employee_count": latest_run.employee_count,
            "flagged_count": latest_run.flagged_count,
            "total_gross": str(latest_run.total_gross),
            "total_deductions": str(latest_run.total_deductions),
            "total_net_pay": str(latest_run.total_net_pay),
        }
        if latest_run
        else None,
    }


def export_payroll_register_csv(payroll_run: PayrollRun) -> str:
    buffer = StringIO()
    from apps.reporting.exports import sanitize_spreadsheet_cell

    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Payslip Number",
            "Employee Code",
            "Employee Name",
            "Department",
            "Working Days",
            "Payable Days",
            "Overtime Hours",
            "Gross Earnings (INR)",
            "Statutory Deductions (INR)",
            "Other Deductions (INR)",
            "Net Pay (INR)",
            "Paid",
        ]
    )
    records = payroll_run.employee_records.select_related(
        "employee", "employee__department"
    ).order_by("employee__employee_code")
    for rec in records:
        writer.writerow(
            [
                sanitize_spreadsheet_cell(rec.payslip_number),
                sanitize_spreadsheet_cell(rec.employee.employee_code),
                sanitize_spreadsheet_cell(rec.employee.full_name),
                sanitize_spreadsheet_cell(rec.recorded_department_name),
                rec.working_days,
                str(rec.payable_days),
                str(rec.overtime_hours),
                str(rec.gross_earnings),
                str(rec.statutory_deductions),
                str(rec.other_deductions),
                str(rec.net_pay),
                "Yes" if rec.is_paid else "No",
            ]
        )
    return buffer.getvalue()
