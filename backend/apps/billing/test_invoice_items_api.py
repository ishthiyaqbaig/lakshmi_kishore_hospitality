import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    HospitalProfile,
    ServiceCatalog,
    Tariff,
)
from apps.audit.models import AuditEvent
from apps.billing.models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
)
from apps.billing.services import (
    add_charge_to_draft_invoice,
    consume_billing_charge_requested_event,
)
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
from apps.patients.models import Patient
from apps.payments.models import Payment, Refund


@pytest.fixture(autouse=True)
def isolated_tariffs(settings):
    settings.BILLING_TAX_BINDINGS = {}
    settings.BILLING_POLICY = {}
    settings.BILLING_FINANCIAL_AUTHORITIES = {}


def _seed_invoice_item_context(suffix=""):
    """Build only the IAM and tariff records these endpoint tests need."""
    now = timezone.now()
    hospital, _ = HospitalProfile.objects.get_or_create(
        hospital_code="INV-ITEM-TEST" + suffix,
        defaults={"hospital_name": "Invoice Item Test Hospital"},
    )
    department, _ = Department.objects.get_or_create(
        code="INV-ITEM-TEST" + suffix,
        defaults={"hospital": hospital, "name": "Invoice Item Test", "is_clinical": False},
    )
    workspace, _ = Workspace.objects.get_or_create(
        slug="billing",
        defaults={"portal_index": 12, "name": "Billing", "is_enabled": True},
    )
    billing_role, _ = Role.objects.get_or_create(code="R-10", defaults={"name": "Billing"})
    finance_role, _ = Role.objects.get_or_create(code="R-11", defaults={"name": "Finance"})
    reception_role, _ = Role.objects.get_or_create(code="R-05", defaults={"name": "Reception"})
    required = [
        (billing_role, "charge", PermissionAction.VIEW),
        (billing_role, "charge", PermissionAction.CREATE),
        (billing_role, "reconciliation", PermissionAction.VIEW),
        (billing_role, "reconciliation", PermissionAction.UPDATE),
        (billing_role, "invoice", PermissionAction.CREATE),
        (billing_role, "invoice", PermissionAction.VIEW),
        (billing_role, "invoice", PermissionAction.UPDATE),
        (finance_role, "invoice", PermissionAction.VIEW),
    ]
    for role, resource, action in required:
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-BIL", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role, permission=permission, scope_type=ScopeType.HOSPITAL
        )

    password = "Local-Test-Password-Only!"
    clients = {}
    users = {}
    for username, role in (
        ("invoice-item-billing", billing_role),
        ("invoice-item-finance", finance_role),
        ("invoice-item-reception", reception_role),
    ):
        user = User.objects.create_user(
            username=username + suffix,
            password=password,
            first_name="Invoice Item",
            last_name=username,
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        assignment = UserRole.objects.create(
            user=user, role=role, department=department, valid_from=now,
            assigned_by=user, is_active=True,
        )
        WorkspaceGrant.objects.create(
            user_role=assignment, workspace=workspace, valid_from=now, approved_by=user
        )
        users[username] = user
        client = APIClient()
        login = client.post(
            "/api/v1/auth/login/",
            {"username": username + suffix, "password": password, "workspace_slug": "billing"},
            format="json",
        )
        assert login.status_code == 200, login.content
        clients[username] = client

    service_code = f"ITEM-{uuid.uuid4().hex[:12].upper()}"
    service = ServiceCatalog.objects.create(
        service_code=service_code,
        name="Invoice Item Test Service",
        service_category="CONSULTATION",
        department=department,
        is_active=True,
    )
    from django.conf import settings

    from .synthetic_contracts import release_exempt_tax

    release_exempt_tax(hospital)
    service.tax_code = "SYN"
    service.save(update_fields=["tax_code"])
    tariff = Tariff.objects.create(
        effective_to=now + timezone.timedelta(days=1),
        service=service,
        payer_category="SELF_PAY",
        unit_price=Decimal("450.00"),
        effective_from=now - timezone.timedelta(days=1),
        is_active=True,
    )
    settings.BILLING_POLICY[str(hospital.pk)] = {"tariffs": {str(tariff.pk): {
        "approved": True, "approval": "fixture", "version": "1", "unit": "test",
        "price": "450.00", "service": service_code, "department": str(department.pk),
        "payer": "SELF_PAY", "tax_code": "SYN"}}}
    from apps.finance.tests import _synthetic_policy_release

    settings.BILLING_TAX_BINDINGS[str(hospital.pk)] = {service_code: {
        "tax_code": "SYN", "approved": True, "jurisdiction": "TEST", "category": "TEST",
        "contract": "SYNTHETIC", "hsn_sac_required": False, "approval_reference": "fixture"}}
    _synthetic_policy_release(hospital, "tax", {
        "category": "TEST", "jurisdiction": "TEST", "basis": "exclusive", "calculation_reference": "fixture",
        "rules": {"contract": "SYNTHETIC", "currency": "INR", "source": "ar", "treatment": "exempt",
                  "withholding": None, "components": {}, "rounding": "half_up"}})
    return password, clients, users, service_code


def _pricing(client, pk):
    result = client.get(f"/api/v1/billing/invoices/{pk}/").data["data"]["pricing"]
    assert result["ready"], result
    return {"pricing_revision": result["revision"]}


def _create_charge_and_draft(client, service_code):
    patient_id = uuid.uuid4()
    charge = _create_pending_charge(client, patient_id=patient_id, service_code=service_code)
    response = client.post(
        "/api/v1/billing/invoices/",
        data={"patient_id": str(patient_id), "invoice_type": "OPD", "charge_request_ids": [charge["id"]]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-draft-{uuid.uuid4()}",
    )
    assert response.status_code == 201, response.content
    return patient_id, response.json()["data"]


def _create_pending_charge(
    client,
    *,
    patient_id,
    service_code="A2-CONSULT",
    encounter_id=None,
    admission_id=None,
):
    from apps.opd.models import Encounter

    department = ServiceCatalog.objects.get(service_code=service_code).department
    patient, _ = Patient.objects.get_or_create(pk=patient_id, defaults={
        "hospital": department.hospital, "uhid": uuid.uuid4().hex[:16], "patient_type": "temporary"})
    if not encounter_id:
        encounter, _ = Encounter.objects.get_or_create(patient=patient, department=department,
            defaults={"encounter_number": uuid.uuid4().hex[:20]})
        encounter_id = encounter.pk
    response = client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(patient_id),
            "encounter_id": str(encounter_id) if encounter_id else None,
            "admission_id": str(admission_id) if admission_id else None,
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"item-{uuid.uuid4().hex[:12]}",
            "service_code": service_code,
            "quantity": "2.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-charge-{uuid.uuid4()}",
    )
    assert response.status_code == 201, response.content
    return response.json()["data"]


@pytest.mark.django_db
def test_invoice_item_list_and_create_authorization_and_totals():
    _, clients, _, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    finance_client = clients["invoice-item-finance"]
    reception_client = clients["invoice-item-reception"]
    anonymous = APIClient()

    patient_id, invoice = _create_charge_and_draft(billing_client, service_code)
    pending_charge = _create_pending_charge(billing_client, patient_id=patient_id, service_code=service_code)
    invoice_id = invoice["id"]
    items_url = f"/api/v1/billing/invoices/{invoice_id}/items/"

    assert anonymous.get(items_url).status_code == 401
    assert anonymous.post(items_url, data={}, format="json").status_code == 401
    assert finance_client.get(items_url).status_code == 200
    denied = finance_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-denied-{uuid.uuid4()}",
    )
    assert denied.status_code == 403
    assert reception_client.get(items_url).status_code == 403

    before_count = InvoiceItem.objects.filter(invoice_id=invoice_id).count()
    missing_key = billing_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"]},
        format="json",
    )
    assert missing_key.status_code == 400
    assert (
        billing_client.post(
            items_url,
            data={"charge_request_id": "not-a-uuid"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"item-invalid-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    untrusted_amount = billing_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"], "unit_price": "0.01"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-untrusted-{uuid.uuid4()}",
    )
    assert untrusted_amount.status_code == 400
    assert InvoiceItem.objects.filter(invoice_id=invoice_id).count() == before_count

    request_key = f"item-add-{uuid.uuid4()}"
    created = billing_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=request_key,
    )
    assert created.status_code == 201, created.content
    created_item = created.json()["data"]
    assert created_item["charge_request_id"] == pending_charge["id"]
    assert created_item["unit_price"] == "450.00"
    assert created_item["quantity"] == "2.000"
    assert created_item["net_amount"] == "900.00"

    invoice = Invoice.objects.get(id=invoice_id)
    assert invoice.gross_amount == Decimal("1800.00")
    assert invoice.discount_amount == Decimal("0.00")
    assert invoice.tax_amount == Decimal("0.00")
    assert invoice.net_amount == Decimal("1800.00")
    assert invoice.balance_due == Decimal("1800.00")
    assert BillingChargeRequest.objects.filter(id=pending_charge["id"]).count() == 1
    assert (
        BillingChargeRequest.objects.get(id=pending_charge["id"]).status
        == BillingChargeStatus.INVOICED
    )
    assert AuditEvent.objects.filter(
        action="billing.invoice_item.created", resource_id=created_item["id"]
    ).exists()

    replay = billing_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=request_key,
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == created_item["id"]
    duplicate = billing_client.post(
        items_url,
        data={"charge_request_id": pending_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-duplicate-{uuid.uuid4()}",
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "CHARGE_ALREADY_INVOICED"

    listed = billing_client.get(items_url)
    assert listed.status_code == 200
    assert len(listed.json()["data"]) == before_count + 1


@pytest.mark.django_db
def test_invoice_item_preserves_charge_event_traceability():
    _, clients, users, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    patient_id = uuid.uuid4()
    initial_charge = _create_pending_charge(
        billing_client, patient_id=patient_id, service_code=service_code
    )
    draft_response = billing_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(patient_id),
            "invoice_type": "OPD",
            "charge_request_ids": [initial_charge["id"]],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"trace-draft-{uuid.uuid4()}",
    )
    assert draft_response.status_code == 201, draft_response.content
    invoice_id = draft_response.json()["data"]["id"]

    event_id = uuid.uuid4()
    from .services import configure_outpatient_payer_selection

    source_record_id = uuid.UUID(initial_charge["encounter_id"])
    configure_outpatient_payer_selection(
        hospital_id=HospitalProfile.objects.get(hospital_code="INV-ITEM-TEST").pk,
        encounter_id=source_record_id, actor_user=users["invoice-item-billing"], self_pay=True,
    )
    consume_result = consume_billing_charge_requested_event(
        {
            "event_id": str(event_id),
            "source_module": "FR-OPD",
            "source_record_id": str(source_record_id),
            "charge_key": "opd-consult",
            "patient_id": str(patient_id),
            "encounter_id": initial_charge["encounter_id"],
            "admission_id": None,
            "service_code": service_code,
            "description": "Traceability regression test charge",
            "quantity": "1.000",
            "unit_price": "0.01",
            "discount_amount": "0.00",
            "tax_code": None,
            "performed_at": timezone.now().isoformat(),
            "ordered_by_user_id": str(users["invoice-item-billing"].id),
            "approved_by_user_id": None,
            "idempotency_key": f"trace-event-{uuid.uuid4()}",
            "correlation_id": str(uuid.uuid4()),
        }
    )
    assert consume_result.status == "processed", consume_result.reason_code
    charge = consume_result.charge_request
    assert charge is not None
    assert charge.inbox_record.event_id == event_id

    response = billing_client.post(
        f"/api/v1/billing/invoices/{invoice_id}/items/",
        data={"charge_request_id": str(charge.id)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"trace-item-{uuid.uuid4()}",
    )

    assert response.status_code == 201, response.content
    item = InvoiceItem.objects.get(id=response.json()["data"]["id"])
    assert item.charge_request_id == charge.id
    assert item.source_event_id == event_id
    assert item.charge_request.inbox_record.event_id == event_id
    charge_audit = AuditEvent.objects.get(
        module_code="FR-BIL",
        action="billing.charge.accepted",
        resource_type="BillingChargeRequest",
        resource_id=charge.id,
    )
    assert charge_audit.after_snapshot["event_id"] == str(event_id)
    history_response = billing_client.get(
        f"/api/v1/billing/invoices/{invoice_id}/history/"
    )
    assert history_response.status_code == 200
    assert any(
        event["action"] == "billing.charge.accepted"
        and event["resource_id"] == str(charge.id)
        for event in history_response.json()["data"]
    )


@pytest.mark.django_db
def test_invoice_history_returns_redacted_lifecycle_and_item_events():
    _, clients, users, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    finance_client = clients["invoice-item-finance"]
    reception_client = clients["invoice-item-reception"]
    patient_id, draft = _create_charge_and_draft(billing_client, service_code)
    added_charge = _create_pending_charge(
        billing_client, patient_id=patient_id, service_code=service_code
    )
    items_url = f"/api/v1/billing/invoices/{draft['id']}/items/"
    add_response = billing_client.post(
        items_url,
        data={"charge_request_id": added_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"history-item-{uuid.uuid4()}",
    )
    assert add_response.status_code == 201, add_response.content

    finalize_response = billing_client.post(
        f"/api/v1/billing/invoices/{draft['id']}/finalize/",
        data=_pricing(billing_client, draft['id']),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"history-finalize-{uuid.uuid4()}",
    )
    assert finalize_response.status_code == 200, finalize_response.content
    invoice = Invoice.objects.get(id=draft["id"])
    actor = users["invoice-item-billing"]
    paid_at = timezone.now()
    payment = Payment.objects.create(
        payment_number=f"HIST-PAY-{uuid.uuid4().hex[:12].upper()}",
        receipt_number=f"HIST-REC-{uuid.uuid4().hex[:12].upper()}",
        invoice=invoice,
        patient_id=patient_id,
        payment_method="cash",
        amount=Decimal("10.00"),
        status="completed",
        invoice_net_amount_snapshot=invoice.net_amount,
        invoice_balance_before=invoice.balance_due,
        invoice_balance_after=invoice.balance_due - Decimal("10.00"),
        recorded_by=actor,
        paid_at=paid_at,
    )
    refund = Refund.objects.create(
        refund_number=f"HIST-REF-{uuid.uuid4().hex[:12].upper()}",
        payment=payment,
        invoice=invoice,
        patient_id=patient_id,
        amount=Decimal("5.00"),
        reason="History regression test",
        requested_by=actor,
        requested_at=paid_at,
    )
    AuditEvent.objects.create(
        actor_user=actor,
        action="payment.recorded",
        module_code="FR-PAY",
        resource_type="Payment",
        resource_id=payment.id,
        outcome="success",
    )
    AuditEvent.objects.create(
        actor_user=actor,
        action="refund.requested",
        module_code="FR-PAY",
        resource_type="Refund",
        resource_id=refund.id,
        outcome="success",
    )

    history_url = f"/api/v1/billing/invoices/{draft['id']}/history/"
    assert APIClient().get(history_url).status_code == 401
    assert reception_client.get(history_url).status_code == 403
    response = finance_client.get(history_url)

    assert response.status_code == 200, response.content
    events = response.json()["data"]
    actions = [event["action"] for event in events]
    assert actions[:5] == [
        "billing.charge.created",
        "billing.invoice.created",
        "billing.charge.created",
        "billing.invoice_item.created",
        "billing.invoice.finalized",
    ]
    # The two manually inserted cross-module audit records can share event_time;
    # UUID ordering is not a causal ordering guarantee for tied timestamps.
    assert set(actions[5:]) == {"payment.recorded", "refund.requested"}
    assert [event["module_code"] for event in events] == [
        "FR-BIL",
        "FR-BIL",
        "FR-BIL",
        "FR-BIL",
        "FR-BIL",
        "FR-PAY",
        "FR-PAY",
    ]
    assert all("before_snapshot" not in event for event in events)
    assert all("after_snapshot" not in event for event in events)
    assert response.json()["meta"]["pagination"]["page"] == 1
    assert response.json()["meta"]["pagination"]["count"] == 7
    assert response.json()["links"] == {"next": None, "previous": None}


@pytest.mark.django_db
def test_invoice_list_outstanding_only_filters_to_payable_positive_balances():
    _, clients, _, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    invoices = []
    for _ in range(4):
        _, invoice = _create_charge_and_draft(billing_client, service_code)
        invoices.append(invoice)

    draft_id, final_id, part_paid_id, paid_id = (
        invoice["id"] for invoice in invoices
    )
    finalize_response = billing_client.post(
        f"/api/v1/billing/invoices/{final_id}/finalize/",
        data=_pricing(billing_client, final_id),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"outstanding-finalize-{uuid.uuid4()}",
    )
    assert finalize_response.status_code == 200, finalize_response.content
    Invoice.objects.filter(id=part_paid_id).update(
        status=InvoiceStatus.PART_PAID, balance_due=Decimal("125.00")
    )
    Invoice.objects.filter(id=paid_id).update(
        status=InvoiceStatus.PAID, balance_due=Decimal("0.00")
    )

    response = billing_client.get("/api/v1/billing/invoices/?outstanding_only=true")
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["data"]} == {
        final_id,
        part_paid_id,
    }
    assert all(Decimal(row["balance_due"]) > 0 for row in response.json()["data"])
    assert (
        billing_client.get("/api/v1/billing/invoices/?outstanding_only=unsure").status_code
        == 400
    )


@pytest.mark.django_db
def test_invoice_item_rejects_charge_linked_to_another_encounter_or_admission():
    _, clients, _, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    patient_id = uuid.uuid4()
    from apps.opd.models import Encounter
    department = ServiceCatalog.objects.get(service_code=service_code).department
    patient = Patient.objects.create(pk=patient_id, hospital=department.hospital,
        uhid=uuid.uuid4().hex[:16], patient_type="temporary")
    encounter_id = Encounter.objects.create(patient=patient, department=department,
        encounter_number=uuid.uuid4().hex[:20]).pk
    admission_id = None
    base_charge = _create_pending_charge(
        billing_client,
        patient_id=patient_id,
        service_code=service_code,
        encounter_id=encounter_id,
        admission_id=admission_id,
    )
    draft_response = billing_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(patient_id),
            "invoice_type": "OTHER",
            "encounter_id": str(encounter_id),
            "admission_id": admission_id,
            "charge_request_ids": [base_charge["id"]],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-scoped-draft-{uuid.uuid4()}",
    )
    assert draft_response.status_code == 201, draft_response.content
    items_url = f"/api/v1/billing/invoices/{draft_response.json()['data']['id']}/items/"

    wrong_encounter = _create_pending_charge(
        billing_client,
        patient_id=patient_id,
        service_code=service_code,
        encounter_id=uuid.uuid4(),
        admission_id=admission_id,
    )
    wrong_admission = _create_pending_charge(
        billing_client,
        patient_id=patient_id,
        service_code=service_code,
        encounter_id=encounter_id,
        admission_id=uuid.uuid4(),
    )
    for charge in (wrong_encounter, wrong_admission):
        response = billing_client.post(
            items_url,
            data={"charge_request_id": charge["id"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"item-wrong-scope-{uuid.uuid4()}",
        )
        assert response.status_code == 400, response.content
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert (
            BillingChargeRequest.objects.get(id=charge["id"]).status
            == BillingChargeStatus.PENDING
        )


@pytest.mark.django_db
def test_invoice_item_rejects_cross_patient_final_invoice_and_missing_tariff():
    _, clients, _, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    patient_id, draft = _create_charge_and_draft(billing_client, service_code)
    other_charge = _create_pending_charge(billing_client, patient_id=uuid.uuid4(), service_code=service_code)
    url = f"/api/v1/billing/invoices/{draft['id']}/items/"

    cross_patient = billing_client.post(
        url,
        data={"charge_request_id": other_charge["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-cross-patient-{uuid.uuid4()}",
    )
    assert cross_patient.status_code == 400
    assert BillingChargeRequest.objects.get(id=other_charge["id"]).status == BillingChargeStatus.PENDING

    charge_without_tariff = _create_pending_charge(billing_client, patient_id=patient_id, service_code=service_code)
    BillingChargeRequest.objects.filter(id=charge_without_tariff["id"]).update(tariff=None)
    no_tariff = billing_client.post(
        url,
        data={"charge_request_id": charge_without_tariff["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-no-tariff-{uuid.uuid4()}",
    )
    assert no_tariff.status_code == 422
    assert BillingChargeRequest.objects.get(id=charge_without_tariff["id"]).status == BillingChargeStatus.PENDING

    finalize = billing_client.post(
        f"/api/v1/billing/invoices/{draft['id']}/finalize/",
        data=_pricing(billing_client, draft['id']),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-finalize-{uuid.uuid4()}",
    )
    assert finalize.status_code == 200, finalize.content
    finalized_add = billing_client.post(
        url,
        data={"charge_request_id": charge_without_tariff["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-after-final-{uuid.uuid4()}",
    )
    assert finalized_add.status_code == 409
    assert finalized_add.json()["error"]["code"] == "INVOICE_INVALID_TRANSITION"


@pytest.mark.django_db
def test_invoice_item_mutation_rolls_back_if_audit_recording_fails():
    _, clients, users, service_code = _seed_invoice_item_context()
    billing_client = clients["invoice-item-billing"]
    patient_id, invoice_data = _create_charge_and_draft(billing_client, service_code)
    charge = _create_pending_charge(billing_client, patient_id=patient_id, service_code=service_code)
    invoice = Invoice.objects.get(id=invoice_data["id"])
    initial_totals = (
        invoice.gross_amount,
        invoice.discount_amount,
        invoice.tax_amount,
        invoice.net_amount,
        invoice.balance_due,
    )
    initial_item_count = InvoiceItem.objects.filter(invoice=invoice).count()
    initial_audit_count = AuditEvent.objects.filter(
        action="billing.invoice_item.created"
    ).count()

    with patch(
        "apps.billing.services.record_audit_event",
        side_effect=RuntimeError("audit store unavailable"),
    ), pytest.raises(RuntimeError, match="audit store unavailable"):
        add_charge_to_draft_invoice(
            invoice_id=invoice.id,
            charge_request_id=uuid.UUID(charge["id"]),
            actor_user=users["invoice-item-billing"],
        )

    invoice.refresh_from_db()
    assert (
        invoice.gross_amount,
        invoice.discount_amount,
        invoice.tax_amount,
        invoice.net_amount,
        invoice.balance_due,
    ) == initial_totals
    assert InvoiceItem.objects.filter(invoice=invoice).count() == initial_item_count
    assert BillingChargeRequest.objects.get(id=charge["id"]).status == BillingChargeStatus.PENDING
    assert AuditEvent.objects.filter(action="billing.invoice_item.created").count() == initial_audit_count


@pytest.mark.django_db
def test_billing_records_and_mutations_are_isolated_by_hospital_and_audited():
    _, clients, _, service_code_a = _seed_invoice_item_context()
    client_a = clients["invoice-item-billing"]
    hospital_a = HospitalProfile.objects.get(hospital_code="INV-ITEM-TEST")

    hospital_b = HospitalProfile.objects.create(
        hospital_code="INV-ITEM-OTHER",
        hospital_name="Other Invoice Item Hospital",
    )
    department_b = Department.objects.create(
        hospital=hospital_b,
        code="INV-ITEM-OTHER",
        name="Other Billing",
        is_clinical=False,
    )
    now = timezone.now()
    role = Role.objects.get(code="R-10")
    permission_codes = ("charge", "invoice")
    for resource_code in permission_codes:
        actions = (
            (PermissionAction.CREATE,)
            if resource_code == "charge"
            else (PermissionAction.CREATE, PermissionAction.VIEW, PermissionAction.UPDATE)
        )
        for action in actions:
            permission = Permission.objects.get(
                module_code="FR-BIL", resource_code=resource_code, action=action
            )
            RolePermission.objects.get_or_create(
                role=role,
                permission=permission,
                scope_type=ScopeType.DEPARTMENT,
            )

    user_b = User.objects.create_user(
        username="invoice-item-other-hospital",
        password="Local-Test-Password-Only!",
        first_name="Other Hospital",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    assignment_b = UserRole.objects.create(
        user=user_b,
        role=role,
        department=department_b,
        valid_from=now,
        assigned_by=user_b,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=assignment_b,
        workspace=Workspace.objects.get(slug="billing"),
        valid_from=now,
        approved_by=user_b,
    )
    client_b = APIClient()
    login = client_b.post(
        "/api/v1/auth/login/",
        {
            "username": user_b.username,
            "password": "Local-Test-Password-Only!",
            "workspace_slug": "billing",
        },
        format="json",
    )
    assert login.status_code == 200, login.content

    service_b = ServiceCatalog.objects.create(
        service_code=f"ITEM-B-{uuid.uuid4().hex[:8].upper()}",
        name="Other Hospital Billing Service",
        service_category="CONSULTATION",
        department=department_b,
    )
    from django.conf import settings

    from .synthetic_contracts import release_exempt_tax

    release_exempt_tax(hospital_b)
    service_b.tax_code = "SYN"
    service_b.save(update_fields=["tax_code"])
    tariff_b = Tariff.objects.create(
        effective_to=now + timezone.timedelta(days=1),
        service=service_b,
        payer_category="SELF_PAY",
        unit_price=Decimal("125.00"),
        effective_from=now - timezone.timedelta(days=1),
    )
    settings.BILLING_POLICY[str(hospital_b.pk)] = {"tariffs": {str(tariff_b.pk): {
        "approved": True, "approval": "fixture", "version": "1", "unit": "test",
        "price": "125.00", "service": service_b.service_code, "department": str(department_b.pk),
        "payer": "SELF_PAY", "tax_code": "SYN"}}}
    patient_b = Patient.objects.create(
        hospital=hospital_b,
        uhid=f"UHID-{uuid.uuid4().hex[:12].upper()}",
        patient_type="temporary",
    )

    patient_id_a, invoice_a_data = _create_charge_and_draft(client_a, service_code_a)
    charge_a = BillingChargeRequest.objects.get(patient_id=patient_id_a)
    department_a2 = Department.objects.create(
        hospital=hospital_a,
        code="INV-ITEM-OTHER-DEPT",
        name="Other Department, Same Hospital",
        is_clinical=False,
    )
    user_a2 = User.objects.create_user(
        username="invoice-item-same-hospital-other-dept",
        password="Local-Test-Password-Only!",
        first_name="Same Hospital",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    assignment_a2 = UserRole.objects.create(
        user=user_a2,
        role=role,
        department=department_a2,
        valid_from=now,
        assigned_by=user_a2,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=assignment_a2,
        workspace=Workspace.objects.get(slug="billing"),
        valid_from=now,
        approved_by=user_a2,
    )
    client_a2 = APIClient()
    same_hospital_login = client_a2.post(
        "/api/v1/auth/login/",
        {
            "username": user_a2.username,
            "password": "Local-Test-Password-Only!",
            "workspace_slug": "billing",
        },
        format="json",
    )
    assert same_hospital_login.status_code == 200, same_hospital_login.content

    charge_b_data = _create_pending_charge(
        client_b, patient_id=patient_b.id, service_code=service_b.service_code
    )
    invoice_b_response = client_b.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(patient_b.id),
            "invoice_type": "OPD",
            "charge_request_ids": [charge_b_data["id"]],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"item-other-invoice-{uuid.uuid4()}",
    )
    assert invoice_b_response.status_code == 201, invoice_b_response.content
    invoice_b = Invoice.objects.get(id=invoice_b_response.json()["data"]["id"])
    assert charge_a.hospital_id == hospital_a.id
    assert invoice_b.hospital_id == hospital_b.id

    charge_list = client_a.get("/api/v1/billing/charges/")
    invoice_list = client_a.get("/api/v1/billing/invoices/")
    own_invoice_detail = client_a.get(
        f"/api/v1/billing/invoices/{invoice_a_data['id']}/"
    )
    assert charge_list.status_code == 200
    assert invoice_list.status_code == 200
    assert own_invoice_detail.status_code == 200
    assert client_a2.get(
        f"/api/v1/billing/invoices/{invoice_a_data['id']}/"
    ).status_code == 200
    assert {row["id"] for row in charge_list.json()["data"]} == {str(charge_a.id)}
    assert {row["id"] for row in invoice_list.json()["data"]} == {
        invoice_a_data["id"]
    }

    other_invoice_url = f"/api/v1/billing/invoices/{invoice_b.id}/"
    other_items_url = f"/api/v1/billing/invoices/{invoice_b.id}/items/"
    assert client_a.get(other_invoice_url).status_code == 404
    assert client_a.get(other_items_url).status_code == 404
    assert client_a.get(
        f"/api/v1/billing/invoices/{invoice_b.id}/finance-handoff/"
    ).status_code == 404
    assert (
        client_a.get(
            f"/api/v1/billing/invoices/{invoice_b.id}/history/"
        ).status_code
        == 404
    )
    assert client_a.get(f"/api/v1/billing/invoices/{invoice_b.id}/pdf/").status_code == 404
    assert client_a.post(
        other_items_url,
        data={"charge_request_id": charge_b_data["id"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-item-{uuid.uuid4()}",
    ).status_code == 404
    assert client_a.post(
        f"/api/v1/billing/invoices/{invoice_b.id}/finalize/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-finalize-{uuid.uuid4()}",
    ).status_code == 404
    assert client_a.post(
        f"/api/v1/billing/invoices/{invoice_b.id}/cancel/",
        data={"cancel_reason": "Cross-hospital access test"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-cancel-{uuid.uuid4()}",
    ).status_code == 404
    invoice_b.refresh_from_db()
    assert invoice_b.status == "draft"

    invoice_count_before = Invoice.objects.count()
    cross_hospital_invoice = client_a.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(patient_b.id),
            "invoice_type": "OPD",
            "charge_request_ids": [str(charge_a.id)],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-invoice-{uuid.uuid4()}",
    )
    assert cross_hospital_invoice.status_code == 404
    assert Invoice.objects.count() == invoice_count_before

    cross_patient_charge_count = BillingChargeRequest.objects.count()
    cross_patient_charge = client_a.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(patient_b.id),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"cross-{uuid.uuid4().hex[:12]}",
            "service_code": service_code_a,
            "quantity": "1.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-charge-{uuid.uuid4()}",
    )
    assert cross_patient_charge.status_code == 404
    assert BillingChargeRequest.objects.count() == cross_patient_charge_count

    cross_hospital_event = consume_billing_charge_requested_event(
        {
            "event_id": str(uuid.uuid4()),
            "source_module": "FR-OPD",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"cross-event-{uuid.uuid4().hex[:10]}",
            "patient_id": str(patient_b.id),
            "encounter_id": None,
            "admission_id": None,
            "service_code": service_code_a,
            "description": "Cross hospital integration test",
            "quantity": "1.000",
            "discount_amount": "0.00",
            "tax_code": None,
            "performed_at": timezone.now().isoformat(),
            "ordered_by_user_id": str(user_b.id),
            "approved_by_user_id": None,
            "idempotency_key": f"cross-event-{uuid.uuid4()}",
            "correlation_id": str(uuid.uuid4()),
        }
    )
    assert cross_hospital_event.status == "rejected"
    assert cross_hospital_event.reason_code == "HOSPITAL_SCOPE_MISMATCH"
    assert cross_hospital_event.charge_request is None
    rejected_a = client_a.get("/api/v1/billing/reconciliation/rejected/")
    rejected_b = client_b.get("/api/v1/billing/reconciliation/rejected/")
    assert rejected_a.status_code == 200
    assert rejected_b.status_code == 200
    assert str(cross_hospital_event.inbox.id) not in {
        row["inbox_id"] for row in rejected_a.json()["data"]
    }
    assert str(cross_hospital_event.inbox.id) in {
        row["inbox_id"] for row in rejected_b.json()["data"]
    }
    cross_hospital_replay = client_a.post(
        f"/api/v1/billing/reconciliation/inbox/{cross_hospital_event.inbox.id}/replay/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-replay-{uuid.uuid4()}",
    )
    assert cross_hospital_replay.status_code == 404

    read_audit = AuditEvent.objects.filter(
        action="billing.invoice.viewed", resource_id=invoice_a_data["id"]
    ).first()
    assert read_audit is not None
    assert read_audit.after_snapshot in (None, {})
    denied_audit = AuditEvent.objects.filter(
        action="billing.resource_access_denied",
        resource_id=invoice_b.id,
        outcome="denied",
    )
    assert denied_audit.exists()

    invoice_view_permission = Permission.objects.get(
        module_code="FR-BIL",
        resource_code="invoice",
        action=PermissionAction.VIEW,
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=invoice_view_permission,
        scope_type=ScopeType.HOSPITAL,
    )
    unassigned_user = User.objects.create_user(
        username="invoice-item-unresolved-hospital",
        password="Local-Test-Password-Only!",
        first_name="Unassigned Hospital",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    unassigned_role = UserRole.objects.create(
        user=unassigned_user,
        role=role,
        department=None,
        valid_from=now,
        assigned_by=unassigned_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=unassigned_role,
        workspace=Workspace.objects.get(slug="billing"),
        valid_from=now,
        approved_by=unassigned_user,
    )
    unassigned_client = APIClient()
    unassigned_login = unassigned_client.post(
        "/api/v1/auth/login/",
        {
            "username": unassigned_user.username,
            "password": "Local-Test-Password-Only!",
            "workspace_slug": "billing",
        },
        format="json",
    )
    assert unassigned_login.status_code == 200, unassigned_login.content
    unresolved_scope = unassigned_client.get("/api/v1/billing/invoices/")
    assert unresolved_scope.status_code == 403
    assert unresolved_scope.json()["error"]["code"] == "HOSPITAL_SCOPE_UNRESOLVED"


def synthetic_consolidation(settings, suffix=""):
    from apps.opd.models import Encounter

    password, clients, users, code = _seed_invoice_item_context(suffix)
    client = clients["invoice-item-billing"]
    patient, draft = _create_charge_and_draft(client, code)
    invoice = Invoice.objects.get(pk=draft["id"])
    first = invoice.items.get().charge_request
    other = Encounter.objects.create(patient_id=patient, department=first.service.department,
                                     encounter_number=uuid.uuid4().hex[:20])
    data = _create_pending_charge(client, patient_id=patient, encounter_id=other.pk, service_code=code)
    second = BillingChargeRequest.objects.get(pk=data["id"])
    charges = {str(c.pk): {"encounter": str(c.encounter_id), "admission": None,
                           "payer": c.payer_category, "currency": c.currency} for c in (first, second)}
    today = timezone.localdate().isoformat()
    release = {"approval": "fixture", "approved": True, "patient": str(patient), "from": today, "until": today}
    hospital = str(invoice.hospital_id)
    settings.BILLING_POLICY[hospital]["consolidations"] = {min(charges): {**release, "charges": charges}}
    url = f"/api/v1/billing/invoices/{invoice.pk}/"
    return password, client, users, invoice, first, second, release, hospital, url


@pytest.mark.django_db
def test_consolidation_exact_release_and_removal(settings):
    _, client, users, invoice, first, second, release, hospital, url = synthetic_consolidation(settings)
    def append():
        return client.post(url + "items/", {"charge_request_id": str(second.pk),
            "consolidation_reason": "Synthetic combined episode"}, format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert append().status_code == 400
    settings.BILLING_FINANCIAL_AUTHORITIES[hospital] = {str(users["invoice-item-billing"].pk):
        {**release, "actions": ["consolidate"], "reference": "test"}}
    options = client.get(url + "draft-charges/")
    assert options.status_code == 200, options.content
    assert {r["id"]: bool(r["reason"]) for r in options.data["data"]} == {str(first.pk): True, str(second.pk): False}
    response = append()
    assert response.status_code == 201, response.content
    invoice.refresh_from_db()
    assert invoice.net_amount == Decimal("1800") and not invoice.encounter_id
    assert append().status_code >= 400
    item = invoice.items.get(charge_request=second)
    removal = client.post(url + "draft-charges/", {"item": str(item.pk), "reason": "Synthetic correction"}, format="json")
    assert removal.status_code == 200, removal.content
    invoice.refresh_from_db()
    assert invoice.net_amount == Decimal("900") and invoice.encounter_id == first.encounter_id
    assert append().status_code == 400
    settings.BILLING_POLICY[hospital]["rebilling"] = {str(second.pk): {**release, "released_items": [str(item.pk)]}}
    assert append().status_code == 201
    assert invoice.items.filter(is_active=True).count() == 2
    assert AuditEvent.objects.filter(resource_id=invoice.pk, action="billing.draft.line_released").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_consolidation_only_adds_charge_once(settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    _, client, users, invoice, _, second, release, hospital, url = synthetic_consolidation(settings)
    settings.BILLING_FINANCIAL_AUTHORITIES[hospital] = {
        str(users["invoice-item-billing"].pk): {**release, "actions": ["consolidate"], "reference": "test"}
    }
    gate = Barrier(2, timeout=15)

    def append():
        try:
            worker = APIClient()
            worker.cookies.update(client.cookies)
            gate.wait()
            return worker.post(
                url + "items/", {"charge_request_id": str(second.pk), "consolidation_reason": "Synthetic race"},
                format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(append) for _ in range(2)]
        assert sorted(job.result() for job in attempts) == [201, 409]
    invoice.refresh_from_db()
    assert invoice.net_amount == Decimal("1800")
    assert invoice.items.filter(charge_request=second, is_active=True).count() == 1
