import uuid
from datetime import date, time
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.attendance.models import (
    AttendanceRecord,
    AttendanceStatus,
    ShiftAssignment,
    ShiftAssignmentStatus,
    ShiftDefinition,
)
from apps.audit.models import AuditEvent
from apps.hr.models import (
    Designation,
    DesignationCategory,
    Employee,
    EmployeeLeaveRecord,
    EmploymentType,
    LeaveRecordStatus,
    LeaveType,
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

from .models import (
    AccountingBatchStatus,
    CalculationMethod,
    ComponentType,
    DeductionAdvanceStatus,
    DeductionAdvanceType,
    EmployeeDeductionAdvance,
    EmployeePayrollProfile,
    PayrollAccountingBatch,
    PayrollEmployeeRecord,
    PayrollPayment,
    PayrollPeriod,
    PayrollPeriodStatus,
    PayrollRun,
    PayrollRunStatus,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureComponent,
    StatutoryConfiguration,
    StatutoryType,
)
from .services import _payroll_accounting_totals_by_hospital, approve_payroll_run


def test_payroll_accounting_totals_are_partitioned_by_hospital():
    first_hospital_id, second_hospital_id = uuid.uuid4(), uuid.uuid4()

    def record(hospital_id, gross, deductions, net_pay, employer):
        return SimpleNamespace(
            employee=SimpleNamespace(
                department=SimpleNamespace(hospital_id=hospital_id)
            ),
            gross_earnings=Decimal(gross),
            total_deductions=Decimal(deductions),
            net_pay=Decimal(net_pay),
            employer_contributions=Decimal(employer),
        )

    batches = _payroll_accounting_totals_by_hospital(
        [
            record(first_hospital_id, "100.00", "10.00", "90.00", "0.00"),
            record(second_hospital_id, "200.00", "20.00", "180.00", "0.00"),
        ]
    )

    assert {batch["hospital_id"] for batch in batches} == {
        first_hospital_id,
        second_hospital_id,
    }
    assert all(batch["total_debit"] == batch["total_credit"] for batch in batches)
    assert all(
        all(line["debit"] != line["credit"] for line in batch["journal_lines"])
        for batch in batches
    )


@pytest.mark.django_db
def test_payroll_approval_creates_one_accounting_batch_per_hospital():
    ctx = _create_prl_context()
    second_hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-PRL-SECOND",
        hospital_name="Second payroll hospital",
    )
    second_department = Department.objects.create(
        hospital=second_hospital,
        code="MED-PRL-SECOND",
        name="Second hospital medicine",
    )
    second_designation = Designation.objects.create(
        code="CON-PRL-SECOND",
        name="Second hospital consultant",
        department=second_department,
        category=DesignationCategory.MEDICAL,
    )
    second_employee = Employee.objects.create(
        employee_code="EMP-PRL-SECOND",
        first_name="Leena",
        last_name="Das",
        phone="9876543212",
        department=second_department,
        designation=second_designation,
        employment_type=ctx["emp_type_ft"],
        joining_date=date(2025, 1, 1),
    )
    period = PayrollPeriod.objects.create(
        code="2026-04-MULTI",
        name="April 2026 multi-hospital",
        period_year=2026,
        period_month=4,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
        status=PayrollPeriodStatus.UNDER_REVIEW,
    )
    run = PayrollRun.objects.create(
        run_number="PRL-MULTI-HOSPITAL",
        period=period,
        status=PayrollRunStatus.UNDER_REVIEW,
        prepared_by_id=ctx["maker"].id,
        submitted_by_id=ctx["maker"].id,
        employee_count=2,
        total_gross=Decimal("300.00"),
        total_deductions=Decimal("30.00"),
        total_net_pay=Decimal("270.00"),
        total_employer_contributions=Decimal("0.00"),
    )
    PayrollEmployeeRecord.objects.create(
        payroll_run=run,
        period=period,
        employee=ctx["emp1"],
        payslip_number="PS-PRL-MULTI-1",
        gross_earnings=Decimal("100.00"),
        total_deductions=Decimal("10.00"),
        net_pay=Decimal("90.00"),
    )
    PayrollEmployeeRecord.objects.create(
        payroll_run=run,
        period=period,
        employee=second_employee,
        payslip_number="PS-PRL-MULTI-2",
        gross_earnings=Decimal("200.00"),
        total_deductions=Decimal("20.00"),
        net_pay=Decimal("180.00"),
    )

    from apps.common.exceptions import NextCareApiError

    # A scoped period cannot silently emit another hospital's accounting batch.
    period.hospital = ctx["dept_med"].hospital
    period.save(update_fields=["hospital"])
    with pytest.raises(NextCareApiError) as denied:
        approve_payroll_run(payroll_run=run, actor_user=ctx["checker"])
    assert denied.value.code == "payroll_roster_changed"
    assert not PayrollAccountingBatch.objects.filter(payroll_run=run).exists()
    run.refresh_from_db()
    assert run.status == PayrollRunStatus.UNDER_REVIEW

    # Preserve the existing legacy multi-hospital partitioning case.
    period.hospital = None
    period.save(update_fields=["hospital"])
    approve_payroll_run(payroll_run=run, actor_user=ctx["checker"])

    batches = list(
        PayrollAccountingBatch.objects.filter(payroll_run=run).order_by("hospital_id")
    )
    assert len(batches) == 2
    assert {batch.hospital_id for batch in batches} == {
        ctx["dept_med"].hospital_id,
        second_hospital.id,
    }
    assert all(batch.total_debit == batch.total_credit for batch in batches)
    for batch in batches:
        lines = {line["mapping_key"]: line for line in batch.journal_lines}
        assert len(batch.journal_lines) == 3
        assert set(lines) == {"gross_expense", "salary_payable", "statutory_payable"}
        assert Decimal(lines["gross_expense"]["debit"]) == batch.total_debit
        assert Decimal(lines["statutory_payable"]["credit"]) == batch.total_debit / 10
        assert Decimal(lines["salary_payable"]["credit"]) == batch.total_debit * Decimal("0.9")


