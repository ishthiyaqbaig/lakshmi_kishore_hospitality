from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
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
    Designation,
    DesignationCategory,
    DocumentClassification,
    Employee,
    EmployeeDocument,
    EmployeeLifecycleEvent,
    EmploymentStatus,
    EmploymentType,
    LifecycleEventType,
    OnboardingStatus,
    RecruitmentStatus,
    VerificationStatus,
)
from .services import register_employee


def _create_hr_context():
    hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-HR-TEST",
        hospital_name="Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_adm = Department.objects.create(
        hospital=hospital, code="ADM-T", name="Administration", is_clinical=False
    )
    dept_opd = Department.objects.create(
        hospital=hospital, code="OPD-T", name="General Medicine", is_clinical=True
    )
    desig_mgr = Designation.objects.create(
        code="HR-MGR",
        name="HR Manager",
        department=dept_adm,
        category=DesignationCategory.MANAGEMENT,
    )
    desig_doc = Designation.objects.create(
        code="SR-CON",
        name="Senior Consultant",
        department=dept_opd,
        category=DesignationCategory.MEDICAL,
    )
    emp_type = EmploymentType.objects.create(code="FT", name="Full-Time")

    hrms_ws = Workspace.objects.create(
        slug="hrms",
        portal_index=17,
        name="HRMS",
        audience="staff",
        accent_hex="#52638c",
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
    rec_role = Role.objects.create(code="R-05", name="Receptionist", is_system_role=True)

    hr_perms = [
        ("FR-HR", "employee", PermissionAction.VIEW),
        ("FR-HR", "employee", PermissionAction.CREATE),
        ("FR-HR", "employee", PermissionAction.UPDATE),
        ("FR-HR", "employee_confidential", PermissionAction.VIEW),
        ("FR-HR", "master_data", PermissionAction.VIEW),
        ("FR-HR", "master_data", PermissionAction.CONFIGURE),
        ("FR-HR", "document", PermissionAction.VIEW),
        ("FR-HR", "document", PermissionAction.CREATE),
        ("FR-HR", "credential", PermissionAction.VIEW),
        ("FR-HR", "credential", PermissionAction.CREATE),
        ("FR-HR", "credential", PermissionAction.APPROVE),
        ("FR-HR", "recruitment", PermissionAction.VIEW),
        ("FR-HR", "recruitment", PermissionAction.CREATE),
        ("FR-HR", "recruitment", PermissionAction.UPDATE),
        ("FR-HR", "recruitment", PermissionAction.APPROVE),
        ("FR-HR", "onboarding", PermissionAction.VIEW),
        ("FR-HR", "onboarding", PermissionAction.UPDATE),
        ("FR-HR", "leave_record", PermissionAction.VIEW),
        ("FR-HR", "leave_record", PermissionAction.CREATE),
        ("FR-HR", "leave_record", PermissionAction.UPDATE),
        ("FR-HR", "performance", PermissionAction.VIEW),
        ("FR-HR", "performance", PermissionAction.CREATE),
    ]
    for mod, res, act in hr_perms:
        perm, _ = Permission.objects.get_or_create(
            module_code=mod, resource_code=res, action=act
        )
        RolePermission.objects.get_or_create(
            role=hr_role, permission=perm, scope_type=ScopeType.HOSPITAL
        )

    hr_user = User.objects.create_user(
        username="hr.manager.test",
        password="NextCareDev!2026",
        first_name="Meera",
        last_name="Rao",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    now = timezone.now()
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

    rec_user = User.objects.create_user(
        username="rec.user.test",
        password="NextCareDev!2026",
        first_name="Kiran",
        last_name="Das",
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

    # Non-confidential HR viewer (no employee_confidential grant)
    limited_role = Role.objects.create(code="R-99-HRVIEW", name="HR Viewer")
    for res, act in [
        ("employee", PermissionAction.VIEW),
        ("document", PermissionAction.VIEW),
    ]:
        p, _ = Permission.objects.get_or_create(
            module_code="FR-HR", resource_code=res, action=act
        )
        RolePermission.objects.create(
            role=limited_role, permission=p, scope_type=ScopeType.HOSPITAL
        )
    limited_user = User.objects.create_user(
        username="hr.viewer.test",
        password="NextCareDev!2026",
        first_name="Viewer",
        last_name="User",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    limited_ur = UserRole.objects.create(
        user=limited_user,
        role=limited_role,
        department=dept_adm,
        valid_from=now,
        assigned_by=hr_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=limited_ur, workspace=hrms_ws, valid_from=now, approved_by=hr_user
    )

    return {
        "dept_adm": dept_adm,
        "dept_opd": dept_opd,
        "desig_mgr": desig_mgr,
        "desig_doc": desig_doc,
        "emp_type": emp_type,
        "hr_user": hr_user,
        "rec_user": rec_user,
        "limited_user": limited_user,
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
def test_hr_employee_lifecycle_search_confidential_and_audit():
    ctx = _create_hr_context()
    hr_client = _login_client("hr.manager.test", "hrms")
    limited_client = _login_client("hr.viewer.test", "hrms")
    rec_client = _login_client("rec.user.test", "reception")

    # Unauthenticated request rejected
    anon_resp = APIClient().get("/api/v1/hr/employees/")
    assert anon_resp.status_code in (401, 403)

    # Wrong workspace rejected (Receptionist cannot access HRMS)
    denied_resp = rec_client.get("/api/v1/hr/employees/")
    assert denied_resp.status_code == 403

    # Register employee via API
    create_resp = hr_client.post(
        "/api/v1/hr/employees/",
        {
            "first_name": "Ananya",
            "last_name": "Sharma",
            "phone": "9876543210",
            "work_email": "ananya.sharma@lksh.example",
            "department": str(ctx["dept_opd"].id),
            "designation": str(ctx["desig_doc"].id),
            "employment_type": str(ctx["emp_type"].id),
            "joining_date": "2026-01-15",
            "pan_number": "ABCDE1234F",
            "aadhaar_last4": "4321",
        },
        format="json",
    )
    assert create_resp.status_code == 201, create_resp.content
    emp_data = create_resp.json()["data"]
    emp_id = emp_data["id"]
    assert emp_data["employee_code"].startswith("EMP-")
    assert emp_data["pan_number"] == "ABCDE1234F"

    # Limited viewer cannot see confidential fields
    limited_detail = limited_client.get(f"/api/v1/hr/employees/{emp_id}/")
    assert limited_detail.status_code == 200
    assert "pan_number" not in limited_detail.json()["data"]
    assert "aadhaar_last4" not in limited_detail.json()["data"]

    # Search & filter
    search_resp = hr_client.get("/api/v1/hr/employees/?q=Ananya")
    assert search_resp.status_code == 200
    assert len(search_resp.json()["data"]) == 1

    # Transfer department via lifecycle endpoint
    transfer_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/lifecycle/",
        {
            "event_type": LifecycleEventType.DEPARTMENT_TRANSFER,
            "effective_date": "2026-03-01",
            "to_department": str(ctx["dept_adm"].id),
            "reason": "Administrative rotation",
        },
        format="json",
    )
    assert transfer_resp.status_code == 200
    assert transfer_resp.json()["data"]["department"] == str(ctx["dept_adm"].id)

    # Resignation & deactivation + reactivation
    sep_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/lifecycle/",
        {
            "event_type": LifecycleEventType.RESIGNATION,
            "effective_date": "2026-06-30",
            "reason": "Personal relocation",
        },
        format="json",
    )
    assert sep_resp.status_code == 200
    assert sep_resp.json()["data"]["is_active"] is False
    assert sep_resp.json()["data"]["employment_status"] == EmploymentStatus.RESIGNED

    # Hard delete blocked
    emp_obj = Employee.objects.get(id=emp_id)
    with pytest.raises(PermissionError):
        emp_obj.delete()

    # Lifecycle history preserved
    history_resp = hr_client.get(f"/api/v1/hr/employees/{emp_id}/lifecycle/")
    assert history_resp.status_code == 200
    assert len(history_resp.json()["data"]) == 3

    # Audit events recorded
    assert AuditEvent.objects.filter(
        module_code="FR-HR", resource_id=emp_obj.id, action="hr.employee.registered"
    ).exists()


@pytest.mark.django_db
def test_hr_documents_validation_versioning_and_confidential_access(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    ctx = _create_hr_context()
    hr_client = _login_client("hr.manager.test", "hrms")
    limited_client = _login_client("hr.viewer.test", "hrms")

    emp = Employee.objects.create(
        employee_code="EMP-2026-00099",
        first_name="Ravi",
        last_name="Kumar",
        phone="9123456789",
        department=ctx["dept_opd"],
        designation=ctx["desig_doc"],
        employment_type=ctx["emp_type"],
        joining_date=date(2026, 2, 1),
    )

    # Reject mismatched magic bytes (fake PDF)
    fake_pdf = SimpleUploadedFile(
        "fake.pdf", b"NOT_A_REAL_PDF_HEADER", content_type="application/pdf"
    )
    bad_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp.id}/documents/",
        {
            "file": fake_pdf,
            "document_type": DocumentClassification.IDENTITY,
            "title": "Fake ID",
            "is_confidential": True,
        },
        format="multipart",
    )
    assert bad_resp.status_code == 400

    # Valid PDF upload v1
    valid_pdf_1 = SimpleUploadedFile(
        "id_v1.pdf", b"%PDF-1.4\n%test content v1\n", content_type="application/pdf"
    )
    v1_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp.id}/documents/",
        {
            "file": valid_pdf_1,
            "document_type": DocumentClassification.IDENTITY,
            "title": "PAN Card",
            "is_confidential": True,
        },
        format="multipart",
    )
    assert v1_resp.status_code == 201
    v1_id = v1_resp.json()["data"]["id"]
    assert v1_resp.json()["data"]["version"] == 1

    # Replace document -> v2, v1 marked not latest
    valid_pdf_2 = SimpleUploadedFile(
        "id_v2.pdf", b"%PDF-1.4\n%test content v2\n", content_type="application/pdf"
    )
    v2_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp.id}/documents/",
        {
            "file": valid_pdf_2,
            "document_type": DocumentClassification.IDENTITY,
            "title": "PAN Card Updated",
            "is_confidential": True,
            "replaces_document": v1_id,
        },
        format="multipart",
    )
    assert v2_resp.status_code == 201
    assert v2_resp.json()["data"]["version"] == 2
    assert EmployeeDocument.objects.get(id=v1_id).is_latest is False

    # Limited viewer cannot download confidential document
    denied_dl = limited_client.get(f"/api/v1/hr/documents/{v1_id}/download/")
    assert denied_dl.status_code == 403

    # HR manager can download with nosniff header
    ok_dl = hr_client.get(f"/api/v1/hr/documents/{v1_id}/download/")
    assert ok_dl.status_code == 200
    assert ok_dl["X-Content-Type-Options"] == "nosniff"


