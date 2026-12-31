import json
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.administration.models import (
    Department,
    HospitalProfile,
    ServiceCatalog,
    SystemConfiguration,
    Tariff,
)
from apps.audit.models import AuditEvent
from apps.billing.models import BillingChargeRequest
from apps.billing.services import (
    LEGACY_CHARGE_KEY_COMPATIBILITY,
    MAX_INBOX_ACQUIRE_ATTEMPTS,
    consume_billing_charge_requested_event,
    replay_rejected_inbox_item,
)
from apps.billing.synthetic_contracts import episode, release_tariffs
from apps.billing.tasks import (
    consume_pending_charge_outbox,
    process_billing_charge_requested_event,
)
from apps.iam.models import User
from apps.integration.models import (
    InboxStatus,
    IntegrationInbox,
    IntegrationOutbox,
    OutboxStatus,
)


def _build_payload(
    *,
    service_code: str = "CONS-OPD-GEN",
    charge_key: object = "opd-consult",
    source_module: str = "FR-OPD",
    seed_episode: bool = True,
    source_record_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    event_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    unit_price: str | None = None,
    quantity: str = "1.000",
    discount_amount: str = "0.00",
    performed_at: str | None = None,
    ordered_by_user_id: uuid.UUID | None = None,
    encounter_id: uuid.UUID | None = None,
) -> dict:
    src_id = source_record_id or uuid.uuid4()
    patient_id = patient_id or uuid.uuid4()
    if seed_episode:
        encounter_id = episode(patient_id, encounter_id or src_id)
    ck_suffix = str(charge_key)[:30] if isinstance(charge_key, str) else "invalid"
    return {
        "event_id": str(event_id or uuid.uuid4()),
        "source_module": source_module,
        "source_record_id": str(src_id),
        "charge_key": charge_key,
        "patient_id": str(patient_id or uuid.uuid4()),
        "encounter_id": str(encounter_id) if encounter_id else None,
        "admission_id": None,
        "service_code": service_code,
        "description": f"Synthetic charge for {service_code}",
        "quantity": quantity,
        "unit_price": unit_price,
        "discount_amount": discount_amount,
        "tax_code": None,
        "performed_at": performed_at or timezone.now().isoformat(),
        "ordered_by_user_id": str(ordered_by_user_id or uuid.uuid4()),
        "approved_by_user_id": None,
        "idempotency_key": idempotency_key or f"idem-{src_id}-{ck_suffix}",
        "correlation_id": str(uuid.uuid4()),
    }


def _seed_service_and_tariff(
    *,
    service_code: str = "CONS-OPD-GEN",
    unit_price: Decimal | None = Decimal("500.00"),
    service_active: bool = True,
    tariff_active: bool = True,
    effective_from=None,
    effective_to=None,
) -> tuple[ServiceCatalog, Tariff | None]:
    hospital, _ = HospitalProfile.objects.get_or_create(
        hospital_code="LKSH",
        defaults={
            "hospital_name": "Lakshmi Kishore Synthetic Hospital",
            "currency_code": "INR",
            "timezone_name": "Asia/Kolkata",
        },
    )
    dept, _ = Department.objects.get_or_create(
        code="BIL",
        defaults={"hospital": hospital, "name": "Billing", "is_clinical": False},
    )
    service, _ = ServiceCatalog.objects.update_or_create(
        service_code=service_code,
        defaults={
            "name": f"Synthetic {service_code}",
            "service_category": "CONSULTATION",
            "department": dept,
            "is_active": service_active,
        },
    )
    tariff = None
    if unit_price is not None:
        tariff = Tariff.objects.create(
            service=service,
            payer_category="SELF_PAY",
            unit_price=unit_price,
            effective_from=effective_from or (timezone.now() - timedelta(days=1)),
            effective_to=effective_to,
            is_active=tariff_active,
        )
    release_tariffs(service)
    return service, tariff


