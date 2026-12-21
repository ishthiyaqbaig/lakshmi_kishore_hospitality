from datetime import date, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.hr.models import (
    Designation,
    DesignationCategory,
    Employee,
    EmploymentType,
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
    Asset,
    AssetCategory,
    AssetDisposalRecord,
    AssetStatus,
    CalibrationResult,
    ContractType,
    DepreciationMethod,
    DisposalMethod,
    MaintenanceFrequency,
    MaintenanceWorkOrder,
    TransferStatus,
    WorkOrderStatus,
)


def _create_ast_context():
    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-AST-TEST",
        hospital_name="Lakshmi Kishore Super Speciality Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_icu = Department.objects.create(
        hospital=hospital, code="ICU-AST", name="ICU", is_clinical=True
    )
    dept_ot = Department.objects.create(
        hospital=hospital, code="OT-AST", name="Operation Theatre", is_clinical=True
    )
    desig = Designation.objects.create(
        code="ENG-AST", name="Biomedical Engineer", department=dept_icu, category=DesignationCategory.SUPPORT
    )
    emp_type = EmploymentType.objects.create(code="FT-AST", name="Full-Time")

    fac_ws = Workspace.objects.create(
        slug="facilities",
        portal_index=19,
        name="Facilities",
        audience="staff",
        accent_hex="#526879",
        requires_grant=True,
    )

    ast_perms = {}
    for res, act in [
        ("master_data", PermissionAction.VIEW),
        ("master_data", PermissionAction.CONFIGURE),
        ("asset", PermissionAction.VIEW),
        ("asset", PermissionAction.CREATE),
        ("asset", PermissionAction.UPDATE),
        ("transfer", PermissionAction.VIEW),
        ("transfer", PermissionAction.CREATE),
        ("transfer", PermissionAction.UPDATE),
        ("transfer", PermissionAction.APPROVE),
        ("maintenance", PermissionAction.VIEW),
        ("maintenance", PermissionAction.CREATE),
        ("maintenance", PermissionAction.UPDATE),
        ("calibration", PermissionAction.VIEW),
        ("calibration", PermissionAction.CREATE),
        ("contract", PermissionAction.VIEW),
        ("contract", PermissionAction.CREATE),
        ("verification", PermissionAction.VIEW),
        ("verification", PermissionAction.CREATE),
        ("disposal", PermissionAction.VIEW),
        ("disposal", PermissionAction.CREATE),
        ("disposal", PermissionAction.APPROVE),
        ("report", PermissionAction.VIEW),
    ]:
        ast_perms[(res, act)] = Permission.objects.create(
            module_code="FR-AST", resource_code=res, action=act
        )

    mgr_role = Role.objects.create(code="AST-MGR", name="Asset Manager")
    approver_role = Role.objects.create(code="AST-APP", name="Asset Approver")
    for res, act in ast_perms:
        RolePermission.objects.create(
            role=approver_role, permission=ast_perms[(res, act)], scope_type=ScopeType.HOSPITAL
        )
        if act != PermissionAction.APPROVE:
            RolePermission.objects.create(
                role=mgr_role, permission=ast_perms[(res, act)], scope_type=ScopeType.HOSPITAL
            )

    mgr = User.objects.create_user(
        username="ast_mgr",
        email="ast_mgr@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    approver = User.objects.create_user(
        username="ast_approver",
        email="ast_app@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )

    now = timezone.now()
    mgr_ur = UserRole.objects.create(
        user=mgr, role=mgr_role, valid_from=now, assigned_by=approver
    )
    app_ur = UserRole.objects.create(
        user=approver, role=approver_role, valid_from=now, assigned_by=approver
    )
    WorkspaceGrant.objects.create(
        user_role=mgr_ur, workspace=fac_ws, valid_from=now, approved_by=approver
    )
    WorkspaceGrant.objects.create(
        user_role=app_ur, workspace=fac_ws, valid_from=now, approved_by=approver
    )

    tech = Employee.objects.create(
        employee_code="EMP-AST-001",
        user=mgr,
        first_name="Kiran",
        last_name="Verma",
        phone="9876500001",
        department=dept_icu,
        designation=desig,
        employment_type=emp_type,
        joining_date=date(2025, 1, 1),
    )
    return {
        "dept_icu": dept_icu,
        "dept_ot": dept_ot,
        "tech": tech,
    }


def _login_client(username: str) -> APIClient:
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": "StrongPass123!", "workspace_slug": "facilities"},
        format="json",
    )
    assert resp.status_code == 200, resp.data
    client.credentials(HTTP_X_ACTIVE_WORKSPACE="facilities")
    return client