def _create_prl_context():
    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-PRL-TEST",
        hospital_name="Lakshmi Kishore Super Speciality Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_med = Department.objects.create(
        hospital=hospital, code="MED-PRL", name="General Medicine", is_clinical=True
    )
    desig_doc = Designation.objects.create(
        code="CON-PRL", name="Consultant", department=dept_med, category=DesignationCategory.MEDICAL
    )
    emp_type_ft = EmploymentType.objects.create(code="FT-PRL", name="Full-Time")

    hrms_ws = Workspace.objects.create(
        slug="hrms",
        portal_index=17,
        name="HRMS",
        audience="staff",
        accent_hex="#52638c",
        requires_grant=True,
    )
    self_ws = Workspace.objects.create(
        slug="staff_self_service",
        portal_index=18,
        name="Staff Self Service",
        audience="staff",
        accent_hex="#087f80",
        requires_grant=True,
    )

    prl_perms = {}
    for res, act in [
        ("master_data", PermissionAction.VIEW),
        ("master_data", PermissionAction.CONFIGURE),
        ("profile", PermissionAction.VIEW),
        ("profile", PermissionAction.CREATE),
        ("compensation", PermissionAction.VIEW),
        ("compensation", PermissionAction.UPDATE),
        ("payroll_run", PermissionAction.VIEW),
        ("payroll_run", PermissionAction.CREATE),
        ("payroll_run", PermissionAction.UPDATE),
        ("payroll_run", PermissionAction.APPROVE),
        ("payroll_run", PermissionAction.REJECT),
        ("payslip", PermissionAction.VIEW),
        ("payment", PermissionAction.VIEW),
        ("payment", PermissionAction.CREATE),
        ("report", PermissionAction.VIEW),
    ]:
        prl_perms[(res, act)] = Permission.objects.create(
            module_code="FR-PRL", resource_code=res, action=act
        )

    maker_role = Role.objects.create(code="PRL-MAKER", name="Payroll Preparer")
    checker_role = Role.objects.create(code="PRL-CHECKER", name="Payroll Approver")
    staff_role = Role.objects.create(code="PRL-STAFF", name="Staff Self Payslip")

    for res, act in prl_perms:
        if act in {PermissionAction.APPROVE, PermissionAction.REJECT}:
            RolePermission.objects.create(
                role=checker_role, permission=prl_perms[(res, act)], scope_type=ScopeType.HOSPITAL
            )
        else:
            RolePermission.objects.create(
                role=maker_role, permission=prl_perms[(res, act)], scope_type=ScopeType.HOSPITAL
            )
            RolePermission.objects.create(
                role=checker_role, permission=prl_perms[(res, act)], scope_type=ScopeType.HOSPITAL
            )

    RolePermission.objects.create(
        role=staff_role,
        permission=prl_perms[("payslip", PermissionAction.VIEW)],
        scope_type=ScopeType.HOSPITAL,
    )

    maker = User.objects.create_user(
        username="prl_maker",
        email="maker@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    checker = User.objects.create_user(
        username="prl_checker",
        email="checker@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    emp1_user = User.objects.create_user(
        username="emp1_user",
        email="emp1@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    emp2_user = User.objects.create_user(
        username="emp2_user",
        email="emp2@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    now = timezone.now()
    maker_ur = UserRole.objects.create(
        user=maker, role=maker_role, valid_from=now, assigned_by=maker
    )
    checker_ur = UserRole.objects.create(
        user=checker, role=checker_role, valid_from=now, assigned_by=maker
    )
    emp1_ur = UserRole.objects.create(
        user=emp1_user, role=staff_role, valid_from=now, assigned_by=maker
    )
    emp2_ur = UserRole.objects.create(
        user=emp2_user, role=staff_role, valid_from=now, assigned_by=maker
    )

    WorkspaceGrant.objects.create(
        user_role=maker_ur, workspace=hrms_ws, valid_from=now, approved_by=maker
    )
    WorkspaceGrant.objects.create(
        user_role=checker_ur, workspace=hrms_ws, valid_from=now, approved_by=maker
    )
    WorkspaceGrant.objects.create(
        user_role=emp1_ur, workspace=self_ws, valid_from=now, approved_by=maker
    )
    WorkspaceGrant.objects.create(
        user_role=emp2_ur, workspace=self_ws, valid_from=now, approved_by=maker
    )

    emp1 = Employee.objects.create(
        employee_code="EMP-PRL-001",
        user=emp1_user,
        first_name="Asha",
        last_name="Rao",
        phone="9876543210",
        department=dept_med,
        designation=desig_doc,
        employment_type=emp_type_ft,
        joining_date=date(2025, 1, 1),
    )
    emp2 = Employee.objects.create(
        employee_code="EMP-PRL-002",
        user=emp2_user,
        first_name="Vikram",
        last_name="Nair",
        phone="9876543211",
        department=dept_med,
        designation=desig_doc,
        employment_type=emp_type_ft,
        joining_date=date(2025, 1, 1),
    )

    return {
        "dept_med": dept_med,
        "desig_doc": desig_doc,
        "emp_type_ft": emp_type_ft,
        "maker": maker,
        "checker": checker,
        "emp1_user": emp1_user,
        "emp2_user": emp2_user,
        "emp1": emp1,
        "emp2": emp2,
    }


def _login_client(username: str, workspace: str = "hrms") -> APIClient:
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "StrongPass123!", "workspace_slug": workspace},
        format="json",
    )
    assert resp.status_code == 200, resp.data
    client.credentials(HTTP_X_ACTIVE_WORKSPACE=workspace)
    return client


