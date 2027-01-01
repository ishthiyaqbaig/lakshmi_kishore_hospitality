import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent, AuditOutcome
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


@pytest.mark.django_db
class TestAuditEventViewerAPI:
    def _create_actor(
        self, *, username: str, role_code: str, role_name: str, ws_slug: str, grant_audit: bool
    ):
        now = timezone.now()
        password = "Str0ngTest#Password91"
        user = User.objects.create_user(
            username=username,
            password=password,
            first_name="Audit",
            last_name="Tester",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        role, _ = Role.objects.get_or_create(
            code=role_code, defaults={"name": role_name, "is_system_role": True, "is_active": True}
        )
        if grant_audit:
            perm, _ = Permission.objects.get_or_create(
                module_code="FR-SYS", resource_code="audit", action=PermissionAction.VIEW
            )
            RolePermission.objects.get_or_create(
                role=role, permission=perm, scope_type=ScopeType.HOSPITAL
            )
        ws, _ = Workspace.objects.get_or_create(
            slug=ws_slug,
            defaults={
                "portal_index": 0 if ws_slug == "administration" else 1 if ws_slug == "management" else 2,
                "name": ws_slug.title(),
                "audience": "staff",
                "accent_hex": "#102D43",
                "requires_grant": True,
                "is_enabled": True,
            },
        )
        from apps.administration.models import Department, HospitalProfile

        hospital, _ = HospitalProfile.objects.get_or_create(
            hospital_code="SYS-TEST", defaults={"hospital_name": "Synthetic audit hospital"}
        )
        department, _ = Department.objects.get_or_create(
            hospital=hospital, code="SYS-TEST", defaults={"name": "Synthetic administration"}
        )
        ur = UserRole.objects.create(
            department=department,
            user=user, role=role, valid_from=now, assigned_by=user, is_active=True
        )
        WorkspaceGrant.objects.create(
            user_role=ur, workspace=ws, valid_from=now, approved_by=user
        )
        client = APIClient()
        login_res = client.post(
            "/api/v1/auth/login/",
            {"username": username, "password": password, "workspace_slug": ws_slug},
            format="json",
        )
        assert login_res.status_code == 200, login_res.content
        return client, user

    def test_authorized_admin_and_auditor_list_and_redact_sensitive_fields(self):
        admin_client, admin_user = self._create_actor(
            username="audit.admin",
            role_code="R-01",
            role_name="Hospital Administrator",
            ws_slug="administration",
            grant_audit=True,
        )
        auditor_client, _ = self._create_actor(
            username="audit.auditor",
            role_code="R-15",
            role_name="Auditor",
            ws_slug="management",
            grant_audit=True,
        )

        AuditEvent.objects.create(
            actor_user=admin_user,
            actor_role_code="R-01",
            action="patient.view",
            module_code="FR-PAT",
            resource_type="Patient",
            resource_id=uuid.uuid4(),
            patient_id=uuid.uuid4(),
            outcome=AuditOutcome.SUCCESS,
            reason="Sensitive free text phone=9999999999",
            ip_address="192.168.1.25",
            user_agent="Mozilla/5.0 SecretAgent",
            before_snapshot={"first_name": "SecretPatient"},
            after_snapshot={"password_hash": "pbkdf2_secret"},
        )
        AuditEvent.objects.create(
            actor_user=admin_user,
            actor_role_code="R-01",
            action="auth.permission_denied",
            module_code="FR-OPD",
            resource_type="Encounter",
            outcome=AuditOutcome.DENIED,
            reason="missing_permission",
        )

        res = admin_client.get("/api/v1/audit/events/?module_code=FR-PAT&outcome=success")
        assert res.status_code == 200
        body = res.json()
        assert body["meta"]["pagination"]["count"] == 1
        row = body["data"][0]
        assert row["actor_username"] == "audit.admin"
        assert row["module_code"] == "FR-PAT"
        assert row["outcome"] == "success"
        assert row["event_time_ist"].endswith("IST")
        scoped = admin_client.get(
            "/api/v1/audit/events/?actor=audit.admin&resource_type=Patient&date_from=2020-01-01&date_to=2099-12-31"
        )
        assert scoped.status_code == 200
        assert scoped.json()["meta"]["pagination"]["count"] == 1
        for sensitive_key in (
            "patient_id",
            "before_snapshot",
            "after_snapshot",
            "ip_address",
            "user_agent",
            "reason",
            "password",
        ):
            assert sensitive_key not in row

        auditor_res = auditor_client.get("/api/v1/audit/events/?outcome=denied")
        assert auditor_res.status_code == 200
        assert auditor_res.json()["meta"]["pagination"]["count"] >= 1

    def test_unauthorized_roles_and_unauthenticated_denied(self):
        anon = APIClient()
        assert anon.get("/api/v1/audit/events/").status_code == 401

        doc_client, _ = self._create_actor(
            username="audit.doc",
            role_code="R-03",
            role_name="Doctor",
            ws_slug="doctor",
            grant_audit=False,
        )
        assert doc_client.get("/api/v1/audit/events/").status_code == 403

        admin_client, _ = self._create_actor(
            username="audit.admin2",
            role_code="R-01",
            role_name="Hospital Administrator",
            ws_slug="administration",
            grant_audit=True,
        )
        bad_outcome = admin_client.get("/api/v1/audit/events/?outcome=invalid_state")
        assert bad_outcome.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_database_rejects_raw_audit_event_update_and_delete():
    from django.db import DatabaseError, connection, transaction

    if connection.vendor != "postgresql":
        pytest.skip("Database-level audit immutability trigger is PostgreSQL-specific.")

    event = AuditEvent.objects.create(
        action="system.immutability_test",
        module_code="FR-SYS",
        resource_type="AuditEvent",
    )

    with (
        pytest.raises(DatabaseError, match="append-only"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE audit_events SET source_system = %s WHERE id = %s",
            ["tampered", event.id],
        )

    with (
        pytest.raises(DatabaseError, match="append-only"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM audit_events WHERE id = %s", [event.id])

    assert AuditEvent.objects.filter(id=event.id, source_system="nextcare").exists()



@pytest.mark.django_db
def test_operational_error_list_view_returns_redacted_sys_failures(iam_fixture, iam_admin_client):
    from apps.audit.operational_errors import record_operational_error
    from apps.iam.models import Permission, RolePermission, ScopeType

    fx = iam_fixture
    grant = fx["grant_admin"]
    p, _ = Permission.objects.get_or_create(
        module_code="FR-SYS", resource_code="audit", action="view"
    )
    RolePermission.objects.get_or_create(
        role=grant.user_role.role, permission=p, scope_type=ScopeType.HOSPITAL
    )
    record_operational_error(exception=RuntimeError("sensitive secret detail"), source="api")
    resp = iam_admin_client.get("/api/v1/audit/errors/")
    assert resp.status_code == 200
    rows = resp.json()["data"]
    assert any(r["action"] == "sys.operational_failure" for r in rows)
    assert "sensitive secret detail" not in str(rows)