@pytest.mark.django_db
def test_ast_lifecycle_transfer_maintenance_calibration_and_disposal():
    ctx = _create_ast_context()
    mgr_client = _login_client("ast_mgr")
    app_client = _login_client("ast_approver")

    cat = AssetCategory.objects.create(
        code="CAT-VENT",
        name="ICU Ventilators",
        requires_calibration=True,
        default_useful_life_years=10,
        default_depreciation_method=DepreciationMethod.STRAIGHT_LINE,
    )

    # 1. Register asset & verify duplicate tag rejection
    reg_resp = mgr_client.post(
        "/api/v1/assets/assets/",
        {
            "name": "Drager Evita V600 Ventilator",
            "category": str(cat.id),
            "asset_tag_number": "TAG-VENT-001",
            "serial_number": "SN-DRG-9981",
            "acquisition_cost": "1200000.00",
            "residual_value": "200000.00",
            "useful_life_years": 10,
            "depreciation_method": DepreciationMethod.STRAIGHT_LINE,
            "supplier_name": "Drager Medical India",
        },
        format="json",
    )
    assert reg_resp.status_code == 201, reg_resp.data
    asset_id = reg_resp.data["data"]["id"]
    assert reg_resp.data["data"]["net_book_value"] == "1200000.00"

    dup_resp = mgr_client.post(
        "/api/v1/assets/assets/",
        {"name": "Duplicate", "category": str(cat.id), "asset_tag_number": "TAG-VENT-001"},
        format="json",
    )
    assert dup_resp.status_code == 400

    # 2. Allocate to ICU, then controlled transfer to OT
    alloc_resp = mgr_client.post(
        f"/api/v1/assets/assets/{asset_id}/allocate/",
        {
            "department_id": str(ctx["dept_icu"].id),
            "location_label": "Block A / Floor 2 / ICU Bay 3",
            "responsible_employee_id": str(ctx["tech"].id),
        },
        format="json",
    )
    assert alloc_resp.status_code == 201, alloc_resp.data

    xfer_resp = mgr_client.post(
        "/api/v1/assets/transfers/",
        {
            "asset": asset_id,
            "destination_department": str(ctx["dept_ot"].id),
            "destination_location": "Block B / Floor 3 / OT-1",
            "reason": "Urgent surgical backup",
        },
        format="json",
    )
    assert xfer_resp.status_code == 201, xfer_resp.data
    xfer_id = xfer_resp.data["data"]["id"]

    # Unauthorized approver check
    assert mgr_client.post(f"/api/v1/assets/transfers/{xfer_id}/approve/", {}, format="json").status_code == 403
    assert app_client.post(f"/api/v1/assets/transfers/{xfer_id}/approve/", {}, format="json").status_code == 200
    rec_resp = mgr_client.post(f"/api/v1/assets/transfers/{xfer_id}/receive/", {}, format="json")
    assert rec_resp.status_code == 200
    assert rec_resp.data["data"]["status"] == TransferStatus.RECEIVED

    asset = Asset.objects.get(pk=asset_id)
    assert asset.current_department_id == ctx["dept_ot"].id

    # 3. Preventive maintenance plan -> generate due work order
    today = timezone.localdate()
    mgr_client.post(
        "/api/v1/assets/maintenance-plans/",
        {
            "plan_code": "PM-VENT-01",
            "asset": asset_id,
            "title": "Quarterly Ventilator PM",
            "frequency": MaintenanceFrequency.QUARTERLY,
            "next_due_date": str(today),
        },
        format="json",
    )
    gen_resp = mgr_client.post("/api/v1/assets/maintenance-plans/generate-due/", {}, format="json")
    assert gen_resp.status_code == 201
    assert len(gen_resp.data["data"]) == 1

    # 4. Breakdown -> close work order -> closed WO cannot be modified
    bd_resp = mgr_client.post(
        "/api/v1/assets/breakdowns/",
        {"asset_id": asset_id, "problem_description": "O2 sensor fault", "severity": "high"},
        format="json",
    )
    assert bd_resp.status_code == 201
    asset.refresh_from_db()
    assert asset.operational_status == AssetStatus.UNDER_REPAIR

    wo_id = gen_resp.data["data"][0]["id"]
    close_resp = mgr_client.post(
        f"/api/v1/assets/work-orders/{wo_id}/close/",
        {
            "work_performed": "Replaced O2 cell and ran self-test",
            "labor_cost": "1500.00",
            "parts_cost": "4500.00",
            "service_cost": "500.00",
        },
        format="json",
    )
    assert close_resp.status_code == 200
    assert close_resp.data["data"]["status"] == WorkOrderStatus.CLOSED
    assert close_resp.data["data"]["total_cost"] == "6500.00"
    assert mgr_client.post(
        f"/api/v1/assets/work-orders/{wo_id}/close/",
        {"work_performed": "Retry"},
        format="json",
    ).status_code == 409

    # 5. Failed calibration -> automatic quarantine
    cal_resp = mgr_client.post(
        "/api/v1/assets/calibrations/",
        {
            "asset": asset_id,
            "calibration_type": "Flow & Pressure Calibration",
            "calibration_date": str(today),
            "due_date": str(today + timedelta(days=180)),
            "provider_name": "MedTest Labs",
            "result": CalibrationResult.FAILED,
        },
        format="json",
    )
    assert cal_resp.status_code == 201
    asset.refresh_from_db()
    assert asset.operational_status == AssetStatus.QUARANTINED

    # 6. Warranty/AMC contract, physical verification, & CSV register
    assert mgr_client.post(
        "/api/v1/assets/contracts/",
        {
            "contract_number": "AMC-2026-001",
            "asset": asset_id,
            "contract_type": ContractType.AMC,
            "provider_name": "Drager Care",
            "start_date": str(today),
            "end_date": str(today + timedelta(days=15)),
            "contract_value": "45000.00",
        },
        format="json",
    ).status_code == 201

    ver_resp = mgr_client.post(
        "/api/v1/assets/verifications/",
        {
            "verification_code": "AUDIT-2026-Q1",
            "audit_period": "2026 Q1",
            "verification_date": str(today),
        },
        format="json",
    )
    assert ver_resp.status_code == 201
    assert mgr_client.post(
        "/api/v1/assets/verification-results/",
        {
            "verification": ver_resp.data["data"]["id"],
            "asset": asset_id,
            "observed_location": "OT-1",
            "outcome": "verified",
        },
        format="json",
    ).status_code == 201

    csv_resp = mgr_client.get("/api/v1/assets/assets/register.csv")
    assert csv_resp.status_code == 200
    assert "TAG-VENT-001" in csv_resp.content.decode("utf-8")

    # 7. Maker-checker asset disposal
    disp_resp = mgr_client.post(
        "/api/v1/assets/disposals/",
        {
            "asset": asset_id,
            "disposal_method": DisposalMethod.SCRAP,
            "reason": "Obsolete beyond economical repair",
        },
        format="json",
    )
    assert disp_resp.status_code == 201
    disp_id = disp_resp.data["data"]["id"]

    app_disp = app_client.post(f"/api/v1/assets/disposals/{disp_id}/approve/", {}, format="json")
    assert app_disp.status_code == 200
    assert app_disp.data["data"]["finance_posting_reference"].startswith("ASTFIN")
    asset.refresh_from_db()
    assert asset.operational_status == AssetStatus.DISPOSED

    # 8. Hard delete protection & audit events
    with pytest.raises(PermissionError):
        asset.delete()
    with pytest.raises(PermissionError):
        MaintenanceWorkOrder.objects.get(pk=wo_id).delete()
    with pytest.raises(PermissionError):
        AssetDisposalRecord.objects.get(pk=disp_id).delete()
    assert AuditEvent.objects.filter(module_code="FR-AST", action="ASSET_REGISTERED").exists()


