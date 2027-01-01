"""Request/response shapes proposed for the future PAT enrollment API.

These serializers are not wired to routes. They validate transport shape only;
they do not define accepted evidence types or authorize an actor.
"""

from rest_framework import serializers

from .models import (
    FirstVisitVerificationState,
    PatientIdentityVerificationState,
    PatientPortalEnrollmentState,
)


class PatientIdentityVerificationRequestSerializer(serializers.Serializer):
    evidence_references = serializers.ListField(
        child=serializers.CharField(max_length=500, trim_whitespace=True),
        required=True,
        allow_empty=True,
        max_length=64,
    )


class PatientIdentityVerificationDecisionSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(
        choices=(
            PatientIdentityVerificationState.VERIFIED,
            PatientIdentityVerificationState.REJECTED,
        )
    )
    decision_code = serializers.CharField(max_length=64, trim_whitespace=True, allow_blank=False)


class PatientPortalEnrollmentRequestSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()


class PatientPortalEnrollmentStatusQuerySerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()


class PatientIdentityVerificationResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    hospital_id = serializers.UUIDField()
    state = serializers.ChoiceField(choices=PatientIdentityVerificationState.choices)
    created = serializers.BooleanField()
    requested_at = serializers.DateTimeField()


class PatientIdentityVerificationDecisionResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    hospital_id = serializers.UUIDField()
    state = serializers.ChoiceField(choices=PatientIdentityVerificationState.choices)
    decision_code = serializers.CharField()
    policy_version = serializers.CharField()
    decided_at = serializers.DateTimeField()


class PatientPortalEnrollmentResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    hospital_id = serializers.UUIDField()
    state = serializers.ChoiceField(choices=PatientPortalEnrollmentState.choices)
    created = serializers.BooleanField()
    requested_at = serializers.DateTimeField()


class PatientPortalEnrollmentStatusSerializer(serializers.Serializer):
    """Minimum persisted operational state for an authorized PAT detail view."""

    enrollment_request_id = serializers.UUIDField(allow_null=True)
    state = serializers.ChoiceField(
        choices=PatientPortalEnrollmentState.choices,
        allow_null=True,
    )
    requested_at = serializers.DateTimeField(allow_null=True)


class PatientPortalProvisionResponseSerializer(serializers.Serializer):
    enrollment_request_id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    state = serializers.ChoiceField(choices=PatientPortalEnrollmentState.choices)
    username = serializers.CharField()
    activation_credential = serializers.CharField(allow_blank=True, read_only=True)
    created = serializers.BooleanField()


class FirstVisitVerificationRequestSerializer(serializers.Serializer):
    candidate_patient_id = serializers.UUIDField()


class FirstVisitVerificationReviewSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(
        choices=(FirstVisitVerificationState.VERIFIED, FirstVisitVerificationState.REJECTED)
    )
    decision_code = serializers.CharField(max_length=64, trim_whitespace=True, allow_blank=False)
    evidence_references = serializers.ListField(
        child=serializers.CharField(max_length=500, trim_whitespace=True),
        required=True,
        allow_empty=False,
        max_length=64,
    )


class FirstVisitVerificationStatusSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    appointment_id = serializers.UUIDField()
    candidate_patient_id = serializers.UUIDField()
    candidate_patient_name = serializers.CharField()
    candidate_patient_uhid = serializers.CharField()
    candidate_identity_status = serializers.CharField()
    hospital_id = serializers.UUIDField()
    state = serializers.ChoiceField(choices=FirstVisitVerificationState.choices)
    requested_by_id = serializers.UUIDField()
    requested_at = serializers.DateTimeField()
    reviewed_by_id = serializers.UUIDField(allow_null=True)
    reviewed_at = serializers.DateTimeField(allow_null=True)
    decision_code = serializers.CharField()
    policy_version = serializers.CharField()
    portal_account_owner_confirmed_at = serializers.DateTimeField(allow_null=True)
    link_available = serializers.BooleanField()
    link_blocker = serializers.CharField(allow_blank=True)
    linked_by_id = serializers.UUIDField(allow_null=True)
    linked_at = serializers.DateTimeField(allow_null=True)
    created = serializers.BooleanField(required=False)


class FirstVisitVerificationQueueItemSerializer(FirstVisitVerificationStatusSerializer):
    """Minimal identity and provenance needed by a policy-authorized verifier."""

    appointment_number = serializers.CharField()
    portal_user_id = serializers.UUIDField()
    evidence_references = serializers.ListField(child=serializers.CharField())


class MyFirstVisitVerificationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    appointment_id = serializers.UUIDField()
    appointment_number = serializers.CharField()
    state = serializers.ChoiceField(choices=FirstVisitVerificationState.choices)
    account_owner_confirmed = serializers.BooleanField()
    account_owner_confirmed_at = serializers.DateTimeField(allow_null=True)
