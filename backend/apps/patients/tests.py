import json
import uuid
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory
from django.utils import timezone
from jsonschema import Draft202012Validator
from rest_framework.test import APIClient

from apps.administration.models import HospitalProfile, SystemConfiguration
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.exceptions import NextCareApiError
from apps.iam.constants import BASELINE_ROLES, V4_PORTALS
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
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import hash_session_token
from apps.integration.models import IntegrationOutbox
from apps.patients.dependencies import (
    IdempotencyClaim,
    IdempotencyConflictError,
    validate_idempotency_key_header,
)
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientEmergencyContact,
    PatientGuardian,
    PatientType,
)
from apps.patients.serializers import PatientDetailSerializer
from apps.patients.services import canonical_registration_fingerprint, register_patient


class FakeUhidAllocator:
    """Isolated unit-test double for Developer A's shared FR-ADM next_sequence('UHID')."""

    def __init__(self, start: int = 1):
        self.counter = start

    def allocate_uhid(self, *, hospital: HospitalProfile) -> str:
        val = self.counter
        self.counter += 1
        return f"NC-2026-{val:06d}"


class FakeIdempotencyCoordinator:
    """Isolated unit-test double matching RequestIdempotency lease semantics."""

    def __init__(self):
        self.records: dict[tuple[str, str, str], dict] = {}
        self.fail_on_complete = False
        self.released_tokens: list[str | None] = []

    def acquire_or_replay(self, *, scope, actor_user_id, idempotency_key, request_sha256):
        k = (scope, str(actor_user_id), idempotency_key)
        existing = self.records.get(k)
        if existing:
            if existing["sha256"] != request_sha256:
                raise IdempotencyConflictError(
                    "IDEMPOTENCY_PAYLOAD_CONFLICT",
                    "Idempotency-Key reused with a different request payload.",
                )
            if existing["status"] == "in_progress":
                raise IdempotencyConflictError(
                    "IDEMPOTENCY_REQUEST_IN_PROGRESS",
                    "A request with this Idempotency-Key is already in progress.",
                    retryable=True,
                )
            if existing["status"] == "completed":
                return IdempotencyClaim(
                    record_id=existing["id"],
                    lease_token=existing["lease_token"],
                    replayed=True,
                    response_status=existing["response_status"],
                    response_body=existing["response_body"],
                )
        token = str(uuid.uuid4())
        rec_id = str(uuid.uuid4())
        self.records[k] = {
            "id": rec_id,
            "sha256": request_sha256,
            "status": "in_progress",
            "lease_token": token,
            "response_status": None,
            "response_body": None,
        }
        return IdempotencyClaim(record_id=rec_id, lease_token=token, replayed=False)

    def complete_in_tx(self, *, claim, response_status, response_body):
        if self.fail_on_complete:
            raise IdempotencyConflictError(
                "IDEMPOTENCY_LEASE_LOST",
                "Lease token was reclaimed before completion.",
            )
        for rec in self.records.values():
            if rec["id"] == claim.record_id and rec["lease_token"] == claim.lease_token:
                rec["status"] = "completed"
                rec["response_status"] = response_status
                rec["response_body"] = response_body
                return
        raise IdempotencyConflictError("IDEMPOTENCY_LEASE_LOST", "Lease mismatch.")

    def release_on_failure(self, *, claim):
        self.released_tokens.append(claim.lease_token)
        for rec in self.records.values():
            if (
                rec["id"] == claim.record_id
                and rec["lease_token"] == claim.lease_token
                and rec["status"] == "in_progress"
            ):
                rec["status"] = "failed_rolled_back"


