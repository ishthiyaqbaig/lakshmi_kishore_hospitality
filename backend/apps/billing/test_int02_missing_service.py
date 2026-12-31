import json
import threading
import uuid
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import jsonschema
import pytest
from django.conf import settings as django_settings
from django.db import connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import BillingChargeRequest, Invoice
from apps.billing.services import (
    consume_billing_charge_requested_event,
)
from apps.billing.tasks import consume_pending_charge_outbox
from apps.billing.test_integration_idempotency import (
    _build_payload,
    _seed_service_and_tariff,
)
from apps.billing.tests import _login_client, _seed_dev_users
from apps.integration.models import (
    InboxStatus,
    IntegrationInbox,
    IntegrationOutbox,
    OutboxStatus,
)


def _load_charge_schema() -> dict:
    schema_path = (
        Path(django_settings.REPO_ROOT)
        / "contracts"
        / "events"
        / "billing.charge_requested.v1.schema.json"
    )
    return json.loads(schema_path.read_text(encoding="utf-8"))


def _build_opd_null_service_payload(
    *,
    encounter_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    event_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    source_module: str = "FR-OPD",
    charge_key: str = "opd-consult",
    correlation_id: uuid.UUID | None = None,
) -> dict:
    enc_id = encounter_id or uuid.uuid4()
    return {
        "event_id": str(event_id or uuid.uuid4()),
        "source_module": source_module,
        "source_record_id": str(enc_id),
        "charge_key": charge_key,
        "patient_id": str(patient_id or uuid.uuid4()),
        "encounter_id": str(enc_id),
        "admission_id": None,
        "service_code": None,
        "description": "OPD Consultation (default service unconfigured)",
        "quantity": "1.000",
        "unit_price": None,
        "discount_amount": "0.00",
        "tax_code": None,
        "performed_at": timezone.now().isoformat(),
        "ordered_by_user_id": str(uuid.uuid4()),
        "approved_by_user_id": None,
        "idempotency_key": idempotency_key or f"opd-enc-{enc_id}",
        "correlation_id": str(correlation_id or uuid.uuid4()),
    }