@pytest.mark.django_db
def test_hr_credentials_expiry_recruitment_leave_training_performance_contacts():
    ctx = _create_hr_context()
    hr_client = _login_client("hr.manager.test", "hrms")

    # Recruitment -> Hire -> Onboarding
    rec_resp = hr_client.post(
        "/api/v1/hr/recruitment/",
        {
            "candidate_name": "Dr. Priya Nair",
            "candidate_phone": "9988776655",
            "candidate_email": "priya.nair@example.com",
            "department": str(ctx["dept_opd"].id),
            "designation": str(ctx["desig_doc"].id),
            "employment_type": str(ctx["emp_type"].id),
            "status": RecruitmentStatus.ACCEPTED,
            "applied_date": "2026-04-01",
        },
        format="json",
    )
    assert rec_resp.status_code == 201
    rec_id = rec_resp.json()["data"]["id"]

    hire_resp = hr_client.post(
        f"/api/v1/hr/recruitment/{rec_id}/hire/",
        {"joining_date": "2026-05-01", "iam_access_requested": True},
        format="json",
    )
    assert hire_resp.status_code == 201
    ob_data = hire_resp.json()["data"]
    emp_id = ob_data["employee"]
    ob_id = ob_data["id"]

    # Complete onboarding
    ob_patch = hr_client.patch(
        f"/api/v1/hr/onboarding/{ob_id}/",
        {"status": OnboardingStatus.COMPLETED},
        format="json",
    )
    assert ob_patch.status_code == 200
    assert ob_patch.json()["data"]["completed_at"] is not None

    # Qualification & Credential + Expiry tracking + Verification
    qual_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/qualifications/",
        {
            "qualification_type": "educational",
            "degree_or_certificate": "MD General Medicine",
            "institution": "NTRUHS",
            "year_completed": 2020,
        },
        format="json",
    )
    assert qual_resp.status_code == 201

    soon_expiry = (timezone.localdate() + timedelta(days=10)).isoformat()
    cred_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/credentials/",
        {
            "credential_name": "APMC Medical Registration",
            "registration_number": "APMC-991122",
            "issuing_authority": "Andhra Pradesh Medical Council",
            "issued_date": "2021-05-01",
            "expiry_date": soon_expiry,
        },
        format="json",
    )
    assert cred_resp.status_code == 201
    cred_id = cred_resp.json()["data"]["id"]

    verify_resp = hr_client.post(
        f"/api/v1/hr/credentials/{cred_id}/verify/",
        {"verification_status": VerificationStatus.VERIFIED},
        format="json",
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["data"]["verification_status"] == VerificationStatus.VERIFIED

    exp_resp = hr_client.get("/api/v1/hr/credentials/expiring/?within_days=30")
    assert exp_resp.status_code == 200
    assert len(exp_resp.json()["data"]) == 1

    # Leave record validation failure & success
    bad_leave = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/leave-records/",
        {
            "leave_type": "casual",
            "start_date": "2026-06-10",
            "end_date": "2026-06-08",
            "days_count": "2.0",
        },
        format="json",
    )
    assert bad_leave.status_code == 400

    ok_leave = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/leave-records/",
        {
            "leave_type": "casual",
            "start_date": "2026-06-10",
            "end_date": "2026-06-11",
            "days_count": str(Decimal("2.0")),
            "reason": "Family event",
        },
        format="json",
    )
    assert ok_leave.status_code == 201
    leave_id = ok_leave.data["data"]["id"]
    path = f"/api/v1/hr/leave-records/{leave_id}/"
    assert hr_client.patch(path, {"status": "approved"}, format="json").status_code == 400
    assert hr_client.post(path + "approve/", {}, format="json").status_code == 403
    assert hr_client.post(path + "reject/", {"reason": "self"}, format="json").status_code == 403
    rows = hr_client.get(f"/api/v1/hr/employees/{emp_id}/leave-records/").data["data"]
    assert not rows[0]["can_approve"] and not rows[0]["can_reject"]

    # Training, Performance, Emergency Contact
    tr_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/training/",
        {
            "program_name": "NABH Infection Control",
            "start_date": "2026-05-10",
            "status": "completed",
        },
        format="json",
    )
    assert tr_resp.status_code == 201

    perf_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/performance/",
        {
            "review_period": "2026-H1",
            "review_date": "2026-06-30",
            "rating": 5,
            "summary": "Excellent clinical leadership.",
        },
        format="json",
    )
    assert perf_resp.status_code == 201

    ec_resp = hr_client.post(
        f"/api/v1/hr/employees/{emp_id}/emergency-contacts/",
        {
            "contact_name": "Suresh Nair",
            "relationship": "Spouse",
            "phone": "9000011111",
            "is_primary": True,
        },
        format="json",
    )
    assert ec_resp.status_code == 201

    # Overview endpoint
    ov_resp = hr_client.get("/api/v1/hr/overview/")
    assert ov_resp.status_code == 200
    assert ov_resp.json()["data"]["total_employees"] >= 1