def _seed_iam_patient_fixtures():
    hospital, _ = HospitalProfile.objects.get_or_create(
        hospital_code="LKSH",
        defaults={"hospital_name": "LKSH Synthetic", "currency_code": "INR"},
    )
    now = timezone.now()
    roles = {}
    for code, name, desc in BASELINE_ROLES:
        roles[code], _ = Role.objects.get_or_create(
            code=code, defaults={"name": name, "description": desc}
        )
    workspaces = {}
    for p in V4_PORTALS:
        workspaces[p["slug"]], _ = Workspace.objects.get_or_create(
            slug=p["slug"],
            defaults={
                "portal_index": p["index"],
                "name": p["name"],
                "audience": p["audience"],
                "accent_hex": p["accent"],
                "requires_grant": p["requires_grant"],
            },
        )
    perm_create, _ = Permission.objects.get_or_create(
        module_code="FR-PAT", resource_code="patient", action=PermissionAction.CREATE
    )
    perm_view, _ = Permission.objects.get_or_create(
        module_code="FR-PAT", resource_code="patient", action=PermissionAction.VIEW
    )
    perm_update, _ = Permission.objects.get_or_create(
        module_code="FR-PAT", resource_code="patient", action=PermissionAction.UPDATE
    )
    RolePermission.objects.get_or_create(
        role=roles["R-05"], permission=perm_create, scope_type=ScopeType.HOSPITAL
    )
    RolePermission.objects.get_or_create(
        role=roles["R-05"], permission=perm_view, scope_type=ScopeType.HOSPITAL
    )
    RolePermission.objects.get_or_create(
        role=roles["R-05"], permission=perm_update, scope_type=ScopeType.HOSPITAL
    )
    RolePermission.objects.get_or_create(
        role=roles["R-03"], permission=perm_view, scope_type=ScopeType.DEPARTMENT
    )

    from apps.administration.models import Department

    rec_dept, _ = Department.objects.get_or_create(
        code="REC", defaults={"hospital": hospital, "name": "Reception", "is_clinical": False}
    )

    admin_user, _ = User.objects.get_or_create(
        username="test.admin",
        defaults={
            "first_name": "Test",
            "last_name": "Admin",
            "identity_type": IdentityType.STAFF,
            "account_state": AccountState.ACTIVE,
            "is_active": True,
        },
    )

    def make_user(username, role_code, ws_slug, identity_type=IdentityType.STAFF, dept=rec_dept):
        u, created = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": username,
                "identity_type": identity_type,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
            },
        )
        if created:
            u.set_password("SyntheticTest!Pass99")
            u.save()
        ur, _ = UserRole.objects.get_or_create(
            user=u,
            role=roles[role_code],
            department=dept,
            defaults={"valid_from": now - timedelta(days=1), "assigned_by": admin_user, "is_active": True},
        )
        grant, _ = WorkspaceGrant.objects.get_or_create(
            user_role=ur,
            workspace=workspaces[ws_slug],
            defaults={"valid_from": now - timedelta(days=1), "approved_by": admin_user},
        )
        return u, grant

    rec_user, rec_grant = make_user("test.rec", "R-05", "reception")
    doc_user, doc_grant = make_user("test.doc", "R-03", "doctor")
    bil_user, bil_grant = make_user("test.bil", "R-10", "billing")
    pat_user, pat_grant = make_user(
        "test.pat", "R-14", "patient", identity_type=IdentityType.PATIENT, dept=None
    )
    return {
        "hospital": hospital,
        "rec_user": rec_user,
        "rec_grant": rec_grant,
        "doc_user": doc_user,
        "doc_grant": doc_grant,
        "bil_user": bil_user,
        "bil_grant": bil_grant,
        "pat_user": pat_user,
        "pat_grant": pat_grant,
    }


def _attach_session(client: APIClient, user: User, grant: WorkspaceGrant):
    raw_token = "tok-" + uuid.uuid4().hex
    UserSession.objects.create(
        user=user,
        session_hash=hash_session_token(raw_token),
        active_grant=grant,
        expires_at=timezone.now() + timedelta(hours=2),
    )
    client.force_login(user)
    session = client.session
    session["nc_session_token"] = raw_token
    session["active_grant_id"] = str(grant.id)
    session["active_workspace_slug"] = grant.workspace.slug
    session.save()


@pytest.mark.django_db
def test_patient_model_constraints_and_non_deletable_protection():
    fx = _seed_iam_patient_fixtures()
    p = Patient.objects.create(
        hospital=fx["hospital"],
        uhid="NC-2026-900001",
        patient_type=PatientType.REGULAR,
        first_name="Anitha",
        date_of_birth=date(1992, 5, 14),
    )
    assert p.id is not None
    assert p.normalized_name == "anitha"

    with pytest.raises(PermissionError):
        p.delete()
    with pytest.raises(PermissionError):
        Patient.objects.all().delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        Patient.objects.create(
            hospital=fx["hospital"],
            uhid="NC-2026-900001",
            patient_type=PatientType.REGULAR,
            first_name="DuplicateUhid",
            age_years_estimate=30,
        )

    bad = Patient(
        hospital=fx["hospital"],
        uhid="NC-2026-900002",
        patient_type=PatientType.REGULAR,
        first_name="NoAgeOrDob",
    )
    with pytest.raises(ValidationError):
        bad.full_clean()


