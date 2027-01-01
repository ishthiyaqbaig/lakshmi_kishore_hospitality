from datetime import timedelta
from uuid import uuid4

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from apps.appointments.models import Appointment
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.billing.models import Invoice
from apps.iam.models import (
    AccountState,
    IdentityType,
    PatientPortalActivationChallenge,
    Permission,
    PermissionAction,
    RolePermission,
    ScopeType,
    User,
    WorkspaceGrant,
)
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.enrollment_services import request_patient_portal_enrollment
from apps.patients.models import IdentityStatus, Patient, PatientPortalEnrollmentRequest

POLICY_SETTINGS = {
    "PATIENT_ENROLLMENT_POLICY_APPROVED": True,
    "PATIENT_ENROLLMENT_POLICY_PROVIDER": "apps.patients.enrollment_services.ApprovedHospitalEnrollmentPolicy",
    "PATIENT_ENROLLMENT_POLICY_VERSION": "synthetic-enrollment-policy-v1",
    "NEXTCARE_PATIENT_PORTAL_ACTIVATION_CREDENTIAL_TTL_SECONDS": 3600,
}


def _grant_reception_enrollment_permissions(fixtures):
    grant = fixtures["rec_grant"]
    grant.hospital = fixtures["hospital"]
    grant.save(update_fields=["hospital"])
    role = grant.user_role.role
    for module, resource, action in (
        ("FR-PAT", "patient", PermissionAction.UPDATE),
        ("FR-IAM", "patient_portal_account", PermissionAction.CREATE),
    ):
        permission, _ = Permission.objects.get_or_create(
            module_code=module,
            resource_code=resource,
            action=action,
        )
        RolePermission.objects.get_or_create(
            role=role,
            permission=permission,
            scope_type=ScopeType.HOSPITAL,
        )