@pytest.mark.django_db
def test_prl_end_to_end_calculation_maker_checker_payment_and_pdf():
    ctx = _create_prl_context()
    maker_client = _login_client("prl_maker", "hrms")
    checker_client = _login_client("prl_checker", "hrms")

    # 1. Configure components, structure, and statutory parameters
    basic = SalaryComponent.objects.create(
        code="BASIC",
        name="Basic Salary",
        component_type=ComponentType.EARNING,
        calculation_method=CalculationMethod.FIXED,
        is_prorated=True,
    )
    hra = SalaryComponent.objects.create(
        code="HRA",
        name="House Rent Allowance",
        component_type=ComponentType.EARNING,
        calculation_method=CalculationMethod.PERCENT_OF_BASIC,
        default_value=Decimal("40.00"),
    )
    ot = SalaryComponent.objects.create(
        code="OT",
        name="Overtime Pay",
        component_type=ComponentType.EARNING,
        calculation_method=CalculationMethod.PER_HOUR_OVERTIME,
        default_value=Decimal("500.00"),
    )
    night_allow = SalaryComponent.objects.create(
        code="NIGHT",
        name="Night Duty Allowance",
        component_type=ComponentType.EARNING,
        calculation_method=CalculationMethod.PER_SHIFT_NIGHT,
        default_value=Decimal("400.00"),
    )

    structure = SalaryStructure.objects.create(
        code="STR-DOC-01",
        name="Medical Consultant Structure",
        designation=ctx["desig_doc"],
        employment_type=ctx["emp_type_ft"],
        effective_from=date(2026, 1, 1),
    )
    SalaryStructureComponent.objects.create(
        structure=structure, component=basic, calculation_method=CalculationMethod.FIXED, value=Decimal("0.00"), display_order=1
    )
    SalaryStructureComponent.objects.create(
        structure=structure, component=hra, calculation_method=CalculationMethod.PERCENT_OF_BASIC, value=Decimal("40.00"), display_order=2
    )
    SalaryStructureComponent.objects.create(
        structure=structure, component=ot, calculation_method=CalculationMethod.PER_HOUR_OVERTIME, value=Decimal("500.00"), display_order=3
    )
    SalaryStructureComponent.objects.create(
        structure=structure, component=night_allow, calculation_method=CalculationMethod.PER_SHIFT_NIGHT, value=Decimal("400.00"), display_order=4
    )

    StatutoryConfiguration.objects.create(
        code="PF-2026",
        name="Provident Fund 12%",
        statutory_type=StatutoryType.PF,
        employee_rate_percent=Decimal("12.00"),
        employer_rate_percent=Decimal("12.00"),
        wage_ceiling=Decimal("15000.00"),
        effective_from=date(2026, 1, 1),
    )
    StatutoryConfiguration.objects.create(
        code="PT-KA-2026",
        name="Professional Tax",
        statutory_type=StatutoryType.PT,
        flat_monthly_amount=Decimal("200.00"),
        applies_above_gross=Decimal("15000.00"),
        effective_from=date(2026, 1, 1),
    )

    # 2. Create payroll profiles & assign compensation
    EmployeePayrollProfile.objects.create(
        employee=ctx["emp1"],
        payroll_code="PRL-001",
        pf_applicable=True,
        pt_applicable=True,
        overtime_hourly_rate=Decimal("500.00"),
        night_shift_allowance_rate=Decimal("400.00"),
    )
    resp = maker_client.post(
        "/api/v1/payroll/compensations/",
        {
            "employee_id": str(ctx["emp1"].id),
            "salary_structure_id": str(structure.id),
            "base_monthly_salary": "50000.00",
            "effective_from": "2026-03-01",
            "revision_reason": "Initial appointment",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.data

    # Active staff advance of 5000 with 1000 monthly recovery
    adv = EmployeeDeductionAdvance.objects.create(
        employee=ctx["emp1"],
        reference_code="ADV-001",
        deduction_type=DeductionAdvanceType.SALARY_ADVANCE,
        description="Emergency Advance",
        total_amount=Decimal("5000.00"),
        monthly_installment=Decimal("1000.00"),
        start_date=date(2026, 3, 1),
    )

    # 3. Attendance & night shift integration from FR-ATT
    night_shift = ShiftDefinition.objects.create(
        code="NIGHT-1",
        name="Night Shift",
        start_time=time(20, 0),
        end_time=time(8, 0),
        is_overnight=True,
    )
    ShiftAssignment.objects.create(
        employee=ctx["emp1"],
        shift=night_shift,
        department=ctx["dept_med"],
        effective_from=date(2026, 3, 5),
        effective_to=date(2026, 3, 5),
        status=ShiftAssignmentStatus.ACTIVE,
    )
    AttendanceRecord.objects.create(
        employee=ctx["emp1"],
        department=ctx["dept_med"],
        attendance_date=date(2026, 3, 5),
        status=AttendanceStatus.PRESENT,
        worked_minutes=480,
        overtime_minutes=120,  # 2 hours OT -> 1000.00
    )

    # 4. Create period & run, calculate, submit
    period = PayrollPeriod.objects.create(
        hospital=ctx["emp1"].department.hospital,
        code="2026-03",
        name="March 2026",
        period_year=2026,
        period_month=3,
        start_date=date(2026, 3, 1),
        end_date=date(2026, 3, 31),
        standard_working_days=1,
    )
    run_resp = maker_client.post(
        "/api/v1/payroll/runs/",
        {"period_id": str(period.id), "notes": "March regular payroll"},
        format="json",
    )
    assert run_resp.status_code == 201, run_resp.data
    run_id = run_resp.data["data"]["id"]

    # Duplicate regular run blocked
    dup_run = maker_client.post(
        "/api/v1/payroll/runs/",
        {"period_id": str(period.id)},
        format="json",
    )
    assert dup_run.status_code == 409

    calc_resp = maker_client.post(f"/api/v1/payroll/runs/{run_id}/calculate/", {}, format="json")
    assert calc_resp.status_code == 200, calc_resp.data
    assert calc_resp.data["data"]["status"] == PayrollRunStatus.CALCULATED
    assert calc_resp.data["data"]["employee_count"] == 1

    rec = PayrollEmployeeRecord.objects.get(payroll_run_id=run_id, employee=ctx["emp1"])
    # Basic 50000 + HRA 20000 + OT 1000 + Night 400 = 71400.00
    assert rec.gross_earnings == Decimal("71400.00")
    # PF = 12% of 15000 ceiling = 1800.00; PT = 200.00; Advance = 1000.00 => Total deductions = 3000.00
    assert rec.statutory_deductions == Decimal("2000.00")
    assert rec.other_deductions == Decimal("1000.00")
    assert rec.net_pay == Decimal("68400.00")

    submit_resp = maker_client.post(f"/api/v1/payroll/runs/{run_id}/submit/", {}, format="json")
    assert submit_resp.status_code == 200, submit_resp.data

    from types import SimpleNamespace

    from apps.reporting.services import build_payroll_summary_report

    def payroll_summary():
        return build_payroll_summary_report(
            SimpleNamespace(hospital=rec.employee.department.hospital),
            department=rec.employee.department,
            start_date=period.start_date,
            end_date=period.end_date,
            start_dt=timezone.now() - timezone.timedelta(days=1),
            end_dt=timezone.now() + timezone.timedelta(days=1),
        )["payroll_register"]

    assert payroll_summary()["employee_record_count"] == 0

    # 5. Maker-checker: maker cannot approve own run (403)
    self_app = maker_client.post(f"/api/v1/payroll/runs/{run_id}/approve/", {}, format="json")
    assert self_app.status_code == 403

    # Checker approves
    app_resp = checker_client.post(f"/api/v1/payroll/runs/{run_id}/approve/", {}, format="json")
    assert app_resp.status_code == 200, app_resp.data
    assert app_resp.data["data"]["status"] == PayrollRunStatus.APPROVED

    register = payroll_summary()
    assert register["employee_record_count"] == 1
    assert Decimal(str(register["net_payable_inr"])) == rec.net_pay

    adv.refresh_from_db()
    assert adv.recovered_amount == Decimal("1000.00")
    assert adv.status == DeductionAdvanceStatus.ACTIVE

    batch = PayrollAccountingBatch.objects.get(payroll_run_id=run_id)
    assert batch.hospital_id == ctx["dept_med"].hospital_id
    assert batch.status == AccountingBatchStatus.READY_FOR_POSTING
    assert batch.total_debit == batch.total_credit
    assert {line["mapping_key"] for line in batch.journal_lines} == {
        "gross_expense",
        "employer_contribution_expense",
        "salary_payable",
        "statutory_payable",
    }
    assert all("account_code" not in line for line in batch.journal_lines)

    # Exercise the actual attendance-derived batch, including both statutory components.
    from apps.finance.models import (
        AccountType,
        FinanceAccount,
        FinancialPeriod,
        JournalEntry,
    )
    from apps.finance.services import post_payroll_accounting_batch
    from apps.finance.tests import _synthetic_posting_mapping

    site = batch.hospital
    FinancialPeriod.objects.create(
        hospital=site, name="Test March", starts_on=period.start_date, ends_on=period.end_date,
    )
    expense = FinanceAccount.objects.create(
        hospital=site, code="TEST-PRL-D", name="Synthetic expense", account_type=AccountType.EXPENSE,
    )
    liability = FinanceAccount.objects.create(
        hospital=site, code="TEST-PRL-C", name="Synthetic payable", account_type=AccountType.LIABILITY,
    )
    for line in batch.journal_lines:
        _synthetic_posting_mapping(
            hospital=site, source_system="FR-PRL", component=line["mapping_key"],
            debit_account=expense, credit_account=liability,
        )
    posting = {"hospital_id": site.pk, "batch_id": batch.pk, "actor": ctx["checker"], "request": None}
    entry = post_payroll_accounting_batch(**posting)
    assert entry.total_debit == entry.total_credit == batch.total_debit
    assert post_payroll_accounting_batch(**posting).pk == entry.pk
    assert JournalEntry.objects.filter(
        hospital=site, source_system="FR-PRL", source_reference=batch.batch_reference, status="posted",
    ).count() == 1
    batch.refresh_from_db()
    assert batch.status == AccountingBatchStatus.POSTED

    # 6. Payment & duplicate-payment prevention
    pay_resp = checker_client.post(
        "/api/v1/payroll/payments/",
        {"payroll_record_id": str(rec.id), "transaction_reference": "UTR123456"},
        format="json",
    )
    assert pay_resp.status_code == 201, pay_resp.data
    from datetime import datetime, timedelta

    from apps.reporting.services import (
        build_attendance_summary_report,
        build_hr_summary_report,
    )

    def report_window(start, end):
        return {
            "actor": SimpleNamespace(hospital=site), "department": ctx["dept_med"],
            "start_date": start, "end_date": end,
            "start_dt": timezone.make_aware(datetime.combine(start, time.min)),
            "end_dt": timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min)),
        }

    march = report_window(period.start_date, period.end_date)
    assert build_hr_summary_report(**march)["headcount"]["total_employees"] >= 1
    assert build_attendance_summary_report(**march)["attendance"]["total_records"] == 1
    assert build_payroll_summary_report(**march)["payroll_register"]["net_payable_inr"] == str(rec.net_pay)
    payment = PayrollPayment.objects.get(payroll_record=rec)
    paid = report_window(payment.payment_date, payment.payment_date)
    disbursed = build_payroll_summary_report(**paid)["disbursements"]
    assert disbursed["payment_count"] == 1
    assert disbursed["total_disbursed_inr"] == str(payment.amount)
    previous = payment.payment_date - timedelta(days=1)
    assert build_payroll_summary_report(**report_window(previous, previous))["disbursements"]["payment_count"] == 0
    dup_pay = checker_client.post(
        "/api/v1/payroll/payments/",
        {"payroll_record_id": str(rec.id)},
        format="json",
    )
    assert dup_pay.status_code == 409

    # A later same-hospital move must not relabel the approved payroll.
    moved = Department.objects.create(hospital=ctx["dept_med"].hospital, code="PRL-MOVED", name="Moved unit")
    Employee.objects.filter(pk=rec.employee_id).update(department=moved)
    records = checker_client.get("/api/v1/payroll/records/").json()["data"]
    assert next(r for r in records if r["id"] == str(rec.id))["department_name"] == "General Medicine"

    # 7. PDF Payslip & CSV register export
    pdf_resp = checker_client.get(f"/api/v1/payroll/records/{rec.id}/payslip.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp["Content-Type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")

    csv_resp = checker_client.get(f"/api/v1/payroll/runs/{run_id}/register.csv")
    assert csv_resp.status_code == 200
    assert "EMP-PRL-001" in csv_resp.content.decode("utf-8")
    assert b"General Medicine" in csv_resp.content and b"Moved unit" not in csv_resp.content

    # 8. Hard delete protection & audit events
    with pytest.raises(PermissionError):
        rec.delete()
    with pytest.raises(PermissionError):
        PayrollRun.objects.get(pk=run_id).delete()
    with pytest.raises(PermissionError):
        PayrollPayment.objects.get(payroll_record=rec).delete()

    assert AuditEvent.objects.filter(
        module_code="FR-PRL", action="PAYROLL_RUN_APPROVED"
    ).exists()


@pytest.mark.django_db
def test_prl_blocks_unapproved_leave_and_enforces_self_payslip_isolation():
    ctx = _create_prl_context()
    maker_client = _login_client("prl_maker", "hrms")
    emp1_client = _login_client("emp1_user", "staff_self_service")
    emp2_client = _login_client("emp2_user", "staff_self_service")

    EmployeePayrollProfile.objects.create(employee=ctx["emp1"], payroll_code="PRL-001")
    structure = SalaryStructure.objects.create(
        code="STR-GEN", name="General", effective_from=date(2026, 1, 1)
    )
    maker_client.post(
        "/api/v1/payroll/compensations/",
        {
            "employee_id": str(ctx["emp1"].id),
            "salary_structure_id": str(structure.id),
            "base_monthly_salary": "30000.00",
            "effective_from": "2026-04-01",
        },
        format="json",
    )

    # Unapproved leave record in FR-HR must block submission
    EmployeeLeaveRecord.objects.create(
        employee=ctx["emp1"],
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 4, 10),
        end_date=date(2026, 4, 10),
        days_count=Decimal("1.0"),
        status=LeaveRecordStatus.RECORDED,
    )
    period = PayrollPeriod.objects.create(
        hospital=ctx["emp1"].department.hospital,
        code="2026-04",
        name="April 2026",
        period_year=2026,
        period_month=4,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
        standard_working_days=30,
    )
    run_id = maker_client.post(
        "/api/v1/payroll/runs/", {"period_id": str(period.id)}, format="json"
    ).data["data"]["id"]

    maker_client.post(f"/api/v1/payroll/runs/{run_id}/calculate/", {}, format="json")
    rec = PayrollEmployeeRecord.objects.get(payroll_run_id=run_id, employee=ctx["emp1"])
    assert rec.has_blocking_flags is True

    # Submit blocked due to unapproved leave
    sub_resp = maker_client.post(f"/api/v1/payroll/runs/{run_id}/submit/", {}, format="json")
    assert sub_resp.status_code == 400

    # Employee 1 can download own payslip; Employee 2 is denied (403)
    own_pdf = emp1_client.get(f"/api/v1/payroll/records/{rec.id}/payslip.pdf")
    assert own_pdf.status_code == 200
    other_pdf = emp2_client.get(f"/api/v1/payroll/records/{rec.id}/payslip.pdf")
    assert other_pdf.status_code == 403