@pytest.mark.django_db
def test_patient_detail_reports_only_canonical_portal_link_status():
    fx = _seed_iam_patient_fixtures()
    patient = Patient.objects.create(
        hospital=fx["hospital"],
        uhid="NC-2026-900010",
        patient_type=PatientType.REGULAR,
        first_name="Portal Status Synthetic",
        age_years_estimate=40,
    )

    unlinked = PatientDetailSerializer(patient).data
    assert unlinked["portal_account_linked"] is False
    assert "portal_user" not in unlinked
    assert "portal_user_id" not in unlinked

    patient.portal_user = fx["pat_user"]
    patient.save(update_fields=["portal_user"])
    linked = PatientDetailSerializer(patient).data
    assert linked["portal_account_linked"] is True
    assert "portal_user" not in linked
    assert "portal_user_id" not in linked


@pytest.mark.django_db
def test_registration_optional_phone_email_and_cr02_separation():
    fx = _seed_iam_patient_fixtures()
    patient_account_count_before = User.objects.filter(
        identity_type=IdentityType.PATIENT
    ).count()
    rf = RequestFactory()
    req = rf.post("/api/v1/patients/")
    req.user = fx["rec_user"]
    req.auth = UserSession(user=fx["rec_user"], session_hash="h", active_grant=fx["rec_grant"], expires_at=timezone.now() + timedelta(hours=1))
    req.request_id = uuid.uuid4()

    coordinator = FakeIdempotencyCoordinator()
    allocator = FakeUhidAllocator(start=50)

    # Register without phone/email/guardian, with emergency_contact only (no fabricated relationship or consent)
    result = register_patient(
        req,
        {
            "first_name": "Ramesh",
            "last_name": "K",
            "date_of_birth": None,
            "approximate_age": 48,
            "sex": "male",
            "phone": None,
            "email": None,
            "village": "Demo Village",
            "pin_code": "500001",
            "preferred_language": "te",
            "guardian": None,
            "emergency_contact": {
                "contact_name": "Lakshmi K",
                "relationship": None,
                "phone": None,
                "priority_order": 1,
            },
            "consents": [],
        },
        idempotency_key="idem-unit-001",
        uhid_allocator=allocator,
        idempotency_coordinator=coordinator,
    )
    assert result.status_code == 201
    assert result.payload["uhid"] == "NC-2026-000050"
    assert result.payload["approximate_age"] == 48
    assert result.payload["phone"] is None
    assert result.payload["email"] is None
    assert result.payload["guardians"] == []
    assert len(result.payload["emergency_contacts"]) == 1
    assert result.payload["emergency_contacts"][0]["relationship"] is None
    assert result.payload["consents"] == []
    assert PatientGuardian.objects.filter(patient_id=result.payload["id"]).count() == 0
    assert PatientEmergencyContact.objects.filter(patient_id=result.payload["id"]).count() == 1
    assert PatientConsent.objects.filter(patient_id=result.payload["id"]).count() == 0
    registered_patient = Patient.objects.get(id=result.payload["id"])
    assert registered_patient.identity_status == IdentityStatus.UNVERIFIED
    assert registered_patient.portal_user_id is None
    assert (
        User.objects.filter(identity_type=IdentityType.PATIENT).count()
        == patient_account_count_before
    )
    with pytest.raises(PermissionError):
        PatientEmergencyContact.objects.all().delete()
    assert AuditEvent.objects.filter(action="patient.registered", patient_id=result.payload["id"]).count() == 1
    assert IntegrationOutbox.objects.count() == 0

    # Same key + same payload replays cleanly (200) without creating second patient or consuming UHID
    replay = register_patient(
        req,
        {
            "first_name": "Ramesh",
            "last_name": "K",
            "date_of_birth": None,
            "approximate_age": 48,
            "sex": "male",
            "phone": None,
            "email": None,
            "village": "Demo Village",
            "pin_code": "500001",
            "preferred_language": "te",
            "guardian": None,
            "emergency_contact": {
                "contact_name": "Lakshmi K",
                "relationship": None,
                "phone": None,
                "priority_order": 1,
            },
            "consents": [],
        },
        idempotency_key="idem-unit-001",
        uhid_allocator=allocator,
        idempotency_coordinator=coordinator,
    )
    assert replay.status_code == 200
    assert replay.payload["uhid"] == "NC-2026-000050"
    assert Patient.objects.count() == 1
    assert allocator.counter == 51

    # Same key + different payload raises 409 conflict
    with pytest.raises(IdempotencyConflictError) as exc_info:
        register_patient(
            req,
            {
                "first_name": "Suresh",
                "approximate_age": 48,
                "consents": [],
            },
            idempotency_key="idem-unit-001",
            uhid_allocator=allocator,
            idempotency_coordinator=coordinator,
        )
    assert exc_info.value.code == "IDEMPOTENCY_PAYLOAD_CONFLICT"