@pytest.mark.django_db
def test_charge_key_strict_acceptance_and_rejections():
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    actor_id = uuid.uuid4()

    # (1) Valid canonical 1..80 char charge_key accepted (including max 80 chars)
    long_valid_key = "a" + ("b0._:-" * 13) + "z"  # 1 + 78 + 1 = 80 chars
    assert len(long_valid_key) == 80
    res_valid = consume_billing_charge_requested_event(
        _build_payload(charge_key=long_valid_key, ordered_by_user_id=actor_id)
    )
    assert res_valid.status == "processed"
    assert res_valid.charge_request is not None
    assert res_valid.charge_request.charge_key == long_valid_key

    # Legacy fallback stays strictly inactive
    assert LEGACY_CHARGE_KEY_COMPATIBILITY["enabled"] is False

    # (2) Missing charge_key rejected (never repaired or defaulted)
    missing_payload = _build_payload(ordered_by_user_id=actor_id)
    del missing_payload["charge_key"]
    res_missing = consume_billing_charge_requested_event(missing_payload)
    assert res_missing.status == "rejected"
    assert res_missing.reason_code == "INVALID_CHARGE_KEY"

    # (3)-(5) null, "", whitespace-only, leading/trailing whitespace, uppercase, >80, invalid chars
    bad_keys = [
        None,
        "",
        "   ",
        " opd-consult",
        "opd-consult ",
        "OPD-CONSULT",
        "a" * 81,
        "opd/consult",
        "_leading-underscore",
        "opd consult",
        "opd\n",
    ]
    for bad in bad_keys:
        res_bad = consume_billing_charge_requested_event(
            _build_payload(
                charge_key=bad,
                idempotency_key=f"bad-{uuid.uuid4()}",
                ordered_by_user_id=actor_id,
            )
        )
        assert res_bad.status == "rejected", f"Expected rejection for charge_key={bad!r}"
        assert res_bad.reason_code == "INVALID_CHARGE_KEY"

    assert BillingChargeRequest.objects.count() == 1


@pytest.mark.django_db
def test_charge_event_rejects_values_outside_billing_decimal_field_precision():
    _seed_service_and_tariff(service_code="PRECISION-QTY", unit_price=Decimal("1.00"))
    quantity_payload = _build_payload(
        service_code="PRECISION-QTY", quantity="1000000000.000"
    )
    quantity_overflow = consume_billing_charge_requested_event(quantity_payload)
    assert quantity_overflow.status == "rejected"
    assert quantity_overflow.reason_code == "VALIDATION_ERROR"

    _seed_service_and_tariff(
        service_code="PRECISION-DISCOUNT", unit_price=Decimal("1.00")
    )
    discount_payload = _build_payload(
        service_code="PRECISION-DISCOUNT",
        discount_amount="1000000000000.00",
    )
    discount_overflow = consume_billing_charge_requested_event(discount_payload)
    assert discount_overflow.status == "rejected"
    assert discount_overflow.reason_code == "VALIDATION_ERROR"

    _seed_service_and_tariff(
        service_code="PRECISION-GROSS", unit_price=Decimal("999999999999.99")
    )
    gross_payload = _build_payload(service_code="PRECISION-GROSS", quantity="2.000")
    gross_overflow = consume_billing_charge_requested_event(gross_payload)
    assert gross_overflow.status == "rejected"
    assert gross_overflow.reason_code == "VALIDATION_ERROR"
    tested_source_ids = [
        quantity_payload["source_record_id"],
        discount_payload["source_record_id"],
        gross_payload["source_record_id"],
    ]
    assert not BillingChargeRequest.objects.filter(
        source_record_id__in=tested_source_ids
    ).exists()


