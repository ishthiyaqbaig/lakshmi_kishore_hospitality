import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connections
from django.db import transaction as db_tx
from django.test import override_settings
from django.utils import timezone
from kombu.exceptions import KombuError
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.administration.models import ServiceCatalog, Tariff
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    QueueToken,
    QueueTokenStatus,
)
from apps.appointments.test_queue_checkin import (
    _grant_que_permissions,
    _seed_approved_counters,
    _seed_confirmed_appointment,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import BillingChargeRequest
from apps.billing.services import (
    configure_outpatient_payer_selection,
    consume_billing_charge_requested_event,
    replay_rejected_inbox_item,
)
from apps.common.exceptions import NextCareApiError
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
from apps.integration.models import (
    InboxStatus,
    IntegrationInbox,
    IntegrationOutbox,
    OutboxStatus,
)
from apps.opd.models import (
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
)
from apps.opd.services import (
    LEGACY_UNKNOWN_CONSULT_DESCRIPTION,
    QUEUE_CLINICAL_PERMISSIONS,
    UNCONFIGURED_CONSULT_DESCRIPTION,
    authorize_doctor_encounter_access,
    complete_consultation,
    complete_encounter_from_queue,
    filter_encounters_for_doctor,
    get_authorized_encounter_for_doctor,
    start_encounter_from_queue,
)
from config.celery import app as celery_app


def _grant_opd_permissions():
    r03 = Role.objects.get(code="R-03")
    for act in (
        PermissionAction.VIEW,
        PermissionAction.CREATE,
        PermissionAction.UPDATE,
    ):
        perm, _ = Permission.objects.get_or_create(
            module_code="FR-OPD", resource_code="encounter", action=act
        )
        RolePermission.objects.get_or_create(
            role=r03, permission=perm, scope_type=ScopeType.DEPARTMENT
        )


def _create_same_department_peer_doctor(fx):
    now = timezone.now()
    admin_actor = fx["doc1_grant"].approved_by
    r03 = Role.objects.get(code="R-03")
    ws_doc = Workspace.objects.get(slug="doctor")
    peer_user = User.objects.create_user(
        username=f"doc_peer_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Vikram",
        last_name="Rao",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    peer_role = UserRole.objects.create(
        user=peer_user,
        role=r03,
        department=fx["opd_dept"],
        valid_from=now - timedelta(hours=1),
        assigned_by=admin_actor,
        is_active=True,
    )
    peer_grant = WorkspaceGrant.objects.create(
        user_role=peer_role,
        workspace=ws_doc,
        valid_from=now - timedelta(hours=1),
        approved_by=admin_actor,
    )
    peer_profile = DoctorProfile.objects.create(
        user=peer_user,
        registration_number=f"PEER-{uuid.uuid4().hex[:8].upper()}",
        department=fx["opd_dept"],
        specialization=fx["doc_profile_1"].specialization,
        consultation_duration_minutes=15,
        consultation_room_label="Counter 1",
        default_service=fx["svc_gen"],
        is_available_for_booking=True,
    )
    return peer_user, peer_role, peer_grant, peer_profile


def _assert_state_unchanged(enc: Encounter, tok: QueueToken, appt: Appointment, *, expected_enc_status: str, expected_tok_status: str, expected_tok_ver: int, expected_appt_status: str, expected_appt_ver: int):
    enc.refresh_from_db()
    tok.refresh_from_db()
    appt.refresh_from_db()
    assert enc.status == expected_enc_status
    assert tok.status == expected_tok_status
    assert tok.version == expected_tok_ver
    assert appt.status == expected_appt_status
    assert appt.version == expected_appt_ver


@pytest.mark.django_db
def test_b4_cd01_assigned_doctor_service_and_queue_authorization_matrix():
    """Enforce strict assigned-doctor + active departmental grant checks across service & API."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, peer_profile = _create_same_department_peer_doctor(fx)

    appt = _seed_confirmed_appointment(fx, hour=9, minute=0)
    peer_appt = Appointment.objects.create(
        appointment_number=f"APT-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient=fx["patient_2"],
        doctor=peer_profile,
        department=fx["opd_dept"],
        service=fx["svc_gen"],
        service_code="CONS-OPD-GEN",
        appointment_date=appt.appointment_date,
        start_at=appt.start_at + timedelta(minutes=30),
        end_at=appt.end_at + timedelta(minutes=30),
        status=AppointmentStatus.CONFIRMED,
        remarks="Follow-up evaluation",
    )

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])

    doc_assigned = APIClient()
    _attach_session(doc_assigned, fx["doc_user_1"], fx["doc1_grant"])

    doc_same_dept_peer = APIClient()
    _attach_session(doc_same_dept_peer, peer_user, peer_grant)

    doc_other_dept = APIClient()
    _attach_session(doc_other_dept, fx["doc_user_2"], fx["doc2_grant"])

    # Check in doc1's appointment + peer's appointment, plus create an unassigned walk-in token/encounter
    ci_res = rec_client.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-ci-1",
    )
    assert ci_res.status_code == 200
    enc_id = uuid.UUID(ci_res.json()["data"]["encounter_id"])
    token_id = uuid.UUID(ci_res.json()["data"]["token_id"])

    ci_peer = rec_client.post(
        f"/api/v1/appointments/{peer_appt.id}/check-in/",
        data={"counter_label": "Counter 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-ci-peer",
    )
    assert ci_peer.status_code == 200
    peer_token_id = uuid.UUID(ci_peer.json()["data"]["token_id"])

    enc_num_unassigned, _, _ = allocate_sequence_number(
        "ENCOUNTER", default_prefix="ENC", default_padding=6
    )
    unassigned_enc = Encounter.objects.create(
        encounter_number=enc_num_unassigned,
        patient=fx["patient_2"],
        doctor=None,
        department=fx["opd_dept"],
        status=EncounterStatus.DRAFT,
        reason="Unassigned encounter",
        created_by=fx["rec_user"],
    )
    unassigned_tok_res = rec_client.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": None,
            "priority": 3,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-unassigned-tok",
    )
    assert unassigned_tok_res.status_code == 201
    unassigned_tok_id = uuid.UUID(unassigned_tok_res.json()["data"]["id"])

    # Call both tokens to make them transition-eligible for start
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{token_id}/call/", data={}, format="json"
        ).status_code
        == 200
    )
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{unassigned_tok_id}/call/",
            data={"counter_label": "Counter 1"},
            format="json",
        ).status_code
        == 200
    )

    enc = Encounter.objects.get(id=enc_id)
    tok = QueueToken.objects.get(id=token_id)
    appt.refresh_from_db()

    # 1. Operational queue retains R-03 DEPARTMENT scope. Appointment list/detail
    #    and OPD Encounter filter/detail enforce strict ASSIGNED-DOCTOR scope.
    worklist_doc1 = doc_assigned.get("/api/v1/queue/tokens/")
    assert worklist_doc1.status_code == 200
    assert {t["id"] for t in worklist_doc1.json()["data"]} == {
        str(token_id),
        str(peer_token_id),
        str(unassigned_tok_id),
    }

    appts_doc1 = doc_assigned.get("/api/v1/appointments/")
    assert appts_doc1.status_code == 200
    assert {a["id"] for a in appts_doc1.json()["data"]} == {str(appt.id)}

    # Operational cross-department filters still rejected 403
    assert (
        doc_assigned.get(f"/api/v1/queue/tokens/?department_id={fx['cardio_dept'].id}").status_code
        == 403
    )
    assert (
        doc_assigned.get(
            f"/api/v1/appointments/?department_id={fx['cardio_dept'].id}"
        ).status_code
        == 403
    )

    # OPD Encounter worklist strictly assigned-doctor only & rejects client filter tampering
    visible_encounters = list(
        filter_encounters_for_doctor(
            actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
        ).values_list("id", flat=True)
    )
    assert visible_encounters == [enc.id]
    assert unassigned_enc.id not in visible_encounters
    with pytest.raises(PermissionDenied):
        filter_encounters_for_doctor(
            actor_user=fx["doc_user_1"],
            actor_grant=fx["doc1_grant"],
            requested_doctor_id=peer_profile.id,
        )
    with pytest.raises(PermissionDenied):
        filter_encounters_for_doctor(
            actor_user=fx["doc_user_1"],
            actor_grant=fx["doc1_grant"],
            requested_department_id=fx["cardio_dept"].id,
        )

    # Assigned doctor with active matching grant allowed on encounter access
    ctx = authorize_doctor_encounter_access(
        enc, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
    )
    assert ctx.doctor_profile.id == fx["doc_profile_1"].id
    fetched_enc, _ = get_authorized_encounter_for_doctor(
        enc.id, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
    )
    assert fetched_enc.id == enc.id

    # 2. Different doctor in SAME department:
    #    - Allowed to read operational queue, but appointment reads stay doctor-scoped
    #    - Denied on Encounter access & clinical queue start
    assert doc_same_dept_peer.get(f"/api/v1/queue/tokens/{token_id}/").status_code == 200
    assert doc_same_dept_peer.get(f"/api/v1/appointments/{appt.id}/").status_code == 403
    peer_appts = doc_same_dept_peer.get("/api/v1/appointments/")
    assert peer_appts.status_code == 200
    assert {a["id"] for a in peer_appts.json()["data"]} == {str(peer_appt.id)}
    assert doc_same_dept_peer.get(f"/api/v1/appointments/{peer_appt.id}/").status_code == 200
    with pytest.raises(PermissionDenied):
        authorize_doctor_encounter_access(
            enc, actor_user=peer_user, actor_grant=peer_grant
        )
    with pytest.raises(PermissionDenied):
        get_authorized_encounter_for_doctor(
            enc.id, actor_user=peer_user, actor_grant=peer_grant
        )
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=peer_user,
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=peer_grant,
        )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # 3. Doctor from ANOTHER department denied
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_2"],
            actor_role_code="R-03",
            grant_department_id=fx["cardio_dept"].id,
            actor_grant=fx["doc2_grant"],
        )
    assert doc_other_dept.get(f"/api/v1/queue/tokens/{token_id}/").status_code == 403
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # 4. Reception user denied on clinical start & completion (both API & service even if role arg spoofed)
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
        ).status_code
        == 403
    )
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["rec_user"],
            actor_role_code="R-05",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["rec_grant"],
        )
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["rec_user"],
            actor_role_code="R-03",  # Spoofed argument still fails DB User/Doctor/Grant check
            grant_department_id=fx["opd_dept"].id,
        )

    # 5. Unassigned encounter NOT exposed & clinical start denied on both unassigned Encounter and unassigned token
    #    while operational queue token detail in authorized department retains department read scope
    with pytest.raises(PermissionDenied):
        authorize_doctor_encounter_access(
            unassigned_enc, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
        )
    with pytest.raises(PermissionDenied):
        get_authorized_encounter_for_doctor(
            unassigned_enc.id, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
        )
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=unassigned_enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
        )
    assert doc_assigned.get(f"/api/v1/queue/tokens/{unassigned_tok_id}/").status_code == 200
    assert (
        doc_assigned.post(
            f"/api/v1/queue/tokens/{unassigned_tok_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # All denials so far must leave ZERO partial state changes on enc, tok, and appt
    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.DRAFT,
        expected_tok_status=QueueTokenStatus.CALLED,
        expected_tok_ver=2,
        expected_appt_status=AppointmentStatus.CHECKED_IN,
        expected_appt_ver=2,
    )

    # 6. Assigned doctor with EXPIRED workspace grant denied (service + API)
    orig_valid_from = fx["doc1_grant"].valid_from
    fx["doc1_grant"].valid_from = timezone.now() - timedelta(hours=2)
    fx["doc1_grant"].valid_until = timezone.now() - timedelta(minutes=5)
    fx["doc1_grant"].save(update_fields=["valid_from", "valid_until"])
    with pytest.raises(PermissionDenied):
        authorize_doctor_encounter_access(
            enc, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
        )
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
        )
    assert (
        doc_assigned.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # Restore expiration, then test REVOKED workspace grant -> denied (service + API)
    fx["doc1_grant"].valid_from = orig_valid_from
    fx["doc1_grant"].valid_until = None
    fx["doc1_grant"].revoked_at = timezone.now()
    fx["doc1_grant"].save(update_fields=["valid_from", "valid_until", "revoked_at"])
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
        )
    assert (
        doc_assigned.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # Restore valid grant, test INACTIVE doctor user -> denied
    fx["doc1_grant"].revoked_at = None
    fx["doc1_grant"].save(update_fields=["revoked_at"])
    fx["doc_user_1"].is_active = False
    fx["doc_user_1"].account_state = AccountState.SUSPENDED
    fx["doc_user_1"].save(update_fields=["is_active", "account_state"])
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
        )

    # Restore active user; verify state still untouched prior to authorized start
    fx["doc_user_1"].is_active = True
    fx["doc_user_1"].account_state = AccountState.ACTIVE
    fx["doc_user_1"].save(update_fields=["is_active", "account_state"])
    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.DRAFT,
        expected_tok_status=QueueTokenStatus.CALLED,
        expected_tok_ver=2,
        expected_appt_status=AppointmentStatus.CHECKED_IN,
        expected_appt_ver=2,
    )

    # Lifecycle rule check: cannot complete while still draft (409)
    with pytest.raises(NextCareApiError) as exc_info:
        complete_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
            required_permissions=QUEUE_CLINICAL_PERMISSIONS,
        )
    assert exc_info.value.status_code == 409

    # 7. Assigned active doctor starts consultation via Queue API -> Allowed
    start_res = doc_assigned.post(
        f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
    )
    assert start_res.status_code == 200
    assert start_res.json()["data"]["status"] == QueueTokenStatus.IN_SERVICE
    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.IN_PROGRESS,
        expected_tok_status=QueueTokenStatus.IN_SERVICE,
        expected_tok_ver=3,
        expected_appt_status=AppointmentStatus.IN_CONSULTATION,
        expected_appt_ver=3,
    )

    # 8. Different same-department doctor, cross-dept doctor, reception, revoked/expired grant DENIED on COMPLETE
    with pytest.raises(PermissionDenied):
        complete_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=peer_user,
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=peer_grant,
        )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
        ).status_code
        == 403
    )
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
        ).status_code
        == 403
    )
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
        ).status_code
        == 403
    )
    with pytest.raises(PermissionDenied):
        complete_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["rec_user"],
            actor_role_code="R-05",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["rec_grant"],
        )

    # Revoke temporarily during IN_PROGRESS -> completion denied cleanly without partial commit
    fx["doc1_grant"].revoked_at = timezone.now()
    fx["doc1_grant"].save(update_fields=["revoked_at"])
    with pytest.raises(PermissionDenied):
        complete_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
        )
    fx["doc1_grant"].revoked_at = None
    fx["doc1_grant"].save(update_fields=["revoked_at"])

    # In-progress state must remain completely untouched after all completion denials
    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.IN_PROGRESS,
        expected_tok_status=QueueTokenStatus.IN_SERVICE,
        expected_tok_ver=3,
        expected_appt_status=AppointmentStatus.IN_CONSULTATION,
        expected_appt_ver=3,
    )

    # 9. Authorized assigned doctor completes consultation -> Allowed
    comp_res = doc_assigned.post(
        f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
    )
    assert comp_res.status_code == 200
    assert comp_res.json()["data"]["status"] == QueueTokenStatus.COMPLETED
    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.COMPLETED,
        expected_tok_status=QueueTokenStatus.COMPLETED,
        expected_tok_ver=4,
        expected_appt_status=AppointmentStatus.COMPLETED,
        expected_appt_ver=4,
    )

    # Completed encounter cannot be restarted (409 lifecycle guard)
    with pytest.raises(NextCareApiError) as exc_restart:
        start_encounter_from_queue(
            encounter_id=enc.id,
            actor_user=fx["doc_user_1"],
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=fx["doc1_grant"],
            required_permissions=QUEUE_CLINICAL_PERMISSIONS,
        )
    assert exc_restart.value.status_code == 409

    # Audit events for denied attempts committed durably despite transaction rollbacks
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-OPD",
        resource_id=enc.id,
        outcome=AuditOutcome.DENIED,
    ).exists()
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-QUE",
        resource_id=tok.id,
        outcome=AuditOutcome.DENIED,
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_b4_cd01_denial_audit_persists_with_rolled_back_real_pg_tx():
    """Verify real PG transaction rollback leaves state untouched while AuditEvent(DENIED) commits."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, _ = _create_same_department_peer_doctor(fx)

    appt = _seed_confirmed_appointment(fx, hour=10, minute=0)
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    ci = rec_client.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-pg-tx-ci",
    )
    assert ci.status_code == 200
    enc_id = uuid.UUID(ci.json()["data"]["encounter_id"])
    token_id = uuid.UUID(ci.json()["data"]["token_id"])
    assert (
        rec_client.post(
            f"/api/v1/queue/tokens/{token_id}/call/", data={}, format="json"
        ).status_code
        == 200
    )

    # Record baseline counts (AuditEvent is append-only), then trigger peer start denials
    before_opd_denials = AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-OPD",
        resource_id=enc_id,
        outcome=AuditOutcome.DENIED,
    ).count()
    before_que_denials = AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-QUE",
        resource_id=token_id,
        outcome=AuditOutcome.DENIED,
    ).count()
    with pytest.raises(PermissionDenied):
        start_encounter_from_queue(
            encounter_id=enc_id,
            actor_user=peer_user,
            actor_role_code="R-03",
            grant_department_id=fx["opd_dept"].id,
            actor_grant=peer_grant,
        )

    peer_client = APIClient()
    _attach_session(peer_client, peer_user, peer_grant)
    assert (
        peer_client.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    enc = Encounter.objects.get(id=enc_id)
    tok = QueueToken.objects.get(id=token_id)
    appt.refresh_from_db()
    assert enc.status == EncounterStatus.DRAFT
    assert enc.started_at is None
    assert tok.status == QueueTokenStatus.CALLED
    assert appt.status == AppointmentStatus.CHECKED_IN
    assert (
        AuditEvent.objects.filter(
            action="auth.permission_denied",
            module_code="FR-OPD",
            resource_id=enc_id,
            outcome=AuditOutcome.DENIED,
        ).count()
        == before_opd_denials + 1
    )
    assert (
        AuditEvent.objects.filter(
            action="auth.permission_denied",
            module_code="FR-QUE",
            resource_id=token_id,
            outcome=AuditOutcome.DENIED,
        ).count()
        == before_que_denials + 1
    )


@pytest.mark.django_db
def test_b4_cd01_operational_queue_department_scope_call_recall_skip_vs_clinical():
    """Verify R-03 operational call/recall/skip remain department-scoped while start/complete are assigned-doctor-only."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, _ = _create_same_department_peer_doctor(fx)

    appt = _seed_confirmed_appointment(fx, hour=10, minute=15)

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    doc_assigned = APIClient()
    _attach_session(doc_assigned, fx["doc_user_1"], fx["doc1_grant"])
    doc_same_dept_peer = APIClient()
    _attach_session(doc_same_dept_peer, peer_user, peer_grant)
    doc_other_dept = APIClient()
    _attach_session(doc_other_dept, fx["doc_user_2"], fx["doc2_grant"])

    ci_res = rec_client.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-ops-ci-1",
    )
    assert ci_res.status_code == 200
    token_id = ci_res.json()["data"]["token_id"]
    enc_id = ci_res.json()["data"]["encounter_id"]

    unassigned_res = rec_client.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": None,
            "priority": 3,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd01-ops-unassigned",
    )
    assert unassigned_res.status_code == 201
    unassigned_tok_id = unassigned_res.json()["data"]["id"]

    # Cross-department R-03 doctor denied on operational call/skip/recall (403 + durable AuditEvent)
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{token_id}/call/",
            data={"counter_label": "OPD Room 1"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{token_id}/skip/",
            data={"reason": "Cross-dept attempt"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{unassigned_tok_id}/call/",
            data={"counter_label": "Counter 1"},
            format="json",
        ).status_code
        == 403
    )
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-QUE",
        resource_id=uuid.UUID(token_id),
        outcome=AuditOutcome.DENIED,
    ).exists()

    # Same-department R-03 peer doctor ALLOWED on operational call, skip, recall (even on peer/unassigned tokens)
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{unassigned_tok_id}/call/",
            data={"counter_label": "Counter 1"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/call/",
            data={"counter_label": "Counter 1"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/skip/",
            data={"reason": "Waiting for triage"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/recall/",
            data={"counter_label": "OPD Room 1"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_other_dept.post(
            f"/api/v1/queue/tokens/{token_id}/recall/",
            data={},
            format="json",
        ).status_code
        == 403
    )

    # Same-department R-03 peer STILL denied on clinical start, while assigned doctor succeeds
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/start/",
            data={},
            format="json",
        ).status_code
        == 403
    )
    enc = Encounter.objects.get(id=enc_id)
    assert enc.status == EncounterStatus.DRAFT

    assert (
        doc_assigned.post(
            f"/api/v1/queue/tokens/{token_id}/start/",
            data={},
            format="json",
        ).status_code
        == 200
    )
    assert (
        doc_same_dept_peer.post(
            f"/api/v1/queue/tokens/{token_id}/complete/",
            data={},
            format="json",
        ).status_code
        == 403
    )
    assert (
        doc_assigned.post(
            f"/api/v1/queue/tokens/{token_id}/complete/",
            data={},
            format="json",
        ).status_code
        == 200
    )
    enc.refresh_from_db()
    assert enc.status == EncounterStatus.COMPLETED


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd02_worklist_and_encounter_read_patch_scoping_and_immutability():
    """Verify worklist/encounters read scoping, filtering, PATCH notes, and completed 409 guard."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, peer_profile = _create_same_department_peer_doctor(fx)

    appt = _seed_confirmed_appointment(fx, hour=9, minute=0)
    peer_appt = Appointment.objects.create(
        appointment_number=f"APT-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient=fx["patient_2"],
        doctor=peer_profile,
        department=fx["opd_dept"],
        service=fx["svc_gen"],
        service_code="CONS-OPD-GEN",
        appointment_date=appt.appointment_date,
        start_at=appt.start_at + timedelta(minutes=30),
        end_at=appt.end_at + timedelta(minutes=30),
        status=AppointmentStatus.CONFIRMED,
        remarks="Peer patient",
    )

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])
    doc_peer = APIClient()
    _attach_session(doc_peer, peer_user, peer_grant)
    doc_other = APIClient()
    _attach_session(doc_other, fx["doc_user_2"], fx["doc2_grant"])

    ci_doc1 = rec_client.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-wl-1",
    )
    assert ci_doc1.status_code == 200
    enc_id = ci_doc1.json()["data"]["encounter_id"]

    ci_peer = rec_client.post(
        f"/api/v1/appointments/{peer_appt.id}/check-in/",
        data={"counter_label": "Counter 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-wl-peer",
    )
    assert ci_peer.status_code == 200
    peer_enc_id = ci_peer.json()["data"]["encounter_id"]

    unassigned_num, _, _ = allocate_sequence_number("ENCOUNTER", default_prefix="ENC", default_padding=6)
    unassigned_enc = Encounter.objects.create(
        encounter_number=unassigned_num,
        patient=fx["patient_2"],
        doctor=None,
        department=fx["opd_dept"],
        status=EncounterStatus.DRAFT,
        reason="Unassigned triage",
        created_by=fx["rec_user"],
    )

    # Assigned doctor sees only own encounter in worklist & encounters
    wl_res = doc1.get("/api/v1/opd/worklist/")
    assert wl_res.status_code == 200
    wl_ids = {item["id"] for item in wl_res.json()["data"]}
    assert wl_ids == {enc_id}

    item = wl_res.json()["data"][0]
    assert item["uhid"] == fx["patient_1"].uhid
    assert item["queue_token_number"].startswith("Q-")
    assert item["appointment_id"] == str(appt.id)

    enc_list_res = doc1.get("/api/v1/opd/encounters/")
    assert enc_list_res.status_code == 200
    assert {row["id"] for row in enc_list_res.json()["data"]} == {enc_id}

    # Filter support: date, patient_id, visit_type, status, search, ordering
    ist_date = appt.appointment_date.isoformat()
    filtered = doc1.get(
        f"/api/v1/opd/worklist/?status=draft&date={ist_date}&patient_id={fx['patient_1'].id}"
        f"&visit_type=new&search={fx['patient_1'].uhid}&ordering=-created_at"
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["data"]) == 1

    # Tampered doctor_id / department_id query parameters return 403 + audit denial
    assert doc1.get(f"/api/v1/opd/worklist/?doctor_id={peer_profile.id}").status_code == 403
    assert doc1.get(f"/api/v1/opd/encounters/?department_id={fx['cardio_dept'].id}").status_code == 403

    # Detail retrieval allowed only for assigned doctor; denied for peer/other/unassigned
    assert doc1.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 200
    assert doc_peer.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    assert doc_other.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    assert doc1.get(f"/api/v1/opd/encounters/{peer_enc_id}/").status_code == 403
    assert doc1.get(f"/api/v1/opd/encounters/{unassigned_enc.id}/").status_code == 403
    assert doc1.get(f"/api/v1/opd/encounters/{uuid.uuid4()}/").status_code == 404

    # PATCH writable notes (reason, follow_up) allowed in draft & in_progress; rejects immutable/empty
    assert doc1.patch(f"/api/v1/opd/encounters/{enc_id}/", data={}, format="json").status_code == 400
    assert (
        doc1.patch(
            f"/api/v1/opd/encounters/{enc_id}/",
            data={"status": "completed", "reason": "Bypass"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        doc1.patch(
            f"/api/v1/opd/encounters/{enc_id}/",
            data={"doctor_id": str(peer_profile.id)},
            format="json",
        ).status_code
        == 400
    )
    patch_res = doc1.patch(
        f"/api/v1/opd/encounters/{enc_id}/",
        data={"reason": "Persistent cough x3d", "follow_up": "CBC + review in 5 days"},
        format="json",
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["data"]["reason"] == "Persistent cough x3d"
    assert patch_res.json()["data"]["follow_up"] == "CBC + review in 5 days"
    assert AuditEvent.objects.filter(
        action="opd.encounter.updated",
        module_code="FR-OPD",
        resource_id=uuid.UUID(enc_id),
        outcome=AuditOutcome.SUCCESS,
    ).exists()

    # Complete via OPD start -> complete, then PATCH must fail 409 and worklist hides completed by default
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 200
    patch_ip = doc1.patch(
        f"/api/v1/opd/encounters/{enc_id}/",
        data={"follow_up": "Updated during consult"},
        format="json",
    )
    assert patch_ip.status_code == 200
    assert patch_ip.json()["data"]["follow_up"] == "Updated during consult"

    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 200
    patch_done = doc1.patch(
        f"/api/v1/opd/encounters/{enc_id}/",
        data={"reason": "Late edit"},
        format="json",
    )
    assert patch_done.status_code == 409
    assert patch_done.json()["error"]["code"] == "INVALID_ENCOUNTER_STATE"

    assert doc1.get("/api/v1/opd/worklist/").json()["data"] == []
    assert len(doc1.get("/api/v1/opd/worklist/?status=completed").json()["data"]) == 1
    assert len(doc1.get("/api/v1/opd/worklist/?include_completed=true").json()["data"]) == 1
    assert len(doc1.get("/api/v1/opd/encounters/").json()["data"]) == 1


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd02_strict_authorization_and_permission_action_denials():
    """Verify strict VIEW/UPDATE enforcement (no CREATE fallback), grant expiry/revocation, and role blocks."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=10, minute=0)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    ci = rec.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-auth-ci",
    )
    assert ci.status_code == 200
    enc_id = ci.json()["data"]["encounter_id"]

    # Unauthenticated -> 401 across all 6 endpoints
    anon = APIClient()
    assert anon.get("/api/v1/opd/worklist/").status_code == 401
    assert anon.get("/api/v1/opd/encounters/").status_code == 401
    assert anon.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 401
    assert anon.patch(f"/api/v1/opd/encounters/{enc_id}/", data={"reason": "x"}, format="json").status_code == 401
    assert anon.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 401
    assert anon.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 401

    # Reception (R-05) -> 403 across all 6 endpoints
    assert rec.get("/api/v1/opd/worklist/").status_code == 403
    assert rec.get("/api/v1/opd/encounters/").status_code == 403
    assert rec.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    assert rec.patch(f"/api/v1/opd/encounters/{enc_id}/", data={"reason": "x"}, format="json").status_code == 403
    assert rec.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 403
    assert rec.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 403

    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])
    r03 = Role.objects.get(code="R-03")

    # Missing VIEW permission (only CREATE + UPDATE granted): reads must be 403 (NO CREATE fallback)
    view_perm = Permission.objects.get(module_code="FR-OPD", resource_code="encounter", action=PermissionAction.VIEW)
    RolePermission.objects.filter(role=r03, permission=view_perm).delete()
    assert doc1.get("/api/v1/opd/worklist/").status_code == 403
    assert doc1.get("/api/v1/opd/encounters/").status_code == 403
    assert doc1.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    RolePermission.objects.get_or_create(role=r03, permission=view_perm, scope_type=ScopeType.DEPARTMENT)

    # Missing UPDATE permission (only VIEW + CREATE granted): PATCH/start/complete must be 403 (NO CREATE fallback)
    upd_perm = Permission.objects.get(module_code="FR-OPD", resource_code="encounter", action=PermissionAction.UPDATE)
    RolePermission.objects.filter(role=r03, permission=upd_perm).delete()
    assert doc1.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 200
    assert doc1.patch(f"/api/v1/opd/encounters/{enc_id}/", data={"reason": "No upd"}, format="json").status_code == 403
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 403
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 403
    RolePermission.objects.get_or_create(role=r03, permission=upd_perm, scope_type=ScopeType.DEPARTMENT)

    # Revoked / expired grant invalidates the session (401).
    fx["doc1_grant"].revoked_at = timezone.now() - timedelta(seconds=5)
    fx["doc1_grant"].save(update_fields=["revoked_at"])
    assert doc1.get("/api/v1/opd/worklist/").status_code == 401
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 401
    fx["doc1_grant"].revoked_at = None
    fx["doc1_grant"].valid_from = timezone.now() - timedelta(hours=2)
    fx["doc1_grant"].valid_until = timezone.now() - timedelta(seconds=5)
    fx["doc1_grant"].save(update_fields=["revoked_at", "valid_from", "valid_until"])
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 401
    fx["doc1_grant"].valid_until = None
    fx["doc1_grant"].save(update_fields=["valid_until"])

    # Inactive UserRole -> 401; Doctor closing future booking still allowed to consult own encounter -> 200
    fx["doc1_grant"].user_role.is_active = False
    fx["doc1_grant"].user_role.save(update_fields=["is_active"])
    assert doc1.get("/api/v1/opd/worklist/").status_code == 401
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 401
    fx["doc1_grant"].user_role.is_active = True
    fx["doc1_grant"].user_role.save(update_fields=["is_active"])

    # Inactive Doctor account (user.is_active=False) -> 401/403
    fx["doc_user_1"].is_active = False
    fx["doc_user_1"].save(update_fields=["is_active"])
    assert doc1.get("/api/v1/opd/worklist/").status_code in (401, 403)
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code in (401, 403)


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd02_canonical_start_complete_sync_and_int02_service_variants():
    """Verify OPD/Queue cross-path transitions, 409 guards, and INT-02 active/inactive/missing service payloads."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    # Case A: Active default service via OPD /start/ + Queue /complete/
    appt_a = _seed_confirmed_appointment(fx, hour=11, minute=0)
    ci_a = rec.post(
        f"/api/v1/appointments/{appt_a.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-case-a",
    ).json()["data"]
    enc_a_id = uuid.UUID(ci_a["encounter_id"])
    tok_a_id = uuid.UUID(ci_a["token_id"])

    # Completing before start -> 409
    assert doc1.post(f"/api/v1/opd/encounters/{enc_a_id}/complete/", data={}, format="json").status_code == 409

    # Start via OPD API transitions Encounter + Appointment + QueueToken consistently
    start_a = doc1.post(f"/api/v1/opd/encounters/{enc_a_id}/start/", data={}, format="json")
    assert start_a.status_code == 200
    enc_a = Encounter.objects.get(id=enc_a_id)
    tok_a = QueueToken.objects.get(id=tok_a_id)
    appt_a.refresh_from_db()
    assert enc_a.status == EncounterStatus.IN_PROGRESS
    assert enc_a.started_at is not None
    assert tok_a.status == QueueTokenStatus.IN_SERVICE
    assert appt_a.status == AppointmentStatus.IN_CONSULTATION

    # Duplicate OPD start -> 409
    assert doc1.post(f"/api/v1/opd/encounters/{enc_a_id}/start/", data={}, format="json").status_code == 409

    # Complete via Queue API -> completes Encounter, Appointment, QueueToken & emits single INT-02 outbox
    comp_a_q = doc1.post(f"/api/v1/queue/tokens/{tok_a_id}/complete/", data={}, format="json")
    assert comp_a_q.status_code == 200
    enc_a.refresh_from_db()
    tok_a.refresh_from_db()
    appt_a.refresh_from_db()
    assert enc_a.status == EncounterStatus.COMPLETED
    assert tok_a.status == QueueTokenStatus.COMPLETED
    assert appt_a.status == AppointmentStatus.COMPLETED

    # Duplicate completion on both endpoints -> 409 with no duplicate outbox
    assert doc1.post(f"/api/v1/opd/encounters/{enc_a_id}/complete/", data={}, format="json").status_code == 409
    assert doc1.post(f"/api/v1/queue/tokens/{tok_a_id}/complete/", data={}, format="json").status_code == 409

    outbox_a = IntegrationOutbox.objects.filter(
        event_type="billing.charge_requested.v1",
        aggregate_type="Encounter",
        aggregate_id=enc_a_id,
    )
    assert outbox_a.count() == 1
    row_a = outbox_a.first()
    assert row_a.status == OutboxStatus.PENDING
    assert row_a.payload["source_module"] == "FR-OPD"
    assert row_a.payload["source_record_id"] == str(enc_a_id)
    assert row_a.payload["charge_key"] == "opd-consult"
    assert row_a.payload["patient_id"] == str(fx["patient_1"].id)
    assert row_a.payload["encounter_id"] == str(enc_a_id)
    assert row_a.payload["admission_id"] is None
    assert row_a.payload["service_code"] == fx["svc_gen"].service_code
    assert row_a.payload["description"] == fx["svc_gen"].name
    assert row_a.payload["quantity"] == "1.000"
    assert row_a.payload["unit_price"] is None
    assert row_a.payload["discount_amount"] == "0.00"
    assert row_a.payload["tax_code"] is None
    assert row_a.payload["ordered_by_user_id"] == str(fx["doc_user_1"].id)
    assert row_a.payload["approved_by_user_id"] is None
    assert row_a.payload["idempotency_key"] == f"opd-enc-{enc_a_id}"

    # Case B: Inactive doctor.default_service -> clinical completion succeeds, emits configured code
    inactive_svc = ServiceCatalog.objects.create(
        service_code="CONS-INACTIVE",
        name="Inactive Consult Tariff",
        service_category="CONSULTATION",
        department=fx["opd_dept"],
        is_active=False,
    )
    fx["doc_profile_1"].default_service = inactive_svc
    fx["doc_profile_1"].save(update_fields=["default_service"])

    appt_b = _seed_confirmed_appointment(fx, hour=11, minute=30)
    appt_b.service = None
    appt_b.service_code = ""
    appt_b.save(update_fields=["service", "service_code"])
    ci_b = rec.post(
        f"/api/v1/appointments/{appt_b.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-case-b",
    ).json()["data"]
    enc_b_id = uuid.UUID(ci_b["encounter_id"])
    tok_b_id = uuid.UUID(ci_b["token_id"])
    assert rec.post(f"/api/v1/queue/tokens/{tok_b_id}/call/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/queue/tokens/{tok_b_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc_b_id}/complete/", data={}, format="json").status_code == 200
    row_b = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1", aggregate_id=enc_b_id
    )
    assert row_b.payload["service_code"] == "CONS-INACTIVE"
    assert row_b.payload["description"] == "Inactive Consult Tariff"

    # Case C: Missing doctor.default_service -> clinical completion succeeds, service_code=None & exact unconfigured description
    fx["doc_profile_1"].default_service = None
    fx["doc_profile_1"].save(update_fields=["default_service"])

    appt_c = _seed_confirmed_appointment(fx, hour=12, minute=0)
    appt_c.service = None
    appt_c.service_code = ""
    appt_c.save(update_fields=["service", "service_code"])
    ci_c = rec.post(
        f"/api/v1/appointments/{appt_c.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-case-c",
    ).json()["data"]
    enc_c_id = uuid.UUID(ci_c["encounter_id"])
    assert doc1.post(f"/api/v1/opd/encounters/{enc_c_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc_c_id}/complete/", data={}, format="json").status_code == 200
    row_c = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1", aggregate_id=enc_c_id
    )
    assert row_c.payload["service_code"] is None
    assert row_c.payload["description"] == UNCONFIGURED_CONSULT_DESCRIPTION
    assert row_c.payload["description"] == "OPD Consultation (default service unconfigured)"


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db(transaction=True)
def test_b4_cd02_atomic_rollback_on_outbox_failure_on_commit_and_broker_resilience(monkeypatch):
    """Verify full DB rollback on outbox failure, post-commit dispatch timing, and Kombu/Redis outage resilience."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=14, minute=0)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    ci = rec.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-atomic-1",
    ).json()["data"]
    enc_id = uuid.UUID(ci["encounter_id"])
    tok_id = uuid.UUID(ci["token_id"])
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 200

    enc = Encounter.objects.get(id=enc_id)
    tok = QueueToken.objects.get(id=tok_id)
    appt.refresh_from_db()
    tok_ver_before = tok.version
    appt_ver_before = appt.version

    # Inject outbox creation failure -> everything rolls back cleanly (zero orphan DB writes)
    def _boom_outbox(**kwargs):
        raise RuntimeError("Simulated INT-02 persistence failure")

    dispatched: list[str] = []
    monkeypatch.setattr("apps.opd.services._create_int02_consultation_outbox", _boom_outbox)
    monkeypatch.setattr(
        "apps.opd.services.schedule_outbox_dispatch",
        lambda oid: dispatched.append(str(oid)) or True,
    )

    with pytest.raises(RuntimeError, match="Simulated INT-02 persistence failure"):
        complete_consultation(encounter_id=enc_id, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"])

    _assert_state_unchanged(
        enc,
        tok,
        appt,
        expected_enc_status=EncounterStatus.IN_PROGRESS,
        expected_tok_status=QueueTokenStatus.IN_SERVICE,
        expected_tok_ver=tok_ver_before,
        expected_appt_status=AppointmentStatus.IN_CONSULTATION,
        expected_appt_ver=appt_ver_before,
    )
    assert (
        IntegrationOutbox.objects.filter(
            event_type="billing.charge_requested.v1", aggregate_id=enc_id
        ).count()
        == 0
    )
    assert dispatched == []

    # Restore outbox creation & verify post-commit timing + Kombu/Redis broker resilience
    monkeypatch.undo()

    class _TaskProxy:
        def apply_async(self, *args, **kwargs):
            raise KombuError("Broker unavailable via apply_async")

    monkeypatch.setattr(celery_app.tasks, "get", lambda *a, **k: _TaskProxy())
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda *a, **k: (_ for _ in ()).throw(KombuError("Broker unavailable via send_task")),
    )
    ws_calls: list[str] = []
    monkeypatch.setattr(
        "apps.opd.services.emit_workspace_event",
        lambda group, payload: ws_calls.append(group),
    )

    real_schedule = __import__("apps.integration.services", fromlist=["schedule_outbox_dispatch"]).schedule_outbox_dispatch
    schedule_calls: list[tuple[str, bool]] = []

    def _spied_schedule(outbox_id):
        res = real_schedule(outbox_id)
        schedule_calls.append((str(outbox_id), res))
        return res

    monkeypatch.setattr("apps.opd.services.schedule_outbox_dispatch", _spied_schedule)

    # Wrap in outer transaction block to prove on_commit hooks never fire before outer commit
    with db_tx.atomic():
        comp_enc = complete_consultation(
            encounter_id=enc_id, actor_user=fx["doc_user_1"], actor_grant=fx["doc1_grant"]
        )
        assert comp_enc.status == EncounterStatus.COMPLETED
        assert schedule_calls == []
        assert ws_calls == []

    enc.refresh_from_db()
    tok.refresh_from_db()
    appt.refresh_from_db()
    assert enc.status == EncounterStatus.COMPLETED
    assert tok.status == QueueTokenStatus.COMPLETED
    assert appt.status == AppointmentStatus.COMPLETED
    outbox = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1", aggregate_id=enc_id
    )
    assert outbox.status == OutboxStatus.PENDING
    assert schedule_calls == [(str(outbox.id), False)]
    assert "workspace_doctor" in ws_calls and "workspace_reception" in ws_calls


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db(transaction=True)
def test_b4_cd02_concurrent_opd_vs_queue_completion_single_winner():
    """Verify global lock order prevents deadlocks and ensures single INT-02 winner under race."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=15, minute=0)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    ci = rec.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-race-1",
    ).json()["data"]
    enc_id = uuid.UUID(ci["encounter_id"])
    tok_id = uuid.UUID(ci["token_id"])
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 200

    barrier = threading.Barrier(2)

    def _run_opd_complete() -> int:
        connections.close_all()
        try:
            client = APIClient()
            _attach_session(client, fx["doc_user_1"], fx["doc1_grant"])
            barrier.wait(timeout=5)
            return client.post(
                f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json"
            ).status_code
        finally:
            connections.close_all()

    def _run_queue_complete() -> int:
        connections.close_all()
        try:
            client = APIClient()
            _attach_session(client, fx["doc_user_1"], fx["doc1_grant"])
            barrier.wait(timeout=5)
            return client.post(
                f"/api/v1/queue/tokens/{tok_id}/complete/", data={}, format="json"
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_opd_complete)
        f2 = pool.submit(_run_queue_complete)
        statuses = sorted([f1.result(timeout=15), f2.result(timeout=15)])

    assert statuses == [200, 409]
    assert (
        IntegrationOutbox.objects.filter(
            event_type="billing.charge_requested.v1",
            aggregate_type="Encounter",
            aggregate_id=enc_id,
        ).count()
        == 1
    )
    enc = Encounter.objects.get(id=enc_id)
    tok = QueueToken.objects.get(id=tok_id)
    appt.refresh_from_db()
    assert enc.status == EncounterStatus.COMPLETED
    assert tok.status == QueueTokenStatus.COMPLETED
    assert appt.status == AppointmentStatus.COMPLETED


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd02_openapi_schema_and_walkin_queue_regression():
    """Verify zero OpenAPI warnings with OPD routes mounted and bare walk-in queue regression safety."""
    from io import StringIO

    from django.core.management import call_command

    buf = StringIO()
    call_command("spectacular", validate=True, fail_on_warn=True, stdout=buf)
    schema_text = buf.getvalue()
    assert "/api/v1/opd/worklist/" in schema_text
    assert "/api/v1/opd/encounters/{encounter_id}/complete/" in schema_text

    # Walk-in QueueToken without linked Appointment/Encounter completes without fabricating fake Encounter/charge
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    tok_res = rec.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "priority": 3,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-bare-walkin",
    )
    assert tok_res.status_code == 201
    tok_id = tok_res.json()["data"]["id"]
    assert tok_res.json()["data"]["encounter_id"] is None

    # Unlinked bare walk-in QueueToken blocks clinical start/complete with 409 ENCOUNTER_REQUIRED until linked
    assert rec.post(f"/api/v1/queue/tokens/{tok_id}/call/", data={}, format="json").status_code == 200
    no_enc_start = doc1.post(f"/api/v1/queue/tokens/{tok_id}/start/", data={}, format="json")
    assert no_enc_start.status_code == 409
    assert no_enc_start.json()["error"]["code"] == "ENCOUNTER_REQUIRED"
    assert not Encounter.objects.filter(patient=fx["patient_2"]).exists()

    # After Reception links Encounter via ensure-encounter/, doctor can start & complete cleanly
    link_res = rec.post(
        f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
        data={"visit_type": "new", "reason": "Walk-in checkup", "expected_version": 2},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd02-bare-walkin-link",
    )
    assert link_res.status_code == 201
    assert doc1.post(f"/api/v1/queue/tokens/{tok_id}/start/", data={}, format="json").status_code == 200
    comp = doc1.post(f"/api/v1/queue/tokens/{tok_id}/complete/", data={}, format="json")
    assert comp.status_code == 200
    assert comp.json()["data"]["status"] == QueueTokenStatus.COMPLETED
    assert comp.json()["data"]["encounter_id"] == link_res.json()["data"]["encounter_id"]


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd03_service_selection_precedence_reschedule_and_immutable_snapshots():
    """Verify NC-DEC8-V3-B4-CD03-001 service category/dept rules, reschedule revalidation, and immutable snapshots."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, peer_profile = _create_same_department_peer_doctor(fx)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    # Alternate consultation service for Reception explicit selection, plus non-consult & lab services
    svc_followup = ServiceCatalog.objects.create(
        service_code="CONS-OPD-FU",
        name="General Medicine Follow-Up Consult",
        service_category="CONSULTATION",
        department=fx["opd_dept"],
        is_active=True,
    )
    ServiceCatalog.objects.create(
        service_code="LAB-OPD-CBC",
        name="OPD Lab CBC",
        service_category="LABORATORY",
        department=fx["opd_dept"],
        is_active=True,
    )

    day_str = "2026-12-07"
    slots = rec.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_1'].id}&date={day_str}"
    ).json()["data"]["slots"]
    avail = [s for s in slots if s["status"] == "available"]

    # 1. Invalid service_category (LABORATORY) rejected 400 — never silently replaced with doctor default
    bad_cat = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": avail[0]["start_at"],
            "service_code": "LAB-OPD-CBC",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-bad-cat",
    )
    assert bad_cat.status_code == 400
    assert "service_code" in bad_cat.json()["error"]["field_errors"]

    # 2. Department-incompatible service (CONS-OPD-CARD on OPD-GEN) rejected 400
    bad_dept = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": avail[0]["start_at"],
            "service_code": "CONS-OPD-CARD",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-bad-dept",
    )
    assert bad_dept.status_code == 400

    # 3. Explicit Appointment consultation service takes precedence over doctor.default_service
    explicit_book = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": avail[0]["start_at"],
            "visit_type": "follow_up",
            "service_code": "CONS-OPD-FU",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-explicit-fu",
    )
    assert explicit_book.status_code == 201
    appt_id = explicit_book.json()["data"]["id"]
    assert explicit_book.json()["data"]["service_code"] == "CONS-OPD-FU"

    # 4. Compatible reschedule (new slot / same dept) preserves existing service; cross-dept without correction rejects 400
    compat_rs = rec.post(
        f"/api/v1/appointments/{appt_id}/reschedule/",
        data={"new_start_at": avail[1]["start_at"], "reason": "Move slot 15m"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-rs-compat",
    )
    assert compat_rs.status_code == 200
    assert compat_rs.json()["data"]["service_code"] == "CONS-OPD-FU"

    incompat_rs = rec.post(
        f"/api/v1/appointments/{appt_id}/reschedule/",
        data={
            "new_doctor_id": str(fx["doc_profile_2"].id),
            "new_department_id": str(fx["cardio_dept"].id),
            "new_start_at": avail[2]["start_at"],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-rs-incompat",
    )
    assert incompat_rs.status_code == 400
    assert "service_code" in incompat_rs.json()["error"]["field_errors"]

    # Check in -> Encounter snapshots CONS-OPD-FU ("captured") at creation
    ci = rec.post(
        f"/api/v1/appointments/{appt_id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-ci-fu",
    )
    assert ci.status_code == 200
    enc_id = uuid.UUID(ci.json()["data"]["encounter_id"])
    enc = Encounter.objects.get(id=enc_id)
    assert enc.consultation_service_id == svc_followup.id
    assert enc.consultation_service_code == "CONS-OPD-FU"
    assert enc.consultation_service_name == "General Medicine Follow-Up Consult"
    assert enc.consultation_service_snapshot_status == ConsultationServiceSnapshotStatus.CAPTURED
    assert enc.consultation_service_snapshot_at is not None
    orig_snap_at = enc.consultation_service_snapshot_at

    # Mutate master data (rename service, deactivate it, change doctor default) AFTER check-in!
    svc_followup.name = "Renamed Later Consultation"
    svc_followup.is_active = False
    svc_followup.save(update_fields=["name", "is_active"])
    fx["doc_profile_1"].default_service = None
    fx["doc_profile_1"].save(update_fields=["default_service"])

    # PATCH cannot modify snapshot fields (rejected 400)
    assert (
        doc1.patch(
            f"/api/v1/opd/encounters/{enc_id}/",
            data={"consultation_service_code": "CONS-OPD-GEN", "reason": "Tamper"},
            format="json",
        ).status_code
        == 400
    )

    # Start & Complete preserve exact original snapshot identity & emit historical code/name!
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 200
    enc.refresh_from_db()
    assert enc.consultation_service_code == "CONS-OPD-FU"
    assert enc.consultation_service_name == "General Medicine Follow-Up Consult"
    assert enc.consultation_service_snapshot_at == orig_snap_at

    outbox = IntegrationOutbox.objects.get(event_type="billing.charge_requested.v1", aggregate_id=enc_id)
    assert outbox.payload["service_code"] == "CONS-OPD-FU"
    assert outbox.payload["description"] == "General Medicine Follow-Up Consult"

    # Legacy pre-snapshot Encounter (`legacy_unknown`): completes safely, emits service_code=None, preserves status
    legacy_num, _, _ = allocate_sequence_number("ENCOUNTER", default_prefix="ENC", default_padding=6)
    legacy_enc = Encounter.objects.create(
        encounter_number=legacy_num,
        patient=fx["patient_2"],
        doctor=fx["doc_profile_1"],
        department=fx["opd_dept"],
        status=EncounterStatus.IN_PROGRESS,
        started_at=timezone.now(),
        created_by=fx["rec_user"],
    )
    assert legacy_enc.consultation_service_snapshot_status == ConsultationServiceSnapshotStatus.LEGACY_UNKNOWN
    assert legacy_enc.consultation_service_snapshot_at is None
    assert (
        doc1.post(f"/api/v1/opd/encounters/{legacy_enc.id}/complete/", data={}, format="json").status_code
        == 200
    )
    legacy_enc.refresh_from_db()
    assert legacy_enc.consultation_service_snapshot_status == ConsultationServiceSnapshotStatus.LEGACY_UNKNOWN
    assert legacy_enc.consultation_service_snapshot_at is None
    leg_outbox = IntegrationOutbox.objects.get(
        event_type="billing.charge_requested.v1", aggregate_id=legacy_enc.id
    )
    assert leg_outbox.payload["service_code"] is None
    assert leg_outbox.payload["description"] == LEGACY_UNKNOWN_CONSULT_DESCRIPTION

    # Explicit Cardiology reschedule WITH explicit correction CONS-OPD-CARD works cleanly
    fx["doc_profile_1"].default_service = fx["svc_gen"]
    fx["doc_profile_1"].save(update_fields=["default_service"])
    book2 = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": avail[3]["start_at"],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-book2",
    )
    assert book2.status_code == 201
    b2_id = book2.json()["data"]["id"]
    cardio_slots = rec.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_2'].id}&date={day_str}"
    ).json()["data"]["slots"]
    cardio_avail = [s for s in cardio_slots if s["status"] == "available"]
    fixed_rs = rec.post(
        f"/api/v1/appointments/{b2_id}/reschedule/",
        data={
            "new_doctor_id": str(fx["doc_profile_2"].id),
            "new_department_id": str(fx["cardio_dept"].id),
            "new_start_at": cardio_avail[0]["start_at"],
            "service_code": "CONS-OPD-CARD",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-rs-fixed",
    )
    assert fixed_rs.status_code == 200
    assert fixed_rs.json()["data"]["service_code"] == "CONS-OPD-CARD"


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db(transaction=True)
def test_b4_cd03_reception_walkin_ensure_encounter_auth_concurrency_and_rollback(monkeypatch):
    """Verify Reception-only ensure-encounter/, R-03 denial, no clinical leaks, concurrency 1:1, and rollback."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    peer_user, _, peer_grant, peer_profile = _create_same_department_peer_doctor(fx)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])
    doc_peer = APIClient()
    _attach_session(doc_peer, peer_user, peer_grant)
    doc_cardio = APIClient()
    _attach_session(doc_cardio, fx["doc_user_2"], fx["doc2_grant"])

    # Issue bare walk-in QueueToken with no assigned doctor (appointment_id=None, doctor_id=None)
    tok_res = rec.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": None,
            "priority": 2,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-create-1",
    )
    assert tok_res.status_code == 201
    tok_id = uuid.UUID(tok_res.json()["data"]["id"])
    assert tok_res.json()["data"]["encounter_id"] is None

    # R-03 Doctor (even with FR-OPD:encounter:CREATE) is DENIED 403 on Reception-only ensure-encounter/
    r03_attempt = doc1.post(
        f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
        data={"doctor_id": str(fx["doc_profile_1"].id), "expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-r03-forbidden",
    )
    assert r03_attempt.status_code == 403
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        module_code="FR-QUE",
        outcome=AuditOutcome.DENIED,
    ).exists()

    # Rollback safety: failure inside create_walkin_encounter_for_token leaves zero orphan Encounters
    monkeypatch.setattr(
        "apps.appointments.queue_services.create_walkin_encounter_for_token",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("Simulated walk-in DB fail")),
    )
    rb_res = rec.post(
        f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
        data={"doctor_id": str(fx["doc_profile_1"].id), "expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-rollback",
    )
    assert rb_res.status_code == 500
    assert Encounter.objects.filter(origin_queue_token_id=tok_id).count() == 0
    assert QueueToken.objects.get(id=tok_id).version == 1
    monkeypatch.undo()

    # Missing expected_version on new mutation -> 400; stale expected_version -> 409
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
            data={"doctor_id": str(fx["doc_profile_1"].id)},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-no-ver",
        ).status_code
        == 400
    )
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
            data={"doctor_id": str(fx["doc_profile_1"].id), "expected_version": 99},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-stale-ver",
        ).status_code
        == 409
    )

    # Concurrent ensure-encounter race (ThreadPoolExecutor + Barrier(2) with different Idempotency-Keys)
    barrier = threading.Barrier(2)

    def _race_link(key_suffix: str) -> tuple[int, dict]:
        connections.close_all()
        try:
            c = APIClient()
            _attach_session(c, fx["rec_user"], fx["rec_grant"])
            barrier.wait(timeout=5)
            r = c.post(
                f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
                data={
                    "doctor_id": str(fx["doc_profile_1"].id),
                    "visit_type": "urgent",
                    "reason": "Chest discomfort walk-in",
                    "expected_version": 1,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"b4-cd03-wi-race-{key_suffix}",
            )
            return r.status_code, r.json()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_race_link, "1")
        f2 = pool.submit(_race_link, "2")
        res_pair = sorted([f1.result(timeout=15), f2.result(timeout=15)], key=lambda x: x[0])

    assert [res_pair[0][0], res_pair[1][0]] == [201, 409]
    win_data = res_pair[0][1]["data"]
    enc_id = win_data["encounter_id"]
    assert win_data["encounter_created"] is True
    assert Appointment.objects.count() == 0  # ZERO fake Appointment created!
    assert Encounter.objects.filter(origin_queue_token_id=tok_id).count() == 1
    assert Encounter.objects.get(id=enc_id).consultation_service_code == "CONS-OPD-GEN"

    # Zero clinical notes/diagnosis leakage in Reception response
    assert "follow_up" not in win_data
    assert "reason" not in win_data
    assert "diagnoses" not in win_data
    assert "allergies" not in win_data
    assert rec.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403

    # Compatible duplicate ensure-encounter without expected_version -> 200 encounter_created=False; conflict -> 409
    compat_dup = rec.post(
        f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
        data={"doctor_id": str(fx["doc_profile_1"].id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-compat-dup",
    )
    assert compat_dup.status_code == 200
    assert compat_dup.json()["data"]["encounter_created"] is False
    assert compat_dup.json()["data"]["encounter_id"] == enc_id

    conflict_doc = rec.post(
        f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
        data={"doctor_id": str(peer_profile.id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-conflict-doc",
    )
    assert conflict_doc.status_code == 409

    # Walk-in Encounter now appears on assigned doctor's worklist, peer & cross-dept still denied, canonical completion works
    wl = doc1.get("/api/v1/opd/worklist/").json()["data"]
    assert {row["id"] for row in wl} == {enc_id}
    assert doc_peer.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    assert doc_cardio.get(f"/api/v1/opd/encounters/{enc_id}/").status_code == 403
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc_id}/complete/", data={}, format="json").status_code == 200
    assert (
        IntegrationOutbox.objects.filter(
            event_type="billing.charge_requested.v1",
            aggregate_type="Encounter",
            aggregate_id=enc_id,
        ).count()
        == 1
    )

    # Terminal token (completed / cancelled) rejected 409 on ensure-encounter
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_id}/ensure-encounter/",
            data={"doctor_id": str(fx["doc_profile_1"].id)},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b4-cd03-wi-terminal",
        ).status_code
        == 409
    )