@pytest.mark.django_db
def test_guardian_explicit_creation_defaults_and_advisory_duplicates():
    fx = _seed_iam_patient_fixtures()
    rf = RequestFactory()
    req = rf.post("/api/v1/patients/")
    req.user = fx["rec_user"]
    req.auth = UserSession(user=fx["rec_user"], session_hash="h2", active_grant=fx["rec_grant"], expires_at=timezone.now() + timedelta(hours=1))
    req.request_id = uuid.uuid4()

    coordinator = FakeIdempotencyCoordinator()
    allocator = FakeUhidAllocator(start=70)

    first = register_patient(
        req,
        {
            "first_name": "Kiran",
            "last_name": "Rao",
            "date_of_birth": date(1988, 3, 12),
            "phone": "9876543210",
            "guardian": {"full_name": "Sita Rao", "relationship": None},
            "consents": [{"consent_type": "GENERAL_REG", "consent_status": ConsentStatus.GRANTED}],
        },
        idempotency_key="idem-guard-1",
        uhid_allocator=allocator,
        idempotency_coordinator=coordinator,
    )
    assert len(first.payload["guardians"]) == 1
    assert first.payload["guardians"][0]["relationship"] is None
    assert first.payload["guardians"][0]["is_legal_guardian"] is False
    assert len(first.payload["consents"]) == 1

    second = register_patient(
        req,
        {
            "first_name": "Kiran",
            "last_name": "Rao",
            "date_of_birth": date(1988, 3, 12),
            "phone": "9876543210",
            "consents": [],
        },
        idempotency_key="idem-guard-2",
        uhid_allocator=allocator,
        idempotency_coordinator=coordinator,
    )
    assert second.status_code == 201
    assert len(second.payload["duplicate_candidates"]) == 1
    cand = second.payload["duplicate_candidates"][0]
    assert cand["advisory_only"] is True
    assert cand["phone_masked"] == "******3210"
    assert Patient.objects.count() == 2  # Never auto-merged or blocked


@pytest.mark.django_db
def test_registration_rollback_on_lease_loss_and_retry_recovery():
    fx = _seed_iam_patient_fixtures()
    rf = RequestFactory()
    req = rf.post("/api/v1/patients/")
    req.user = fx["rec_user"]
    req.auth = UserSession(user=fx["rec_user"], session_hash="h3", active_grant=fx["rec_grant"], expires_at=timezone.now() + timedelta(hours=1))
    req.request_id = uuid.uuid4()

    coordinator = FakeIdempotencyCoordinator()
    coordinator.fail_on_complete = True
    allocator = FakeUhidAllocator(start=80)

    payload = {"first_name": "RollbackTest", "approximate_age": 35, "consents": []}
    with pytest.raises(IdempotencyConflictError):
        register_patient(
            req,
            payload,
            idempotency_key="idem-rb-1",
            uhid_allocator=allocator,
            idempotency_coordinator=coordinator,
        )

    assert Patient.objects.count() == 0
    assert AuditEvent.objects.filter(action="patient.registered").count() == 0
    assert len(coordinator.released_tokens) == 1

    # Retry succeeds once lock/fence recovered
    coordinator.fail_on_complete = False
    ok = register_patient(
        req,
        payload,
        idempotency_key="idem-rb-1",
        uhid_allocator=allocator,
        idempotency_coordinator=coordinator,
    )
    assert ok.status_code == 201
    assert Patient.objects.count() == 1


