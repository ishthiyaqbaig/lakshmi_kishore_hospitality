"""Synthetic configuration only. These fixtures confer no runtime authority."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import DatabaseError, close_old_connections, connections, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import HospitalProfile
from apps.iam.models import User
from apps.procurement.models import Supplier

from .models import (
    FinancePolicyEvent,
    FinancePolicyProposal,
    FinanceTaxSnapshot,
    PayableInvoice,
)
from .tax_engine import calculate
from .tests import _finance_dashboard_api_client, _synthetic_policy_release, ledger  # noqa: F401

BASE = "/api/v1/finance/"
POL = BASE + "policy-proposals/"
REG = BASE + "tax-register/"


def synthetic(hospital, users, invoice):
    day = timezone.localdate().isoformat()
    roles = ["policy_review", "policy_review", "policy_legal", "policy_owner"]
    grants = {
        str(u.pk): {
            "tax": {
                role: {"from": day, "until": day, "reference": "TEST"}
                for role in [roles[i], "policy_activation"]
            }
        }
        for i, u in enumerate(users)
    }
    data = {
        "approved": True,
        "contract": "TEST-1",
        "system": invoice.source_system,
        "reference": invoice.source_reference,
        "invoice": invoice.invoice_number,
        "category": "X",
        "jurisdiction": "Y",
        "amount": "100",
        "discount": "5",
        "adjustment": "5",
    }
    return {str(hospital.pk): grants}, {
        str(hospital.pk): {"ap": {str(invoice.pk): data}, "credit": {}}
    }


def terms():
    return {
        "category": "X",
        "jurisdiction": "Y",
        "calculation_reference": "TEST",
        "basis": "exclusive",
        "rules": {
            "source": "ap",
            "currency": "INR",
            "contract": "TEST-1",
            "treatment": "taxable",
            "components": {"A": "3", "B": "4"},
            "rounding": "half_up",
            "withholding": {
                "kind": "TDS",
                "rate": "2",
                "threshold": "100",
                "base": "net",
            },
        },
    }


@pytest.mark.parametrize(
    "kind", ["exempt", "nil-rated", "non-GST", "reverse-charge", "taxable"]
)
def test_treatment(kind):
    t = terms()
    t["rules"]["treatment"] = kind
    if kind not in ("taxable", "reverse-charge"):
        t["rules"]["components"] = {}
    r = calculate(t, "105", "10", "5")
    assert r["gross"] == ("107.00" if kind == "taxable" else "100.00")
    assert r["withheld"] == "2.00"
    assert r["gst"] == ("7.00" if t["rules"]["components"] else "0.00")


@pytest.mark.parametrize("bad", ["NaN", "-1", 0.1, "0", None, "1e7"])
def test_invalid_component(bad):
    t = terms()
    t["rules"]["components"]["A"] = bad
    with pytest.raises(ValidationError):
        calculate(t, "107", "0", "0")


def test_inclusive():
    t = terms()
    t["basis"] = "inclusive"
    assert calculate(t, "107", "0", "0")["net"] == "100.00"
    assert calculate(t, "1.01", "0", "0")["withheld"] == "0.00"
    with pytest.raises(ValidationError):
        calculate(t, "1", "2", "0")


@pytest.fixture
def setup(ledger, settings):  # noqa: F811
    h = ledger.hospital
    day = timezone.localdate()
    users = [ledger.actor, ledger.reviewer] + [
        User.objects.create_user(
            "synthetic" + str(i),
            "Test-only!",
            identity_type="staff",
            account_state="active",
            is_active=True,
        )
        for i in range(2)
    ]
    permissions = [
        ("finance_policy", "view"),
        ("finance_policy", "configure"),
        ("policy_review", "approve"),
        ("policy_owner", "approve"),
        ("policy_activation", "release"),
        ("policy_legal", "approve"),
        ("tax_register", "view"),
        ("tax_register", "create"),
        ("ap_invoice", "view"),
        ("ar_invoice", "view"),
    ]
    clients = [
        _finance_dashboard_api_client(user=u, hospital=h, extra_permissions=permissions)
        for u in users
    ]
    supplier = Supplier.objects.create(hospital=h, supplier_code="TEST", name="Test")
    invoice = PayableInvoice.objects.create(
        hospital=h,
        supplier=supplier,
        invoice_number="TEST",
        invoice_date=day,
        due_date=day,
        amount=Decimal("107"),
        status="approved",
    )
    settings.FINANCE_POLICY_AUTHORITIES, settings.FINANCE_TAX_SOURCES = synthetic(
        h, users, invoice
    )
    proposal = {
        "kind": "tax",
        "name": "Synthetic",
        "terms": terms(),
        "effective_from": day.isoformat(),
        "owner_reference": "TEST", "change_reason": "Synthetic coverage", "evidence_reference": "fixture",
    }
    payload = {"source_type": "ap", "source_id": str(invoice.pk)}
    return clients, proposal, payload, h


def draft(clients, p):
    r = clients[0].post(POL, p, format="json")
    assert r.status_code == 201, r.data
    url = POL + r.data["data"]["id"] + "/decisions/"

    def act(i, action, status=200):
        r = clients[i].post(
            url, {"action": action, "reason": "Synthetic"}, format="json"
        )
        assert r.status_code == status, r.data

    return act


def activate(c, p, expected=200):
    act = draft(c, p)
    for i, step in [(0, "submit"), (1, "review"), (2, "legal"), (3, "approve")]:
        act(i, step)
    act(1, "activate", expected)


@pytest.mark.django_db
def test_lifecycle(setup, settings):
    c, p, payload, h = setup
    act = draft(c, p)
    proposal = FinancePolicyProposal.objects.get(hospital=h)
    with pytest.raises(DatabaseError), transaction.atomic():
        FinancePolicyEvent.objects.create(
            proposal=proposal,
            created_by_id=proposal.created_by_id,
            action="activate",
            state="ACTIVE",
            reason="Test",
            authority="Test",
            sequence=1,
        )
    act(0, "submit")
    act(0, "review", 403)
    act(3, "review", 403)
    act(1, "review")
    act(3, "approve", 400)
    act(2, "legal")
    act(2, "legal", 400)
    act(3, "approve")
    act(3, "activate", 403)
    act(1, "activate")
    act(1, "activate", 400)
    history = FinancePolicyEvent.objects.filter(proposal__hospital=h)
    assert history.count() == 5
    activate(c, {**p, "name": "Overlapping"}, 400)
    activate(c, p)
    assert history.filter(action="supersede").count() == 1
    act = draft(c, p)
    act(0, "submit")
    act(1, "reject")
    act(0, "submit", 400)
    draft(c, p)(0, "withdraw")
    old = (timezone.localdate() - timedelta(days=1)).isoformat()
    act = draft(c, {**p, "effective_from": old, "effective_until": old})
    act(0, "submit", 400)
    act(1, "expire")
    activate(
        c,
        {**p, "effective_from": (timezone.localdate() + timedelta(days=1)).isoformat()},
        400,
    )
    for rows in (history, FinancePolicyProposal.objects.filter(hospital=h)):
        with pytest.raises(DatabaseError), transaction.atomic():
            rows.update(is_active=False)


@pytest.mark.django_db
def test_clarification_and_revocation_preserve_policy_history(setup):
    clients, policy, _, hospital = setup
    decide = draft(clients, policy)
    decide(0, "submit")
    decide(1, "review")
    decide(0, "clarify", 403)
    decide(1, "clarify")
    decide(3, "approve", 400)
    activate(clients, policy)
    proposal = FinancePolicyProposal.objects.filter(hospital=hospital).latest("version")
    path = BASE + f"policy-proposals/{proposal.pk}/decisions/"
    payload = {"action": "revoke", "reason": "Synthetic policy withdrawal"}
    assert clients[0].post(path, payload, format="json").status_code == 403
    assert clients[1].post(path, payload, format="json").status_code == 200
    assert proposal.events.get(action="revoke").state == "REVOKED"
    assert proposal.events.filter(action="approve").exists()


@pytest.mark.django_db
def test_stale_policy_cannot_be_approved(setup):
    clients, policy, _, _ = setup
    older = draft(clients, policy)
    older(0, "submit")
    older(1, "review")
    older(2, "legal")
    draft(clients, policy)(0, "submit")
    older(3, "approve", 400)


@pytest.mark.django_db
def test_policy_review_assignment(setup):
    clients, policy, _, hospital = setup
    decide = draft(clients, policy)
    decide(0, "submit")
    proposal = FinancePolicyProposal.objects.get(hospital=hospital)
    path = POL + f"{proposal.pk}/decisions/"
    payload = {"action": "assign_review", "reason": "Synthetic assignment"}
    unauthorized = User.objects.get(username="synthetic0")
    reviewer = User.objects.get(username="finance-reviewer")
    assert clients[0].post(path, {**payload, "reviewer_id": str(unauthorized.pk)}, format="json").status_code == 403
    assert clients[0].post(path, {**payload, "reviewer_id": str(reviewer.pk)}, format="json").status_code == 200
    assert proposal.events.get(action="assign_review").authority == str(reviewer.pk)
    decide(1, "review")
    assert clients[0].post(path, {**payload, "reviewer_id": str(reviewer.pk)}, format="json").status_code == 400


@pytest.mark.django_db
def test_delegation_is_limited_by_the_released_principal_authority(ledger, settings):  # noqa: F811
    from rest_framework.exceptions import PermissionDenied

    from .policy_bindings import approval_evidence, approval_limit

    hospital, principal, delegate = ledger.hospital, ledger.actor, ledger.reviewer
    today = timezone.localdate()
    terms = {
        "stage": "financial_adjustment", "role_reference": "TEST",
        "limit_reference": "TEST", "delegation": str(delegate.pk),
        "escalation": "none",
    }
    policy = _synthetic_policy_release(hospital, "approval", terms)
    key = str(policy.pk)
    base = {"approved": True, "terms": terms, "from": today.isoformat(), "until": today.isoformat()}
    parent = {**base, "maximum": "50.00"}
    settings.FINANCE_LIMIT_AUTHORITIES = {str(hospital.pk): {
        str(principal.pk): {key: parent},
        str(delegate.pk): {key: {**base, "maximum": "100.00", "delegated_by": str(principal.pk)}},
    }}
    args = (hospital.pk, delegate.pk, "financial_adjustment")
    approved = approval_limit(*args, Decimal("50.00"), today)
    assert approved == policy
    assert approval_evidence(approved) == {
        "approval_policy_id": str(policy.pk),
        "approval_policy_version": policy.version,
        "approval_authority_user_id": str(delegate.pk),
        "approval_delegated_by_user_id": str(principal.pk),
    }
    with pytest.raises(PermissionDenied):
        approval_limit(*args, Decimal("50.01"), today)
    parent["approved"] = False
    with pytest.raises(PermissionDenied):
        approval_limit(*args, Decimal("10.00"), today)


@pytest.mark.django_db
def test_register(setup, settings):
    c, p, payload, h = setup
    client = c[0]

    def register(data):
        return client.post(REG, data, format="json")

    assert register(payload).status_code == 400
    activate(c, p)
    other = HospitalProfile.objects.create(hospital_name="Other", hospital_code="OTHER")
    foreign = _finance_dashboard_api_client(
        user=User.objects.get(username="finance-test"),
        hospital=other,
        extra_permissions=[
            ("tax_register", "create"),
            ("tax_register", "view"),
            ("ap_invoice", "view"),
            ("finance_policy", "view"),
        ],
    )
    assert foreign.post(REG, payload, format="json").status_code == 404
    assert foreign.get(POL).data["data"] == []
    assert register({**payload, "rate": "0"}).status_code == 400
    assert register(payload).status_code == 201
    snap = FinanceTaxSnapshot.objects.get(hospital=h)
    assert snap.result["payable"] == "105.00"
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceTaxSnapshot.objects.create(
            hospital=other,
            proposal=snap.proposal,
            source_type="ap",
            source_id=uuid4(),
            source_date=snap.source_date,
            inputs={},
            result={},
            created_by_id=snap.created_by_id,
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceTaxSnapshot.objects.filter(pk=snap.pk).update(result={})
    p["terms"]["rules"]["components"]["A"] = "9"
    activate(c, p)
    assert register(payload).status_code == 200
    assert FinanceTaxSnapshot.objects.get(hospital=h).proposal.version == 1
    credit = {"source_type": "credit", "source_id": str(uuid4())}
    settings.FINANCE_TAX_SOURCES[str(h.pk)]["credit"][credit["source_id"]] = {
        "contract": "TEST",
        "approved": True,
        "original": str(snap.pk),
        "amount": "107.00",
        "currency": "INR",
        "date": timezone.localdate().isoformat(),
    }
    assert register(credit).status_code == 201
    report = client.get(REG).data["data"]
    assert report["totals"]["INR"]["gst"] == "0.00" and len(report["exceptions"]) == 1
    assert {r["gl"] for r in report["register"]} == {"UNPOSTED", "CREDIT_GL_UNVERIFIED"}
    assert foreign.get(REG).data["data"]["register"] == []
    PayableInvoice.objects.filter(pk=payload["source_id"]).update(amount=1)
    assert any(
        r["source_check"] == "MISMATCH"
        for r in client.get(REG).data["data"]["register"]
    )


@pytest.mark.django_db(transaction=True)
def test_simultaneous_registration(setup):
    c, p, payload, h = setup
    activate(c, p)

    def run(client):
        close_old_connections()
        try:
            return client.post(REG, payload, format="json").status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, c[:2])) == [200, 201]
    assert FinanceTaxSnapshot.objects.filter(hospital=h).count() == 1


def test_component_reconciliation():
    from types import SimpleNamespace

    from .tax_register import component_check

    lines = [
        SimpleNamespace(account_id=i, debit=Decimal(i), credit=Decimal(0))
        for i in [2, 3, 4]
    ]
    bindings = {
        "gst.A": {"account": "3", "side": "debit"},
        "gst.B": {"account": "4", "side": "debit"},
        "withheld": {"account": "2", "side": "debit"},
    }
    result = calculate(terms(), "100", "0", "0")
    assert component_check(lines, result, None) == "GROSS_MATCH_ONLY"
    assert component_check(lines, result, bindings) == "COMPONENTS_MATCH"
    lines[1].debit += 1
    assert component_check(lines, result, bindings) == "COMPONENT_MISMATCH"
    bindings.pop("gst.A")
    assert component_check(lines, result, bindings) == "MAPPING_INCOMPLETE"


@pytest.mark.django_db
def test_billing_source_and_date_filters(setup, settings):
    from apps.billing.models import Invoice

    from .models import DebtorAccount, ReceivableInvoice

    c, p, payload, h = setup
    day = timezone.localdate()
    invoice = Invoice.objects.create(
        hospital=h,
        invoice_number="SYN-BILL",
        patient_id=uuid4(),
        gross_amount=100,
        net_amount=107,
        tax_amount=7,
        status="final",
    )
    ar = ReceivableInvoice.objects.create(
        hospital=h,
        debtor=DebtorAccount.objects.create(hospital=h, code="X", name="Test"),
        invoice_number="SYN-AR",
        invoice_date=day,
        due_date=day,
        amount=107,
        status="approved",
        source_system="FR-BIL",
        source_reference=str(invoice.pk),
    )
    p["terms"]["rules"]["source"] = "ar"
    activate(c, p)
    obj = {"source_type": "ar", "source_id": str(ar.pk)}
    assert c[0].post(REG, obj, format="json").status_code == 400
    sources = settings.FINANCE_TAX_SOURCES[str(h.pk)]
    sources["ar"] = {
        str(ar.pk): {
            **sources["ap"][payload["source_id"]],
            "system": "FR-BIL",
            "reference": str(invoice.pk),
            "invoice": ar.invoice_number,
        }
    }
    assert c[0].post(REG, obj, format="json").status_code == 201
    ar.pk = uuid4()
    ar.invoice_number = "SYN-AR-SECOND"
    ar.save(force_insert=True)
    sources["ar"][str(ar.pk)] = {
        **sources["ar"][obj["source_id"]],
        "invoice": ar.invoice_number,
    }
    assert (
        c[0].post(REG, {**obj, "source_id": str(ar.pk)}, format="json").status_code
        == 400
    )
    assert c[0].get(REG, {"to": day - timedelta(days=1)}).data["data"]["register"] == []
    Invoice.objects.filter(pk=invoice.pk).update(tax_amount=0)
    assert c[0].get(REG).data["data"]["register"][0]["source_check"] == "MISMATCH"


@pytest.mark.django_db
def test_expired_authority_and_cross_hospital_decision(setup, settings):
    c, p, _, h = setup
    act = draft(c, p)
    act(0, "submit")
    for user in settings.FINANCE_POLICY_AUTHORITIES[str(h.pk)].values():
        for role in user["tax"].values():
            role["until"] = (timezone.localdate() - timedelta(days=1)).isoformat()
    act(1, "review", 403)
    other = HospitalProfile.objects.create(hospital_name="Other", hospital_code="OTHER")
    foreign = _finance_dashboard_api_client(
        user=User.objects.get(username="finance-test"),
        hospital=other,
        extra_permissions=[("finance_policy", "view"), ("policy_review", "approve")],
    )
    url = POL + str(FinancePolicyProposal.objects.get(hospital=h).pk) + "/decisions/"
    assert (
        foreign.post(
            url, {"action": "review", "reason": "Test"}, format="json"
        ).status_code
        == 404
    )
    assert FinancePolicyEvent.objects.filter(proposal__hospital=h).count() == 1


@pytest.mark.django_db
def test_procurement_tax_and_acknowledged_gl(setup, settings):
    from apps.administration.models import SystemConfiguration
    from apps.procurement.models import (
        AccountsPayableHandoff,
        PurchaseOrder,
        SupplierInvoice,
    )

    from .models import FinanceAccount, FinancePostingMapping, FinancialPeriod

    c, p, payload, h = setup
    actor = User.objects.get(username="finance-test")
    ap = PayableInvoice.objects.get(pk=payload["source_id"])
    order = PurchaseOrder.objects.create(supplier=ap.supplier, created_by=actor)
    inv = SupplierInvoice.objects.create(
        hospital=h,
        supplier=ap.supplier,
        purchase_order=order,
        invoice_number=ap.invoice_number,
        invoice_date=ap.invoice_date,
        submitted_amount=110,
        ap_handoff_status="pending_finance_integration",
        match_status="exact_match",
        recorded_by=actor,
    )
    handoff = AccountsPayableHandoff.objects.create(
        hospital=h,
        supplier=ap.supplier,
        purchase_order=order,
        supplier_invoice=inv,
        handoff_number="SYN-TAX",
        initiated_by=actor,
        gross_invoice_amount=110,
        return_credit_amount=3,
        net_payable_amount=107,
    )
    ap.source_system = "FR-PRO"
    ap.source_reference = str(handoff.pk)
    ap.created_by_id = actor.pk
    ap.save()
    data = settings.FINANCE_TAX_SOURCES[str(h.pk)]["ap"][str(ap.pk)]
    from .tests import _synthetic_posting_mapping

    payable = FinanceAccount.objects.create(hospital=h, code="TEST-PAY", name="Test", account_type="liability")
    splits = [{"component": "ap_invoice", "amount": "98.00"}]
    bindings = {}
    for component, amount in [("gst.A", "3.00"), ("gst.B", "4.00"), ("withheld", "2.00")]:
        account = FinanceAccount.objects.create(hospital=h, code="FIX-" + component, name=component,
                                                account_type="asset")
        _synthetic_posting_mapping(hospital=h, source_system="FR-FIN", component=component,
                                   debit_account=account, credit_account=payable)
        bindings[component] = {"account": str(account.pk), "side": "debit"}
        splits.append({"component": component, "amount": amount})
    data.update(system=ap.source_system, reference=ap.source_reference,
                gl_components=bindings, posting_splits=splits)
    activate(c, p)
    assert c[0].post(REG, payload, format="json").status_code == 201
    if not FinancialPeriod.objects.filter(
        hospital=h, starts_on__lte=ap.invoice_date, ends_on__gte=ap.invoice_date
    ).exists():
        FinancialPeriod.objects.create(
            hospital=h,
            name="Synthetic posting",
            starts_on=ap.invoice_date,
            ends_on=ap.invoice_date + timedelta(days=1),
        )
    SystemConfiguration.objects.create(
        config_key="procurement.approved_finance_contract",
        config_value={"contract_approved": True},
        effective_from=timezone.now(),
    )
    mapping = FinancePostingMapping.objects.create(
        hospital=h,
        source_system="FR-FIN",
        component="ap_invoice",
        debit_account=FinanceAccount.objects.get(hospital=h, code="TEST-CASH"),
        credit_account=payable,
    )
    poster = _finance_dashboard_api_client(
        user=User.objects.get(username="synthetic1"),
        hospital=h,
        extra_permissions=[("ap_invoice", "release"), ("ap_invoice", "view")],
    )
    endpoint = BASE + "subledger/ap/post/"
    posting_payload = {"invoice_id": str(ap.pk)}
    denied = poster.post(endpoint, posting_payload, format="json")
    assert denied.status_code == 400
    assert "mapping" in denied.data["error"]["field_errors"]
    for grants in settings.FINANCE_POLICY_AUTHORITIES[str(h.pk)].values():
        grants["mapping"] = dict(grants["tax"])
    decide = draft(c, {
        "kind": "mapping",
        "name": "Synthetic procurement AP mapping",
        "effective_from": ap.invoice_date.isoformat(),
        "owner_reference": "TEST", "change_reason": "Synthetic coverage", "evidence_reference": "fixture",
        "terms": {
            "source_system": mapping.source_system,
            "component": mapping.component,
            "debit_code": mapping.debit_account.code,
            "credit_code": mapping.credit_account.code,
        },
    })
    for actor, action in [(0, "submit"), (1, "review"), (3, "approve"), (1, "activate")]:
        decide(actor, action)
    posted = poster.post(
        endpoint, posting_payload, format="json"
    )
    assert posted.status_code == 200, posted.data
    handoff.refresh_from_db()
    assert handoff.status == "posted"
    assert c[0].get(REG).data["data"]["register"][0]["gl"] == "COMPONENTS_MATCH"
    AccountsPayableHandoff.objects.filter(pk=handoff.pk).update(return_credit_amount=4)
    assert c[0].get(REG).data["data"]["register"][0]["source_check"] == "MISMATCH"


@pytest.mark.django_db
@pytest.mark.parametrize("code", [f"POL-{n:03}" for n in range(1, 11)])
def test_register_separation_and_history(setup, settings, code):
    clients, _, _, hospital = setup
    url = BASE + "policy-register/"
    initial = clients[0].get(url).data["data"]
    assert len(initial) == 10 and all(r["latest"] == "PENDING" and not r["active"] for r in initial)
    for grants in settings.FINANCE_POLICY_AUTHORITIES[str(hospital.pk)].values():
        grants[code] = dict(grants["tax"])
    proposal = {"kind": "register", "name": code, "owner_reference": "isolated fixture",
                "effective_from": timezone.localdate().isoformat(),
                "terms": {"document_reference": "fixture", "change_reason": "exercise workflow",
                          "evidence_reference": "test only", "document_sha256": "1" * 64}}
    act = draft(clients, proposal)
    act(0, "submit")
    act(0, "approve", 403)
    act(1, "review")
    if code == "POL-009":
        act(3, "approve", 400)
        act(2, "legal")
    act(3, "approve")
    act(3, "activate", 403)
    act(1, "activate")
    assert [r["code"] for r in clients[0].get(url).data["data"] if r["active"]] == [code]
    act(1, "suspend")
    act(1, "retire")
    assert not any(r["active"] for r in clients[0].get(url).data["data"])
    second = draft(clients, proposal)
    second(0, "submit")
    second(1, "reject")
    rows = clients[0].get(POL).data["data"]
    assert [(r["version"], r["lifecycle"]) for r in rows] == [(2, "REJECTED"), (1, "RETIRED")]
    assert rows[1]["proposal_evidence"]["evidence_reference"] == "test only"


@pytest.mark.django_db
def test_reconciliation_evidence_without_clearance(setup, ledger):  # noqa: F811
    clients, _, _, h = setup
    url = BASE + "reports/reconciliation-exceptions/?integrations=1&full=1"
    assert clients[0].get(url).status_code == 403
    client = _finance_dashboard_api_client(user=ledger.reviewer, hospital=h, extra_permissions=[
        ("journal_entry", "view"), ("journal_entry", "release"), ("ap_invoice", "view"), ("ar_invoice", "view")])
    response = client.get(url)
    assert response.status_code == 200, response.data
    row = next(r for r in response.data["data"] if r.get("side") == "AP")
    assert "Missing posting" in row["categories"] and row["classification"] == "Exception"
    payload = {"revision": row["revision"], "reason": "missing source", "evidence": "test"}
    assert client.post(url, payload, format="json").status_code == 200
    assert client.post(url, payload, format="json").data["data"]["status"] == "already recorded"
    again = next(r for r in client.get(url).data["data"] if r.get("side") == "AP")
    assert len(again["reviews"]) == 1 and again["classification"] == "Exception"
    assert not PayableInvoice.objects.get(hospital=h).journal_entry_id


@pytest.mark.parametrize(("finding", "expected"), [
    ({"status": "Matched", "error": "failed"}, "Failed"),
    ({"status": "Matched", "acknowledged": False}, "Pending"),
    ({"status": "Matched", "difference": "1.00"}, "Exception"),
    ({"status": "Matched", "unresolved": ["event"]}, "Exception"),
    ({"status": "Unlinked"}, "Exception"),
    ({"status": "Conflict", "delivery": "dead"}, "Failed"),
    ({"status": "Matched"}, "Matched"),
])
def test_reconciliation_does_not_clear_outstanding_evidence(finding, expected):
    from .source_register import classify

    assert classify(finding)[0] == expected