@pytest.mark.django_db
def test_payroll_records_payslip_payments_and_register_are_hospital_scoped():
    """PRL-006/010/011/013: Payroll records, payslips, payments & register must enforce hospital isolation."""
    ctx = _create_prl_context()
    maker_client = _login_client("prl_maker", "hrms")
    EmployeePayrollProfile.objects.create(employee=ctx["emp1"], payroll_code="PRL-001")
    structure = SalaryStructure.objects.create(
        code="STR-GEN", name="General", effective_from=date(2026, 1, 1)
    )
    compensation = maker_client.post(
        "/api/v1/payroll/compensations/",
        {
            "employee_id": str(ctx["emp1"].id),
            "salary_structure_id": str(structure.id),
            "base_monthly_salary": "30000.00",
            "effective_from": "2026-04-01",
        },
        format="json",
    )

    assert compensation.status_code == 201, compensation.data
    period = PayrollPeriod.objects.create(
        hospital=ctx["emp1"].department.hospital,
        code=f"2026-05-{uuid.uuid4().hex[:4]}",
        name="May 2026",
        period_year=2026,
        period_month=5,
        start_date=date(2026, 5, 1),
        end_date=date(2026, 5, 31),
        standard_working_days=31,
    )
    run_id = maker_client.post(
        "/api/v1/payroll/runs/", {"period_id": str(period.id)}, format="json"
    ).data["data"]["id"]
    maker_client.post(f"/api/v1/payroll/runs/{run_id}/calculate/", {}, format="json")
    rec = PayrollEmployeeRecord.objects.filter(payroll_run_id=run_id).first()
    assert rec is not None

    UserRole.objects.filter(user=ctx["maker"], role__code="PRL-MAKER").update(department=ctx["dept_med"])
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"PRL-H-{uuid.uuid4().hex[:6]}",
        hospital_name="Foreign Payroll Hospital",
    )
    other_dept = Department.objects.create(
        hospital=other_hospital,
        code=f"PRL-D-{uuid.uuid4().hex[:6]}",
        name="Foreign Dept",
    )
    other_user = User.objects.create_user(
        username=f"prl_foreign_{uuid.uuid4().hex[:6]}",
        email="foreign@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    maker_role = Role.objects.get(code="PRL-MAKER")
    hrms_ws = Workspace.objects.get(slug="hrms")
    ur = UserRole.objects.create(
        user=other_user,
        role=maker_role,
        department=other_dept,
        valid_from=timezone.now(),
        assigned_by=other_user,
    )
    WorkspaceGrant.objects.create(
        user_role=ur,
        workspace=hrms_ws,
        valid_from=timezone.now(),
        approved_by=other_user,
    )
    foreign_client = _login_client(other_user.username, "hrms")
    profiles = "/api/v1/payroll/profiles/"
    profile = EmployeePayrollProfile.objects.get(employee=ctx["emp1"])
    assert maker_client.get(profiles, {"search": profile.payroll_code}).status_code == 200
    assert maker_client.get(f"{profiles}{profile.pk}/").status_code == 200
    assert foreign_client.get(f"{profiles}{profile.pk}/").status_code == 404
    assert foreign_client.get(profiles).data["data"] == []
    rejected = foreign_client.post(
        profiles, {"employee": str(ctx["emp2"].pk), "payroll_code": "FOREIGN"}, format="json"
    )
    assert rejected.status_code == 400 and not EmployeePayrollProfile.objects.filter(payroll_code="FOREIGN").exists()
    assert foreign_client.get("/api/v1/payroll/records/").json()["data"] == []
    assert foreign_client.get(f"/api/v1/payroll/records/{rec.id}/payslip.pdf").status_code == 404
    assert foreign_client.get("/api/v1/payroll/payments/").json()["data"] == []
    assert foreign_client.get(f"/api/v1/payroll/runs/{run_id}/register.csv").status_code == 404

    assert foreign_client.get("/api/v1/payroll/compensations/").data["data"] == []
    assert foreign_client.get("/api/v1/payroll/runs/").data["data"] == []
    assert foreign_client.get("/api/v1/payroll/periods/").data["data"] == []
    assert foreign_client.get("/api/v1/payroll/overview/").data["data"]["latest_run"] is None
    assert foreign_client.post(f"/api/v1/payroll/runs/{run_id}/calculate/", {}, format="json").status_code == 404
    assert foreign_client.post("/api/v1/payroll/runs/", {"period_id": str(period.pk)}, format="json").status_code == 400