@pytest.mark.django_db
@override_settings(**POLICY_SETTINGS)
def test_reception_provision_once_patient_activates_and_logs_in_with_canonical_patient():
    fixtures = seed_appointment_fixtures()
    _grant_reception_enrollment_permissions(fixtures)
    patient = fixtures["patient_1"]
    patient.identity_status = IdentityStatus.VERIFIED
    patient.mobile_primary = "9123456780"
    patient.save(update_fields=["identity_status", "mobile_primary", "updated_at"])

    # This completed encounter predates account provisioning. Activation must
    # expose this same historical record without creating clinical or billing data.
    historical_encounter = Encounter.objects.create(
        encounter_number="ENC-ENR-HISTORICAL-001",
        patient=patient,
        department=fixtures["opd_dept"],
        doctor=fixtures["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        reason="Synthetic pre-provisioning historical encounter",
    )
    other_patient_encounter = Encounter.objects.create(
        encounter_number="ENC-ENR-HISTORICAL-OTHER-001",
        patient=fixtures["patient_2"],
        department=fixtures["opd_dept"],
        doctor=fixtures["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        reason="Synthetic other-patient encounter",
    )
    patient_id = patient.id
    patient_uhid = patient.uhid
    patient_portal_user_id = patient.portal_user_id
    before_activation_counts = (
        Appointment.objects.filter(patient=patient).count(),
        Encounter.objects.filter(patient=patient).count(),
        Invoice.objects.filter(patient_id=patient.id).count(),
    )

    policy_request = APIRequestFactory().post("/api/v1/patients/enrollments/")
    policy_request.user = fixtures["rec_user"]
    policy_request.active_grant = fixtures["rec_grant"]
    policy_request.request_id = str(uuid4())
    enrollment, created = request_patient_portal_enrollment(
        policy_request,
        patient=patient,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="synthetic-provision-enrollment-001",
    )
    assert created is True
    original_patient_values = (patient.id, patient.uhid, patient.portal_user_id)

    client = APIClient()
    _attach_session(client, fixtures["rec_user"], fixtures["rec_grant"])
    provisioned = client.post(
        f"/api/v1/patients/enrollments/{enrollment.id}/provision/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-provision-idempotency-001",
    )
    assert provisioned.status_code == 201, provisioned.content
    result = provisioned.json()["data"]
    assert result["enrollment_request_id"] == str(enrollment.id)
    assert result["patient_id"] == str(patient.id)
    assert result["state"] == "activation_pending"
    assert result["created"] is True
    raw_credential = result["activation_credential"]
    assert len(raw_credential) >= 32

    patient.refresh_from_db()
    enrollment.refresh_from_db()
    account = User.objects.get(id=patient.portal_user_id)
    challenge = PatientPortalActivationChallenge.objects.get(user=account)
    grant = WorkspaceGrant.objects.get(user_role__user=account, workspace__slug="patient")
    assert (patient.id, patient.uhid) == original_patient_values[:2]
    assert patient.portal_user_id is not None
    assert enrollment.state == "activation_pending"
    assert account.identity_type == IdentityType.PATIENT
    assert account.account_state == AccountState.INVITED
    assert account.is_active is False
    assert grant.hospital_id == fixtures["hospital"].id
    assert challenge.credential_hash != raw_credential
    assert challenge.credential_hash == __import__("hashlib").sha256(raw_credential.encode()).hexdigest()
    assert all(
        raw_credential not in str(event.after_snapshot)
        for event in AuditEvent.objects.all()
    )

    # The released-record endpoint requires the canonical patient self-scope
    # grant. Restricted access still cannot use this grant before activation.
    own_records_permission, _ = Permission.objects.get_or_create(
        module_code="FR-POR",
        resource_code="own_records",
        action=PermissionAction.VIEW,
    )
    RolePermission.objects.get_or_create(
        role=grant.user_role.role,
        permission=own_records_permission,
        scope_type=ScopeType.SELF,
    )

    replay = client.post(
        f"/api/v1/patients/enrollments/{enrollment.id}/provision/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-provision-idempotency-001",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["activation_credential"] == ""
    assert replay.json()["data"]["created"] is False
    assert User.objects.filter(phone="9123456780").count() == 1

    patient_password = "Synthetic!PatientPortalPassword970"
    activated = client.post(
        "/api/v1/auth/patient/enrollment/activate/",
        {"activation_credential": raw_credential, "password": patient_password},
        format="json",
    )
    assert activated.status_code == 200, activated.content
    assert activated.json()["data"] == {"activated": True, "username": account.username}
    account.refresh_from_db()
    challenge.refresh_from_db()
    enrollment.refresh_from_db()
    patient.refresh_from_db()
    assert account.is_active is True
    assert account.account_state == AccountState.ACTIVE
    assert challenge.consumed_at is not None
    assert enrollment.state == "active"
    assert patient.portal_user_id == account.id
    assert patient.uhid == original_patient_values[1]

    replay_activation = client.post(
        "/api/v1/auth/patient/enrollment/activate/",
        {"activation_credential": raw_credential, "password": patient_password},
        format="json",
    )
    assert replay_activation.status_code == 400

    patient_client = APIClient()
    login = patient_client.post(
        "/api/v1/auth/unified-login/",
        {"identifier": account.username, "password": patient_password, "audience": "patient"},
        format="json",
    )
    assert login.status_code == 200, login.content
    status = patient_client.get("/api/v1/auth/patient/enrollment-status/")
    assert status.status_code == 200, status.content
    assert status.json()["data"]["status"] == "linked"
    assert status.json()["data"]["clinical_linked"] is True

    historical_records = patient_client.get("/api/v1/patient/clinical-records/")
    assert historical_records.status_code == 200, historical_records.content
    historical_rows = historical_records.json()["data"]["completed_encounters"]
    assert [row["id"] for row in historical_rows] == [str(historical_encounter.id)]
    assert historical_rows[0]["encounter_number"] == "ENC-ENR-HISTORICAL-001"
    assert all(row["id"] != str(other_patient_encounter.id) for row in historical_rows)
    assert patient_client.get("/api/v1/patients/").status_code == 403

    patient.refresh_from_db()
    assert (patient.id, patient.uhid, patient.portal_user_id) == (
        patient_id,
        patient_uhid,
        account.id,
    )
    assert patient_portal_user_id is None
    assert Patient.objects.filter(id=patient_id).count() == 1
    assert (
        Appointment.objects.filter(patient=patient).count(),
        Encounter.objects.filter(patient=patient).count(),
        Invoice.objects.filter(patient_id=patient.id).count(),
    ) == before_activation_counts
    assert User.objects.filter(phone="9123456780").count() == 1
    assert Encounter.objects.filter(encounter_number="ENC-ENR-HISTORICAL-001").count() == 1


@pytest.mark.django_db
@override_settings(**POLICY_SETTINGS)
def test_expired_activation_credential_cannot_activate_or_login_and_can_be_reissued(caplog):
    fixtures = seed_appointment_fixtures()
    _grant_reception_enrollment_permissions(fixtures)
    patient = fixtures["patient_1"]
    patient.identity_status = IdentityStatus.VERIFIED
    patient.mobile_primary = "9123456781"
    patient.save(update_fields=["identity_status", "mobile_primary", "updated_at"])

    policy_request = APIRequestFactory().post("/api/v1/patients/enrollments/")
    policy_request.user = fixtures["rec_user"]
    policy_request.active_grant = fixtures["rec_grant"]
    policy_request.request_id = str(uuid4())
    enrollment, _ = request_patient_portal_enrollment(
        policy_request,
        patient=patient,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="synthetic-expiry-enrollment-001",
    )
    receptionist = APIClient()
    _attach_session(receptionist, fixtures["rec_user"], fixtures["rec_grant"])
    first = receptionist.post(
        f"/api/v1/patients/enrollments/{enrollment.id}/provision/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-expiry-provision-001",
    )
    assert first.status_code == 201, first.content
    expired_credential = first.json()["data"]["activation_credential"]
    assert expired_credential
    patient.refresh_from_db()
    account = User.objects.get(id=patient.portal_user_id)
    challenge = PatientPortalActivationChallenge.objects.get(user=account)
    PatientPortalActivationChallenge.objects.filter(id=challenge.id).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )

    patient_password = "Synthetic!PatientPortalPassword971"
    expired_activation = receptionist.post(
        "/api/v1/auth/patient/enrollment/activate/",
        {"activation_credential": expired_credential, "password": patient_password},
        format="json",
    )
    assert expired_activation.status_code == 400
    assert expired_activation.json()["error"]["code"] == "PATIENT_PORTAL_ACTIVATION_REJECTED"
    account.refresh_from_db()
    patient.refresh_from_db()
    enrollment.refresh_from_db()
    challenge.refresh_from_db()
    assert account.account_state == AccountState.INVITED
    assert account.is_active is False
    assert patient.portal_user_id == account.id
    assert enrollment.state == "activation_pending"
    assert challenge.consumed_at is None

    login = APIClient().post(
        "/api/v1/auth/unified-login/",
        {"identifier": account.username, "password": patient_password, "audience": "patient"},
        format="json",
    )
    assert login.status_code != 200
    assert not account.sessions.filter(
        revoked_at__isnull=True, expires_at__gt=timezone.now()
    ).exists()

    reissued = receptionist.post(
        f"/api/v1/patients/enrollments/{enrollment.id}/provision/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-expiry-provision-002",
    )
    assert reissued.status_code == 201, reissued.content
    fresh_credential = reissued.json()["data"]["activation_credential"]
    assert fresh_credential and fresh_credential != expired_credential
    assert User.objects.filter(phone="9123456781").count() == 1
    assert PatientPortalActivationChallenge.objects.filter(user=account).count() == 2

    replay_expired = receptionist.post(
        "/api/v1/auth/patient/enrollment/activate/",
        {"activation_credential": expired_credential, "password": patient_password},
        format="json",
    )
    assert replay_expired.status_code == 400
    new_password = "Synthetic!PatientPortalPassword972"
    activated = receptionist.post(
        "/api/v1/auth/patient/enrollment/activate/",
        {"activation_credential": fresh_credential, "password": new_password},
        format="json",
    )
    assert activated.status_code == 200, activated.content
    patient.refresh_from_db()
    account.refresh_from_db()
    assert patient.portal_user_id == account.id
    assert account.is_active is True
    assert account.account_state == AccountState.ACTIVE
    assert User.objects.filter(phone="9123456781").count() == 1
    assert expired_credential not in caplog.text
    assert fresh_credential not in caplog.text
    assert all(
        secret not in str((event.before_snapshot, event.after_snapshot, event.reason))
        for event in AuditEvent.objects.all()
        for secret in (expired_credential, fresh_credential)
    )


@pytest.mark.django_db
@override_settings(**POLICY_SETTINGS)
def test_reception_provision_denies_missing_permission_without_creating_account():
    fixtures = seed_appointment_fixtures()
    fixtures["rec_grant"].hospital = fixtures["hospital"]
    fixtures["rec_grant"].save(update_fields=["hospital"])
    patient = fixtures["patient_1"]
    patient.identity_status = IdentityStatus.VERIFIED
    patient.save(update_fields=["identity_status", "updated_at"])
    enrollment = PatientPortalEnrollmentRequest.objects.create(
        patient=patient,
        hospital=fixtures["hospital"],
        requested_by=fixtures["rec_user"],
        idempotency_key_hash="a" * 64,
        request_fingerprint="b" * 64,
    )
    client = APIClient()
    _attach_session(client, fixtures["rec_user"], fixtures["rec_grant"])

    denied = client.post(
        f"/api/v1/patients/enrollments/{enrollment.id}/provision/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="synthetic-denied-provision-001",
    )
    assert denied.status_code == 403
    patient.refresh_from_db()
    enrollment.refresh_from_db()
    assert patient.portal_user_id is None
    assert enrollment.state == "requested"
    assert not PatientPortalActivationChallenge.objects.exists()