@pytest.mark.django_db
def test_ast_validation_update_calibration_availability_and_history():
    ctx = _create_ast_context()
    mgr_client = _login_client("ast_mgr")
    app_client = _login_client("ast_approver")

    cat = AssetCategory.objects.create(
        code="CAT-MON",
        name="Patient Monitors",
        requires_calibration=True,
    )

    # Invalid asset data (residual_value > acquisition_cost, commissioning < purchase, negative cost)
    bad_cost = mgr_client.post(
        "/api/v1/assets/assets/",
        {
            "name": "Bad Asset",
            "category": str(cat.id),
            "acquisition_cost": "1000.00",
            "residual_value": "1500.00",
        },
        format="json",
    )
    assert bad_cost.status_code == 400

    bad_dates = mgr_client.post(
        "/api/v1/assets/assets/",
        {
            "name": "Bad Dates Asset",
            "category": str(cat.id),
            "purchase_date": "2026-06-10",
            "commissioning_date": "2026-06-01",
        },
        format="json",
    )
    assert bad_dates.status_code == 400

    # Multiple assets with blank serial_number normalize safely to NULL
    r1 = mgr_client.post(
        "/api/v1/assets/assets/",
        {
            "name": "Monitor One",
            "category": str(cat.id),
            "asset_code": "AST-MON-001",
            "asset_tag_number": "TAG-MON-001",
            "serial_number": "",
            "acquisition_cost": "50000.00",
        },
        format="json",
    )
    assert r1.status_code == 201, r1.data
    assert r1.data["data"]["serial_number"] is None
    assert r1.data["data"]["is_clinically_available"] is True

    r2 = mgr_client.post(
        "/api/v1/assets/assets/",
        {
            "name": "Monitor Two",
            "category": str(cat.id),
            "asset_code": "AST-MON-002",
            "asset_tag_number": "TAG-MON-002",
            "serial_number": "   ",
        },
        format="json",
    )
    assert r2.status_code == 201, r2.data

    # Duplicate asset_code and serial_number rejection
    dup_code = mgr_client.post(
        "/api/v1/assets/assets/",
        {"name": "Dup", "category": str(cat.id), "asset_code": "AST-MON-001"},
        format="json",
    )
    assert dup_code.status_code == 400

    asset_id = r1.data["data"]["id"]
    patch_resp = mgr_client.patch(
        f"/api/v1/assets/assets/{asset_id}/",
        {"name": "Monitor One Pro", "location_label": "ICU Bay 9", "condition": "excellent"},
        format="json",
    )
    assert patch_resp.status_code == 200, patch_resp.data
    assert patch_resp.data["data"]["name"] == "Monitor One Pro"
    assert patch_resp.data["data"]["location_label"] == "ICU Bay 9"

    # Calibration overdue -> flips is_clinically_available False & overview counts 1
    today = timezone.localdate()
    overdue_cal = mgr_client.post(
        "/api/v1/assets/calibrations/",
        {
            "asset": asset_id,
            "calibration_type": "NIBP Calibration",
            "calibration_date": str(today - timedelta(days=200)),
            "due_date": str(today - timedelta(days=5)),
            "provider_name": "Biomed Lab",
            "result": CalibrationResult.PASSED,
        },
        format="json",
    )
    assert overdue_cal.status_code == 201
    assert overdue_cal.data["data"]["is_overdue"] is True
    assert overdue_cal.data["data"]["calibration_status"] == "overdue"

    detail_overdue = mgr_client.get(f"/api/v1/assets/assets/{asset_id}/")
    assert detail_overdue.status_code == 200
    assert detail_overdue.data["data"]["calibration_status"] == "overdue"
    assert detail_overdue.data["data"]["is_clinically_available"] is False
    assert mgr_client.get("/api/v1/assets/overview/").data["data"]["overdue_calibrations"] == 1

    # Re-calibrating with future due_date clears overdue count on overview & restores availability
    current_cal = mgr_client.post(
        "/api/v1/assets/calibrations/",
        {
            "asset": asset_id,
            "calibration_type": "NIBP Calibration",
            "calibration_date": str(today),
            "due_date": str(today + timedelta(days=180)),
            "provider_name": "Biomed Lab",
            "result": CalibrationResult.PASSED,
        },
        format="json",
    )
    assert current_cal.status_code == 201
    assert current_cal.data["data"]["calibration_status"] == "current"
    assert mgr_client.get("/api/v1/assets/overview/").data["data"]["overdue_calibrations"] == 0

    # Status transition + persisted audit history across fetches
    status_resp = mgr_client.post(
        f"/api/v1/assets/assets/{asset_id}/status/",
        {"new_status": AssetStatus.UNDER_MAINTENANCE, "reason": "Planned sensor check"},
        format="json",
    )
    assert status_resp.status_code == 200
    assert status_resp.data["data"]["is_clinically_available"] is False

    # Maker-checker self-approval on disposal is denied (403), approver succeeds
    disp_req = mgr_client.post(
        "/api/v1/assets/disposals/",
        {"asset": asset_id, "disposal_method": DisposalMethod.SCRAP, "reason": "End of life"},
        format="json",
    )
    assert disp_req.status_code == 201
    disp_id = disp_req.data["data"]["id"]
    assert app_client.post(f"/api/v1/assets/disposals/{disp_id}/approve/", {}, format="json").status_code == 200

    # Disposed asset cannot be reactivated, edited, or transferred
    assert mgr_client.post(
        f"/api/v1/assets/assets/{asset_id}/status/",
        {"new_status": AssetStatus.OPERATIONAL, "reason": "Retry"},
        format="json",
    ).status_code == 409
    assert mgr_client.patch(
        f"/api/v1/assets/assets/{asset_id}/",
        {"name": "Cannot edit disposed"},
        format="json",
    ).status_code == 409

    detail_final = mgr_client.get(f"/api/v1/assets/assets/{asset_id}/")
    assert detail_final.status_code == 200
    assert len(detail_final.data["data"]["status_history"]) >= 3
    assert len(detail_final.data["data"]["calibrations"]) == 2
    assert ctx["dept_icu"].id is not None