def _seed_authorized_opd_payer_context():
    """Create the canonical encounter and explicit payer used by positive replay tests."""
    from apps.appointments.tests import seed_appointment_fixtures
    from apps.billing.services import configure_outpatient_payer_selection
    from apps.opd.models import Encounter, EncounterStatus

    fixture = seed_appointment_fixtures()
    encounter = Encounter.objects.create(
        encounter_number=f"INT02-{uuid.uuid4().hex[:10].upper()}",
        patient=fixture["patient_1"],
        department=fixture["opd_dept"],
        doctor=fixture["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=fixture["doc_user_1"],
    )
    configure_outpatient_payer_selection(
        hospital_id=fixture["hospital"].id,
        encounter_id=encounter.id,
        actor_user=fixture["doc_user_1"],
        self_pay=True,
    )
    return encounter.id, fixture["patient_1"].id


def test_schema_validation_allows_opd_null_and_rejects_invalid_variants():
    """Validate billing.charge_requested.v1 JSON Schema against valid & invalid examples."""
    schema = _load_charge_schema()
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker()
    )

    valid_int01 = _build_payload(
        seed_episode=False,
        source_module="FR-PAT",
        charge_key="reg-card",
        service_code="REG-OPD-CARD",
        idempotency_key=f"pat-reg-{uuid.uuid4()}",
    )
    valid_int01["encounter_id"] = None
    validator.validate(valid_int01)
    valid_payer_context = dict(valid_int01, payer_category="PMJAY")
    validator.validate(valid_payer_context)
    invalid_payer_context = dict(valid_int01, payer_category=" ")
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(invalid_payer_context)

    valid_opd_service = _build_payload(
        seed_episode=False,
        source_module="FR-OPD",
        charge_key="opd-consult",
        service_code="CONS-OPD-GEN",
    )
    validator.validate(valid_opd_service)

    valid_opd_null = _build_opd_null_service_payload()
    validator.validate(valid_opd_null)

    missing_service = dict(valid_opd_null)
    del missing_service["service_code"]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(missing_service)

    for blank_val in ("", "   "):
        blank_payload = dict(valid_opd_service, service_code=blank_val)
        with pytest.raises(jsonschema.ValidationError):
            validator.validate(blank_payload)

    non_opd_null = _build_opd_null_service_payload(source_module="FR-PAT")
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(non_opd_null)

    bad_key_null = _build_opd_null_service_payload(charge_key="opd-other")
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(bad_key_null)

    no_enc_null = dict(_build_opd_null_service_payload(), encounter_id=None)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(no_enc_null)


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_int02_t01_to_t12_t14_t15_missing_service_validation_reconciliation_and_replay():
    """T01-T12, T14-T15: Existing compatibility, strict null gate, durable inbox & replay."""
    password = _seed_dev_users(django_settings.REPO_ROOT)
    _seed_service_and_tariff(service_code="REG-OPD-CARD", unit_price=Decimal("50.00"))
    _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))
    _seed_service_and_tariff(service_code="CONS-OPD-FREE", unit_price=Decimal("0.00"))
    _seed_service_and_tariff(
        service_code="CONS-INACTIVE", unit_price=Decimal("400.00"), service_active=False
    )
    _seed_service_and_tariff(service_code="CONS-NO-TARIFF", unit_price=None)

    # T01: Valid existing INT-01 event unchanged
    pat_id = uuid.uuid4()
    int01_payload = _build_payload(
        source_module="FR-PAT",
        source_record_id=pat_id,
        patient_id=pat_id,
        charge_key="reg-card",
        service_code="REG-OPD-CARD",
        idempotency_key=f"pat-reg-{pat_id}",
    )
    # Explicit episode is required by the tariff contract.
    assert int01_payload["encounter_id"]
    r_t01 = consume_billing_charge_requested_event(int01_payload)
    assert r_t01.status == "processed"
    assert r_t01.charge_request is not None
    assert r_t01.charge_request.net_amount == Decimal("50.00")

    # T02: Valid FR-OPD service_code and tariff unchanged
    enc_t02 = uuid.uuid4()
    r_t02 = consume_billing_charge_requested_event(
        _build_payload(
            source_module="FR-OPD",
            source_record_id=enc_t02,
            charge_key="opd-consult",
            service_code="CONS-OPD-GEN",
            idempotency_key=f"opd-enc-{enc_t02}",
        )
    )
    assert r_t02.status == "processed"
    assert r_t02.charge_request is not None
    assert r_t02.charge_request.net_amount == Decimal("500.00")

    # T04: Missing service_code key rejected as VALIDATION_ERROR
    missing_payload = _build_opd_null_service_payload()
    del missing_payload["service_code"]
    r_t04 = consume_billing_charge_requested_event(missing_payload)
    assert r_t04.status == "rejected"
    assert r_t04.reason_code == "VALIDATION_ERROR"

    # T05: Blank and whitespace service_code rejected as VALIDATION_ERROR
    for blank in ("", "   "):
        r_t05 = consume_billing_charge_requested_event(
            _build_payload(service_code=blank)
        )
        assert r_t05.status == "rejected"
        assert r_t05.reason_code == "VALIDATION_ERROR"

    # T06: Null service_code from unsupported source module rejected as VALIDATION_ERROR
    r_t06 = consume_billing_charge_requested_event(
        _build_opd_null_service_payload(source_module="FR-PAT")
    )
    assert r_t06.status == "rejected"
    assert r_t06.reason_code == "VALIDATION_ERROR"

    # T07: Invalid FR-OPD charge identity with service_code=null rejected as VALIDATION_ERROR
    bad_variants = [
        _build_opd_null_service_payload(charge_key="opd-other"),
        dict(_build_opd_null_service_payload(), encounter_id=None),
        _build_opd_null_service_payload(
            encounter_id=uuid.uuid4(),
            idempotency_key=f"opd-enc-{uuid.uuid4()}",
        ),
        dict(
            _build_opd_null_service_payload(),
            encounter_id=str(uuid.uuid4()),
        ),
    ]
    for bad in bad_variants:
        r_t07 = consume_billing_charge_requested_event(bad)
        assert r_t07.status == "rejected"
        assert r_t07.reason_code == "VALIDATION_ERROR"

    # T03: Valid FR-OPD event with service_code=None -> durable SERVICE_NOT_CONFIGURED inbox
    enc_id, pat_opd_id = _seed_authorized_opd_payer_context()
    corr_id = uuid.uuid4()
    opd_null_payload = _build_opd_null_service_payload(
        encounter_id=enc_id,
        patient_id=pat_opd_id,
        correlation_id=corr_id,
    )
    before_charges = BillingChargeRequest.objects.count()
    before_invoices = Invoice.objects.count()
    with patch("apps.billing.services._safe_emit_billing_realtime") as mock_rt:
        r_t03 = consume_billing_charge_requested_event(opd_null_payload)

    assert r_t03.status == "rejected"
    assert r_t03.reason_code == "SERVICE_NOT_CONFIGURED"
    assert r_t03.charge_request is None
    assert BillingChargeRequest.objects.count() == before_charges
    assert Invoice.objects.count() == before_invoices
    assert r_t03.inbox.status == InboxStatus.REJECTED
    assert r_t03.inbox.idempotency_key == f"opd-enc-{enc_id}"
    assert r_t03.inbox.correlation_id == corr_id
    assert r_t03.inbox.payload_sha256
    assert r_t03.inbox.payload["source_record_id"] == str(enc_id)
    assert r_t03.inbox.payload["patient_id"] == str(pat_opd_id)
    assert r_t03.inbox.payload["encounter_id"] == str(enc_id)
    assert r_t03.inbox.payload["charge_key"] == "opd-consult"
    assert r_t03.inbox.payload["service_code"] is None
    mock_rt.assert_called_once()
    assert mock_rt.call_args.kwargs["event_type"] == "billing.charge.reconciliation_required"

    # T08: Reconciliation list exposes SERVICE_NOT_CONFIGURED obligation to R-10/R-01; denies R-11/R-05/R-03
    bil_client = _login_client("demo.billing", password, "billing")
    adm_client = _login_client("demo.admin", password, "administration")
    rec_client = _login_client("demo.reception", password, "reception")
    fin_client = _login_client("test.cashier", password, "finance")
    doc_client = _login_client("demo.doctor", password, "doctor")

    for allowed_client in (bil_client, adm_client):
        lst = allowed_client.get(
            "/api/v1/billing/reconciliation/rejected/?source_module=FR-OPD"
        )
        assert lst.status_code == 200
        matches = [
            row
            for row in lst.json()["data"]
            if row["inbox_id"] == str(r_t03.inbox.id)
        ]
        assert len(matches) == 1
        assert matches[0]["reason_code"] == "SERVICE_NOT_CONFIGURED"

    # T14: Unauthorized replay denied & audited
    for denied in (rec_client, fin_client, doc_client):
        assert (
            denied.post(
                f"/api/v1/billing/reconciliation/inbox/{r_t03.inbox.id}/replay/",
                data={"override_service_code": "CONS-OPD-GEN"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"deny-{uuid.uuid4()}",
            ).status_code
            == 403
        )
    assert (
        AuditEvent.objects.filter(
            module_code="FR-BIL",
            action="auth.permission_denied",
            outcome=AuditOutcome.DENIED,
        ).count()
        >= 3
    )

    # T09: Replay without override remains rejected (422 SERVICE_NOT_CONFIGURED)
    no_ovr = bil_client.post(
        f"/api/v1/billing/reconciliation/inbox/{r_t03.inbox.id}/replay/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"no-ovr-{uuid.uuid4()}",
    )
    assert no_ovr.status_code == 422
    assert no_ovr.json()["error"]["code"] == "SERVICE_NOT_CONFIGURED"
    assert BillingChargeRequest.objects.filter(source_record_id=enc_id).count() == 0

    # T10: Replay with inactive, invalid, or untariffed override remains rejected 422
    for bad_svc, expected_code in (
        ("CONS-INACTIVE", "INVALID_TARIFF_CONFIG"),
        ("DOES-NOT-EXIST", "TARIFF_NOT_CONFIGURED"),
        ("CONS-NO-TARIFF", "TARIFF_NOT_CONFIGURED"),
    ):
        bad_rep = bil_client.post(
            f"/api/v1/billing/reconciliation/inbox/{r_t03.inbox.id}/replay/",
            data={"override_service_code": bad_svc},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"bad-ovr-{uuid.uuid4()}",
        )
        assert bad_rep.status_code == 422
        assert bad_rep.json()["error"]["code"] == expected_code

    # T11 & T15: Authorized replay with valid override & positive tariff creates single charge & lineage
    rep_ok = bil_client.post(
        f"/api/v1/billing/reconciliation/inbox/{r_t03.inbox.id}/replay/",
        data={"override_service_code": "CONS-OPD-GEN"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rep-ok-{uuid.uuid4()}",
    )
    assert rep_ok.status_code == 200, rep_ok.content
    body = rep_ok.json()["data"]
    assert body["replayed_from_inbox_id"] == str(r_t03.inbox.id)
    charge = BillingChargeRequest.objects.get(source_record_id=enc_id)
    assert charge.source_module == "FR-OPD"
    assert charge.charge_key == "opd-consult"
    assert charge.patient_id == pat_opd_id
    assert charge.encounter_id == enc_id
    assert charge.service_code == "CONS-OPD-GEN"
    assert charge.net_amount == Decimal("500.00")

    # Original rejected inbox row preserves original payload with service_code=None & excluded from unresolved list
    orig_refreshed = IntegrationInbox.objects.get(id=r_t03.inbox.id)
    assert orig_refreshed.status == InboxStatus.REJECTED
    assert orig_refreshed.payload["service_code"] is None
    child_inbox = IntegrationInbox.objects.get(id=body["replayed_inbox_id"])
    assert child_inbox.status == InboxStatus.PROCESSED
    assert child_inbox.replayed_from_inbox_id == r_t03.inbox.id
    assert (
        AuditEvent.objects.filter(
            action="billing.reconciliation.replayed",
            resource_id=child_inbox.id,
            outcome=AuditOutcome.SUCCESS,
        ).count()
        == 1
    )

    unresolved_after = bil_client.get(
        "/api/v1/billing/reconciliation/rejected/?source_module=FR-OPD"
    )
    assert all(
        row["inbox_id"] != str(r_t03.inbox.id) for row in unresolved_after.json()["data"]
    )

    # T12: Replay with valid zero-value tariff creates one legitimate zero-value charge
    enc_zero, pat_zero_id = _seed_authorized_opd_payer_context()
    r_zero = consume_billing_charge_requested_event(
        _build_opd_null_service_payload(
            encounter_id=enc_zero, patient_id=pat_zero_id
        )
    )
    assert r_zero.status == "rejected" and r_zero.reason_code == "SERVICE_NOT_CONFIGURED"
    rep_zero = adm_client.post(
        f"/api/v1/billing/reconciliation/inbox/{r_zero.inbox.id}/replay/",
        data={"override_service_code": "CONS-OPD-FREE"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rep-zero-{uuid.uuid4()}",
    )
    assert rep_zero.status_code == 200
    zero_charge = BillingChargeRequest.objects.get(source_record_id=enc_zero)
    assert zero_charge.unit_price == Decimal("0.00")
    assert zero_charge.net_amount == Decimal("0.00")


@pytest.mark.django_db(transaction=True)
def test_int02_t16_outbox_dead_terminal_state_preserves_durable_rejection():
    """T16: Outbox consumer marks SERVICE_NOT_CONFIGURED outbox DEAD without endless retries."""
    enc_id = uuid.uuid4()
    payload = _build_opd_null_service_payload(encounter_id=enc_id)
    now = timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(payload["event_id"]),
        event_type="billing.charge_requested.v1",
        schema_version=1,
        aggregate_type="Encounter",
        aggregate_id=enc_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=uuid.UUID(payload["correlation_id"]),
    )

    res1 = consume_pending_charge_outbox(outbox_id=str(outbox.id))
    assert res1 == {"processed": 0, "deduplicated": 0, "rejected": 1}

    outbox.refresh_from_db()
    assert outbox.status == OutboxStatus.DEAD
    assert outbox.last_error_code == "SERVICE_NOT_CONFIGURED"
    assert outbox.attempt_count == 1
    assert BillingChargeRequest.objects.filter(source_record_id=enc_id).count() == 0

    inbox = IntegrationInbox.objects.get(event_id=uuid.UUID(payload["event_id"]))
    assert inbox.status == InboxStatus.REJECTED
    assert inbox.reason_code == "SERVICE_NOT_CONFIGURED"

    # Subsequent Beat sweep skips DEAD outbox row
    res2 = consume_pending_charge_outbox(limit=50)
    assert res2 == {"processed": 0, "deduplicated": 0, "rejected": 0}


@override_settings(DEBUG=True)
class ConcurrentInt02MissingServiceReplayPGTests(TransactionTestCase):
    """T13: Duplicate and concurrent replay against PostgreSQL cannot create multiple active charges."""

    def test_int02_t13_concurrent_and_repeated_replay_create_single_active_charge(self):
        password = _seed_dev_users(django_settings.REPO_ROOT)
        _seed_service_and_tariff(service_code="CONS-OPD-GEN", unit_price=Decimal("500.00"))

        enc_id, patient_id = _seed_authorized_opd_payer_context()
        r_rej = consume_billing_charge_requested_event(
            _build_opd_null_service_payload(
                encounter_id=enc_id, patient_id=patient_id
            )
        )
        assert r_rej.status == "rejected"
        assert r_rej.reason_code == "SERVICE_NOT_CONFIGURED"

        barrier = threading.Barrier(2)
        results: list[int] = []
        lock = threading.Lock()

        def _worker():
            connections.close_all()
            client = _login_client("demo.billing", password, "billing")
            barrier.wait(timeout=10)
            resp = client.post(
                f"/api/v1/billing/reconciliation/inbox/{r_rej.inbox.id}/replay/",
                data={"override_service_code": "CONS-OPD-GEN"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-rep-{uuid.uuid4()}",
            )
            with lock:
                results.append(resp.status_code)
            connections.close_all()

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert sorted(results) == [200, 409]
        assert (
            BillingChargeRequest.objects.filter(
                source_module="FR-OPD",
                source_record_id=enc_id,
                charge_key="opd-consult",
                is_reversed=False,
            ).count()
            == 1
        )


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
