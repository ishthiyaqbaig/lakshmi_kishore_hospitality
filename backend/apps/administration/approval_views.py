from rest_framework import serializers
from rest_framework.views import APIView
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.iam.services import has_scoped_permission
from apps.common.responses import api_success
from .approval_models import DepartmentalApprovalVersion
from .approval_policy import CATALOGUE, UNSUPPORTED, PolicyInput, create_version, describe, transition
from .services import active_hospital_for_grant


class ApprovalPolicyView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"GET": [("FR-ADM", "master_data", PermissionAction.VIEW)],
                      "POST": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)]}
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-ADM"

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        def allowed(module, resource, action):
            return has_scoped_permission(request.user, request.active_grant, module_code=module,
                                         resource_code=resource, action=action)
        domain_view = allowed("FR-PRO", "approval_policies", PermissionAction.VIEW)
        admin_configure = allowed("FR-ADM", "master_data", PermissionAction.CONFIGURE)
        capabilities = {"configure": admin_configure and allowed("FR-PRO", "approval_policies", PermissionAction.CONFIGURE),
                        "activate": allowed("FR-PRO", "approval_policies", PermissionAction.APPROVE),
                        "deactivate": admin_configure and allowed("FR-PRO", "approval_policies", PermissionAction.CONFIGURE)}
        rows = DepartmentalApprovalVersion.objects.filter(hospital=hospital).select_related("procurement_policy").order_by("-version") if domain_view else []
        return api_success({"catalogue": CATALOGUE, "unsupported": UNSUPPORTED, "capabilities": capabilities,
                            "versions": [describe(row) for row in rows]}, request=request)

    def post(self, request):
        active_hospital_for_grant(request.active_grant)
        serializer = PolicyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return api_success(describe(create_version(request, serializer.validated_data)), request=request, status=201)


class ApprovalPolicyTransitionView(ApprovalPolicyView):
    permission_map = {"POST": [("FR-PRO", "approval_policies", PermissionAction.VIEW)]}

    def post(self, request, version_id, action):
        from apps.iam.permissions import check_portal_permission

        if action == "activate":
            check_portal_permission(
                request,
                required_permissions=[("FR-PRO", "approval_policies", PermissionAction.APPROVE)],
                allowed_workspaces=("administration",),
                audit_module_code="FR-ADM",
                audit_resource_type="DepartmentalApprovalVersion",
            )
        elif action == "deactivate":
            check_portal_permission(
                request,
                required_permissions=[
                    ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
                    ("FR-PRO", "approval_policies", PermissionAction.CONFIGURE),
                ],
                allowed_workspaces=("administration",),
                audit_module_code="FR-ADM",
                audit_resource_type="DepartmentalApprovalVersion",
            )
        row = transition(request, version_id, action)
        return api_success(describe(row), request=request)
