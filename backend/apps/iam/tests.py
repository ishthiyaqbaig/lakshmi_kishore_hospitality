from django.test import SimpleTestCase

from .constants import BASELINE_ROLES, V4_PORTALS


class IamConstantsTests(SimpleTestCase):
    def test_baseline_roles_count_and_codes(self):
        self.assertEqual(len(BASELINE_ROLES), 17)
        codes = [r[0] for r in BASELINE_ROLES]
        self.assertEqual(codes[0], "R-01")
        self.assertEqual(codes[-1], "R-17")

    def test_v4_portals_count_and_public_grant_flag(self):
        self.assertEqual(len(V4_PORTALS), 24)
        public = [p for p in V4_PORTALS if p["audience"] == "public"]
        self.assertEqual(len(public), 1)
        self.assertFalse(public[0]["requires_grant"])
        for portal in V4_PORTALS:
            if portal["audience"] != "public":
                self.assertTrue(portal["requires_grant"])
from django.db import IntegrityError
from django.test import TestCase

from .models import PatientEnrollmentChallenge, PatientEnrollmentPurpose
from .services import (
    PatientEnrollmentError,
    create_patient_enrollment_challenge,
    verify_patient_enrollment_challenge,
)


class PatientEnrollmentChallengeModelTests(TestCase):
    def test_otp_is_stored_as_hash_field_and_purpose_is_explicit(self):
        challenge = PatientEnrollmentChallenge.objects.create(
            enrollment_identifier="9876543210",
            purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
            otp_hash="hashed-value",
        )
        self.assertEqual(challenge.otp_hash, "hashed-value")
        self.assertEqual(challenge.purpose, PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT)

    def test_only_one_active_challenge_per_identifier_and_purpose(self):
        values = dict(enrollment_identifier="9876543210", purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT, otp_hash="hash")
        PatientEnrollmentChallenge.objects.create(**values)
        with self.assertRaises(IntegrityError):
            PatientEnrollmentChallenge.objects.create(**values)

    def test_service_hashes_and_verifies_generated_otp(self):
        challenge_id, otp = create_patient_enrollment_challenge(identifier="9876543210")
        self.assertNotEqual(PatientEnrollmentChallenge.objects.get(id=challenge_id).otp_hash, otp)
        self.assertEqual(verify_patient_enrollment_challenge(challenge_id=challenge_id, identifier="9876543210", otp=otp), challenge_id)

    def test_wrong_otp_increments_attempts(self):
        challenge_id, _ = create_patient_enrollment_challenge(identifier="9876543210")
        with self.assertRaises(PatientEnrollmentError):
            verify_patient_enrollment_challenge(challenge_id=challenge_id, identifier="9876543210", otp="000000")
        self.assertEqual(PatientEnrollmentChallenge.objects.get(id=challenge_id).attempt_count, 1)
