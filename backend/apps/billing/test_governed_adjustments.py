from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.finance.models import FinanceTaxConfiguration
from apps.finance.tax_engine import calculate_tax_amount
from apps.iam.models import User
from apps.integration.models import IntegrationOutbox

from .models import BillingPackage, BillingRelease, Invoice
from .test_a2_invoice_lifecycle import (
    _create_charge_and_draft,
    _login_client,
    _pricing,
    _seed_tariff_and_patient,
    _seed_test_users,
)


@pytest.fixture()
def draft(db):
    return prepare_draft()


def prepare_draft():
    password = _seed_test_users()
    service, _, _ = _seed_tariff_and_patient()
    client = _login_client("demo.billing", password, "billing")
    _, _, result = _create_charge_and_draft(client)
    invoice = Invoice.objects.get(pk=result["id"])
    from apps.iam.models import UserRole, WorkspaceGrant

    maker = User.objects.get(username="demo.billing")
    reviewer = User.objects.get(username="test.cashier")
    grant = WorkspaceGrant.objects.get(user_role__user=maker, workspace__slug="billing")
    role = UserRole.objects.create(user=reviewer, role=grant.user_role.role, department=grant.user_role.department,
                                   valid_from=timezone.now(), assigned_by=grant.approved_by)
    WorkspaceGrant.objects.create(user_role=role, workspace=grant.workspace, valid_from=timezone.now(),
                                  approved_by=grant.approved_by)
    return client, invoice, service, maker, reviewer, _login_client(reviewer.username, password, "billing")


def test_billing_tax_effective_overlap_and_evidence(draft):
    _, invoice, _, maker, reviewer, _ = draft
    today = invoice.billing_date
    code = uuid4().hex
    common = dict(hospital_id=invoice.hospital_id, tax_code=code, tax_name="Synthetic",
                  rate_percent=Decimal("2.50"), created_by_id=maker.pk)
    cfg = FinanceTaxConfiguration.objects.create(**common, effective_from=today, is_hospital_approved=True)

    def quote(day):
        return calculate_tax_amount(hospital_id=invoice.hospital_id, tax_code=code,
                                    taxable_amount=Decimal("100"), on_date=day)

    with pytest.raises(ValidationError):
        quote(today)
    cfg.approved_at = timezone.now()
    cfg.approved_by_id = reviewer.pk
    cfg.save()
    assert quote(today)["tax_amount"] == "2.50"
    tomorrow = today + timedelta(days=1)
    FinanceTaxConfiguration.objects.create(**common, effective_from=tomorrow)
    with pytest.raises(ValidationError, match="Overlapping"):
        quote(tomorrow)
    assert quote(today)["tax_amount"] == "2.50"


def test_package_replay_and_adjustments(draft, settings):
    exercise_adjustments(draft, settings)
    client, invoice, _, _, _, checker = draft
    url = f"/api/v1/billing/invoices/{invoice.pk}/entries/"
    # A catalogue note alone cannot authorize a second balance mutation.
    legacy = client.post(f"/api/v1/billing/invoices/{invoice.pk}/adjustment-notes/",
                         {"note_type": "credit", "amount": "10.00", "reason": "Synthetic"}, format="json")
    assert legacy.status_code == 201, legacy.content
    legacy_url = "/api/v1/billing/adjustment-notes/" + legacy.json()["data"]["id"] + "/approve/"
    assert client.post(legacy_url, {}, format="json").status_code == 403
    assert checker.post(legacy_url, {}, format="json").status_code == 409
    invoice.refresh_from_db()
    assert invoice.balance_due == Decimal("800.00")
    debit = invoice.balance_entries.get(kind="debit")
    payload = {"kind": "reversal", "reference": "undo", "original": str(debit.pk), "reason": "Synthetic"}
    response = client.post(url, payload, format="json")
    assert response.status_code == 200, response.content
    path = url + response.json()["data"]["id"] + "/decision/"
    review = {"decision": "approved", "reason": "Synthetic independent review"}
    assert checker.post(path, review, format="json").status_code == 200
    assert checker.post(path, review, format="json").status_code == 200
    payload["reference"] = "duplicate"
    assert client.post(url, payload, format="json").status_code == 400
    invoice.refresh_from_db()
    assert invoice.balance_due == Decimal("780.00")
    assert invoice.net_amount == Decimal("800.00")
    assert invoice.balance_entries.count() == 3


