import uuid
from types import SimpleNamespace
import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import PermissionDenied
from apps.iam.models import Permission, RolePermission, ScopeType, User, UserRole, WorkspaceGrant
from apps.iam.test_security_integration import iam_fixture, iam_admin_client
from apps.administration.models import HospitalProfile, Department
from apps.administration.approval_models import DepartmentalApprovalVersion
from apps.procurement.models import PurchaseRequisition, RequisitionStatus
from apps.procurement.services import approve_record, resolve_active_approved_policy, ProcurementPolicyPending


@pytest.mark.django_db
def test_managed_purchase_policy_lifecycle_and_domain_consumption(iam_fixture, iam_admin_client):
    fx = iam_fixture
    grant = fx["grant_admin"]
    grant.user_role.department = fx["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    for module, resource, action in (("FR-ADM", "master_data", "view"), ("FR-ADM", "master_data", "configure"),
          ("FR-PRO", "approval_policies", "view"), ("FR-PRO", "approval_policies", "configure"),
          ("FR-PRO", "approval_policies", "approve"), ("FR-PRO", "requisitions", "approve")):
        p, _ = Permission.objects.get_or_create(module_code=module, resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=grant.user_role.role, permission=p, scope_type=ScopeType.HOSPITAL)
    client = iam_admin_client
    path = "/api/v1/admin/approval-policies/"
    payload = {"workflow": "procurement.purchase_approval", "reason": "Synthetic policy",
               "max_requisition_amount": "1000.00", "max_po_amount": "2000.00"}
    assert client.post(path, {**payload, "department": str(fx["dept_rec"].id)}, format="json").status_code == 400
    assert client.post(path, {**payload, "workflow": "finance.universal"}, format="json").status_code == 400
    draft = client.post(path, payload, format="json")
    assert draft.status_code == 201, draft.content
    version = draft.json()["data"]["id"]
    assert client.post(path + version + "/activate/").status_code == 403
    second = User.objects.create_user(username="second-" + uuid.uuid4().hex, password="SyntheticPass!99",
        identity_type="staff", account_state="active", is_active=True)
    assignment = UserRole.objects.create(user=second, role=grant.user_role.role, department=fx["dept_rec"],
        valid_from=timezone.now(), assigned_by=fx["admin_user"], is_active=True)
    WorkspaceGrant.objects.create(user_role=assignment, workspace=grant.workspace, valid_from=timezone.now(), approved_by=fx["admin_user"])
    reviewer = APIClient()
    assert reviewer.post("/api/v1/auth/login/", {"username": second.username, "password": "SyntheticPass!99",
        "workspace_slug": "administration"}, format="json").status_code == 200
    assert reviewer.post(path + version + "/activate/").status_code == 200
    hospital = fx["dept_rec"].hospital
    policy = resolve_active_approved_policy(hospital)
    from apps.procurement.serializers import ProcurementApprovalPolicySerializer
    assert ProcurementApprovalPolicySerializer(policy).data["managed_by_administration"] is True
    assert DepartmentalApprovalVersion.objects.get(id=version).procurement_policy_id == policy.id
    req = PurchaseRequisition.objects.create(department=fx["dept_rec"], requested_by=fx["admin_user"],
        status=RequisitionStatus.SUBMITTED)
    maker = SimpleNamespace(user=fx["admin_user"], active_grant=grant, META={})
    with pytest.raises(PermissionDenied):
        approve_record(request=maker, record=req, record_type="Requisition")
    req.refresh_from_db()
    assert req.status == RequisitionStatus.SUBMITTED
    checker = SimpleNamespace(user=second, active_grant=assignment.workspace_grants.first(), META={})
    approve_record(request=checker, record=req, record_type="Requisition")
    req.refresh_from_db()
    assert req.status == RequisitionStatus.APPROVED
    # Department-only domain approval cannot authorize another department.
    other_dept = Department.objects.create(hospital=hospital, code="D-" + uuid.uuid4().hex[:8], name="Synthetic other")
    RolePermission.objects.filter(role=grant.user_role.role, permission__module_code="FR-PRO",
        permission__resource_code="requisitions", permission__action="approve").update(scope_type=ScopeType.DEPARTMENT)
    other_req = PurchaseRequisition.objects.create(department=other_dept, requested_by=fx["admin_user"],
        status=RequisitionStatus.SUBMITTED)
    with pytest.raises(PermissionDenied):
        approve_record(request=checker, record=other_req, record_type="Requisition")
    other_req.refresh_from_db()
    assert other_req.status == RequisitionStatus.SUBMITTED
    from apps.audit.models import AuditEvent
    assert AuditEvent.objects.filter(action="adm.approval_policy.activate", resource_id=version).exists()
    second_draft = client.post(path, {**payload, "max_requisition_amount": "500.00", "reason": "Synthetic revision"}, format="json")
    second_version = second_draft.json()["data"]["id"]
    assert reviewer.post(path + second_version + "/activate/").status_code == 200
    assert DepartmentalApprovalVersion.objects.get(id=version).status == "superseded"
    assert resolve_active_approved_policy(hospital).id != policy.id
    assert client.post(path + second_version + "/deactivate/").status_code == 200
    with pytest.raises(ProcurementPolicyPending):
        resolve_active_approved_policy(hospital)
    assert client.get(path).json()["data"]["versions"][0]["status"] == "inactive"
    foreign = HospitalProfile.objects.create(hospital_code="F-" + uuid.uuid4().hex[:12], hospital_name="Synthetic foreign")
    foreign_dept = Department.objects.create(hospital=foreign, code="F-" + uuid.uuid4().hex[:8], name="Synthetic foreign")
    outsider = User.objects.create_user(username="outside-" + uuid.uuid4().hex, password="SyntheticPass!99",
        identity_type="staff", account_state="active", is_active=True)
    foreign_role = UserRole.objects.create(user=outsider, role=grant.user_role.role, department=foreign_dept,
        valid_from=timezone.now(), assigned_by=fx["admin_user"], is_active=True)
    WorkspaceGrant.objects.create(user_role=foreign_role, workspace=grant.workspace, valid_from=timezone.now(),
                                  approved_by=fx["admin_user"])
    outside = APIClient()
    assert outside.post("/api/v1/auth/login/", {"username": outsider.username, "password": "SyntheticPass!99",
        "workspace_slug": "administration"}, format="json").status_code == 200
    assert outside.get(path).json()["data"]["versions"] == []
    assert outside.post(path + second_version + "/activate/").status_code == 404



@pytest.mark.django_db
def test_approval_policy_transition_denies_view_only_user(iam_fixture, iam_admin_client):
    """GOV-035: ApprovalPolicyTransitionView must reject view-only users at the view layer."""
    fx = iam_fixture
    grant = fx["grant_admin"]
    grant.user_role.department = fx["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    for module, resource, action in (
        ("FR-ADM", "master_data", "view"),
        ("FR-PRO", "approval_policies", "view"),
    ):
        p, _ = Permission.objects.get_or_create(
            module_code=module, resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=grant.user_role.role, permission=p, scope_type=ScopeType.HOSPITAL
        )
    resp = iam_admin_client.post(
        f"/api/v1/admin/approval-policies/{uuid.uuid4()}/activate/"
    )
    assert resp.status_code == 403