@pytest.mark.django_db
def test_hr_transaction_rollback_on_lifecycle_failure():
    ctx = _create_hr_context()

    class DummyRequest:
        def __init__(self, user):
            self.user = user
            self.META = {}
            self.auth = None

    req = DummyRequest(ctx["hr_user"])

    with (
        patch(
            "apps.hr.services.EmployeeLifecycleEvent.objects.create",
            side_effect=RuntimeError("Simulated DB failure"),
        ),
        pytest.raises(RuntimeError),
    ):
        register_employee(
            request=req,
            validated_data={
                "first_name": "Rollback",
                "last_name": "Test",
                "phone": "9000090000",
                "department": ctx["dept_adm"],
                "designation": ctx["desig_mgr"],
                "employment_type": ctx["emp_type"],
                "joining_date": date(2026, 5, 1),
            },
        )

    assert not Employee.objects.filter(first_name="Rollback").exists()
    assert EmployeeLifecycleEvent.objects.count() == 0

    # Validation failure on invalid doctor profile link also rolls back cleanly
    with pytest.raises(ValidationError):
        register_employee(
            request=req,
            validated_data={
                "first_name": "BadDoctor",
                "last_name": "Link",
                "phone": "9000090001",
                "department": ctx["dept_opd"],
                "designation": ctx["desig_doc"],
                "employment_type": ctx["emp_type"],
                "joining_date": date(2026, 5, 1),
                "doctor_profile_id": "00000000-0000-0000-0000-000000000000",
            },
        )
    assert not Employee.objects.filter(first_name="BadDoctor").exists()


