from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import HospitalProfile

from .models import (
    AccountState,
    IdentityType,
    PatientEnrollmentChallenge,
    PatientEnrollmentPurpose,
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
from .services import (
    PatientEnrollmentError,
    active_grants_for_user,
    create_unlinked_patient_portal_account,
    has_scoped_permission,
    is_workspace_department_authorized,
)


class RestrictedPatientAccessTests(TestCase):
    def setUp(self):
        suffix = timezone.now().strftime("%H%M%S%f")
        self.hospital = HospitalProfile.objects.create(
            hospital_code=f"RPA-{suffix}",
            hospital_name="Restricted Portal Test Hospital",
        )
        self.actor = User.objects.create_superuser(
            username=f"restricted-actor-{suffix}",
            password="Service!ActorPassword44",
            first_name="Service",
        )
        self.role, _ = Role.objects.get_or_create(code="R-14", defaults={"name": "Patient"})
        self.workspace, _ = Workspace.objects.get_or_create(
            slug="patient",
            defaults={
                "portal_index": 22,
                "name": "Patient Portal",
                "audience": "patient",
                "requires_grant": True,
            },
        )
        self.identifier = f"9{suffix[-9:]}"
        self.password = "Restricted!Account774"
        self.challenge = PatientEnrollmentChallenge.objects.create(
            enrollment_identifier=self.identifier,
            purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
            otp_hash="unused-before-verification",
            hospital=self.hospital,
            expires_at=timezone.now() + timedelta(minutes=5),
            delivery_status="submitted",
        )

    def enroll(self):
        with override_settings(
            NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=self.actor.username
        ), patch("apps.iam.services._emit_iam_grant_changed"):
            return create_unlinked_patient_portal_account(
                challenge_id=self.challenge.id,
                identifier=self.identifier,
                otp="314159",
                first_name="Synthetic",
                password=self.password,
                hospital=self.hospital,
            )

    def test_enrollment_provisions_restricted_grant_and_login_without_uhid(self):
        from django.contrib.auth.hashers import make_password

        self.challenge.otp_hash = make_password("314159")
        self.challenge.save(update_fields=["otp_hash"])
        user = self.enroll()
        grant = active_grants_for_user(user).get(workspace=self.workspace)
        self.assertEqual(grant.access_class, "restricted")
        self.assertEqual(grant.hospital_id, self.hospital.id)
        self.assertFalse(hasattr(user, "patient_profile"))
        self.assertFalse(
            is_workspace_department_authorized(
                user, grant, workspace_slug="patient"
            )
        )

        client = APIClient()
        response = client.post(
            "/api/v1/auth/unified-login/",
            {"identifier": self.identifier, "password": self.password, "audience": "patient"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        status = client.get("/api/v1/auth/patient/enrollment-status/")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.data["data"]["status"], "restricted")
        self.assertEqual(client.get("/api/v1/notifications/").status_code, 200)
        self.assertEqual(client.get("/api/v1/appointments/doctors/").status_code, 401)
        self.assertEqual(client.get("/api/v1/patient/clinical-records/").status_code, 401)
        self.assertEqual(client.get("/api/v1/patient/appointments/").status_code, 401)

        permission, _ = Permission.objects.get_or_create(
            module_code="FR-POR",
            resource_code="own_records",
            action=PermissionAction.VIEW,
        )
        RolePermission.objects.get_or_create(
            role=self.role, permission=permission, scope_type=ScopeType.SELF
        )
        self.assertFalse(
            has_scoped_permission(
                user,
                grant,
                module_code="FR-POR",
                resource_code="own_records",
                action=PermissionAction.VIEW,
            )
        )
        me = client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["data"]["effective_permissions"], [])

    def test_missing_service_actor_fails_closed_and_rolls_back_enrollment(self):
        from django.contrib.auth.hashers import make_password

        self.challenge.otp_hash = make_password("314159")
        self.challenge.save(update_fields=["otp_hash"])
        with (
            override_settings(NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=""),
            self.assertRaises(PatientEnrollmentError),
        ):
            create_unlinked_patient_portal_account(
                challenge_id=self.challenge.id,
                identifier=self.identifier,
                otp="314159",
                first_name="Synthetic",
                password=self.password,
                hospital=self.hospital,
            )
        self.assertFalse(User.objects.filter(username=self.identifier).exists())
        self.challenge.refresh_from_db()
        self.assertIsNone(self.challenge.consumed_at)

    def test_non_superuser_service_actor_requires_hospital_scoped_iam_grant(self):
        from django.contrib.auth.hashers import make_password

        self.challenge.otp_hash = make_password("314159")
        self.challenge.save(update_fields=["otp_hash"])
        actor = User.objects.create_user(
            username=f"unscoped-service-actor-{self.identifier}",
            password="Service!ActorPassword44",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
            is_staff=True,
        )
        with (
            override_settings(
                NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=actor.username
            ),
            self.assertRaises(PatientEnrollmentError),
        ):
            create_unlinked_patient_portal_account(
                challenge_id=self.challenge.id,
                identifier=self.identifier,
                otp="314159",
                first_name="Synthetic",
                password=self.password,
                hospital=self.hospital,
            )
        self.assertFalse(User.objects.filter(phone=self.identifier).exists())
        self.challenge.refresh_from_db()
        self.assertIsNone(self.challenge.consumed_at)

    def test_wrong_hospital_or_revoked_enrollment_hides_restricted_grant(self):
        from django.contrib.auth.hashers import make_password

        self.challenge.otp_hash = make_password("314159")
        self.challenge.save(update_fields=["otp_hash"])
        user = self.enroll()
        grant = active_grants_for_user(user).get(workspace=self.workspace)
        other_hospital = HospitalProfile.objects.create(
            hospital_code=f"OTHER-{self.identifier}",
            hospital_name="Other Test Hospital",
        )
        grant.hospital = other_hospital
        grant.save(update_fields=["hospital"])
        self.assertFalse(active_grants_for_user(user).filter(id=grant.id).exists())
        grant.hospital = self.hospital
        grant.save(update_fields=["hospital"])
        self.challenge.revoked_at = timezone.now()
        self.challenge.save(update_fields=["revoked_at"])
        self.assertFalse(active_grants_for_user(user).filter(id=grant.id).exists())

    def test_existing_staff_grant_is_not_restricted_by_patient_rules(self):
        staff_role, _ = Role.objects.get_or_create(code="R-05", defaults={"name": "Receptionist"})
        staff = User.objects.create_user(
            username=f"staff-{self.identifier}",
            password="Staff!Password774",
            first_name="Staff",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        assignment = UserRole.objects.create(
            user=staff,
            role=staff_role,
            valid_from=timezone.now(),
            assigned_by=self.actor,
        )
        reception_workspace, _ = Workspace.objects.get_or_create(
            slug="reception",
            defaults={
                "portal_index": 2,
                "name": "Reception",
                "audience": "staff",
                "requires_grant": True,
            },
        )
        grant = WorkspaceGrant.objects.create(
            user_role=assignment,
            workspace=reception_workspace,
            valid_from=timezone.now(),
            approved_by=self.actor,
        )
        self.assertTrue(active_grants_for_user(staff).filter(id=grant.id).exists())
        response = APIClient().post(
            "/api/v1/auth/login/",
            {
                "username": staff.username,
                "password": "Staff!Password774",
                "workspace_slug": "reception",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
