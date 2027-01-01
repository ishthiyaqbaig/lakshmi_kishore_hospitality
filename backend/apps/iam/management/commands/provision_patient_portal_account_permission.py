from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.administration.models import HospitalProfile
from apps.audit.models import AuditEvent, AuditOutcome
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    ScopeType,
    User,
)
from apps.iam.role_policy_models import HospitalRolePermission
from apps.iam.services import active_grants_for_user, has_scoped_permission

PERMISSION_IDENTITY = ("FR-IAM", "patient_portal_account", PermissionAction.CREATE)
APPROVED_ROLE_CODE = "R-05"
APPROVED_SCOPE = ScopeType.HOSPITAL
ACTOR_PERMISSION = ("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)


def _authorized_context(*, hospital_id, lock=False):
    actor_username = str(
        getattr(settings, "NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME", "")
    ).strip()
    if not actor_username:
        raise CommandError("Configured Patient IAM service actor is unavailable.")

    actor_query = User.objects.filter(username=actor_username)
    if lock:
        actor_query = actor_query.select_for_update()
    actor = actor_query.first()
    if (
        actor is None
        or not actor.is_active
        or actor.account_state != AccountState.ACTIVE
        or actor.identity_type != IdentityType.STAFF
    ):
        raise CommandError("Configured Patient IAM service actor is inactive or invalid.")

    hospital_query = HospitalProfile.objects.filter(id=hospital_id, is_active=True)
    if lock:
        hospital_query = hospital_query.select_for_update()
    hospital = hospital_query.first()
    if hospital is None:
        raise CommandError("The selected active hospital does not exist.")

    grant_query = active_grants_for_user(actor).filter(
        workspace__slug="administration",
        user_role__role__code="R-01",
        hospital_id=hospital.id,
        access_class="clinical",
    )
    if lock:
        grant_query = grant_query.select_for_update(of=("self",))
    grants = list(
        grant_query
        .order_by("id")[:2]
    )
    if len(grants) != 1:
        raise CommandError(
            "Exactly one active R-01 Administration grant for the selected hospital is required."
        )
    grant = grants[0]
    if not has_scoped_permission(
        actor,
        grant,
        module_code=ACTOR_PERMISSION[0],
        resource_code=ACTOR_PERMISSION[1],
        action=ACTOR_PERMISSION[2],
    ):
        raise CommandError(
            "The configured actor lacks hospital-scoped FR-IAM users administer_access."
        )
    return actor, hospital


def provision_patient_portal_account_permission(*, hospital_id, apply=False):
    """Ensure the one approved R-05 hospital binding, with an explicit IAM actor."""
    with transaction.atomic():
        actor, hospital = _authorized_context(hospital_id=hospital_id, lock=apply)
        role_query = Role.objects.filter(code=APPROVED_ROLE_CODE, is_active=True)
        if apply:
            role_query = role_query.select_for_update()
        role_rows = list(role_query[:2])
        if len(role_rows) != 1:
            raise CommandError("The approved Reception role R-05 is missing or ambiguous.")
        role = role_rows[0]

        permission_query = Permission.objects.filter(
            module_code=PERMISSION_IDENTITY[0],
            resource_code=PERMISSION_IDENTITY[1],
            action=PERMISSION_IDENTITY[2],
        )
        if apply:
            permission_query = permission_query.select_for_update()
        permission_rows = list(permission_query[:2])
        if len(permission_rows) > 1:
            raise CommandError("The approved permission catalogue entry is ambiguous.")
        permission = permission_rows[0] if permission_rows else None

        if permission and role.role_permissions.filter(
            permission=permission, scope_type=APPROVED_SCOPE
        ).exists():
            raise CommandError(
                "A global R-05 hospital binding already exists; review its scope before proceeding."
            )

        existing_override = None
        if permission:
            override_query = HospitalRolePermission.objects.filter(
                hospital=hospital,
                role=role,
                permission=permission,
                scope_type=APPROVED_SCOPE,
            )
            if apply:
                override_query = override_query.select_for_update()
            existing_override = override_query.first()
            if existing_override and not existing_override.enabled:
                raise CommandError(
                    "An explicit disabled hospital override exists; refusing to override it."
                )

        permission_would_be_created = permission is None
        binding_would_be_created = existing_override is None
        if not apply:
            return {
                "permission_would_be_created": permission_would_be_created,
                "binding_would_be_created": binding_would_be_created,
                "already_configured": not permission_would_be_created
                and not binding_would_be_created,
            }

        locked_hospital = HospitalProfile.objects.select_for_update().get(id=hospital.id)
        locked_role = Role.objects.select_for_update().get(id=role.id, is_active=True)
        permission, permission_created = Permission.objects.get_or_create(
            module_code=PERMISSION_IDENTITY[0],
            resource_code=PERMISSION_IDENTITY[1],
            action=PERMISSION_IDENTITY[2],
            defaults={"description": ""},
        )

        if locked_role.role_permissions.filter(
            permission=permission, scope_type=APPROVED_SCOPE
        ).exists():
            raise CommandError(
                "A global R-05 hospital binding exists; refusing to broaden or alter it."
            )

        binding, binding_created = HospitalRolePermission.objects.get_or_create(
            hospital=locked_hospital,
            role=locked_role,
            permission=permission,
            scope_type=APPROVED_SCOPE,
            defaults={"enabled": True, "updated_by": actor},
        )
        if not binding_created and not binding.enabled:
            raise CommandError(
                "An explicit disabled hospital override exists; refusing to override it."
            )

        changed = permission_created or binding_created
        if changed:
            AuditEvent.objects.create(
                actor_user=actor,
                actor_role_code="R-01",
                action="iam.role_permission.changed",
                module_code="FR-IAM",
                resource_type="RolePermission",
                resource_id=binding.id,
                hospital_id=locked_hospital.id,
                outcome=AuditOutcome.SUCCESS,
                reason="Provision approved Reception Patient Portal account permission.",
                before_snapshot={
                    "permission_present": not permission_created,
                    "hospital_binding_present": not binding_created,
                },
                after_snapshot={
                    "module_code": PERMISSION_IDENTITY[0],
                    "resource_code": PERMISSION_IDENTITY[1],
                    "action": PERMISSION_IDENTITY[2],
                    "role_code": APPROVED_ROLE_CODE,
                    "scope": APPROVED_SCOPE,
                    "enabled": binding.enabled,
                    "hospital_id": str(locked_hospital.id),
                },
            )

    return {
        "permission_created": permission_created,
        "hospital_binding_created": binding_created,
        "already_configured": not changed,
    }


class Command(BaseCommand):
    help = "Preview or provision the approved Reception Patient Portal account permission."

    def add_arguments(self, parser):
        parser.add_argument("--hospital-id", required=True)
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Apply the narrowly scoped permission provisioning; default is a dry run.",
        )

    def handle(self, *args, **options):
        try:
            result = provision_patient_portal_account_permission(
                hospital_id=options["hospital_id"], apply=options["apply"]
            )
        except (ValueError, TypeError, ValidationError) as exc:
            raise CommandError("A valid hospital UUID is required.") from exc

        if options["apply"]:
            self.stdout.write(self.style.SUCCESS(f"Provisioning result: {result}"))
        else:
            self.stdout.write(f"Dry run: {result}")
