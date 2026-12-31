from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from django.contrib.auth.hashers import check_password
from django.test import override_settings
from rest_framework.test import APIClient

from apps.administration.models import HospitalProfile
from apps.iam.models import (
    AccountState,
    IdentityType,
    PatientEnrollmentChallenge,
    Role,
    User,
    Workspace,
    WorkspaceGrant,
)


@pytest.mark.django_db
@override_settings(NEXTCARE_HOSPITAL_CODE="ENR-HTTP")
def test_enrollment_http_request_verify_complete_and_status_contract():
    hospital = HospitalProfile.objects.create(
        hospital_code="ENR-HTTP", hospital_name="Synthetic Enrollment Hospital", is_active=True
    )
    Role.objects.get_or_create(code="R-14", defaults={"name": "Patient"})
    Workspace.objects.get_or_create(
        slug="patient",
        defaults={
            "portal_index": 22,
            "name": "Patient Portal",
            "audience": "patient",
            "requires_grant": True,
            "is_enabled": True,
        },
    )
    actor = User.objects.create_superuser(
        username="enrollment-http-actor-" + uuid4().hex[:10],
        password="Synthetic!ServiceActorPassword91",
        first_name="Synthetic Service Actor",
    )
    phone = "9" + str(uuid4().int % 1_000_000_000).zfill(9)
    patient_password = "Synthetic!PatientPassword91"
    User.objects.create_user(
        username="syntheticpatient",
        first_name="Existing",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.INVITED,
        is_active=False,
    )
    delivered = Mock(return_value={"id": "synthetic-provider-reference"})
    client = APIClient()

    with (
        override_settings(
            NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER="synthetic.sender",
            NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=actor.username,
        ),
        patch("apps.iam.services.import_string", return_value=delivered),
        patch("apps.iam.services._emit_iam_grant_changed"),
    ):
        requested = client.post(
            "/api/v1/auth/patient/enrollment/otp/request/",
            {"phone": phone},
            format="json",
        )
        assert requested.status_code == 202
        challenge_id = requested.json()["data"]["challenge_id"]
        challenge = PatientEnrollmentChallenge.objects.get(id=challenge_id)
        otp = delivered.call_args.kwargs["code"]
        assert challenge.hospital_id == hospital.id
        assert challenge.delivery_status == "submitted"
        assert challenge.last_sent_at is not None
        assert challenge.otp_hash != otp
        assert check_password(otp, challenge.otp_hash)
        assert delivered.call_args.kwargs["recipient"] == phone

        bad_code = client.post(
            "/api/v1/auth/patient/enrollment/otp/verify/",
            {
                "challenge_id": challenge_id,
                "phone": phone,
                "otp": "000000" if otp != "000000" else "000001",
            },
            format="json",
        )
        assert bad_code.status_code == 400
        assert bad_code.json()["error"]["code"] == "PATIENT_ENROLLMENT_INVALID"

        verified = client.post(
            "/api/v1/auth/patient/enrollment/otp/verify/",
            {"challenge_id": challenge_id, "phone": phone, "otp": otp},
            format="json",
        )
        assert verified.status_code == 200
        assert verified.json()["data"]["verified"] is True

        completed = client.post(
            "/api/v1/auth/patient/enrollment/complete/",
            {
                "challenge_id": challenge_id,
                "phone": phone,
                "otp": otp,
                "first_name": "Synthetic",
                "last_name": "Patient",
                "password": patient_password,
            },
            format="json",
        )
        assert completed.status_code == 201
        assert completed.json()["data"]["enrollment_status"] == "restricted"
        assert completed.json()["data"]["username"] == "syntheticpatient2"
        assert "otp" not in completed.json()["data"]
        assert "password" not in completed.json()["data"]

    patient = User.objects.get(username="syntheticpatient2")
    patient_role = Role.objects.get(code="R-14")
    patient_workspace = Workspace.objects.get(slug="patient")
    grant = WorkspaceGrant.objects.get(
        user_role__user=patient, user_role__role=patient_role, workspace=patient_workspace
    )
    assert patient.identity_type == IdentityType.PATIENT
    assert patient.account_state == AccountState.ACTIVE
    assert grant.access_class == "restricted"
    assert grant.hospital_id == hospital.id
    assert not hasattr(patient, "patient_profile")

    login = client.post(
        "/api/v1/auth/login/",
        {"username": patient.username, "password": patient_password, "workspace_slug": "patient"},
        format="json",
    )
    assert login.status_code == 200
    status = client.get("/api/v1/auth/patient/enrollment-status/")
    assert status.status_code == 200
    assert status.json()["data"]["status"] == "restricted"


@pytest.mark.django_db
@override_settings(NEXTCARE_HOSPITAL_CODE="ENR-HTTP-RESEND")
def test_enrollment_resend_replaces_code_and_enforces_existing_hourly_limit():
    HospitalProfile.objects.create(
        hospital_code="ENR-HTTP-RESEND", hospital_name="Synthetic Resend Hospital", is_active=True
    )
    phone = "8" + str(uuid4().int % 1_000_000_000).zfill(9)
    delivered = Mock(return_value={"id": "synthetic-resend-reference"})
    client = APIClient()

    with (
        override_settings(NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER="synthetic.sender"),
        patch("apps.iam.services.import_string", return_value=delivered),
    ):
        requested = client.post(
            "/api/v1/auth/patient/enrollment/otp/request/", {"phone": phone}, format="json"
        )
        assert requested.status_code == 202
        challenge_id = requested.json()["data"]["challenge_id"]
        original_otp = delivered.call_args.kwargs["code"]

        for _ in range(4):
            resent = client.post(
                "/api/v1/auth/patient/enrollment/otp/resend/",
                {"challenge_id": challenge_id, "phone": phone},
                format="json",
            )
            assert resent.status_code == 202
            assert resent.json()["data"]["accepted"] is True

        challenge = PatientEnrollmentChallenge.objects.get(id=challenge_id)
        newest_otp = delivered.call_args.kwargs["code"]
        assert challenge.resend_count == 4
        assert challenge.delivery_status == "submitted"
        assert not check_password(original_otp, challenge.otp_hash)
        assert check_password(newest_otp, challenge.otp_hash)

        limited = client.post(
            "/api/v1/auth/patient/enrollment/otp/resend/",
            {"challenge_id": challenge_id, "phone": phone},
            format="json",
        )
        assert limited.status_code == 202
        assert limited.json()["data"]["accepted"] is False
        assert delivered.call_count == 5


@pytest.mark.django_db
@override_settings(NEXTCARE_HOSPITAL_CODE="ENR-HTTP-NO-SMS")
def test_enrollment_request_without_sms_configuration_fails_closed_without_usable_otp():
    hospital = HospitalProfile.objects.create(
        hospital_code="ENR-HTTP-NO-SMS", hospital_name="Synthetic No SMS Hospital", is_active=True
    )
    phone = "7" + str(uuid4().int % 1_000_000_000).zfill(9)
    response = APIClient().post(
        "/api/v1/auth/patient/enrollment/otp/request/", {"phone": phone}, format="json"
    )
    assert response.status_code == 202
    challenge_id = response.json()["data"]["challenge_id"]
    challenge = PatientEnrollmentChallenge.objects.get(
        enrollment_identifier=phone, hospital=hospital
    )
    assert str(challenge.id) != challenge_id
    assert challenge.delivery_status == "failed"
    assert challenge.invalidated_at is not None
