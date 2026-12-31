import re
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from django.db import close_old_connections, connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import DocumentNumberSequence
from apps.audit.models import AuditEvent
from apps.common.idempotency import IdempotencyLeaseLostError
from apps.common.models import IdempotencyStatus, RequestIdempotency
from apps.iam.models import UserSession
from apps.patients.dependencies import shared_dependency_status
from apps.patients.models import Patient

DEP_STATUS = shared_dependency_status()
HAS_A_CP01 = (
    DEP_STATUS["administration_allocate_uhid"]
    and DEP_STATUS["common_request_idempotency"]
    and DEP_STATUS["iam_portal_permission"]
)

SKIP_REASON = (
    "BLOCKED — SHARED DEPENDENCY: P01-A-CP01 "
    "(administration.allocate_uhid, common.RequestIdempotency, iam.PortalPermission) "
    "not yet merged/accepted in integration/sprint-01."
)


@pytest.mark.skipif(not HAS_A_CP01, reason=SKIP_REASON)
@pytest.mark.django_db(transaction=True)
def test_a_cp01_live_uhid_and_idempotency_concurrent_pg_registration():
    """Real PostgreSQL concurrency test against live A-CP01 UHID & RequestIdempotency."""
    from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures

    fx = _seed_iam_patient_fixtures()

    def submit_same_key(_idx: int):
        close_old_connections()
        try:
            c = APIClient()
            _attach_session(c, fx["rec_user"], fx["rec_grant"])
            return c.post(
                "/api/v1/patients/",
                data={"first_name": "Concurrent", "approximate_age": 31},
                format="json",
                HTTP_IDEMPOTENCY_KEY="live-concurrent-key-1",
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit_same_key, [1, 2]))

    codes = sorted(r.status_code for r in responses)
    assert codes in ([200, 201], [201, 409])
    assert Patient.objects.count() == 1
    patient = Patient.objects.get()
    assert re.fullmatch(r"NC-\d{4}-\d{6}", patient.uhid)
    assert RequestIdempotency.objects.filter(
        scope="FR-PAT:register",
        actor_user=fx["rec_user"],
        idempotency_key="live-concurrent-key-1",
        status=IdempotencyStatus.COMPLETED,
    ).count() == 1


@pytest.mark.skipif(not HAS_A_CP01, reason=SKIP_REASON)
@pytest.mark.django_db(transaction=True)
def test_a_cp01_concurrent_distinct_keys_unique_uhids_and_rollback_safety():
    """Distinct concurrent registrations allocate unique sequential UHIDs and fence rollbacks."""
    from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures

    fx = _seed_iam_patient_fixtures()

    def submit_distinct(idx: int):
        close_old_connections()
        try:
            c = APIClient()
            _attach_session(c, fx["rec_user"], fx["rec_grant"])
            return c.post(
                "/api/v1/patients/",
                data={"first_name": f"ParallelPatient{idx}", "approximate_age": 20 + idx},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"live-distinct-key-{idx}",
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(submit_distinct, [1, 2, 3, 4]))

    assert all(r.status_code == 201 for r in responses)
    uhids = [r.json()["data"]["uhid"] for r in responses]
    assert len(set(uhids)) == 4
    assert Patient.objects.count() == 4

    # Simulated lease-loss inside Tx 2 rolls back patient + audit + leaves idempotency clean for retry
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])
    seq_before = DocumentNumberSequence.objects.get(document_type="UHID").current_value
    with patch(
        "apps.patients.dependencies.complete_idempotency_lease",
        side_effect=IdempotencyLeaseLostError("Simulated Tx 2 fence loss"),
    ):
        lost = client.post(
            "/api/v1/patients/",
            data={"first_name": "FenceLost", "approximate_age": 44},
            format="json",
            HTTP_IDEMPOTENCY_KEY="live-fence-loss-key",
        )
    assert lost.status_code == 409
    assert lost.json()["error"]["code"] == "IDEMPOTENCY_REQUEST_IN_PROGRESS"
    assert Patient.objects.count() == 4
    assert DocumentNumberSequence.objects.get(document_type="UHID").current_value == seq_before

    recovered = client.post(
        "/api/v1/patients/",
        data={"first_name": "FenceLost", "approximate_age": 44},
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-fence-loss-key",
    )
    assert recovered.status_code == 201
    assert Patient.objects.count() == 5


@pytest.mark.skipif(not HAS_A_CP01, reason=SKIP_REASON)
@pytest.mark.django_db
def test_a_cp01_idempotent_replay_conflict_and_auth_revocation_guard():
    """Live PG replay returns 200, conflict returns 409, and revoked caller cannot replay."""
    from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures

    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    payload = {"first_name": "Meena", "last_name": "Devi", "approximate_age": 38}
    created = client.post(
        "/api/v1/patients/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-replay-guard-1",
    )
    assert created.status_code == 201
    uhid = created.json()["data"]["uhid"]
    patient_id = created.json()["data"]["id"]

    # Identical retry replays 200 without duplicating patient, UHID, or AuditEvent
    replay = client.post(
        "/api/v1/patients/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-replay-guard-1",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == patient_id
    assert replay.json()["data"]["uhid"] == uhid
    assert Patient.objects.count() == 1
    assert AuditEvent.objects.filter(action="patient.registered", patient_id=patient_id).count() == 1

    # Different payload with same key -> 409 IDEMPOTENCY_PAYLOAD_CONFLICT
    conflict = client.post(
        "/api/v1/patients/",
        data={"first_name": "Meena Changed", "approximate_age": 38},
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-replay-guard-1",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    # Revoke workspace grant on active session before replay -> 403 without disclosing patient data
    fx["rec_grant"].revoked_at = timezone.now()
    fx["rec_grant"].save(update_fields=["revoked_at"])
    grant_revoked_replay = client.post(
        "/api/v1/patients/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-replay-guard-1",
    )
    assert grant_revoked_replay.status_code == 401
    assert uhid not in grant_revoked_replay.content.decode("utf-8")
    fx["rec_grant"].revoked_at = None
    fx["rec_grant"].save(update_fields=["revoked_at"])

    # Revoke active session before replay -> 401 and must NOT disclose stored patient payload
    UserSession.objects.filter(user=fx["rec_user"]).update(revoked_at=timezone.now())
    revoked_replay = client.post(
        "/api/v1/patients/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="live-replay-guard-1",
    )
    assert revoked_replay.status_code == 401
    assert uhid not in revoked_replay.content.decode("utf-8")