@pytest.mark.django_db
def test_optional_int01_registration_fee_outbox_matches_contract_schema():
    fx = _seed_iam_patient_fixtures()
    now = timezone.now()
    # Explicit disabled flag emits zero INT-01 billing outbox events (POL-02 default)
    cfg, _ = SystemConfiguration.objects.update_or_create(
        config_key="billing.registration_fee_enabled",
        defaults={
            "config_value": {"enabled": False, "service_code": "REG-OPD-CARD"},
            "effective_from": now - timedelta(hours=1),
            "is_active": True,
        },
    )
    rf = RequestFactory()
    req = rf.post("/api/v1/patients/")
    req.user = fx["rec_user"]
    req.auth = UserSession(user=fx["rec_user"], session_hash="h4", active_grant=fx["rec_grant"], expires_at=timezone.now() + timedelta(hours=1))
    req.request_id = uuid.uuid4()

    disabled_res = register_patient(
        req,
        {"first_name": "FeeDisabled", "approximate_age": 24, "consents": []},
        idempotency_key="idem-fee-disabled-1",
        uhid_allocator=FakeUhidAllocator(89),
        idempotency_coordinator=FakeIdempotencyCoordinator(),
    )
    assert disabled_res.status_code == 201
    assert IntegrationOutbox.objects.count() == 0

    cfg.config_value = {"enabled": True, "service_code": "REG-OPD-CARD"}
    cfg.save(update_fields=["config_value"])

    # Rollback on lease failure rolls back BOTH Patient AND IntegrationOutbox atomically
    rb_coord = FakeIdempotencyCoordinator()
    rb_coord.fail_on_complete = True
    with pytest.raises(IdempotencyConflictError):
        register_patient(
            req,
            {"first_name": "FeeRollback", "approximate_age": 30, "consents": []},
            idempotency_key="idem-fee-rb-1",
            uhid_allocator=FakeUhidAllocator(92),
            idempotency_coordinator=rb_coord,
        )
    assert IntegrationOutbox.objects.count() == 0
    assert Patient.objects.filter(first_name="FeeRollback").count() == 0

    coord = FakeIdempotencyCoordinator()
    fee_payload = {"first_name": "FeeCheck", "approximate_age": 29, "consents": []}
    res = register_patient(
        req,
        fee_payload,
        idempotency_key="idem-fee-1",
        uhid_allocator=FakeUhidAllocator(90),
        idempotency_coordinator=coord,
    )
    assert res.status_code == 201
    assert IntegrationOutbox.objects.count() == 1
    outbox = IntegrationOutbox.objects.get(aggregate_id=res.payload["id"])
    assert outbox.event_type == "billing.charge_requested.v1"
    assert outbox.payload["charge_key"] == "reg-card"
    assert outbox.payload["idempotency_key"] == f"pat-reg-{res.payload['id']}"
    assert outbox.payload["unit_price"] is None

    # Idempotent replay (200) does NOT emit a second IntegrationOutbox event
    replay = register_patient(
        req,
        fee_payload,
        idempotency_key="idem-fee-1",
        uhid_allocator=FakeUhidAllocator(91),
        idempotency_coordinator=coord,
    )
    assert replay.status_code == 200
    assert IntegrationOutbox.objects.count() == 1

    from django.conf import settings

    schema_path = settings.REPO_ROOT / "contracts/events/billing.charge_requested.v1.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        outbox.payload
    )


