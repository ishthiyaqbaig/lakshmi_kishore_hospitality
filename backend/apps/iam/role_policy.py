from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.views import APIView

from apps.administration.services import active_hospital_for_grant
from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .models import Permission, PermissionAction, Role, RolePermission, ScopeType
from .permissions import PortalPermission
from .role_policy_models import HospitalRolePermission

# Other modules still derive scope from their canonical role bindings.
MANAGED_MODULES = frozenset(("FR-IAM", "FR-ADM", "FR-SYS"))


def grant_bindings(grant, *, module_code=None, resource_code=None, action=None):
    if grant is None:
        return []
    role_id = grant.user_role.role_id
    filters = {}
    if module_code is not None:
        filters["permission__module_code"] = module_code
    if resource_code is not None:
        filters["permission__resource_code"] = resource_code
    if action is not None:
        filters["permission__action"] = action
    defaults = RolePermission.objects.filter(role_id=role_id, **filters).select_related("permission")
    if module_code is not None and module_code not in MANAGED_MODULES:
        return list(defaults)
    department = grant.user_role.department
    if department:
        hospital_id = department.hospital_id
    else:
        from apps.administration.models import HospitalProfile
        ids = list(HospitalProfile.objects.filter(is_active=True).values_list("id", flat=True)[:2])
        hospital_id = ids[0] if len(ids) == 1 else None
    if hospital_id is None:
        return list(defaults.exclude(permission__module_code__in=MANAGED_MODULES))
    overrides = list(HospitalRolePermission.objects.filter(hospital_id=hospital_id, role_id=role_id,
        permission__module_code__in=MANAGED_MODULES, **filters).select_related("permission"))
    keys = {(r.permission_id, r.scope_type) for r in overrides}
    return [r for r in defaults if (r.permission_id, r.scope_type) not in keys] + [r for r in overrides if r.enabled]


class RolePolicyView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-IAM", "roles", PermissionAction.VIEW), ("FR-IAM", "roles", PermissionAction.CONFIGURE)],
        "PUT": [("FR-IAM", "roles", PermissionAction.CONFIGURE)],
    }
    required_permissions = [("FR-IAM", "roles", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        role_id = request.query_params.get("role")
        role = self.role(role_id)
        defaults = {(str(b.permission_id), b.scope_type): True for b in RolePermission.objects.filter(role=role)}
        overrides = {(str(b.permission_id), b.scope_type): b.enabled for b in
            HospitalRolePermission.objects.filter(hospital=hospital, role=role)}
        actor = {(b.permission_id, b.scope_type) for b in grant_bindings(request.active_grant)}
        rows = []
        for p in Permission.objects.filter(module_code__in=MANAGED_MODULES).order_by("module_code", "resource_code", "action"):
            for scope in (ScopeType.HOSPITAL, ScopeType.DEPARTMENT, ScopeType.ASSIGNED_PATIENT, ScopeType.SELF):
                key = (str(p.id), scope)
                if key in defaults or key in overrides or (p.id, scope) in actor:
                    rows.append({"permission": str(p.id), "module": p.module_code, "resource": p.resource_code,
                        "action": p.action, "scope": scope, "enabled": overrides.get(key, defaults.get(key, False)),
                        "delegable": (p.id, ScopeType.HOSPITAL) in actor})
        return api_success({"role": str(role.id), "code": role.code, "bindings": rows}, request=request)

    @staticmethod
    def role(value):
        try:
            import uuid
            value = uuid.UUID(str(value))
        except (ValueError, TypeError):
            raise serializers.ValidationError({"role": "Use a valid role ID."}) from None
        from rest_framework.generics import get_object_or_404
        return get_object_or_404(Role, id=value)

    def put(self, request):
        session = request.auth
        if not session or session.auth_strength != "mfa" or session.created_at < timezone.now() - timedelta(minutes=15):
            raise PermissionDenied("Recent multi-factor authentication is required.")
        hospital = active_hospital_for_grant(request.active_grant)
        role = self.role(request.data.get("role"))
        if role.id == request.active_grant.user_role.role_id:
            raise PermissionDenied("An administrator cannot change their active role.")
        class Input(serializers.Serializer):
            permission = serializers.UUIDField()
            scope = serializers.ChoiceField(choices=ScopeType.choices)
            enabled = serializers.BooleanField()
            reason = serializers.CharField(max_length=500)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        permission = Permission.objects.filter(id=v["permission"]).first()
        if not permission or permission.module_code not in MANAGED_MODULES:
            raise serializers.ValidationError({"permission": "Permission is outside the managed module scope."})
        # Delegation is bounded by the actor's own effective scope.
        if not any(b.permission_id == permission.id and b.scope_type == ScopeType.HOSPITAL for b in grant_bindings(request.active_grant)):
            raise PermissionDenied("Only permissions held at hospital scope may be delegated.")
        with transaction.atomic():
            from apps.administration.models import HospitalProfile
            HospitalProfile.objects.select_for_update().get(id=hospital.id)
            row, _ = HospitalRolePermission.objects.get_or_create(hospital=hospital, role=role, permission=permission,
                scope_type=v["scope"], defaults={"enabled": False, "updated_by": request.user})
            default = RolePermission.objects.filter(role=role, permission=permission, scope_type=v["scope"]).exists()
            before = row.enabled if _ else default
            row.enabled, row.updated_by = v["enabled"], request.user
            row.save()
            record_audit_event(request=request, action="iam.role_permission.changed", module_code="FR-IAM",
                resource_type="Role", resource_id=role.id, reason=v["reason"],
                before_snapshot={"permission": str(permission.id), "scope": v["scope"], "enabled": before},
                after_snapshot={"permission": str(permission.id), "scope": v["scope"], "enabled": row.enabled})
        return api_success({"enabled": row.enabled}, request=request)

class RoleDashboardCatalogView(APIView):
    """Observed active role/workspace grants in the current hospital, without user identities."""
    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)]
    allowed_workspaces = ("administration",)
    allowed_role_codes = ("R-01",)
    audit_module_code = "FR-IAM"

    def get(self, request):
        from django.db.models import Q

        from apps.administration.models import HospitalProfile

        from .models import AccountState, WorkspaceGrant
        from .services import scoped_iam_users
        hospital = active_hospital_for_grant(request.active_grant)
        now = timezone.now()
        scope = Q(user_role__department__hospital=hospital)
        if HospitalProfile.objects.filter(is_active=True).count() == 1:
            scope |= Q(user_role__department__isnull=True)
        rows = WorkspaceGrant.objects.filter(
            scope, user_role__user__in=scoped_iam_users(request.active_grant),
            user_role__user__is_active=True, user_role__user__account_state=AccountState.ACTIVE,
            user_role__is_active=True, user_role__role__is_active=True,
            user_role__valid_from__lte=now, valid_from__lte=now, revoked_at__isnull=True,
            workspace__is_enabled=True, workspace__audience="staff",
        ).filter(Q(user_role__valid_until__isnull=True) | Q(user_role__valid_until__gt=now)
        ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now)).values_list(
            "user_role__role_id", "workspace_id", "workspace__slug", "workspace__name"
        ).distinct().order_by("user_role__role_id", "workspace__name")
        grouped = {}
        for role_id, workspace_id, slug, name in rows:
            grouped.setdefault(str(role_id), []).append({"id": str(workspace_id), "slug": slug, "name": name})
        return api_success([{"role_id": role_id, "dashboards": dashboards}
                            for role_id, dashboards in grouped.items()], request=request)
