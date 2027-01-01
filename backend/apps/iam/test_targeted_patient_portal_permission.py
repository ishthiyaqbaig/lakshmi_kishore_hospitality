from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.audit.models import AuditEvent
from apps.iam.models import Permission, PermissionAction, RolePermission, ScopeType
from apps.iam.role_policy_models import HospitalRolePermission

pytest_plugins = ("apps.iam.test_security_integration",)


COMMAND = "provision_patient_portal_account_permission"
ACTOR_SETTING = "NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME"
PERMISSION = {
    "module_code": "FR-IAM",
    "resource_code": "patient_portal_account",
    "action": PermissionAction.CREATE,
}


def _authorized_actor(settings, fixture):
    grant = fixture["grant_admin"]
    hospital = fixture["dept_rec"].hospital
    grant.hospital = hospital
    grant.save(update_fields=["hospital"])
    setattr(settings, ACTOR_SETTING, fixture["admin_user"].username)
    return fixture["admin_user"]


def _run(fixture, *, apply=False):
    call_command(
        COMMAND,
        hospital_id=str(fixture["dept_rec"].hospital_id),
        apply=apply,
        verbosity=0,
    )


@pytest.mark.db
def test_dry_run_previews_only_without_creating_permission_binding_or_audit(settings, iam_fixture):
    _authorized_actor(settings, iam_fixture)

    _run(iam_fixture)

    assert not Permission.objects.filter(**PERMISSION).exists()
    assert not HospitalRolePermission.objects.filter(
        hospital=iam_fixture["dept_rec"].hospital, role=iam_fixture["role_rec"]
    ).exists()
    assert not AuditEvent.objects.filter(action="iam.role_permission.changed").exists()


@pytest.mark.db
def test_apply_creates_only_reception_hospital_override_and_audits_idempotently(
    settings, iam_fixture
):
    actor = _authorized_actor(settings, iam_fixture)
    unrelated, _ = Permission.objects.get_or_create(
        module_code="FR-TEST", resource_code="kept", action=PermissionAction.VIEW
    )
    preserved, _ = RolePermission.objects.get_or_create(
        role=iam_fixture["role_rec"], permission=unrelated, scope_type=ScopeType.DEPARTMENT
    )

    _run(iam_fixture, apply=True)

    permission = Permission.objects.get(**PERMISSION)
    binding = HospitalRolePermission.objects.get(
        hospital=iam_fixture["dept_rec"].hospital,
        role=iam_fixture["role_rec"],
        permission=permission,
        scope_type=ScopeType.HOSPITAL,
    )
    assert binding.enabled is True
    assert binding.updated_by_id == actor.id
    assert not RolePermission.objects.filter(
        role=iam_fixture["role_rec"], permission=permission
    ).exists()
    assert RolePermission.objects.filter(id=preserved.id).exists()

    events = AuditEvent.objects.filter(
        action="iam.role_permission.changed", resource_id=binding.id
    )
    assert events.count() == 1
    event = events.get()
    assert event.actor_user_id == actor.id
    assert event.actor_role_code == "R-01"
    assert event.hospital_id == iam_fixture["dept_rec"].hospital_id
    assert event.after_snapshot["role_code"] == "R-05"
    assert event.after_snapshot["scope"] == ScopeType.HOSPITAL

    _run(iam_fixture, apply=True)
    assert Permission.objects.filter(**PERMISSION).count() == 1
    assert HospitalRolePermission.objects.filter(
        hospital=iam_fixture["dept_rec"].hospital,
        role=iam_fixture["role_rec"],
        permission=permission,
        scope_type=ScopeType.HOSPITAL,
        enabled=True,
    ).count() == 1
    assert events.count() == 1


@pytest.mark.db
def test_existing_permission_is_reused_without_changing_its_description(settings, iam_fixture):
    _authorized_actor(settings, iam_fixture)
    permission = Permission.objects.create(**PERMISSION, description="Existing IAM catalog text")

    _run(iam_fixture, apply=True)

    permission.refresh_from_db()
    assert permission.description == "Existing IAM catalog text"
    assert HospitalRolePermission.objects.filter(
        hospital=iam_fixture["dept_rec"].hospital,
        role=iam_fixture["role_rec"],
        permission=permission,
    ).exists()


@pytest.mark.db
def test_unconfigured_or_unauthorized_actor_cannot_create_permission(settings, iam_fixture):
    settings.NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME = ""
    with pytest.raises(CommandError, match="service actor is unavailable"):
        _run(iam_fixture, apply=True)

    settings.NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME = iam_fixture["rec_user"].username
    with pytest.raises(CommandError, match="active R-01 Administration grant"):
        _run(iam_fixture, apply=True)

    assert not Permission.objects.filter(**PERMISSION).exists()


@pytest.mark.db
def test_actor_cannot_provision_for_a_hospital_outside_its_active_grant(settings, iam_fixture):
    _authorized_actor(settings, iam_fixture)
    from apps.administration.models import HospitalProfile

    other_hospital = HospitalProfile.objects.create(
        hospital_code="LKSH-OTHER",
        hospital_name="Other synthetic hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    with pytest.raises(CommandError, match="active R-01 Administration grant"):
        call_command(
            COMMAND,
            hospital_id=str(other_hospital.id),
            apply=True,
            verbosity=0,
        )
    assert not Permission.objects.filter(**PERMISSION).exists()


@pytest.mark.db
def test_existing_global_or_disabled_binding_is_never_overridden(settings, iam_fixture):
    _authorized_actor(settings, iam_fixture)
    permission = Permission.objects.create(**PERMISSION)
    RolePermission.objects.create(
        role=iam_fixture["role_rec"], permission=permission, scope_type=ScopeType.HOSPITAL
    )
    with pytest.raises(CommandError, match="global R-05"):
        _run(iam_fixture, apply=True)
    assert not HospitalRolePermission.objects.filter(permission=permission).exists()

    RolePermission.objects.filter(role=iam_fixture["role_rec"], permission=permission).delete()
    HospitalRolePermission.objects.create(
        hospital=iam_fixture["dept_rec"].hospital,
        role=iam_fixture["role_rec"],
        permission=permission,
        scope_type=ScopeType.HOSPITAL,
        enabled=False,
        updated_by=iam_fixture["admin_user"],
    )
    with pytest.raises(CommandError, match="disabled hospital override"):
        _run(iam_fixture, apply=True)
    assert not HospitalRolePermission.objects.get(permission=permission).enabled


@pytest.mark.db
def test_audit_failure_rolls_back_permission_and_hospital_binding(settings, iam_fixture):
    _authorized_actor(settings, iam_fixture)
    with (
        patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("audit unavailable")),
        pytest.raises(RuntimeError, match="audit unavailable"),
    ):
        _run(iam_fixture, apply=True)

    assert not Permission.objects.filter(**PERMISSION).exists()
    assert not HospitalRolePermission.objects.filter(role=iam_fixture["role_rec"]).exists()