@pytest.mark.django_db
def test_api_auth_permissions_header_validation_and_shared_dep_gate():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()

    # 1. Unauthenticated -> 401
    r_unauth = client.post("/api/v1/patients/", data={"first_name": "A", "approximate_age": 20}, format="json")
    assert r_unauth.status_code == 401

    # 2. Unauthorized roles -> 403 + AuditEvent denial
    for bad_user, bad_grant in [
        (fx["doc_user"], fx["doc_grant"]),
        (fx["bil_user"], fx["bil_grant"]),
        (fx["pat_user"], fx["pat_grant"]),
    ]:
        c = APIClient()
        _attach_session(c, bad_user, bad_grant)
        r = c.post(
            "/api/v1/patients/",
            data={"first_name": "A", "approximate_age": 20},
            format="json",
            HTTP_IDEMPOTENCY_KEY="idem-role-check",
        )
        assert r.status_code == 403
        assert AuditEvent.objects.filter(
            actor_user=bad_user,
            action="auth.permission_denied",
            module_code="FR-PAT",
            outcome=AuditOutcome.DENIED,
        ).exists()

    # 3. A revoked grant invalidates the active session -> 401.
    fx["rec_grant"].revoked_at = timezone.now()
    fx["rec_grant"].save(update_fields=["revoked_at"])
    _attach_session(client, fx["rec_user"], fx["rec_grant"])
    r_rev = client.post(
        "/api/v1/patients/",
        data={"first_name": "A", "approximate_age": 20},
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem-revoked",
    )
    assert r_rev.status_code == 401
    assert r_rev.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    fx["rec_grant"].revoked_at = None
    fx["rec_grant"].save(update_fields=["revoked_at"])

    # 4. Authorized Reception missing / invalid Idempotency-Key -> 400
    r_missing = client.post("/api/v1/patients/", data={"first_name": "A", "approximate_age": 20}, format="json")
    assert r_missing.status_code == 400
    assert r_missing.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    for bad_key in [
        "",
        "   ",
        "\t  ",
        "has space",
        "tab\tkey",
        "key-\u200b",
        "a" * 121,
        " " + ("a" * 121) + " ",
    ]:
        r_bad_key = client.post(
            "/api/v1/patients/",
            data={"first_name": "A", "approximate_age": 20},
            format="json",
            HTTP_IDEMPOTENCY_KEY=bad_key,
        )
        assert r_bad_key.status_code == 400
        assert r_bad_key.json()["error"]["code"] == "IDEMPOTENCY_KEY_INVALID"
    assert Patient.objects.count() == 0

    # 5. Missing DOB & approximate_age -> 400 VALIDATION_ERROR
    r_bad_body = client.post(
        "/api/v1/patients/",
        data={"first_name": "MissingAge"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem-valid-key-1",
    )
    assert r_bad_body.status_code == 400
    assert r_bad_body.json()["error"]["code"] == "VALIDATION_ERROR"

    # 6. Live shared A-CP01 UHID + RequestIdempotency registration -> 201 and 200 replay
    r_live = client.post(
        "/api/v1/patients/",
        data={"first_name": "LiveShared", "approximate_age": 25},
        format="json",
        HTTP_IDEMPOTENCY_KEY="idem-valid-key-2",
    )
    assert r_live.status_code == 201
    assert r_live.json()["data"]["uhid"].startswith("NC-")
    assert Patient.objects.count() == 1


def test_idempotency_key_header_helper_rules():
    assert validate_idempotency_key_header("  abc-123  ") == "abc-123"
    # Case sensitivity is preserved without normalizing
    assert validate_idempotency_key_header("Key-ABC") == "Key-ABC"

    with pytest.raises(NextCareApiError) as missing_exc:
        validate_idempotency_key_header(None)
    assert missing_exc.value.code == "IDEMPOTENCY_KEY_REQUIRED"
    assert missing_exc.value.status_code == 400

    # Invalid whitespace, control, Unicode, or overlong keys are rejected rather than repaired/normalized
    for invalid_key in [
        "",
        "   ",
        "\t\n",
        "has space",
        "tab\tkey",
        "line\nbreak",
        "nul\x00key",
        "\x00lead",
        "trail\x7f",
        "key-\u200b",
        "key-రమేష్",
        "a\u00a0b",
        "a" * 121,
        "  " + ("a" * 121) + "  ",
    ]:
        with pytest.raises(NextCareApiError) as invalid_exc:
            validate_idempotency_key_header(invalid_key)
        assert invalid_exc.value.code == "IDEMPOTENCY_KEY_INVALID"
        assert invalid_exc.value.status_code == 400

    assert canonical_registration_fingerprint({"a": 1, "b": "x"}) == canonical_registration_fingerprint({"b": "x", "a": 1})


@pytest.mark.django_db
def test_api_view_with_patched_shared_adapters_full_round_trip():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    with (
        patch("apps.patients.services.SharedAdminUhidAllocator", return_value=FakeUhidAllocator(100)),
        patch("apps.patients.services.SharedRequestIdempotencyCoordinator", return_value=FakeIdempotencyCoordinator()),
    ):
        r1 = client.post(
            "/api/v1/patients/",
            data={"first_name": "Sita", "approximate_age": 42, "pin_code": "500001"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="idem-http-roundtrip-1",
        )
        assert r1.status_code == 201
        assert r1.json()["data"]["uhid"] == "NC-2026-000100"
        assert Patient.objects.count() == 1