@pytest.mark.django_db
def test_db_check_constraint_blocks_unconditional_default_or_invalid_charge_key():
    service, tariff = _seed_service_and_tariff(
        service_code="DB-CK-SVC", unit_price=Decimal("100.00")
    )
    # Direct SQL omitting charge_key must fail NOT NULL (proving zero DB DEFAULT 'primary')
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO billing_charge_requests (
                id, created_at, updated_at, patient_id, source_module,
                source_record_id, service_id, service_code, tariff_id,
                payer_category, description, quantity, unit_price,
                discount_amount, tax_code, tax_amount, net_amount, currency,
                status, performed_at, ordered_by_user_id, is_reversed
            ) VALUES (
                %s, NOW(), NOW(), %s, 'FR-OPD',
                %s, %s, 'DB-CK-SVC', %s,
                'SELF_PAY', 'Test', 1.000, 100.00,
                0.00, '', 0.00, 100.00, 'INR',
                'pending', NOW(), %s, FALSE
            )
            """,
            [
                str(uuid.uuid4()),
                str(uuid.uuid4()),
                str(uuid.uuid4()),
                str(service.id),
                str(tariff.id),
                str(uuid.uuid4()),
            ],
        )

    # Direct ORM insert with noncanonical uppercase/whitespace charge_key blocked by CheckConstraint
    with pytest.raises(IntegrityError), transaction.atomic():
        BillingChargeRequest.objects.create(
            patient_id=uuid.uuid4(),
            source_module="FR-OPD",
            source_record_id=uuid.uuid4(),
            charge_key="UPPER-BAD",
            service=service,
            service_code="DB-CK-SVC",
            tariff=tariff,
            description="Invalid CK",
            quantity=Decimal("1.000"),
            unit_price=Decimal("100.00"),
            net_amount=Decimal("100.00"),
            performed_at=timezone.now(),
            ordered_by_user_id=uuid.uuid4(),
        )


@pytest.mark.django_db
def test_distinct_charge_keys_same_source_and_multi_consumer_isolation():
    _seed_service_and_tariff(service_code="LAB-CBC", unit_price=Decimal("350.00"))
    _seed_service_and_tariff(service_code="LAB-LFT", unit_price=Decimal("750.00"))
    src_id = uuid.uuid4()
    patient_id = uuid.uuid4()

    # (6) Distinct charge_key values on same source_record_id persist independently
    p1 = _build_payload(
        source_module="FR-OPD",
        source_record_id=src_id,
        patient_id=patient_id,
        charge_key="lab-cbc",
        service_code="LAB-CBC",
        idempotency_key=f"lab-{src_id}-cbc",
    )
    p2 = _build_payload(
        source_module="FR-OPD",
        source_record_id=src_id,
        patient_id=patient_id,
        charge_key="lab-lft",
        service_code="LAB-LFT",
        idempotency_key=f"lab-{src_id}-lft",
    )
    r1 = consume_billing_charge_requested_event(p1)
    r2 = consume_billing_charge_requested_event(p2)
    assert r1.status == "processed"
    assert r2.status == "processed"
    assert BillingChargeRequest.objects.filter(source_record_id=src_id).count() == 2

    # Same event_id delivered to distinct consumer_name ("FR-COM") is independently stored
    r_com = consume_billing_charge_requested_event(p1, consumer_name="FR-COM")
    assert r_com.inbox.consumer_name == "FR-COM"
    assert IntegrationInbox.objects.filter(event_id=uuid.UUID(p1["event_id"])).count() == 2


@pytest.mark.django_db
def test_transport_dedup_event_id_and_idempotency_key_and_payload_conflict():
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    src_id = uuid.uuid4()
    base = _build_payload(
        source_record_id=src_id,
        charge_key="opd-consult",
        unit_price="9999.00",  # Producer spoof MUST be ignored in favor of 500.00
        idempotency_key=f"opd-enc-{src_id}",
    )
    first = consume_billing_charge_requested_event(base)
    assert first.status == "processed"
    assert first.charge_request.unit_price == Decimal("500.00")
    assert first.charge_request.net_amount == Decimal("500.00")

    # Identical event_id replay -> idempotent no-op (1 charge)
    same_ev = consume_billing_charge_requested_event(base)
    assert same_ev.status == "idempotent"
    assert same_ev.deduplicated_by == "event_id"
    assert same_ev.charge_request.id == first.charge_request.id

    # Different event_id, SAME idempotency_key + SAME business payload -> idempotent no-op
    diff_ev_same_payload = dict(base)
    diff_ev_same_payload["event_id"] = str(uuid.uuid4())
    dup_key = consume_billing_charge_requested_event(diff_ev_same_payload)
    assert dup_key.status == "idempotent"
    assert dup_key.deduplicated_by == "idempotency_key"
    assert dup_key.charge_request.id == first.charge_request.id
    assert AuditEvent.objects.filter(
        action="billing.charge.accepted",
        module_code="FR-BIL",
        resource_id=first.charge_request.id,
    ).count() == 1

    # Different event_id, SAME idempotency_key + CONFLICTING payload -> rejected conflict
    conflict_payload = dict(base)
    conflict_payload["event_id"] = str(uuid.uuid4())
    conflict_payload["quantity"] = "2.000"
    conflict = consume_billing_charge_requested_event(conflict_payload)
    assert conflict.status == "rejected"
    assert conflict.reason_code == "IDEMPOTENCY_PAYLOAD_CONFLICT"
    assert BillingChargeRequest.objects.filter(source_record_id=src_id).count() == 1


@pytest.mark.django_db
def test_charge_acceptance_audit_failure_rolls_back_charge_and_processed_inbox():
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    payload = _build_payload()

    with (
        patch(
            "apps.billing.services.record_audit_event",
            side_effect=RuntimeError("audit store unavailable"),
        ),
        pytest.raises(RuntimeError, match="audit store unavailable"),
    ):
        consume_billing_charge_requested_event(payload)

    assert not BillingChargeRequest.objects.filter(
        source_record_id=uuid.UUID(payload["source_record_id"])
    ).exists()
    inbox = IntegrationInbox.objects.get(
        consumer_name="FR-BIL", event_id=uuid.UUID(payload["event_id"])
    )
    assert inbox.status == InboxStatus.RECEIVED
    assert "TRANSIENT_FAILURE" in inbox.failure_reason
    assert not AuditEvent.objects.filter(resource_type="BillingChargeRequest").exists()


@pytest.mark.django_db
def test_free_zero_tariff_vs_missing_expired_invalid_and_replay_lineage():
    # (9) Explicit 0.00 free service tariff posts cleanly
    _seed_service_and_tariff(service_code="FREE-COUNSEL", unit_price=Decimal("0.00"))
    free_res = consume_billing_charge_requested_event(
        _build_payload(
            service_code="FREE-COUNSEL",
            charge_key="free-counsel",
            unit_price="250.00",  # Ignored -> 0.00 authoritative tariff
        )
    )
    assert free_res.status == "processed"
    assert free_res.charge_request.unit_price == Decimal("0.00")
    assert free_res.charge_request.net_amount == Decimal("0.00")

    # Inactive service fails closed as INVALID_TARIFF_CONFIG
    _seed_service_and_tariff(
        service_code="INACTIVE-SVC",
        unit_price=Decimal("100.00"),
        service_active=False,
    )
    inactive_res = consume_billing_charge_requested_event(
        _build_payload(service_code="INACTIVE-SVC", charge_key="inactive-test")
    )
    assert inactive_res.status == "rejected"
    assert inactive_res.reason_code == "INVALID_TARIFF_CONFIG"

    # Expired tariff fails closed (never silent 0.00)
    expired_svc, _ = _seed_service_and_tariff(
        service_code="REG-OPD-CARD",
        unit_price=Decimal("50.00"),
        effective_from=timezone.now() - timedelta(days=30),
        effective_to=timezone.now() - timedelta(days=1),
    )
    src_id = uuid.uuid4()
    missing_payload = _build_payload(
        service_code="REG-OPD-CARD",
        source_module="FR-PAT",
        source_record_id=src_id,
        charge_key="reg-card",
        idempotency_key=f"pat-reg-{src_id}",
    )
    rejected_res = consume_billing_charge_requested_event(missing_payload)
    assert rejected_res.status == "rejected"
    assert rejected_res.reason_code == "TARIFF_NOT_CONFIGURED"
    assert BillingChargeRequest.objects.filter(source_record_id=src_id).count() == 0

    # Configure valid tariff and replay the rejected inbox row
    Tariff.objects.create(
        service=expired_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("50.00"),
        effective_from=timezone.now() - timedelta(hours=1),
        is_active=True,
    )
    release_tariffs(expired_svc)
    admin_user = User.objects.create_user(username="replay_tester", password="Synthetic#Password1")
    replayed = replay_rejected_inbox_item(
        inbox_id=rejected_res.inbox.id,
        override_service_code=None,
        actor_user=admin_user,
    )
    assert replayed["replayed_from_inbox_id"] == rejected_res.inbox.id
    assert str(replayed["new_event_id"]) != missing_payload["event_id"]
    replayed_inbox = IntegrationInbox.objects.get(id=replayed["replayed_inbox_id"])
    assert replayed_inbox.replayed_from_inbox_id == rejected_res.inbox.id
    assert replayed_inbox.status == InboxStatus.PROCESSED
    assert replayed["charge_request"].source_record_id == src_id
    assert replayed["charge_request"].charge_key == "reg-card"
    assert replayed["charge_request"].unit_price == Decimal("50.00")

    # Original rejected inbox row stays preserved
    rejected_res.inbox.refresh_from_db()
    assert rejected_res.inbox.status == InboxStatus.REJECTED

    # Duplicate replay after success is blocked (409 INVALID_REPLAY_STATE)
    with pytest.raises(Exception) as dup_exc:
        replay_rejected_inbox_item(
            inbox_id=rejected_res.inbox.id,
            override_service_code=None,
            actor_user=admin_user,
        )
    assert getattr(dup_exc.value, "code", "") == "INVALID_REPLAY_STATE"


@pytest.mark.django_db
def test_transient_crash_rolls_back_charge_records_attempt_then_recovers():
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    payload = _build_payload(charge_key="transient-case")

    def boom(_inbox, _charge):
        raise RuntimeError("simulated worker crash")

    with pytest.raises(RuntimeError, match="simulated worker crash"):
        consume_billing_charge_requested_event(payload, simulated_transient_hook=boom)

    # Zero partial charges persisted; inbox retains attempt_count=1 + RECEIVED status
    assert BillingChargeRequest.objects.count() == 0
    inbox = IntegrationInbox.objects.get(event_id=uuid.UUID(payload["event_id"]))
    assert inbox.status == InboxStatus.RECEIVED
    assert inbox.attempt_count == 1

    # Retry succeeds and increments attempt_count to 2 cleanly
    recovered = consume_billing_charge_requested_event(payload)
    assert recovered.status == "processed"
    recovered.inbox.refresh_from_db()
    assert recovered.inbox.attempt_count == 2
    assert recovered.inbox.status == InboxStatus.PROCESSED
    assert BillingChargeRequest.objects.count() == 1


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_inbox_blank_idempotency_key_normalization_and_seed_flag():
    call_command("seed_demo")
    flag = SystemConfiguration.objects.get(config_key="billing.registration_fee_enabled")
    assert flag.config_value.get("enabled") is False

    # Blank "" idempotency_key normalizes to None without unique collision across rows
    r1 = IntegrationInbox.objects.create(
        consumer_name="FR-BIL",
        event_id=uuid.uuid4(),
        event_type="billing.charge_requested.v1",
        idempotency_key="",
    )
    r2 = IntegrationInbox.objects.create(
        consumer_name="FR-BIL",
        event_id=uuid.uuid4(),
        event_type="billing.charge_requested.v1",
        idempotency_key="   ",
    )
    assert r1.idempotency_key is None
    assert r2.idempotency_key is None


@pytest.mark.django_db
def test_outbox_poll_and_single_task_consume_charge_events():
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    src_id = uuid.uuid4()
    payload = _build_payload(source_record_id=src_id, charge_key="opd-task-test")
    task_res = process_billing_charge_requested_event(payload)
    assert task_res["status"] == "processed"
    assert task_res["charge_request_id"] is not None

    outbox_ev = _build_payload(
        source_record_id=uuid.uuid4(),
        charge_key="outbox-sweep",
    )
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(outbox_ev["event_id"]),
        event_type="billing.charge_requested.v1",
        aggregate_type="Patient",
        aggregate_id=uuid.UUID(outbox_ev["patient_id"]),
        payload=outbox_ev,
        occurred_at=timezone.now(),
        available_at=timezone.now(),
        correlation_id=uuid.UUID(outbox_ev["correlation_id"]),
    )
    sweep_res = consume_pending_charge_outbox(limit=10)
    assert sweep_res["processed"] == 1
    outbox.refresh_from_db()
    assert outbox.status == OutboxStatus.PUBLISHED


class ConcurrentBillingIdempotencyPGTests(TransactionTestCase):
    """Real PostgreSQL multi-threaded concurrency verification for SCH-01 & RC-05."""

    def test_concurrent_same_idempotency_key_different_events_create_one_charge(self):
        _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
        src_id = uuid.uuid4()
        patient_id = uuid.uuid4()
        ordered_by = uuid.uuid4()
        performed = timezone.now().isoformat()

        shared_key = f"concurrent-opd-{src_id}"
        payload_a = _build_payload(
            source_record_id=src_id,
            patient_id=patient_id,
            charge_key="opd-consult",
            idempotency_key=shared_key,
            performed_at=performed,
            ordered_by_user_id=ordered_by,
        )
        # Ensure identical correlation_id/performed_at so payload_sha256 matches across different event_id
        payload_b = json.loads(json.dumps(payload_a))
        payload_b["event_id"] = str(uuid.uuid4())

        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker(p):
            try:
                barrier.wait(timeout=5)
                res = consume_billing_charge_requested_event(p)
                results.append(res)
            except Exception as exc:
                errors.append(exc)
            finally:
                connection.close()

        t1 = threading.Thread(target=worker, args=(payload_a,))
        t2 = threading.Thread(target=worker, args=(payload_b,))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert not errors, f"Unexpected thread errors: {errors}"
        assert len(results) == 2
        statuses = sorted(r.status for r in results)
        assert statuses == ["idempotent", "processed"]
        assert BillingChargeRequest.objects.filter(source_record_id=src_id).count() == 1

    def test_concurrent_double_replay_permits_only_one_success(self):
        svc, _ = _seed_service_and_tariff(
            service_code="REG-OPD-CARD",
            unit_price=Decimal("50.00"),
            effective_from=timezone.now() - timedelta(days=30),
            effective_to=timezone.now() - timedelta(days=1),
        )
        payload = _build_payload(
            service_code="REG-OPD-CARD",
            charge_key="reg-card",
        )
        rejected = consume_billing_charge_requested_event(payload)
        assert rejected.status == "rejected"

        Tariff.objects.create(
            service=svc,
            payer_category="SELF_PAY",
            unit_price=Decimal("50.00"),
            effective_from=timezone.now() - timedelta(hours=1),
            is_active=True,
        )
        release_tariffs(svc)
        actor = User.objects.create_user(
            username="concurrent_replayer", password="Synthetic#Password1"
        )

        barrier = threading.Barrier(2)
        successes = []
        conflicts = []

        def do_replay():
            try:
                barrier.wait(timeout=5)
                res = replay_rejected_inbox_item(
                    inbox_id=rejected.inbox.id,
                    override_service_code=None,
                    actor_user=actor,
                )
                successes.append(res)
            except Exception as exc:
                conflicts.append(exc)
            finally:
                connection.close()

        t1 = threading.Thread(target=do_replay)
        t2 = threading.Thread(target=do_replay)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert len(successes) == 1
        assert len(conflicts) == 1
        assert getattr(conflicts[0], "code", "") == "INVALID_REPLAY_STATE"
        assert (
            BillingChargeRequest.objects.filter(
                source_record_id=uuid.UUID(payload["source_record_id"])
            ).count()
            == 1
        )

    def test_concurrent_same_event_id_acquires_single_inbox_and_charge(self):
        _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
        payload = _build_payload(
            source_record_id=uuid.uuid4(),
            charge_key="concurrent-same-ev",
        )

        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker():
            try:
                barrier.wait(timeout=5)
                results.append(consume_billing_charge_requested_event(dict(payload)))
            except Exception as exc:
                errors.append(exc)
            finally:
                connection.close()

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert not errors, f"Unexpected thread errors: {errors}"
        assert sorted(r.status for r in results) == ["idempotent", "processed"]
        assert (
            IntegrationInbox.objects.filter(
                consumer_name="FR-BIL", event_id=uuid.UUID(payload["event_id"])
            ).count()
            == 1
        )
        assert (
            BillingChargeRequest.objects.filter(
                source_record_id=uuid.UUID(payload["source_record_id"])
            ).count()
            == 1
        )


@pytest.mark.django_db
def test_inbox_acquisition_bounded_retry_and_unrelated_integrity_failure():
    """FIX-RV02: bounded retries on race IntegrityError; immediate fail on unrelated PG IntegrityError."""
    _seed_service_and_tariff()
    payload = _build_payload(charge_key="rv02-bound-test")

    # 1. Persistent unexpected IntegrityError (no pgcode) terminates cleanly at MAX_INBOX_ACQUIRE_ATTEMPTS
    call_count = 0

    def always_fail(*_args, **_kwargs):
        nonlocal call_count
        call_count += 1
        raise IntegrityError("persistent unexpected integrity error")

    with (
        patch.object(IntegrationInbox.objects, "create", side_effect=always_fail),
        pytest.raises(IntegrityError, match="persistent unexpected integrity error"),
    ):
        consume_billing_charge_requested_event(payload)
    assert call_count == MAX_INBOX_ACQUIRE_ATTEMPTS
    assert IntegrationInbox.objects.count() == 0

    # 2. Unrelated PostgreSQL IntegrityError (pgcode 23514 check_violation) fails immediately (1 attempt)
    class FakeCheckCause(Exception):
        pgcode = "23514"

    unrelated_count = 0

    def fail_check(*_args, **_kwargs):
        nonlocal unrelated_count
        unrelated_count += 1
        err = IntegrityError("check constraint violated")
        err.__cause__ = FakeCheckCause("ck_inbox_attempt_count_gte_1")
        raise err

    with (
        patch.object(IntegrationInbox.objects, "create", side_effect=fail_check),
        pytest.raises(IntegrityError, match="check constraint violated"),
    ):
        consume_billing_charge_requested_event(_build_payload(charge_key="rv02-check-fail"))
    assert unrelated_count == 1
    assert IntegrationInbox.objects.count() == 0

    # 3. Genuine concurrent race (1st insert raises 23505, concurrent row now committed) recovers safely
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    race_payload = _build_payload(charge_key="rv02-race-recover")
    orig_create = IntegrationInbox.objects.create
    race_calls = 0

    class FakeUniqueCause(Exception):
        pgcode = "23505"

        class diag:
            constraint_name = "uq_inbox_consumer_event"

    def fail_once_then_win(*args, **kwargs):
        nonlocal race_calls
        race_calls += 1
        if race_calls == 1:
            err = IntegrityError("duplicate key value violates unique constraint")
            err.__cause__ = FakeUniqueCause()
            raise err
        return orig_create(*args, **kwargs)

    with patch.object(IntegrationInbox.objects, "create", side_effect=fail_once_then_win):
        res = consume_billing_charge_requested_event(race_payload)
    assert race_calls == 2
    assert res.status == "processed"
    assert BillingChargeRequest.objects.filter(charge_key="rv02-race-recover").count() == 1


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