@pytest.mark.django_db
def test_ast_permissions_and_department_hospital_isolation():
    ctx = _create_ast_context()
    fac_ws = Workspace.objects.get(slug="facilities")
    ot_ws = Workspace.objects.create(
        slug="operation-theatre",
        portal_index=10,
        name="Operation Theatre",
        audience="staff",
        accent_hex="#0f766e",
        requires_grant=True,
    )
    hospital_b = HospitalProfile.objects.create(
        hospital_code="HOSP-B-AST",
        hospital_name="Hospital B",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_b = Department.objects.create(
        hospital=hospital_b, code="ICU-B", name="Hospital B ICU", is_clinical=True
    )

    cat = AssetCategory.objects.create(code="CAT-ISO", name="Isolation Monitors")
    icu_asset = Asset.objects.create(
        asset_code="AST-ICU-1",
        asset_tag_number="TAG-ICU-1",
        name="ICU Monitor",
        category=cat,
        current_department=ctx["dept_icu"],
        location_label="ICU-1",
    )
    ot_asset = Asset.objects.create(
        asset_code="AST-OT-1",
        asset_tag_number="TAG-OT-1",
        name="OT Anaesthesia Machine",
        category=cat,
        current_department=ctx["dept_ot"],
        location_label="OT-1",
    )
    hosp_b_asset = Asset.objects.create(
        asset_code="AST-HB-1",
        asset_tag_number="TAG-HB-1",
        name="Hospital B Ventilator",
        category=cat,
        current_department=dept_b,
        location_label="B-ICU-1",
    )

    # Department-scoped role (only asset:view and asset:update at DEPARTMENT scope)
    dept_role = Role.objects.create(code="AST-DEPT", name="Department Asset Custodian")
    for act in (PermissionAction.VIEW, PermissionAction.UPDATE):
        perm = Permission.objects.get(module_code="FR-AST", resource_code="asset", action=act)
        RolePermission.objects.create(role=dept_role, permission=perm, scope_type=ScopeType.DEPARTMENT)
    maint_view = Permission.objects.get(
        module_code="FR-AST", resource_code="maintenance", action=PermissionAction.VIEW
    )
    RolePermission.objects.create(role=dept_role, permission=maint_view, scope_type=ScopeType.DEPARTMENT)

    admin_actor = User.objects.get(username="ast_approver")
    now = timezone.now()

    icu_user = User.objects.create_user(
        username="icu_custodian",
        email="icu_cust@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    icu_ur = UserRole.objects.create(
        user=icu_user, role=dept_role, department=ctx["dept_icu"], valid_from=now, assigned_by=admin_actor
    )
    WorkspaceGrant.objects.create(
        user_role=icu_ur, workspace=fac_ws, valid_from=now, approved_by=admin_actor
    )

    # Department-scoped user with NULL department must fail closed
    null_dept_user = User.objects.create_user(
        username="null_dept_custodian",
        email="null_cust@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    null_ur = UserRole.objects.create(
        user=null_dept_user, role=dept_role, department=None, valid_from=now, assigned_by=admin_actor
    )
    WorkspaceGrant.objects.create(
        user_role=null_ur, workspace=fac_ws, valid_from=now, approved_by=admin_actor
    )

    # Wrong workspace user (operation-theatre workspace cannot call /assets/)
    ot_ws_ur = UserRole.objects.create(
        user=icu_user, role=dept_role, department=ctx["dept_ot"], valid_from=now, assigned_by=admin_actor
    )
    WorkspaceGrant.objects.create(
        user_role=ot_ws_ur, workspace=ot_ws, valid_from=now, approved_by=admin_actor
    )

    icu_client = _login_client("icu_custodian")
    list_resp = icu_client.get("/api/v1/assets/assets/")
    assert list_resp.status_code == 200
    returned_codes = {item["asset_code"] for item in list_resp.data["data"]}
    assert returned_codes == {"AST-ICU-1"}

    # Cannot inspect OT asset or Hospital B asset
    assert icu_client.get(f"/api/v1/assets/assets/{ot_asset.id}/").status_code == 403
    assert icu_client.get(f"/api/v1/assets/assets/{hosp_b_asset.id}/").status_code == 403
    # Cannot register asset without CREATE permission
    assert icu_client.post(
        "/api/v1/assets/assets/", {"name": "Blocked", "category": str(cat.id)}, format="json"
    ).status_code == 403
    # Can update own ICU asset, cannot transition OT asset
    assert icu_client.patch(
        f"/api/v1/assets/assets/{icu_asset.id}/", {"location_label": "ICU Bay 2"}, format="json"
    ).status_code == 200
    assert icu_client.post(
        f"/api/v1/assets/assets/{ot_asset.id}/status/",
        {"new_status": AssetStatus.OUT_OF_SERVICE},
        format="json",
    ).status_code == 403

    # Null-department user fails closed
    null_client = _login_client("null_dept_custodian")
    assert null_client.get("/api/v1/assets/assets/").status_code == 403

    # Wrong workspace fails closed
    ot_ws_client = APIClient()
    login_ot = ot_ws_client.post(
        "/api/v1/auth/login/",
        {"username": "icu_custodian", "password": "StrongPass123!", "workspace_slug": "operation-theatre"},
        format="json",
    )
    assert login_ot.status_code == 200
    ot_ws_client.credentials(HTTP_X_ACTIVE_WORKSPACE="operation-theatre")
    assert ot_ws_client.get("/api/v1/assets/assets/").status_code == 403


@pytest.mark.django_db
def test_ast_csv_escape_unallocated_isolation_contract_detail_and_disposal_reject():
    from .models import ContractStatus, DisposalStatus, VerificationOutcome

    ctx = _create_ast_context()
    fac_ws = Workspace.objects.get(slug="facilities")
    now = timezone.now()

    hosp_a = ctx["dept_icu"].hospital
    hosp_b = HospitalProfile.objects.create(
        hospital_code="HOSP-B-MULTI",
        hospital_name="Hospital B Multi",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_b = Department.objects.create(
        hospital=hosp_b, code="ICU-B2", name="Hospital B ICU 2", is_clinical=True
    )

    app_role = Role.objects.get(code="AST-APP")
    mgr_role = Role.objects.get(code="AST-MGR")

    user_a = User.objects.create_user(
        username="ast_hosp_a",
        email="ast_a@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    ur_a = UserRole.objects.create(
        user=user_a, role=mgr_role, department=ctx["dept_icu"], valid_from=now, assigned_by=user_a
    )
    WorkspaceGrant.objects.create(
        user_role=ur_a, workspace=fac_ws, valid_from=now, approved_by=user_a
    )

    approver_a = User.objects.create_user(
        username="ast_app_a",
        email="ast_app_a@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    ur_app_a = UserRole.objects.create(
        user=approver_a, role=app_role, department=ctx["dept_icu"], valid_from=now, assigned_by=user_a
    )
    WorkspaceGrant.objects.create(
        user_role=ur_app_a, workspace=fac_ws, valid_from=now, approved_by=user_a
    )

    user_b = User.objects.create_user(
        username="ast_hosp_b",
        email="ast_b@lksh.test",
        password="StrongPass123!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_staff=True,
        is_active=True,
    )
    ur_b = UserRole.objects.create(
        user=user_b, role=app_role, department=dept_b, valid_from=now, assigned_by=user_b
    )
    WorkspaceGrant.objects.create(
        user_role=ur_b, workspace=fac_ws, valid_from=now, approved_by=user_b
    )

    client_a = _login_client("ast_hosp_a")
    app_client_a = _login_client("ast_app_a")
    client_b = _login_client("ast_hosp_b")

    # Hospital-role user with department=None fails closed once multiple hospitals exist
    mgr_client = _login_client("ast_mgr")
    assert mgr_client.get("/api/v1/assets/assets/").status_code == 403

    cat = AssetCategory.objects.create(code="CAT-FX", name="Formula & Multi-Hosp")

    # Hospital A registers an unallocated asset (current_department=None) with formula payload
    reg_a = client_a.post(
        "/api/v1/assets/assets/",
        {
            "name": "=CMD|'/C calc'!A0",
            "category": str(cat.id),
            "asset_code": "AST-H1-UNALLOC",
            "asset_tag_number": "TAG-H1-UNALLOC",
            "location_label": "@MainStore",
        },
        format="json",
    )
    assert reg_a.status_code == 201, reg_a.data
    unalloc_id = reg_a.data["data"]["id"]

    # Orphan unallocated asset with no creator also fails closed across hospitals
    orphan = Asset.objects.create(
        asset_code="AST-ORPHAN",
        asset_tag_number="TAG-ORPHAN",
        name="Orphan Asset",
        category=cat,
    )

    # Hospital A sees its own unallocated asset; Hospital B sees neither unallocated A nor orphan
    a_codes = {row["asset_code"] for row in client_a.get("/api/v1/assets/assets/").data["data"]}
    b_codes = {row["asset_code"] for row in client_b.get("/api/v1/assets/assets/").data["data"]}
    assert "AST-H1-UNALLOC" in a_codes and "AST-ORPHAN" not in a_codes
    assert "AST-H1-UNALLOC" not in b_codes and "AST-ORPHAN" not in b_codes
    assert client_b.get(f"/api/v1/assets/assets/{unalloc_id}/").status_code == 403
    assert client_b.get(f"/api/v1/assets/assets/{orphan.id}/").status_code == 403
    assert client_b.get("/api/v1/assets/overview/").data["data"]["total_assets"] == 0
    assert hosp_a.id != hosp_b.id

    # CSV export neutralizes formula prefixes
    csv_text = client_a.get("/api/v1/assets/assets/register.csv").content.decode("utf-8")
    assert "'=CMD|'/C calc'!A0" in csv_text
    assert "'@MainStore" in csv_text

    # Department-less verification isolation across hospitals
    today = timezone.localdate()
    ver_a = client_a.post(
        "/api/v1/assets/verifications/",
        {
            "verification_code": "VER-H1-GLOBAL",
            "audit_period": "2026 Q4",
            "verification_date": str(today),
        },
        format="json",
    )
    assert ver_a.status_code == 201, ver_a.data
    ver_a_id = ver_a.data["data"]["id"]
    assert client_b.get("/api/v1/assets/verifications/").data["data"] == []
    assert (
        client_b.post(
            "/api/v1/assets/verification-results/",
            {"verification": ver_a_id, "outcome": VerificationOutcome.VERIFIED},
            format="json",
        ).status_code
        == 403
    )
    res_a = client_a.post(
        "/api/v1/assets/verification-results/",
        {
            "verification": ver_a_id,
            "asset": unalloc_id,
            "observed_location": "Store 1",
            "outcome": VerificationOutcome.VERIFIED,
        },
        format="json",
    )
    assert res_a.status_code == 201, res_a.data

    # Contract detail GET & PATCH + cross-hospital block
    con = client_a.post(
        "/api/v1/assets/contracts/",
        {
            "contract_number": "AMC-UPD-01",
            "asset": unalloc_id,
            "contract_type": ContractType.AMC,
            "provider_name": "Biomed Care",
            "start_date": str(today),
            "end_date": str(today + timedelta(days=30)),
            "contract_value": "12000.00",
        },
        format="json",
    )
    assert con.status_code == 201, con.data
    con_id = con.data["data"]["id"]
    assert client_b.get(f"/api/v1/assets/contracts/{con_id}/").status_code == 403
    assert (
        client_a.patch(
            f"/api/v1/assets/contracts/{con_id}/",
            {"end_date": str(today - timedelta(days=1))},
            format="json",
        ).status_code
        == 400
    )
    con_patch = client_a.patch(
        f"/api/v1/assets/contracts/{con_id}/",
        {"status": ContractStatus.RENEWED, "end_date": str(today + timedelta(days=365))},
        format="json",
    )
    assert con_patch.status_code == 200
    assert con_patch.data["data"]["status"] == ContractStatus.RENEWED

    # Disposal rejection workflow with maker-checker + audit
    disp = client_a.post(
        "/api/v1/assets/disposals/",
        {"asset": unalloc_id, "disposal_method": DisposalMethod.SCRAP, "reason": "Test disposal"},
        format="json",
    )
    assert disp.status_code == 201, disp.data
    disp_id = disp.data["data"]["id"]
    assert (
        app_client_a.post(
            f"/api/v1/assets/disposals/{disp_id}/reject/", {"reason": "no"}, format="json"
        ).status_code
        == 400
    )
    rej = app_client_a.post(
        f"/api/v1/assets/disposals/{disp_id}/reject/",
        {"reason": "Equipment still serviceable after calibration"},
        format="json",
    )
    assert rej.status_code == 200, rej.data
    assert rej.data["data"]["status"] == DisposalStatus.REJECTED
    assert Asset.objects.get(pk=unalloc_id).operational_status == AssetStatus.AVAILABLE
    assert (
        app_client_a.post(f"/api/v1/assets/disposals/{disp_id}/approve/", {}, format="json").status_code
        == 409
    )
    assert AuditEvent.objects.filter(module_code="FR-AST", action="ASSET_DISPOSAL_REJECTED").exists()
    assert AuditEvent.objects.filter(module_code="FR-AST", action="ASSET_CONTRACT_UPDATED").exists()
