from datetime import date, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile, SystemConfiguration
from apps.audit.models import AuditEvent
from apps.hr.models import (
    Designation,
    DesignationCategory,
    Employee,
    EmployeeLeaveRecord,
    EmploymentType,
    LeaveRecordStatus,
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
    AttendanceRecord,
    AttendanceStatus,
    CorrectionStatus,
    GeofenceStatus,
    ShiftAssignment,
    ShiftAssignmentStatus,
)


def _create_att_context():
    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-ATT-TEST",
        hospital_name="Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_opd = Department.objects.create(
        hospital=hospital, code="OPD-ATT", name="General Medicine", is_clinical=True
    )
    dept_adm = Department.objects.create(
        hospital=hospital, code="ADM-ATT", name="Administration", is_clinical=False
    )
    desig = Designation.objects.create(
        code="CON-ATT", name="Consultant", department=dept_opd, category=DesignationCategory.MEDICAL
    )
    emp_type = EmploymentType.objects.create(code="FT-ATT", name="Full-Time")

    hrms_ws = Workspace.objects.create(
        slug="hrms",
        portal_index=17,
        name="HRMS",
        audience="staff",
        accent_hex="#52638c",
        requires_grant=True,
    )
    doc_ws = Workspace.objects.create(
        slug="doctor",
        portal_index=3,
        name="Doctor",
        audience="staff",
        accent_hex="#087f80",
        requires_grant=True,
    )
    rec_ws = Workspace.objects.create(
        slug="reception",
        portal_index=2,
        name="Reception",
        audience="staff",
        accent_hex="#087f80",
        requires_grant=True,
    )

    hr_role = Role.objects.create(code="R-12", name="HR Manager", is_system_role=True)
    approver_role = Role.objects.create(code="R-02", name="Medical Director", is_system_role=True)
    rec_role = Role.objects.create(code="R-05", name="Receptionist", is_system_role=True)

    att_perms = [
        ("FR-ATT", "attendance", PermissionAction.VIEW),
        ("FR-ATT", "attendance", PermissionAction.CREATE),
        ("FR-ATT", "attendance", PermissionAction.UPDATE),
        ("FR-ATT", "attendance", PermissionAction.APPROVE),
        ("FR-ATT", "shift", PermissionAction.VIEW),
        ("FR-ATT", "shift", PermissionAction.CONFIGURE),
        ("FR-ATT", "shift_assignment", PermissionAction.VIEW),
        ("FR-ATT", "shift_assignment", PermissionAction.CREATE),
        ("FR-ATT", "shift_assignment", PermissionAction.CANCEL),
        ("FR-ATT", "report", PermissionAction.VIEW),
        ("FR-HR", "leave_record", PermissionAction.VIEW),
        ("FR-HR", "leave_record", PermissionAction.CREATE),
        ("FR-HR", "leave_record", PermissionAction.APPROVE),
    ]
    for mod, res, act in att_perms:
        p, _ = Permission.objects.get_or_create(
            module_code=mod, resource_code=res, action=act
        )
        RolePermission.objects.get_or_create(
            role=hr_role, permission=p, scope_type=ScopeType.HOSPITAL
        )

    now = timezone.now()
    hr_user = User.objects.create_user(
        username="att.hr.test",
        password="NextCareDev!2026",
        first_name="HR",
        last_name="Manager",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    hr_ur = UserRole.objects.create(
        user=hr_user,
        role=hr_role,
        department=dept_adm,
        valid_from=now,
        assigned_by=hr_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=hr_ur, workspace=hrms_ws, valid_from=now, approved_by=hr_user
    )

    checker_user = User.objects.create_user(
        username="att.checker.test",
        password="NextCareDev!2026",
        first_name="HR",
        last_name="Manager",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    checker_ur = UserRole.objects.create(
        user=checker_user,
        role=hr_role,
        department=dept_adm,
        valid_from=now,
        assigned_by=hr_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=checker_ur, workspace=hrms_ws, valid_from=now, approved_by=hr_user
    )

    approver_user = User.objects.create_user(
        username="att.director.test",
        password="NextCareDev!2026",
        first_name="Medical",
        last_name="Director",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    app_ur = UserRole.objects.create(
        user=approver_user,
        role=approver_role,
        department=dept_opd,
        valid_from=now,
        assigned_by=hr_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=app_ur, workspace=doc_ws, valid_from=now, approved_by=hr_user
    )

    rec_user = User.objects.create_user(
        username="att.rec.test",
        password="NextCareDev!2026",
        first_name="Rec",
        last_name="User",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    rec_ur = UserRole.objects.create(
        user=rec_user,
        role=rec_role,
        department=dept_adm,
        valid_from=now,
        assigned_by=hr_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=rec_ur, workspace=rec_ws, valid_from=now, approved_by=hr_user
    )

    emp = Employee.objects.create(
        employee_code="EMP-ATT-001",
        first_name="Arjun",
        last_name="Menon",
        phone="9876500001",
        department=dept_opd,
        designation=desig,
        employment_type=emp_type,
        joining_date=date(2026, 1, 1),
    )

    inactive_emp = Employee.objects.create(
        employee_code="EMP-ATT-002",
        first_name="Former",
        last_name="Staff",
        phone="9876500002",
        department=dept_opd,
        designation=desig,
        employment_type=emp_type,
        joining_date=date(2025, 1, 1),
        separation_date=date(2026, 1, 10),
        is_active=False,
    )

    return {
        "dept_opd": dept_opd,
        "dept_adm": dept_adm,
        "emp": emp,
        "inactive_emp": inactive_emp,
        "hr_user": hr_user,
        "approver_user": approver_user,
    }


def _login_client(username: str, workspace_slug: str) -> APIClient:
    client = APIClient()
    res = client.post(
        "/api/v1/auth/login/",
        {
            "username": username,
            "password": "NextCareDev!2026",
            "workspace_slug": workspace_slug,
        },
        format="json",
    )
    assert res.status_code == 200, res.content
    return client


@pytest.mark.django_db
def test_att_shift_lifecycle_conflict_and_permissions():
    ctx = _create_att_context()
    hr_client = _login_client("att.hr.test", "hrms")
    rec_client = _login_client("att.rec.test", "reception")

    # Unauthenticated & wrong workspace blocked
    assert APIClient().get("/api/v1/attendance/shifts/").status_code in (401, 403)
    assert rec_client.get("/api/v1/attendance/shifts/").status_code == 403

    # Invalid non-overnight shift timing rejected
    bad_shift = hr_client.post(
        "/api/v1/attendance/shifts/",
        {
            "code": "BAD",
            "name": "Bad Shift",
            "start_time": "14:00:00",
            "end_time": "09:00:00",
            "is_overnight": False,
            "standard_hours": "8.00",
        },
        format="json",
    )
    assert bad_shift.status_code == 400

    # Create morning & night (overnight) shifts
    s1 = hr_client.post(
        "/api/v1/attendance/shifts/",
        {
            "code": "MORNING",
            "name": "Morning Shift",
            "start_time": "08:00:00",
            "end_time": "16:00:00",
            "is_overnight": False,
            "standard_hours": "8.00",
        },
        format="json",
    )
    assert s1.status_code == 201
    s1_id = s1.json()["data"]["id"]

    s2 = hr_client.post(
        "/api/v1/attendance/shifts/",
        {
            "code": "NIGHT",
            "name": "Night Shift",
            "start_time": "20:00:00",
            "end_time": "08:00:00",
            "is_overnight": True,
            "standard_hours": "12.00",
        },
        format="json",
    )
    assert s2.status_code == 201
    s2_id = s2.json()["data"]["id"]

    # Inactive employee assignment rejected
    bad_assign = hr_client.post(
        "/api/v1/attendance/shift-assignments/",
        {
            "employee": str(ctx["inactive_emp"].id),
            "shift": s1_id,
            "effective_from": "2026-12-01",
        },
        format="json",
    )
    assert bad_assign.status_code == 400

    # Assign morning shift
    a1 = hr_client.post(
        "/api/v1/attendance/shift-assignments/",
        {
            "employee": str(ctx["emp"].id),
            "shift": s1_id,
            "effective_from": "2026-12-01",
            "roster_role": "DOCTOR",
        },
        format="json",
    )
    assert a1.status_code == 201
    a1_id = a1.json()["data"]["id"]

    # Overlapping assignment blocked when reassign_existing=False
    conflict = hr_client.post(
        "/api/v1/attendance/shift-assignments/",
        {
            "employee": str(ctx["emp"].id),
            "shift": s2_id,
            "effective_from": "2026-12-05",
            "reassign_existing": False,
        },
        format="json",
    )
    assert conflict.status_code == 400

    # Reassign succeeds and marks prior assignment REASSIGNED
    a2 = hr_client.post(
        "/api/v1/attendance/shift-assignments/",
        {
            "employee": str(ctx["emp"].id),
            "shift": s2_id,
            "effective_from": "2026-12-05",
            "reassign_existing": True,
        },
        format="json",
    )
    assert a2.status_code == 201
    assert ShiftAssignment.objects.get(id=a1_id).status == ShiftAssignmentStatus.REASSIGNED

    # Hard delete blocked
    with pytest.raises(PermissionError):
        ShiftAssignment.objects.get(id=a1_id).delete()


@pytest.mark.django_db
def test_att_geofence_checkin_checkout_duplicate_and_corrections():
    ctx = _create_att_context()
    hr_client = _login_client("att.hr.test", "hrms")
    approver_client = _login_client("att.director.test", "doctor")

    # Configure hospital geofence (LKSH Kurnool coords)
    SystemConfiguration.objects.create(
        config_key="attendance.geofence",
        config_value={
            "enabled": True,
            "latitude": 15.8281,
            "longitude": 78.0373,
            "radius_meters": 200,
        },
        effective_from=timezone.now() - timedelta(days=1),
        is_active=True,
    )

    # Outside radius without allow_exception fails
    far_resp = hr_client.post(
        "/api/v1/attendance/records/check-in/",
        {
            "employee": str(ctx["emp"].id),
            "latitude": 15.9000,
            "longitude": 78.1000,
        },
        format="json",
    )
    assert far_resp.status_code == 400

    # Within radius succeeds
    ok_checkin = hr_client.post(
        "/api/v1/attendance/records/check-in/",
        {
            "employee": str(ctx["emp"].id),
            "latitude": 15.8282,
            "longitude": 78.0374,
        },
        format="json",
    )
    assert ok_checkin.status_code == 201
    rec_id = ok_checkin.json()["data"]["id"]
    assert ok_checkin.json()["data"]["geofence_status"] == GeofenceStatus.VERIFIED

    # Duplicate check-in on same day rejected
    dup_checkin = hr_client.post(
        "/api/v1/attendance/records/check-in/",
        {
            "employee": str(ctx["emp"].id),
            "latitude": 15.8282,
            "longitude": 78.0374,
        },
        format="json",
    )
    assert dup_checkin.status_code == 400

    # Check-out computes worked_minutes
    co_resp = hr_client.post(f"/api/v1/attendance/records/{rec_id}/check-out/", {}, format="json")
    assert co_resp.status_code == 200
    assert co_resp.json()["data"]["check_out_at"] is not None

    # Request correction by HR user
    corr_req = hr_client.post(
        f"/api/v1/attendance/records/{rec_id}/request-correction/",
        {"requested_status": AttendanceStatus.ON_DUTY, "reason": "External camp duty"},
        format="json",
    )
    assert corr_req.status_code == 201
    corr_id = corr_req.json()["data"]["id"]

    # Self-approval blocked
    self_approve = hr_client.post(
        f"/api/v1/attendance/corrections/{corr_id}/review/",
        {"status": CorrectionStatus.APPROVED},
        format="json",
    )
    assert self_approve.status_code == 403

    # Reviewer (different user with permission? approver_client only has leave perms -> 403)
    no_perm = approver_client.post(
        f"/api/v1/attendance/corrections/{corr_id}/review/",
        {"status": CorrectionStatus.APPROVED},
        format="json",
    )
    assert no_perm.status_code == 403

    # Hard delete attendance record blocked
    with pytest.raises(PermissionError):
        AttendanceRecord.objects.get(id=rec_id).delete()

    assert AuditEvent.objects.filter(module_code="FR-ATT").exists()


@pytest.mark.django_db
def test_attendance_respects_hr_leave_and_reports_approved_records():
    ctx = _create_att_context()
    hr_client = _login_client("att.hr.test", "hrms")

    leave_url = f"/api/v1/hr/employees/{ctx['emp'].id}/leave-records/"
    pending_leave = hr_client.post(
        leave_url,
        {
            "leave_type": "casual",
            "start_date": "2026-12-18",
            "end_date": "2026-12-18",
            "days_count": "1.0",
            "status": LeaveRecordStatus.RECORDED,
            "reason": "Pending approval",
        },
        format="json",
    )
    assert pending_leave.status_code == 201
    assert not AttendanceRecord.objects.filter(
        employee=ctx["emp"], attendance_date=date(2026, 12, 18)
    ).exists()

    payload = {
            "leave_type": "casual",
            "start_date": "2026-12-20",
            "end_date": "2026-12-21",
            "days_count": "2.0",
            "status": LeaveRecordStatus.APPROVED,
            "reason": "Conference leave",
    }
    assert hr_client.post(leave_url, payload, format="json").status_code == 400
    payload["status"] = LeaveRecordStatus.RECORDED
    approved_leave = hr_client.post(leave_url, payload, format="json")
    assert approved_leave.status_code == 201
    decision = f"/api/v1/hr/leave-records/{approved_leave.json()['data']['id']}/approve/"
    assert hr_client.post(decision, {}, format="json").status_code == 403
    checker = _login_client("att.checker.test", "hrms")
    response = checker.post(decision, {}, format="json")
    assert response.status_code == 200, response.content
    assert EmployeeLeaveRecord.objects.filter(
        id=approved_leave.json()["data"]["id"], status=LeaveRecordStatus.APPROVED
    ).exists()

    invalid_on_leave = hr_client.post(
        "/api/v1/attendance/records/",
        {
            "employee": str(ctx["emp"].id),
            "attendance_date": "2026-12-18",
            "status": AttendanceStatus.ON_LEAVE,
        },
        format="json",
    )
    assert invalid_on_leave.status_code == 400
    conflict_with_leave = hr_client.post(
        "/api/v1/attendance/records/",
        {
            "employee": str(ctx["emp"].id),
            "attendance_date": "2026-12-20",
            "status": AttendanceStatus.PRESENT,
        },
        format="json",
    )
    assert conflict_with_leave.status_code == 400

    on_leave = hr_client.post(
        "/api/v1/attendance/records/",
        {
            "employee": str(ctx["emp"].id),
            "attendance_date": "2026-12-20",
            "status": AttendanceStatus.ON_LEAVE,
        },
        format="json",
    )
    assert on_leave.status_code == 201
    assert AttendanceRecord.objects.filter(
        employee=ctx["emp"],
        attendance_date=date(2026, 12, 20),
        status=AttendanceStatus.ON_LEAVE,
    ).exists()

    # Reports preserve approved HR leave detail without counting unapproved records.
    rep_json = hr_client.get("/api/v1/attendance/reports/monthly/?month=2026-12")
    assert rep_json.status_code == 200
    rows = rep_json.json()["data"]["rows"]
    assert len(rows) == 1
    assert rows[0]["on_leave_days"] == 1
    assert len(rows[0]["approved_leave_records"]) == 1
    assert len(rep_json.json()["data"]["approved_leave_records"]) == 1

    rep_csv = hr_client.get("/api/v1/attendance/reports/monthly/?month=2026-12&format=csv")
    assert rep_csv.status_code == 200
    assert "text/csv" in rep_csv["Content-Type"]
    assert b"EMP-ATT-001" in rep_csv.content

    date_range = hr_client.get(
        "/api/v1/attendance/reports/monthly/?date_from=2026-12-20&date_to=2026-12-21"
    )
    assert date_range.status_code == 200
    assert date_range.json()["data"]["start_date"] == "2026-12-20"
    assert date_range.json()["data"]["end_date"] == "2026-12-21"

    invalid_workspace = _login_client("att.director.test", "doctor").get(
        "/api/v1/attendance/overview/"
    )
    assert invalid_workspace.status_code == 403


@pytest.mark.django_db
def test_attendance_hospital_scope_filters_lists_reports_and_object_actions():
    ctx = _create_att_context()
    hr_client = _login_client("att.hr.test", "hrms")
    foreign_hospital = HospitalProfile.objects.create(
        hospital_code="OTHER-ATT-TEST",
        hospital_name="Other Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    foreign_department = Department.objects.create(
        hospital=foreign_hospital,
        code="OTHER-ATT-DEPT",
        name="Other Department",
        is_clinical=False,
    )
    foreign_designation = Designation.objects.create(
        code="OTHER-ATT-ROLE",
        name="Other Role",
        department=foreign_department,
        category=DesignationCategory.ADMINISTRATIVE,
    )
    foreign_employee = Employee.objects.create(
        employee_code="EMP-OTHER-ATT-001",
        first_name="Other",
        last_name="Hospital",
        phone="9876500011",
        department=foreign_department,
        designation=foreign_designation,
        employment_type=EmploymentType.objects.get(code="FT-ATT"),
        joining_date=date(2026, 1, 1),
    )
    record_date = date(2026, 12, 20)
    local_record = AttendanceRecord.objects.create(
        employee=ctx["emp"], department=ctx["dept_opd"], attendance_date=record_date
    )
    foreign_record = AttendanceRecord.objects.create(
        employee=foreign_employee,
        department=foreign_department,
        attendance_date=record_date,
    )

    list_response = hr_client.get(
        f"/api/v1/attendance/records/?date_from={record_date}&date_to={record_date}"
    )
    assert list_response.status_code == 200, list_response.content
    listed_ids = {row["id"] for row in list_response.json()["data"]}
    assert str(local_record.id) in listed_ids
    assert str(foreign_record.id) not in listed_ids

    create_foreign_attendance = hr_client.post(
        "/api/v1/attendance/records/",
        {
            "employee": str(foreign_employee.id),
            "attendance_date": "2026-12-21",
            "status": AttendanceStatus.PRESENT,
        },
        format="json",
    )
    assert create_foreign_attendance.status_code == 404

    report_response = hr_client.get(
        f"/api/v1/attendance/reports/monthly/?date_from={record_date}&date_to={record_date}"
    )
    assert report_response.status_code == 200, report_response.content
    report_rows = report_response.json()["data"]["rows"]
    assert {row["employee_code"] for row in report_rows} == {ctx["emp"].employee_code}

    correction_response = hr_client.post(
        f"/api/v1/attendance/records/{foreign_record.id}/request-correction/",
        {"requested_status": AttendanceStatus.ABSENT, "reason": "Scope regression"},
        format="json",
    )
    assert correction_response.status_code == 404


@pytest.mark.django_db
def test_att_calendar_and_monthly_totals():
    from types import SimpleNamespace

    from .services import _compute_worked_and_overtime

    ctx = _create_att_context()
    client = _login_client("att.hr.test", "hrms")
    for source in ("biometric_adapter", "roster_sync", "geofenced_self"):
        response = client.post("/api/v1/attendance/records/", {
            "employee": str(ctx["emp"].pk), "attendance_date": "2026-12-01",
            "source": source, "status": "present",
        }, format="json")
        assert response.status_code == 400
    assert not AttendanceRecord.objects.filter(employee=ctx["emp"]).exists()
    holidays = "/api/v1/attendance/holidays/"
    monthly = "/api/v1/attendance/reports/monthly/"
    for bad in ("0000", "10000", "abcd"):
        assert client.get(holidays, {"year": bad}).status_code == 400
    for bad in ("2026-+1", "99999999999999999-12", "2026-13"):
        assert client.get(monthly, {"month": bad}).status_code == 400
    assert client.get(monthly, {"month": "9999-12"}).json()["data"]["end_date"] == "9999-12-31"
    holiday = {"holiday_date": "2026-12-04", "name": "Synthetic calendar day"}
    assert client.post(holidays, holiday, format="json").status_code == 201
    assert holiday["name"] in client.get(holidays, {"year": "2026"}).content.decode()
    assert holiday["name"] not in client.get(holidays, {"year": "2027"}).content.decode()
    for day, state in enumerate(("absent", "week_off", "late", "holiday"), 1):
        data = {"employee": str(ctx["emp"].pk), "attendance_date": f"2026-12-0{day}", "status": state}
        assert client.post("/api/v1/attendance/records/", data, format="json").status_code == 201
    row = client.get(monthly, {"month": "2026-12"}).json()["data"]["rows"][0]
    for key in ("absent_days", "week_off_days", "late_days", "holiday_days"):
        assert row[key] == 1
    shift = SimpleNamespace(shift=SimpleNamespace(break_minutes=30, standard_hours=8))
    start = timezone.now()
    assert _compute_worked_and_overtime(start, start + timedelta(hours=9), shift) == (510, 30)


@pytest.mark.django_db
def test_early_departures_compare_overnight_end_and_skip_open_shift():
    from datetime import datetime, time

    from .models import ShiftDefinition
    from .services import IST_ZONE

    emp = _create_att_context()["emp"]
    client = _login_client("att.hr.test", "hrms")
    shift = ShiftDefinition.objects.create(
        code="SYN-NIGHT", name="Synthetic night", department=emp.department,
        start_time=time(22), end_time=time(6), is_overnight=True,
    )
    assignment = ShiftAssignment.objects.create(
        employee=emp, department=emp.department, shift=shift, effective_from=date(2026, 12, 1),
    )
    for day, hour in ((1, 5), (2, 6), (3, None)):
        AttendanceRecord.objects.create(
            employee=emp, department=emp.department, shift_assignment=assignment,
            attendance_date=date(2026, 12, day), check_in_at=datetime(2026, 12, day, 22, tzinfo=IST_ZONE),
            check_out_at=datetime(2026, 12, day + 1, hour, tzinfo=IST_ZONE) if hour else None,
        )
    path = "/api/v1/attendance/reports/monthly/?month=2026-12"
    row = client.get(path).json()["data"]["rows"][0]
    assert row["early_departure_days"] == 1
    assert row["present_days"] == 3
    assert b"Departed before shift end" in client.get(path + "&format=csv").content