@override_settings(ROOT_URLCONF="apps.opd.testing_urls")
@pytest.mark.django_db
def test_b4_cd03_int02_consumer_tariffs_reconciliation_and_upgrade_migration():
    """Verify INT-02 producer->consumer across positive/zero/missing tariffs and reconciliation replay."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _grant_opd_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc1 = APIClient()
    _attach_session(doc1, fx["doc_user_1"], fx["doc1_grant"])

    # 1. Positive INR tariff (500.00) -> consume creates BillingChargeRequest(500.00)
    Tariff.objects.create(
        service=fx["svc_gen"],
        payer_category="SELF_PAY",
        unit_price=Decimal("500.00"),
        effective_from=timezone.now() - timedelta(days=1),
        is_active=True,
    )
    appt1 = _seed_confirmed_appointment(fx, hour=9, minute=0)
    ci1 = rec.post(
        f"/api/v1/appointments/{appt1.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-int02-pos",
    ).json()["data"]
    enc1_id = uuid.UUID(ci1["encounter_id"])
    configure_outpatient_payer_selection(hospital_id=fx["hospital"].id, encounter_id=enc1_id, actor_user=fx["doc_user_1"], self_pay=True)
    assert doc1.post(f"/api/v1/opd/encounters/{enc1_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc1_id}/complete/", data={}, format="json").status_code == 200
    outbox1 = IntegrationOutbox.objects.get(event_type="billing.charge_requested.v1", aggregate_id=enc1_id)
    res1 = consume_billing_charge_requested_event(outbox1.payload)
    assert res1.status == "processed"
    assert res1.charge_request.net_amount == Decimal("500.00")

    # 2. Valid zero tariff (0.00) -> processed cleanly as 0.00 charge
    free_svc = ServiceCatalog.objects.create(
        service_code="CONS-FREE",
        name="Free Screening Consult",
        service_category="CONSULTATION",
        department=fx["opd_dept"],
        is_active=True,
    )
    Tariff.objects.create(
        service=free_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("0.00"),
        effective_from=timezone.now() - timedelta(days=1),
        is_active=True,
    )
    appt2 = _seed_confirmed_appointment(fx, hour=9, minute=15)
    appt2.service = free_svc
    appt2.service_code = "CONS-FREE"
    appt2.save(update_fields=["service", "service_code"])
    ci2 = rec.post(
        f"/api/v1/appointments/{appt2.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-int02-zero",
    ).json()["data"]
    enc2_id = uuid.UUID(ci2["encounter_id"])
    configure_outpatient_payer_selection(hospital_id=fx["hospital"].id, encounter_id=enc2_id, actor_user=fx["doc_user_1"], self_pay=True)
    assert doc1.post(f"/api/v1/opd/encounters/{enc2_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc2_id}/complete/", data={}, format="json").status_code == 200
    outbox2 = IntegrationOutbox.objects.get(event_type="billing.charge_requested.v1", aggregate_id=enc2_id)
    res2 = consume_billing_charge_requested_event(outbox2.payload)
    assert res2.status == "processed"
    assert res2.charge_request.net_amount == Decimal("0.00")

    # 3. Missing tariff -> consumer routes to REJECTED (TARIFF_NOT_CONFIGURED), then replay succeeds after tariff added
    notariff_svc = ServiceCatalog.objects.create(
        service_code="CONS-NOTARIFF",
        name="Unpriced Specialty Consult",
        service_category="CONSULTATION",
        department=fx["opd_dept"],
        is_active=True,
    )
    appt3 = _seed_confirmed_appointment(fx, hour=9, minute=30)
    appt3.service = notariff_svc
    appt3.service_code = "CONS-NOTARIFF"
    appt3.save(update_fields=["service", "service_code"])
    ci3 = rec.post(
        f"/api/v1/appointments/{appt3.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="b4-cd03-int02-notariff",
    ).json()["data"]
    enc3_id = uuid.UUID(ci3["encounter_id"])
    configure_outpatient_payer_selection(hospital_id=fx["hospital"].id, encounter_id=enc3_id, actor_user=fx["doc_user_1"], self_pay=True)
    assert doc1.post(f"/api/v1/opd/encounters/{enc3_id}/start/", data={}, format="json").status_code == 200
    assert doc1.post(f"/api/v1/opd/encounters/{enc3_id}/complete/", data={}, format="json").status_code == 200
    outbox3 = IntegrationOutbox.objects.get(event_type="billing.charge_requested.v1", aggregate_id=enc3_id)
    res3 = consume_billing_charge_requested_event(outbox3.payload)
    assert res3.status == "rejected"
    assert res3.reason_code == "TARIFF_NOT_CONFIGURED"
    assert BillingChargeRequest.objects.filter(source_record_id=enc3_id).count() == 0

    Tariff.objects.create(
        service=notariff_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("750.00"),
        effective_from=timezone.now() - timedelta(days=1),
        is_active=True,
    )
    replayed = replay_rejected_inbox_item(
        inbox_id=res3.inbox.id,
        override_service_code=None,
        actor_user=fx["doc1_grant"].approved_by,
    )
    assert IntegrationInbox.objects.filter(
        id=replayed["replayed_inbox_id"], status=InboxStatus.PROCESSED
    ).exists()
    assert replayed["charge_request"].net_amount == Decimal("750.00")
    assert IntegrationInbox.objects.filter(id=res3.inbox.id, status=InboxStatus.REJECTED).exists()



@pytest.mark.django_db(transaction=True)
def test_b4_cd03_upgrade_migration_preserves_legacy_unknown_without_backfill():
    """Verify real PG schema downgrade/upgrade from opd 0001 -> 0002 keeps legacy rows legacy_unknown."""
    from django.db.migrations.executor import MigrationExecutor

    fx = seed_appointment_fixtures()
    connection = connections["default"]

    executor = MigrationExecutor(connection)
    restore_targets = executor.loader.graph.leaf_nodes()

    try:
        executor.migrate([
            ("opd", "0001_initial"),
            ("appointments", "0003_queuetoken_encounter_queuetoken_patient_and_more"),
        ])

        with connection.cursor() as cur:
            enc_id = uuid.uuid4()
            cur.execute(
                """
                INSERT INTO encounters (
                    id, encounter_number, patient_id, doctor_id, department_id,
                    visit_type, status, reason, follow_up, created_at, updated_at
                ) VALUES (%s, %s, %s, %s, %s, 'new', 'draft', 'Pre-migration row', '', NOW(), NOW())
                """,
                [
                    str(enc_id),
                    f"ENC-LEG-{uuid.uuid4().hex[:8].upper()}",
                    str(fx["patient_1"].id),
                    str(fx["doc_profile_1"].id),
                    str(fx["opd_dept"].id),
                ],
            )

        executor = MigrationExecutor(connection)
        executor.migrate([
            ("appointments", "0004_queuetoken_uq_queue_token_active_encounter"),
            ("opd", "0002_encounter_consultation_service_and_more"),
        ])

        upgraded = Encounter.objects.get(id=enc_id)
        assert upgraded.consultation_service_id is None
        assert upgraded.consultation_service_code is None
        assert upgraded.consultation_service_name is None
        assert upgraded.consultation_service_snapshot_status == ConsultationServiceSnapshotStatus.LEGACY_UNKNOWN
        assert upgraded.consultation_service_snapshot_at is None

    finally:
        # Restore all dependent migrations for subsequent tests.
        executor = MigrationExecutor(connection)
        executor.migrate(restore_targets)