@pytest.mark.django_db
def test_hr_designation_and_iam_profile_scope():
    from apps.appointments.models import DoctorProfile

    context = _create_hr_context()
    client = _login_client("hr.manager.test", "hrms")
    dept = context["dept_opd"]
    designation = context["desig_doc"]
    listed = client.get("/api/v1/hr/designations/", {"department_id": dept.pk})
    assert listed.status_code == 200
    assert str(designation.pk) in listed.content.decode()
    assert str(context["desig_mgr"].pk) not in listed.content.decode()
    doctor = DoctorProfile.objects.create(
        user=context["rec_user"], registration_number="SYN-DOCTOR", department=dept,
    )
    employee = {"department": str(dept.pk), "designation": str(designation.pk),
                "first_name": "Synthetic", "last_name": "Staff", "phone": "9876543210",
                "employment_type": str(context["emp_type"].pk), "joining_date": "2026-01-15",
                "user": str(doctor.user_id), "doctor_profile_id": str(doctor.pk)}
    url = "/api/v1/hr/employees/"
    created = client.post(url, employee, format="json")
    assert created.status_code == 201, created.content
    doctor.refresh_from_db()
    pk = created.json()["data"]["id"]
    assert str(doctor.employee_id) == pk
    details = f"{url}{pk}/"
    mismatch = client.patch(details, {"user": str(context["hr_user"].pk)}, format="json")
    assert mismatch.status_code == 400
    assert Employee.objects.get(pk=pk).user_id == doctor.user_id
    other = HospitalProfile.objects.create(hospital_code="SYN-OTHER", hospital_name="Synthetic")
    foreign = Department.objects.create(hospital=other, code="SYN-OPD", name="Other")
    profile = DoctorProfile.objects.create(
        user=context["limited_user"], department=foreign, registration_number="SYN-FOREIGN",
    )
    denied = client.patch(details, {"user": None, "doctor_profile_id": str(profile.pk)}, format="json")
    assert denied.status_code == 400
    assert Employee.objects.get(pk=pk).doctor_profile_id == doctor.pk
    from types import SimpleNamespace

    from .services import transition_employee_lifecycle, update_employee

    request = SimpleNamespace(user=context["hr_user"])
    original = Employee.objects.get(pk=pk)
    events = EmployeeLifecycleEvent.objects.filter(employee_id=pk)
    before = events.count()
    with pytest.raises(ValidationError, match="cannot change the hospital"):
        transition_employee_lifecycle(request=request, employee=original,
                                      event_type=LifecycleEventType.DEPARTMENT_TRANSFER,
                                      effective_date=date(2026, 2, 1), to_department=foreign)
    with pytest.raises(ValidationError):
        update_employee(request=request, employee=original, validated_data={"department": foreign, "user": None})
    original.refresh_from_db()
    assert original.department_id == dept.pk
    assert events.count() == before
    assert client.patch(details, {"doctor_profile_id": None}, format="json").status_code == 200
    doctor.refresh_from_db()
    assert doctor.employee_id is None