def exercise_adjustments(draft, settings, *, cancel_units=False):
    client, invoice, service, maker, reviewer, checker = draft
    day = invoice.billing_date
    hospital = str(invoice.hospital_id)
    url = f"/api/v1/billing/invoices/{invoice.pk}/"
    pkg = BillingPackage.objects.create(
        hospital_id=hospital, code="SYN", name="Demo", package_price=Decimal("800"), effective_from=day,
        approved_by_id=reviewer.pk, approved_at=timezone.now(), is_hospital_approved=True)
    pkg.components.create(service=service, included_quantity=Decimal("2"))
    apply = {"package_id": str(pkg.pk)}
    assert client.post(url+"apply-package/", apply, format="json").status_code == 409
    common = dict(hospital_id=hospital, maker=maker, reviewer=reviewer, reason="Synthetic review",
                  decision="approved", decided_at=timezone.now())
    line = invoice.items.get()
    BillingRelease.objects.create(**common, kind="package", reference="pkg", payload={
        "code": "SYN", "version": "1", "name": "Demo", "eligibility": "fixture", "exclusions": "",
        "currency": invoice.currency, "invoice_type": invoice.invoice_type, "payer": line.charge_request.payer_category,
        "from": day.isoformat(), "until": day.isoformat(), "price": "800.00",
        "services": [{"service": service.service_code, "quantity": "2.000", "price": "800.00"}]})
    proof = dict(episode=str(invoice.encounter_id), approval="synthetic", government=False, authorization=None)
    settings.BILLING_POLICY = {**settings.BILLING_POLICY, hospital: {
        **settings.BILLING_POLICY.get(hospital, {}), "enrollments": {"enr": dict(
            **proof, patient=str(invoice.patient_id), package="pkg", approved=True, eligible=True)}}}
    BillingRelease.objects.create(**common, kind="enrollment", reference="enr", payload={
        **proof, "package": "pkg", "invoice_id": str(invoice.pk), "patient_id": str(invoice.patient_id),
        "price": "800.00"})
    for _ in range(2):
        result = client.post(url+"apply-package/", apply, format="json")
        assert result.status_code == 200, result.content
    assert invoice.items.count() == 1
    response = client.post(url+"finalize/", _pricing(client, invoice.pk), format="json",
                           HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert response.status_code == 200, response.content
    invoice.refresh_from_db()
    assert invoice.net_amount == Decimal("800.00")
    snapshot = invoice.pricing_snapshot["lines"][str(line.id)]
    grants = {"approved": True, "reference": "synthetic", "currency": invoice.currency,
              "from": day.isoformat(), "until": day.isoformat()}
    settings.BILLING_FINANCIAL_AUTHORITIES = {hospital: {
        str(user.pk): dict(grants, actions=[f"{op}_{k}" for k in ("credit", "debit", "reversal")],
                           limits={f"{op}_{k}": "50.00" for k in ("credit", "debit", "reversal")})
        for user, op in [(maker, "submit"), (reviewer, "review")]}}
    settings.BILLING_NOTE_ALLOCATIONS = {hospital: {}}

    for kind, due in [("credit", "780.00"), ("debit", "800.00")]:
        data = {"reference": kind, "amount": "20.00", "reason": "Synthetic", "kind": kind}
        submitted = client.post(url+"entries/", data, format="json")
        assert submitted.status_code == 200, submitted.content
        entry = submitted.json()["data"]["id"]
        decision = {"decision": "approved", "reason": "Synthetic independent review"}
        path = url+f"entries/{entry}/decision/"
        assert client.post(path, decision, format="json").status_code == 403

        def decide(path=path, decision=decision):
            return checker.post(path, decision, format="json")

        assert decide().status_code == 400
        assert not IntegrationOutbox.objects.filter(aggregate_id=entry).exists()
        settings.BILLING_NOTE_ALLOCATIONS[hospital][kind] = {
            "approved": True, "approval_reference": "fixture", "invoice_id": str(invoice.pk),
            "currency": invoice.currency, "kind": kind, "particulars": {"text": "fixture"},
            "evidence": "fixture", "cause": "excess" if kind == "credit" else "undercharge",
            "line_id": str(line.pk), "policy_id": snapshot["policy_id"], "base": "20.00",
            "components": {k: "0.00" for k in snapshot["components"]},
            "package": {"reference": "enr", "authorization": "fixture", "action": "amend"}}
        if cancel_units and kind == "credit":
            settings.BILLING_NOTE_ALLOCATIONS[hospital][kind]["package"].update(
                action="cancel_units", units="2.000", refund="20.00")
        assert decide().status_code == decide().status_code == 200
        invoice.refresh_from_db()
        assert invoice.balance_due == Decimal(due)
        assert invoice.net_amount == Decimal("800.00")
        assert IntegrationOutbox.objects.filter(aggregate_id=entry).count() == 1


def test_tax_proposal_rejects_invalid_scope_and_withholding_as_sales(draft):
    from apps.finance.serializers import FinanceTaxConfigurationSerializer
    from apps.finance.tax_engine import (
        approve_tax_configuration,
        propose_tax_configuration,
    )

    _, invoice, _, maker, reviewer, _ = draft
    values = dict(tax_code="SYN-WITHHELD", tax_name="Synthetic", rate_percent=Decimal("1.00"),
                  effective_from=invoice.billing_date)
    assert not FinanceTaxConfigurationSerializer(data=values).is_valid()
    hospital = invoice.hospital_id

    def propose(**extra):
        return propose_tax_configuration(hospital_id=hospital, actor=maker, values={**values, **extra})

    with pytest.raises(ValidationError):
        propose(tax_category="exempt")
    with pytest.raises(ValidationError):
        propose(tax_category="gst", output_tax_account_id=uuid4())
    with pytest.raises(ValidationError):
        propose(tax_category="gst", effective_to=invoice.billing_date - timedelta(days=1))
    proposal = propose(tax_category="tds")
    assert not proposal.is_hospital_approved
    with pytest.raises(ValidationError):
        propose(tax_category="tds", effective_from=invoice.billing_date + timedelta(days=1))
    with pytest.raises(ValidationError):
        approve_tax_configuration(hospital_id=hospital, config_id=proposal.pk, actor=maker)
    approve_tax_configuration(hospital_id=hospital, config_id=proposal.pk, actor=reviewer)
    with pytest.raises(ValidationError, match="withholding"):
        calculate_tax_amount(hospital_id=hospital, tax_code=proposal.tax_code,
                             taxable_amount=Decimal("10.00"), on_date=invoice.billing_date)


def test_split_package_consumes_only_approved_invoice_slices(draft, settings):
    exercise_split(draft, settings)


def exercise_split(draft, settings):
    from .models import PackageUse
    from .packages import allocated_services, enrollment

    client, first, service, maker, reviewer, _ = draft
    _, _, other = _create_charge_and_draft(client, patient_id=first.patient_id, encounter_id=first.encounter_id)
    second = Invoice.objects.get(pk=other["id"])
    hospital = str(first.hospital_id)
    common = dict(hospital_id=hospital, maker=maker, reviewer=reviewer, reason="Synthetic review",
                  decision="approved", decided_at=timezone.now())
    day = first.billing_date.isoformat()
    package = BillingRelease.objects.create(**common, kind="package", reference="split", payload={
        "code": "SPLIT", "version": "1", "name": "Synthetic", "eligibility": "fixture", "exclusions": "",
        "currency": first.currency, "invoice_type": first.invoice_type, "payer": "SELF_PAY",
        "from": day, "until": day, "price": "1500.00",
        "services": [{"service": service.service_code, "quantity": "4.000", "price": "1500.00"}]})
    slices = {str(inv.pk): [{"service": service.service_code, "quantity": "2.000", "price": amount}]
              for inv, amount in ((first, "700.00"), (second, "800.00"))}
    plan = dict(episode=str(first.encounter_id), patient=str(first.patient_id), approval="synthetic",
                government=False, package="split", approved=True, eligible=True, entitlement="pair", slices=slices)
    settings.BILLING_POLICY = {**settings.BILLING_POLICY, hospital: {
        **settings.BILLING_POLICY[hospital], "enrollments": {"one": plan, "two": plan}}}
    invalid = str(uuid4())
    slices[invalid] = slices.pop(str(second.pk))
    with pytest.raises(ValidationError):
        allocated_services(first, package, "one")
    slices[str(second.pk)] = slices.pop(invalid)
    slices[str(second.pk)][0]["price"] = "800.01"
    with pytest.raises(ValidationError, match="reconcile"):
        allocated_services(first, package, "one")
    slices[str(second.pk)][0]["price"] = "800.00"
    for inv, ref in ((first, "one"), (second, "two")):
        if ref == "two":
            slices[str(first.pk)][0]["price"] = "699.00"
            slices[str(second.pk)][0]["price"] = "801.00"
            with pytest.raises(ValidationError, match="conflicts"):
                enrollment(inv, package, ref)
            slices[str(first.pk)][0]["price"] = "700.00"
            slices[str(second.pk)][0]["price"] = "800.00"
        price = slices[str(inv.pk)][0]["price"]
        proof = enrollment(inv, package, ref)
        BillingRelease.objects.create(**common, kind="enrollment", reference=ref, payload={
            **proof, "package": "split", "invoice_id": str(inv.pk), "patient_id": str(inv.patient_id),
            "price": price})
        url = f"/api/v1/billing/invoices/{inv.pk}/finalize/"
        revision = _pricing(client, inv.pk)
        for _ in range(2):
            response = client.post(url, revision, format="json", HTTP_IDEMPOTENCY_KEY="split-"+ref)
            assert response.status_code == 200, response.content
        inv.refresh_from_db()
        assert inv.net_amount == Decimal(price)
    assert PackageUse.objects.filter(hospital_id=hospital, entitlement__startswith="slice:").count() == 2
    assert first.net_amount + second.net_amount == Decimal("1500.00")
    return [first.invoice_number, second.invoice_number]


def test_multi_component_credit_and_debit_reversal_limits(draft, settings):
    from types import SimpleNamespace

    from apps.payments.models import InvoiceBalanceEntry

    from .entries import emit_balance_entry
    from .note_tax import allocation

    _, invoice, _, maker, reviewer, _ = draft
    line = str(invoice.items.get().pk)
    hospital = str(invoice.hospital_id)
    invoice.pricing_snapshot = {"lines": {line: {
        "net": "103.00", "tax": "3.00", "components": {"A": "1.00", "B": "2.00"},
        "policy_id": "synthetic", "treatment": "taxable",
    }}}
    settings.BILLING_NOTE_ALLOCATIONS = {hospital: {}}

    def correction(kind, ref, a, b):
        settings.BILLING_NOTE_ALLOCATIONS[hospital][ref] = {
            "approved": True, "approval_reference": "fixture", "invoice_id": str(invoice.pk),
            "kind": kind, "currency": invoice.currency, "particulars": {"change": "synthetic"},
            "evidence": "fixture", "cause": "tax", "tax_review": "review",
            "line_id": line, "policy_id": "synthetic", "base": "0.00", "components": {"A": a, "B": b},
        }
        row = InvoiceBalanceEntry(invoice=invoice, hospital_id=hospital, maker=maker, reviewer=reviewer,
                                  decision="approved", decided_at=timezone.now(), reference=ref,
                                  kind=kind, amount=Decimal(a) + Decimal(b), reason="synthetic")
        proof = allocation(invoice, row)
        row.save()
        emit_balance_entry(invoice, row, invoice.balance_due, proof)
        return row

    with pytest.raises(ValidationError, match="remaining"):
        correction("credit", "over", "1.01", "0.00")
    debit = correction("debit", "add", "0.50", "0.00")
    correction("credit", "take", "1.25", "0.75")
    with pytest.raises(ValidationError, match="remaining"):
        allocation(invoice, SimpleNamespace(kind="reversal", original=debit, original_id=debit.pk,
                                           amount=debit.amount))
    with pytest.raises(ValidationError, match="remaining"):
        correction("credit", "excess", "0.26", "0.00")
    assert invoice.balance_entries.count() == 2


def test_package_replacement_requires_finance_receipt_and_blocks_reversal(draft, settings):
    exercise_replacement(draft, settings)


def exercise_replacement(draft, settings):
    from rest_framework.test import APIRequestFactory

    from apps.finance.billing_intake import decide, digest

    from .models import PackageUse
    from .packages import enrollment

    exercise_adjustments(draft, settings, cancel_units=True)
    client, first, service, maker, reviewer, checker = draft
    hospital = str(first.hospital_id)
    _, _, other = _create_charge_and_draft(client, patient_id=first.patient_id, encounter_id=first.encounter_id)
    second = Invoice.objects.get(pk=other["id"])
    policy = settings.BILLING_POLICY[hospital]["enrollments"]
    policy["new"] = {**policy["enr"], "restore_from": "credit", "replacement": {
        "service": service.service_code, "quantity": "2.000", "price": "750.00"}}
    package = BillingRelease.objects.get(hospital_id=hospital, reference="pkg")
    with pytest.raises(ValidationError, match="Finance"):
        enrollment(second, package, "new")
    credit = first.balance_entries.get(kind="credit")
    event = IntegrationOutbox.objects.get(aggregate_id=credit.pk)
    request = APIRequestFactory().post("/")
    request.user = User.objects.get(username="demo.admin")
    request.data = {"event": str(event.event_id), "digest": digest(event),
                    "decision": "processed", "reason": "Synthetic independent receipt"}
    assert decide(first.hospital_id, request)["status"] == "processed"
    proof = enrollment(second, package, "new")
    BillingRelease.objects.create(hospital_id=hospital, maker=maker, reviewer=reviewer, decision="approved",
        reason="synthetic", decided_at=timezone.now(), kind="enrollment", reference="new", payload={
            **proof, "package": "pkg", "invoice_id": str(second.pk), "patient_id": str(second.patient_id),
            "price": "750.00", "currency": second.currency})
    path = f"/api/v1/billing/invoices/{second.pk}/finalize/"
    revision = _pricing(client, second.pk)
    for _ in range(2):
        result = client.post(path, revision, format="json", HTTP_IDEMPOTENCY_KEY="replacement-retry")
        assert result.status_code == 200, result.content
    second.refresh_from_db()
    assert second.net_amount == Decimal("750.00")
    assert PackageUse.objects.filter(invoice=second, entitlement="restored:" + str(event.event_id)).count() == 1
    with pytest.raises(ValidationError, match="already consumed"):
        enrollment(second, package, "new")
    url = f"/api/v1/billing/invoices/{first.pk}/entries/"
    attempt = client.post(url, {"kind": "reversal", "reference": "undo", "original": str(credit.pk),
                                "reason": "synthetic"}, format="json")
    assert attempt.status_code == 200, attempt.content
    path = url + attempt.json()["data"]["id"] + "/decision/"
    denied = checker.post(path, {"decision": "approved", "reason": "synthetic"}, format="json")
    assert denied.status_code == 400 and b"replacement entitlement" in denied.content
    return second.invoice_number


def exercise_payer_correction(env, settings, claim, source):
    from apps.insurance.contracts import (
        invoice_liability,
        reconcile_invoice_settlement_balance,
    )
    from apps.payments.models import InvoiceBalanceEntry

    from .entries import emit_balance_entry
    from .note_tax import allocation

    insurance = source == "FR-INS"
    module = "insurance" if insurance else "government-schemes"
    field = "insurer_receivable_outstanding" if insurance else "scheme_receivable_outstanding"
    invoice = claim.invoice
    before = invoice_liability(invoice, invoice.balance_due)
    assert not before["allocation_review"]
    line = str(uuid4())
    # Synthetic original component evidence in memory. Persist only the note and its event.
    invoice.pricing_snapshot = {"lines": {line: {
        "net": str(invoice.net_amount), "tax": "3.00", "components": {"A": "1.00", "B": "2.00"},
        "policy_id": "synthetic", "treatment": "taxable",
    }}}
    payer = {"source": source, "claim": str(claim.pk), "authorization": "synthetic",
             "version": claim.version + 1}
    settings.BILLING_NOTE_ALLOCATIONS = {str(invoice.hospital_id): {"payer-credit": {
        "approved": True, "approval_reference": "fixture", "invoice_id": str(invoice.pk),
        "kind": "credit", "currency": invoice.currency, "particulars": {"change": "synthetic"},
        "evidence": "fixture", "cause": "tax", "tax_review": "synthetic", "payer": payer,
        "line_id": line, "policy_id": "synthetic", "base": "0.00", "components": {"A": "0.50", "B": "1.00"},
    }}}
    common = dict(invoice=invoice, hospital_id=invoice.hospital_id, maker=env["ins_user" if insurance else "gov_user"],
                  reviewer=env["fin_user"], decision="approved", decided_at=timezone.now(),
                  amount=Decimal("1.50"), reason="synthetic")
    credit = InvoiceBalanceEntry(**common, kind="credit", reference="payer-credit")
    with pytest.raises(ValidationError):
        allocation(invoice, credit)
    payer["version"] = claim.version
    rules = settings.BILLING_NOTE_ALLOCATIONS[str(invoice.hospital_id)]
    for invalid in [{}, {**payer, "authorization": " "}, {**payer, "version": True}]:
        rules["payer-credit"]["payer"] = invalid
        with pytest.raises(ValidationError):
            allocation(invoice, credit)
    rules["payer-credit"]["payer"] = payer
    rules["payer-debit"] = {**rules["payer-credit"], "kind": "debit"}
    debit = InvoiceBalanceEntry(**common, kind="debit", reference="payer-debit")
    with pytest.raises(ValidationError):
        allocation(invoice, debit)
    for row, expected in [(credit, claim.receivable_amount - credit.amount),
                          (debit, claim.receivable_amount),
                          (InvoiceBalanceEntry(**common, kind="reversal", original=debit, reference="undo-debit"),
                           claim.receivable_amount - credit.amount),
                          (InvoiceBalanceEntry(**common, kind="reversal", original=credit, reference="undo"),
                           claim.receivable_amount)]:
        previous = invoice.balance_due
        evidence = allocation(invoice, row)
        row.save()
        reconcile_invoice_settlement_balance(invoice=invoice)
        emit_balance_entry(invoice, row, previous, evidence)
        split = invoice_liability(invoice, invoice.balance_due)
        assert split["patient_due"] == before["patient_due"]
        assert Decimal(split["payer_due"]) == expected
        response = env["bil_client"].get(f"/api/v1/{module}/claims/{claim.pk}/reconcile/")
        assert response.status_code == 200, response.content
        assert Decimal(response.json()["data"][field]) == expected
        endpoint = "/api/v1/insurance/reports/claims/" if insurance else "/api/v1/government-schemes/utilization/"
        report = env["fin_client"].get(endpoint)
        assert report.status_code == 200, report.content
        data = report.json()["data"]
        if insurance:
            assert Decimal(data["receivable_amount"]) == expected
            for key in ["by_insurer", "by_tpa"]:
                assert sum(Decimal(group["outstanding"]) for group in data[key]) == expected
            assert sum(Decimal(group["receivable_amount"]) for group in data["by_status"]) == expected
        else:
            assert sum(Decimal(group["total_receivable_outstanding"]) for group in data) == expected
