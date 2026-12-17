import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.db import DatabaseError, close_old_connections, connections, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.test import APIClient, APIRequestFactory

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from apps.integration.models import IntegrationInbox, IntegrationOutbox, OutboxStatus
from apps.payroll.models import (
    AccountingBatchStatus,
    PayrollAccountingBatch,
    PayrollPeriod,
    PayrollRun,
    PayrollRunStatus,
)
from apps.procurement.models import Supplier

from .models import (
    AccountType,
    DebtorAccount,
    FinanceAccount,
    FinancePostingMapping,
    FinanceVoucher,
    FinanceVoucherStatus,
    FinancialPeriod,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerStatus,
)
from .services import (
    consume_settlement_outbox,
    create_finance_voucher,
    create_journal_entry,
    post_finance_voucher,
    post_journal_entry,
    post_payroll_accounting_batch,
    reverse_journal_entry,
    update_draft_journal_entry,
)
from .views import FinanceSubledgerView, GeneralLedgerView


@pytest.fixture
def ledger():
    hospital = HospitalProfile.objects.create(
        hospital_code="FIN-T", hospital_name="Finance test hospital"
    )
    actor = User.objects.create_user(
        "finance-test",
        "StrongPass123!",
        first_name="Finance",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    period = FinancialPeriod.objects.create(
        hospital=hospital,
        name="Explicit test period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    department = Department.objects.create(
        hospital=hospital,
        code="FIN-TEST-DEPT",
        name="Finance test scope",
        is_clinical=False,
    )
    cash = FinanceAccount.objects.create(
        hospital=hospital,
        code="TEST-CASH",
        name="Test Cash",
        account_type=AccountType.ASSET,
    )
    revenue = FinanceAccount.objects.create(
        hospital=hospital,
        code="TEST-REV",
        name="Test Revenue",
        account_type=AccountType.REVENUE,
    )
    return SimpleNamespace(
        hospital=hospital,
        department=department,
        actor=actor,
        period=period,
        cash=cash,
        revenue=revenue,
    )


@pytest.fixture
def finance_api_client(ledger):
    now = timezone.now()
    role = Role.objects.create(code="FIN-API-TEST", name="Finance API test role")
    workspace, _ = Workspace.objects.get_or_create(
        slug="finance",
        defaults={
            "portal_index": 16,
            "name": "Finance",
            "is_enabled": True,
        },
    )
    for resource, action in (
        ("account", "view"),
        ("account", "configure"),
        ("period", "view"),
        ("period", "configure"),
        ("journal_entry", "view"),
        ("journal_entry", "create"),
        ("journal_entry", "update"),
        ("journal_entry", "approve"),
        ("voucher", "view"),
        ("voucher", "create"),
        ("report", "view"),
        ("debtor_account", "view"),
        ("debtor_account", "create"),
        ("ar_invoice", "view"),
        ("ar_invoice", "create"),
        ("ar_invoice", "approve"),
        ("ar_invoice", "release"),
        ("ar_invoice", "cancel"),
        ("ap_invoice", "view"),
        ("ap_invoice", "create"),
        ("ap_invoice", "submit"),
        ("ap_invoice", "approve"),
        ("ap_invoice", "reject"),
        ("ap_invoice", "release"),
        ("ap_invoice", "cancel"),
        ("supplier_invoice", "view"),
        ("receipt_allocation", "allocate"),
        ("payment_allocation", "allocate"),
        ("subledger_allocation", "reverse"),
    ):
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-FIN", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role, permission=permission, scope_type=ScopeType.HOSPITAL
        )
    assignment = UserRole.objects.create(
        user=ledger.actor,
        role=role,
        department=ledger.department,
        valid_from=now,
        assigned_by=ledger.actor,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=assignment,
        workspace=workspace,
        valid_from=now,
        approved_by=ledger.actor,
    )
    session = UserSession.objects.create(
        user=ledger.actor,
        session_hash=uuid.uuid4().hex,
        active_grant=grant,
        expires_at=now + timezone.timedelta(hours=1),
    )
    client = APIClient()
    client.force_authenticate(user=ledger.actor, token=session)
    return client


@pytest.fixture
def finance_approver_client(ledger, finance_api_client):
    role = ledger.actor.user_roles.get().role
    user = User.objects.create_user(
        "finance-approver",
        "StrongPass123!",
        first_name="Approver",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    now = timezone.now()
    assignment = UserRole.objects.create(
        user=user,
        role=role,
        department=ledger.department,
        valid_from=now,
        assigned_by=ledger.actor,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=assignment,
        workspace=Workspace.objects.get(slug="finance"),
        valid_from=now,
        approved_by=ledger.actor,
    )
    session = UserSession.objects.create(
        user=user,
        session_hash=uuid.uuid4().hex,
        active_grant=grant,
        expires_at=now + timezone.timedelta(hours=1),
    )
    client = APIClient()
    client.force_authenticate(user=user, token=session)
    return client


@pytest.mark.django_db
def test_journal_posting_balances_audits_and_preserves_posted_entry(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-001",
            "entry_date": date(2026, 4, 1),
            "description": "Synthetic balanced journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "125.00", "credit": "0.00"},
                {"account_id": ledger.revenue.id, "debit": "0.00", "credit": "125.00"},
            ],
        },
    )
    entry = update_draft_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
        data={
            "description": "Corrected synthetic entry",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "125.00"},
                {"account_id": ledger.revenue.id, "credit": "125.00"},
            ],
        },
    )
    assert entry.description == "Corrected synthetic entry"
    posted = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    assert posted.status == JournalEntryStatus.POSTED
    assert posted.total_debit == posted.total_credit == Decimal("125.00")
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_id=entry.id,
        action="finance.journal_entry.posted",
    ).exists()
    with pytest.raises(ValidationError, match="Only draft"):
        update_draft_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
            data={"description": "cannot alter posted entry"},
        )
    with pytest.raises(PermissionError):
        posted.description = "changed"
        posted.save()
    with pytest.raises(PermissionError):
        JournalLine.objects.filter(entry=posted).first().delete()
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=posted.id).update(
            description="bypass model guard"
        )
    line = JournalLine.objects.filter(entry=posted).first()
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(id=line.id).update(description="bypass model guard")


@pytest.mark.django_db
def test_journal_cannot_post_unbalanced_or_outside_hospital(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-002",
            "entry_date": date(2026, 4, 1),
            "description": "Unbalanced",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "125.00"},
                {"account_id": ledger.revenue.id, "credit": "124.00"},
            ],
        },
    )
    with pytest.raises(ValidationError, match="equal positive"):
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
    assert JournalEntry.objects.get(id=entry.id).status == JournalEntryStatus.DRAFT
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-OTHER", hospital_name="Other hospital"
    )
    with pytest.raises(ValidationError, match="not found"):
        post_journal_entry(
            hospital_id=other_hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )


@pytest.mark.django_db
def test_closed_period_rejects_journal_posting_and_preserves_draft(ledger):
    from .models import FinancialPeriodStatus

    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-CLOSED-PERIOD-1",
            "entry_date": date(2026, 5, 1),
            "description": "Synthetic closed-period rejection",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "25.00"},
                {"account_id": ledger.revenue.id, "credit": "25.00"},
            ],
        },
    )
    ledger.period.status = FinancialPeriodStatus.CLOSED
    ledger.period.save(update_fields=["status"])
    with pytest.raises(ValidationError, match="closed period"):
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
    entry.refresh_from_db()
    assert entry.status == JournalEntryStatus.DRAFT


@pytest.mark.django_db
def test_journal_create_rolls_back_when_audit_fails(ledger, monkeypatch):
    def fail_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("apps.finance.services.record_audit_event", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        create_journal_entry(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "period_id": ledger.period.id,
                "entry_number": "FIN-TEST-003",
                "entry_date": date(2026, 4, 1),
                "description": "Rollback",
                "lines": [
                    {"account_id": ledger.cash.id, "debit": "1.00"},
                    {"account_id": ledger.revenue.id, "credit": "1.00"},
                ],
            },
        )
    assert not JournalEntry.objects.filter(entry_number="FIN-TEST-003").exists()
    assert not JournalLine.objects.filter(entry__entry_number="FIN-TEST-003").exists()


@pytest.mark.django_db
def test_journal_post_rolls_back_when_audit_fails(ledger, monkeypatch):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-004",
            "entry_date": date(2026, 4, 1),
            "description": "Post rollback",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "1.00"},
                {"account_id": ledger.revenue.id, "credit": "1.00"},
            ],
        },
    )

    def fail_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("apps.finance.services.record_audit_event", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
    assert JournalEntry.objects.get(id=entry.id).status == JournalEntryStatus.DRAFT


@pytest.mark.django_db
def test_payroll_batch_requires_explicit_account_mapping_and_is_idempotent(ledger):
    # Reused test databases may contain demo hospitals; isolate this transaction so
    # the positive path exercises the documented single-hospital payroll boundary.
    HospitalProfile.objects.exclude(id=ledger.hospital.id).update(is_active=False)
    payroll_period = PayrollPeriod.objects.create(
        code="FIN-PRL-2026-04",
        name="April 2026",
        period_year=2026,
        period_month=4,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
    )
    run = PayrollRun.objects.create(
        run_number="FIN-PRL-RUN-1",
        period=payroll_period,
        status=PayrollRunStatus.APPROVED,
    )
    batch = PayrollAccountingBatch.objects.create(
        batch_reference="FIN-PRL-BATCH-1",
        payroll_run=run,
        journal_lines=[
            {"account_code": "FIN-WAGES", "debit": "100.00", "credit": "0.00"},
            {"account_code": "FIN-PAYABLE", "debit": "0.00", "credit": "100.00"},
        ],
        total_debit=Decimal("100.00"),
        total_credit=Decimal("100.00"),
    )
    with pytest.raises(ValidationError, match="Configure active postable account"):
        post_payroll_accounting_batch(
            hospital_id=ledger.hospital.id,
            batch_id=batch.id,
            actor=ledger.actor,
            request=None,
        )
    assert (
        PayrollAccountingBatch.objects.get(id=batch.id).status
        == AccountingBatchStatus.READY_FOR_POSTING
    )
    assert not JournalEntry.objects.filter(
        source_system="FR-PRL", source_reference=batch.batch_reference
    ).exists()

    FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-WAGES",
        name="Configured wages",
        account_type=AccountType.EXPENSE,
    )
    FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-PAYABLE",
        name="Configured payable",
        account_type=AccountType.LIABILITY,
    )
    entry = post_payroll_accounting_batch(
        hospital_id=ledger.hospital.id,
        batch_id=batch.id,
        actor=ledger.actor,
        request=None,
    )
    retry = post_payroll_accounting_batch(
        hospital_id=ledger.hospital.id,
        batch_id=batch.id,
        actor=ledger.actor,
        request=None,
    )
    assert retry.id == entry.id
    assert (
        JournalEntry.objects.filter(
            source_system="FR-PRL", source_reference=batch.batch_reference
        ).count()
        == 1
    )
    assert (
        PayrollAccountingBatch.objects.get(id=batch.id).status
        == AccountingBatchStatus.POSTED
    )


@pytest.mark.django_db
def test_payroll_batch_uses_hospital_configured_mapping_and_replay_is_single_post(
    ledger,
):
    HospitalProfile.objects.exclude(id=ledger.hospital.id).update(is_active=False)
    payroll_period = PayrollPeriod.objects.create(
        code="FIN-MAP-2026-04",
        name="Mapped April 2026",
        period_year=2026,
        period_month=4,
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
    )
    run = PayrollRun.objects.create(
        run_number="FIN-MAP-RUN",
        period=payroll_period,
        status=PayrollRunStatus.APPROVED,
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="OWNER-EXP",
        name="Configured expense",
        account_type=AccountType.EXPENSE,
    )
    liability = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="OWNER-LIAB",
        name="Configured liability",
        account_type=AccountType.LIABILITY,
    )
    for component in ("gross_expense", "salary_payable"):
        FinancePostingMapping.objects.create(
            hospital=ledger.hospital,
            source_system="FR-PRL",
            component=component,
            debit_account=expense,
            credit_account=liability,
        )
    batch = PayrollAccountingBatch.objects.create(
        batch_reference="FIN-MAP-BATCH",
        payroll_run=run,
        journal_lines=[
            {"mapping_key": "gross_expense", "debit": "125.00", "credit": "0.00"},
            {"mapping_key": "salary_payable", "debit": "0.00", "credit": "125.00"},
        ],
        total_debit=Decimal("125.00"),
        total_credit=Decimal("125.00"),
    )
    entry = post_payroll_accounting_batch(
        hospital_id=ledger.hospital.id,
        batch_id=batch.id,
        actor=ledger.actor,
        request=None,
    )
    replay = post_payroll_accounting_batch(
        hospital_id=ledger.hospital.id,
        batch_id=batch.id,
        actor=ledger.actor,
        request=None,
    )
    assert replay.id == entry.id
    assert (
        JournalEntry.objects.filter(
            hospital=ledger.hospital,
            source_system="FR-PRL",
            source_reference=batch.batch_reference,
        ).count()
        == 1
    )
    assert list(
        entry.lines.order_by("created_at").values_list("account_id", flat=True)
    ) == [expense.id, liability.id]


@pytest.mark.django_db
def test_settlement_outbox_uses_explicit_mapping_and_replay_posts_once(ledger):
    import uuid

    from apps.insurance.models import InsuranceSettlement

    debit = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="INS-CLEARING",
        name="Configured settlement debit",
        account_type=AccountType.ASSET,
    )
    credit = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="INS-RECEIVABLE",
        name="Configured receivable credit",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-INS",
        component="settled_amount",
        debit_account=debit,
        credit_account=credit,
    )
    event_id = uuid.uuid4()
    settlement_id = uuid.uuid4()
    settlement = SimpleNamespace(
        id=settlement_id,
        hospital_id=ledger.hospital.id,
        outbox_event_id=event_id,
        settlement_number="INSSET-SYNTH-1",
        settlement_date=date(2026, 4, 10),
        settled_amount=Decimal("125.00"),
        tds_deducted_amount=Decimal("0.00"),
        disallowed_amount=Decimal("0.00"),
        settled_by_id=ledger.actor.id,
        settled_by=ledger.actor,
        finance_posting_status="pending_fr_fin_posting",
        save=Mock(),
    )
    event = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="ins.claim.settled.v1",
        schema_version=1,
        aggregate_type="InsuranceSettlement",
        aggregate_id=settlement_id,
        payload={
            "event_id": str(event_id),
            "source_module": "FR-INS",
            "settlement_id": str(settlement_id),
        },
        occurred_at=timezone.now(),
        available_at=timezone.now(),
        correlation_id=uuid.uuid4(),
    )
    with patch.object(InsuranceSettlement.objects, "select_for_update") as lock:
        lock.return_value.select_related.return_value.get.return_value = settlement
        assert consume_settlement_outbox(event.id) == "processed"

    event.refresh_from_db()
    assert event.status == OutboxStatus.PUBLISHED
    assert IntegrationInbox.objects.filter(
        consumer_name="FR-FIN", event_id=event_id, status="processed"
    ).exists()
    posted = JournalEntry.objects.get(
        hospital=ledger.hospital,
        source_system="FR-INS",
        source_reference=str(settlement_id),
    )
    assert posted.status == JournalEntryStatus.POSTED
    assert posted.lines.count() == 2
    # Event replay resolves through the canonical posted journal and cannot double-post.
    assert consume_settlement_outbox(event.id) == "idempotent"
    assert (
        JournalEntry.objects.filter(
            hospital=ledger.hospital,
            source_system="FR-INS",
            source_reference=str(settlement_id),
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_finance_api_rejects_unauthenticated_access():
    response = APIClient().get("/api/v1/finance/accounts/")
    assert response.status_code == 401


@pytest.mark.django_db
def test_general_ledger_rejects_period_outside_hospital_scope(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-LEDGER-OTHER", hospital_name="Other ledger hospital"
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Other hospital period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    view = GeneralLedgerView()
    request = view.initialize_request(
        APIRequestFactory().get(
            "/api/v1/finance/ledger/", {"period_id": str(other_period.id)}
        )
    )
    view.hospital_id = Mock(return_value=ledger.hospital.id)

    with pytest.raises(NotFound, match="Financial period was not found"):
        view.get(request, ledger.cash.id)


@pytest.mark.django_db
def test_finance_dashboard_aggregates_posted_journals_and_reports_subledger_zeroes(
    ledger, finance_api_client
):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DASH-001",
            "entry_date": date(2026, 4, 1),
            "description": "Synthetic dashboard test journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "125.00", "credit": "0.00"},
                {"account_id": ledger.revenue.id, "debit": "0.00", "credit": "125.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )

    response = finance_api_client.get("/api/v1/finance/dashboard/")

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["metrics"]["posted_revenue"] == "125.00"
    assert payload["metrics"]["posted_expenses"] == "0.00"
    assert payload["metrics"]["net_income"] == "125.00"
    assert payload["metrics"]["outstanding_receivables"] == "0.00"
    assert payload["metrics"]["outstanding_payables"] == "0.00"
    assert payload["metrics"]["posted_receivable_invoice_gross"] == "0.00"
    assert payload["metrics"]["active_receipt_allocations"] == "0.00"
    assert payload["metrics"]["posted_payable_invoice_gross"] == "0.00"
    assert payload["metrics"]["active_payment_allocations"] == "0.00"
    assert payload["metrics"]["cash_and_bank_balances"] is None
    assert "cash_and_bank_balances" in payload["unavailable_metrics"]
    assert payload["posted_journal_count"] == 1


@pytest.mark.django_db
def test_finance_dashboard_reports_posted_ar_ap_outstanding_after_active_allocations(
    ledger, finance_api_client
):
    ar_control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="DASH-AR",
        name="Dashboard AR control",
        account_type=AccountType.ASSET,
    )
    ap_control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="DASH-AP",
        name="Dashboard AP control",
        account_type=AccountType.LIABILITY,
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="DASH-EXP",
        name="Dashboard expense",
        account_type=AccountType.EXPENSE,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="DASH-D-1", name="Dashboard debtor"
    )
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code="DASH-S-1",
        name="Dashboard supplier",
    )

    def posted_entry(number, debit_account, credit_account, amount):
        entry = create_journal_entry(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "period_id": ledger.period.id,
                "entry_number": number,
                "entry_date": date(2026, 4, 2),
                "description": "Dashboard subledger invoice test",
                "lines": [
                    {"account_id": debit_account.id, "debit": str(amount)},
                    {"account_id": credit_account.id, "credit": str(amount)},
                ],
            },
        )
        return post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )

    ar_entry = posted_entry(
        "DASH-AR-INVOICE-JE", ar_control, ledger.revenue, Decimal("100.00")
    )
    ap_entry = posted_entry(
        "DASH-AP-INVOICE-JE", expense, ap_control, Decimal("80.00")
    )
    ar_invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="DASH-AR-1",
        invoice_date=date(2026, 4, 2),
        due_date=date(2026, 4, 30),
        description="Dashboard AR invoice",
        amount=Decimal("100.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=ar_entry,
    )
    ap_invoice = PayableInvoice.objects.create(
        hospital=ledger.hospital,
        supplier=supplier,
        invoice_number="DASH-AP-1",
        invoice_date=date(2026, 4, 2),
        due_date=date(2026, 4, 30),
        description="Dashboard AP invoice",
        amount=Decimal("80.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=ap_entry,
    )
    unposted_entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "DASH-AR-UNPOSTED",
            "entry_date": date(2026, 4, 2),
            "description": "Unposted invoice must not enter dashboard totals",
            "lines": [
                {"account_id": ar_control.id, "debit": "999.99"},
                {"account_id": ledger.revenue.id, "credit": "999.99"},
            ],
        },
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="DASH-AR-UNPOSTED",
        invoice_date=date(2026, 4, 2),
        due_date=date(2026, 4, 30),
        description="Unposted dashboard invoice",
        amount=Decimal("999.99"),
        status=SubledgerStatus.POSTED,
        journal_entry=unposted_entry,
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="DASH-AR-DRAFT",
        invoice_date=date(2026, 4, 2),
        due_date=date(2026, 4, 30),
        description="Draft dashboard invoice",
        amount=Decimal("888.88"),
        status=SubledgerStatus.DRAFT,
    )

    receipt_response = finance_api_client.post(
        "/api/v1/finance/vouchers/",
        {
            "voucher_number": "DASH-AR-RECEIPT",
            "voucher_type": "receipt",
            "voucher_date": "2026-04-03",
            "period_id": str(ledger.period.id),
            "counterparty": "Dashboard debtor",
            "payment_mode": "bank transfer",
            "purpose": "Dashboard allocation test",
            "amount": "40.00",
            "debit_account_id": str(ledger.cash.id),
            "credit_account_id": str(ar_control.id),
        },
        format="json",
    )
    assert receipt_response.status_code == 201
    receipt_id = receipt_response.data["data"]["id"]
    assert finance_api_client.post(
        f"/api/v1/finance/vouchers/{receipt_id}/post/", {}, format="json"
    ).status_code == 200
    receipt = FinanceVoucher.objects.get(id=receipt_id)
    SubledgerAllocation.objects.create(
        hospital=ledger.hospital,
        side=SubledgerAllocation.RECEIVABLE,
        voucher=receipt,
        receivable_invoice=ar_invoice,
        amount=Decimal("30.00"),
    )
    SubledgerAllocation.objects.create(
        hospital=ledger.hospital,
        side=SubledgerAllocation.RECEIVABLE,
        voucher=receipt,
        receivable_invoice=ar_invoice,
        amount=Decimal("10.00"),
        reversed_at=timezone.now(),
        reversal_reason="Excluded reversed allocation in dashboard test",
    )

    payment_response = finance_api_client.post(
        "/api/v1/finance/vouchers/",
        {
            "voucher_number": "DASH-AP-PAYMENT",
            "voucher_type": "payment",
            "voucher_date": "2026-04-03",
            "period_id": str(ledger.period.id),
            "counterparty": "Dashboard supplier",
            "payment_mode": "bank transfer",
            "purpose": "Dashboard allocation test",
            "amount": "20.00",
            "debit_account_id": str(ap_control.id),
            "credit_account_id": str(ledger.cash.id),
        },
        format="json",
    )
    assert payment_response.status_code == 201
    payment_id = payment_response.data["data"]["id"]
    assert finance_api_client.post(
        f"/api/v1/finance/vouchers/{payment_id}/post/", {}, format="json"
    ).status_code == 200
    payment = FinanceVoucher.objects.get(id=payment_id)
    SubledgerAllocation.objects.create(
        hospital=ledger.hospital,
        side=SubledgerAllocation.PAYABLE,
        voucher=payment,
        payable_invoice=ap_invoice,
        amount=Decimal("20.00"),
    )

    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-DASH-OTHER", hospital_name="Other dashboard hospital"
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Other dashboard period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    other_ar = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="OTHER-AR",
        name="Other AR control",
        account_type=AccountType.ASSET,
    )
    other_revenue = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="OTHER-REV",
        name="Other revenue",
        account_type=AccountType.REVENUE,
    )
    other_entry = create_journal_entry(
        hospital_id=other_hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": other_period.id,
            "entry_number": "OTHER-DASH-AR-JE",
            "entry_date": date(2026, 4, 2),
            "description": "Other hospital invoice journal",
            "lines": [
                {"account_id": other_ar.id, "debit": "700.00"},
                {"account_id": other_revenue.id, "credit": "700.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=other_hospital.id,
        entry_id=other_entry.id,
        actor=ledger.actor,
        request=None,
    )
    other_debtor = DebtorAccount.objects.create(
        hospital=other_hospital, code="OTHER-DASH-D", name="Other debtor"
    )
    ReceivableInvoice.objects.create(
        hospital=other_hospital,
        debtor=other_debtor,
        invoice_number="OTHER-DASH-AR-1",
        invoice_date=date(2026, 4, 2),
        due_date=date(2026, 4, 30),
        description="Other hospital invoice",
        amount=Decimal("700.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=other_entry,
    )

    response = finance_api_client.get("/api/v1/finance/dashboard/")

    assert response.status_code == 200
    metrics = response.data["data"]["metrics"]
    assert metrics["outstanding_receivables"] == "70.00"
    assert metrics["outstanding_payables"] == "60.00"
    assert metrics["posted_receivable_invoice_gross"] == "100.00"
    assert metrics["active_receipt_allocations"] == "30.00"
    assert metrics["posted_payable_invoice_gross"] == "80.00"
    assert metrics["active_payment_allocations"] == "20.00"
    assert metrics["cash_and_bank_balances"] is None


@pytest.mark.django_db
def test_finance_reports_use_posted_lines_and_validate_date_filters(
    ledger, finance_api_client
):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-REPORT-001",
            "entry_date": date(2026, 4, 1),
            "description": "Synthetic report journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "125.00", "credit": "0.00"},
                {"account_id": ledger.revenue.id, "debit": "0.00", "credit": "125.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )

    ledger_response = finance_api_client.get(
        f"/api/v1/finance/ledger/{ledger.cash.id}/?from_date=2026-04-01&to_date=2026-04-30&page_size=1"
    )
    assert ledger_response.status_code == 200
    ledger_data = ledger_response.json()["data"]
    assert ledger_data["opening_balance"] == "0.00"
    assert len(ledger_data["entries"]) == 1
    assert ledger_response.json()["meta"]["pagination"]["count"] == 1

    pnl = finance_api_client.get(
        f"/api/v1/finance/reports/profit-loss/?period_id={ledger.period.id}"
    )
    assert pnl.status_code == 200
    assert pnl.json()["data"]["income"] == "125.00"
    assert pnl.json()["data"]["net_income"] == "125.00"

    balance_sheet = finance_api_client.get(
        "/api/v1/finance/reports/balance-sheet/?as_of_date=2026-04-30"
    )
    assert balance_sheet.status_code == 200
    assert balance_sheet.json()["data"]["totals"]["assets"] == "125.00"
    assert balance_sheet.json()["data"]["totals"]["balanced"] is False

    invalid = finance_api_client.get(
        "/api/v1/finance/reports/profit-loss/?from_date=2026-05-01&to_date=2026-04-01"
    )
    assert invalid.status_code == 400


@pytest.mark.django_db
def test_posted_journal_reversal_is_linked_balanced_and_single_use(ledger):
    original = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-REV-001",
            "entry_date": date(2026, 6, 1),
            "description": "Synthetic reversal test",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "75.00", "credit": "0.00"},
                {"account_id": ledger.revenue.id, "debit": "0.00", "credit": "75.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.actor,
        request=None,
    )
    reversal = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        period_id=ledger.period.id,
        entry_date=date(2026, 6, 2),
        reason="Synthetic correction",
        actor=ledger.actor,
        request=None,
    )
    original.refresh_from_db()
    assert reversal.status == JournalEntryStatus.POSTED
    assert reversal.reversal_of_id == original.id
    assert reversal.reversal_reason == "Synthetic correction"
    assert list(
        reversal.lines.order_by("account__code").values_list("debit", "credit")
    ) == [(Decimal("0.00"), Decimal("75.00")), (Decimal("75.00"), Decimal("0.00"))]
    with pytest.raises(ValidationError, match="already has a reversal"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=original.id,
            period_id=ledger.period.id,
            entry_date=date(2026, 6, 3),
            reason="Duplicate",
            actor=ledger.actor,
            request=None,
        )


@pytest.mark.django_db
def test_invoice_posting_journal_cannot_be_reversed_without_credit_workflow(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-REV-AR-INVOICE",
            "entry_date": date(2026, 6, 1),
            "description": "Synthetic posted invoice",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "50.00"},
                {"account_id": ledger.revenue.id, "credit": "50.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id, entry_id=entry.id, actor=ledger.actor, request=None
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="REV-AR-D", name="Synthetic debtor"
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="FIN-REV-AR-INVOICE",
        invoice_date=date(2026, 6, 1),
        due_date=date(2026, 6, 30),
        description="Synthetic invoice",
        amount=Decimal("50.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=entry,
    )

    with pytest.raises(ValidationError, match="credit or cancellation workflow"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            period_id=ledger.period.id,
            entry_date=date(2026, 6, 2),
            reason="Synthetic attempted direct reversal",
            actor=ledger.actor,
            request=None,
        )


@pytest.mark.django_db
def test_voucher_journal_reversal_requires_audited_reversal_of_every_allocation_first(
    ledger, finance_api_client
):
    ar_control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="REV-AR-CONTROL",
        name="Synthetic AR control",
        account_type=AccountType.ASSET,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="REV-AR-D2", name="Synthetic debtor"
    )
    invoice_entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-REV-VOUCHER-INVOICE",
            "entry_date": date(2026, 6, 1),
            "description": "Synthetic AR invoice journal",
            "lines": [
                {"account_id": ar_control.id, "debit": "100.00"},
                {"account_id": ledger.revenue.id, "credit": "100.00"},
            ],
        },
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=invoice_entry.id,
        actor=ledger.actor,
        request=None,
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="FIN-REV-VOUCHER-INVOICE",
        invoice_date=date(2026, 6, 1),
        due_date=date(2026, 6, 30),
        description="Synthetic invoice",
        amount=Decimal("100.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=invoice_entry,
    )
    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "FIN-REV-VOUCHER",
            "voucher_type": "receipt",
            "voucher_date": date(2026, 6, 2),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic debtor",
            "purpose": "Synthetic receipt",
            "amount": Decimal("25.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ar_control.id,
        },
    )
    voucher = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=voucher.id,
        actor=ledger.actor,
        request=None,
    )
    allocation_one = SubledgerAllocation.objects.create(
        hospital=ledger.hospital,
        side=SubledgerAllocation.RECEIVABLE,
        voucher=voucher,
        receivable_invoice=invoice,
        amount=Decimal("10.00"),
    )
    allocation_two = SubledgerAllocation.objects.create(
        hospital=ledger.hospital,
        side=SubledgerAllocation.RECEIVABLE,
        voucher=voucher,
        receivable_invoice=invoice,
        amount=Decimal("15.00"),
    )

    with pytest.raises(ValidationError, match="Reverse active voucher allocations"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=voucher.journal_entry_id,
            period_id=ledger.period.id,
            entry_date=date(2026, 6, 3),
            reason="Synthetic attempted voucher reversal",
            actor=ledger.actor,
            request=None,
        )
    assert not JournalEntry.objects.filter(reversal_of=voucher.journal_entry).exists()
    assert SubledgerAllocation.objects.filter(
        id__in=[allocation_one.id, allocation_two.id], reversed_at__isnull=True
    ).count() == 2

    reverse_url = "/api/v1/finance/subledger/allocations/reverse/"
    first_reversal = finance_api_client.post(
        reverse_url,
        {"allocation_id": str(allocation_one.id), "reason": "Synthetic correction"},
        format="json",
    )
    assert first_reversal.status_code == 200
    duplicate_allocation_reversal = finance_api_client.post(
        reverse_url,
        {"allocation_id": str(allocation_one.id), "reason": "Duplicate request"},
        format="json",
    )
    assert duplicate_allocation_reversal.status_code == 404
    with pytest.raises(ValidationError, match="Reverse active voucher allocations"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=voucher.journal_entry_id,
            period_id=ledger.period.id,
            entry_date=date(2026, 6, 3),
            reason="Still partially allocated",
            actor=ledger.actor,
            request=None,
        )
    assert not JournalEntry.objects.filter(reversal_of=voucher.journal_entry).exists()

    second_reversal = finance_api_client.post(
        reverse_url,
        {"allocation_id": str(allocation_two.id), "reason": "Synthetic correction"},
        format="json",
    )
    assert second_reversal.status_code == 200
    assert AuditEvent.objects.filter(
        action="finance.subledger.allocation_reversed",
        resource_id__in=[allocation_one.id, allocation_two.id],
    ).count() == 2
    posted_reversal = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=voucher.journal_entry_id,
        period_id=ledger.period.id,
        entry_date=date(2026, 6, 3),
        reason="All allocations reversed",
        actor=ledger.actor,
        request=None,
    )
    assert posted_reversal.status == JournalEntryStatus.POSTED
    with pytest.raises(ValidationError, match="already has a reversal"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=voucher.journal_entry_id,
            period_id=ledger.period.id,
            entry_date=date(2026, 6, 4),
            reason="Duplicate journal reversal",
            actor=ledger.actor,
            request=None,
        )


@pytest.mark.django_db
def test_receipt_payment_and_contra_voucher_foundation_posts_single_journal(ledger):
    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "RCPT-TEST-001",
            "voucher_type": "receipt",
            "voucher_date": date(2026, 7, 1),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic payer",
            "payment_mode": "manual reference",
            "reference_number": "SYNTH-REF-1",
            "purpose": "Synthetic receipt",
            "amount": Decimal("45.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ledger.revenue.id,
        },
    )
    posted = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=voucher.id,
        actor=ledger.actor,
        request=None,
    )
    posted.refresh_from_db()
    assert posted.status == FinanceVoucherStatus.POSTED
    assert posted.journal_entry.status == JournalEntryStatus.POSTED
    assert (
        posted.journal_entry.total_debit
        == posted.journal_entry.total_credit
        == Decimal("45.00")
    )
    assert (
        post_finance_voucher(
            hospital_id=ledger.hospital.id,
            voucher_id=posted.id,
            actor=ledger.actor,
            request=None,
        ).journal_entry_id
        == posted.journal_entry_id
    )
    assert (
        JournalEntry.objects.filter(
            source_system="FR-FIN-VOUCHER", source_reference=str(posted.id)
        ).count()
        == 1
    )
    posted.purpose = "attempted mutation of posted synthetic voucher"
    with pytest.raises(PermissionError, match="immutable"):
        posted.save()
    with pytest.raises(PermissionError, match="cannot be deleted"):
        posted.delete()


@pytest.mark.django_db
def test_posted_receivable_financial_fields_are_immutable(ledger):
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="SYN-AR-IMMUTABLE", name="Synthetic debtor"
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="SYN-AR-IMM-1",
        invoice_date=date(2026, 7, 1),
        due_date=date(2026, 7, 31),
        description="Synthetic test invoice",
        amount=Decimal("100.00"),
        status="approved",
    )
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "entry_number": "SYN-AR-IMM-JE",
            "period_id": ledger.period.id,
            "entry_date": date(2026, 7, 1),
            "description": "Synthetic AR posting",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "100.00"},
                {"account_id": ledger.revenue.id, "credit": "100.00"},
            ],
        },
    )
    entry = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    invoice.journal_entry = entry
    invoice.status = "posted"
    invoice.save(update_fields=["journal_entry", "status"])
    invoice.amount = Decimal("110.00")
    with pytest.raises(PermissionError, match="immutable"):
        invoice.save()


@pytest.mark.django_db
def test_subledger_allocation_requires_one_invoice_matching_side(ledger):
    from django.db import IntegrityError

    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "SYN-ALLOC-V-1",
            "voucher_type": "receipt",
            "voucher_date": date(2026, 7, 1),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic payer",
            "payment_mode": "manual reference",
            "purpose": "Synthetic allocation test",
            "amount": Decimal("100.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ledger.revenue.id,
        },
    )
    voucher = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=voucher.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        SubledgerAllocation.objects.create(
            hospital=ledger.hospital,
            side="receivable",
            voucher=voucher,
            amount=Decimal("10.00"),
        )


@pytest.mark.django_db
def test_subledger_ageing_filters_customer_and_paginates(ledger):
    from rest_framework.request import Request

    first = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="AGE-01", name="Ageing Customer One"
    )
    second = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="AGE-02", name="Ageing Customer Two"
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=first,
        invoice_number="AGE-INV-01",
        invoice_date=date(2026, 1, 1),
        due_date=date(2026, 9, 30),
        description="Over ninety days overdue",
        amount=Decimal("125.00"),
        status="posted",
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=second,
        invoice_number="AGE-INV-02",
        invoice_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        description="Not due",
        amount=Decimal("75.00"),
        status="posted",
    )
    request = Request(
        APIRequestFactory().get(
            "/api/v1/finance/subledger/ar/ageing/",
            {"as_of_date": "2026-12-31", "party_id": str(first.id), "page_size": 1},
        )
    )
    response = FinanceSubledgerView()._outstanding_report(
        request, ledger.hospital.id, "receivable"
    )
    assert response.data["data"][0]["invoice_number"] == "AGE-INV-01"
    assert response.data["data"][0]["age_bucket"] == "over_90"
    assert response.data["meta"]["pagination"]["count"] == 1
    assert response.data["meta"]["summary"]["total_outstanding"] == "125.00"


@pytest.mark.django_db
def test_customer_statement_includes_opening_and_closing_balances(ledger):
    from rest_framework.request import Request

    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="STMT-01", name="Statement Customer"
    )
    ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="STMT-INV-01",
        invoice_date=date(2026, 1, 10),
        due_date=date(2026, 2, 10),
        description="Opening balance invoice",
        amount=Decimal("210.00"),
        status="posted",
    )
    request = Request(
        APIRequestFactory().get(
            "/api/v1/finance/subledger/ar/statements/",
            {"from_date": "2026-02-01", "to_date": "2026-02-28"},
        )
    )
    response = FinanceSubledgerView()._statement(
        request, ledger.hospital.id, "receivable", str(debtor.id)
    )
    assert response.data["data"] == []
    assert response.data["meta"]["statement"]["opening_balance"] == "210.00"
    assert response.data["meta"]["statement"]["closing_balance"] == "210.00"


@pytest.mark.django_db
def test_subledger_hospital_isolation_for_lists_details_statements_and_allocation_ids(
    ledger, finance_api_client
):
    other = HospitalProfile.objects.create(
        hospital_code="FIN-OTHER", hospital_name="Other synthetic hospital"
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other,
        name="Other synthetic period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    other_debtor = DebtorAccount.objects.create(
        hospital=other, code="OTHER-D-1", name="Other synthetic debtor"
    )
    other_ar = ReceivableInvoice.objects.create(
        hospital=other,
        debtor=other_debtor,
        invoice_number="OTHER-AR-1",
        invoice_date=date(2026, 4, 1),
        due_date=date(2026, 4, 30),
        description="Other synthetic invoice",
        amount=Decimal("100.00"),
        status=SubledgerStatus.POSTED,
    )
    other_supplier = Supplier.objects.create(
        hospital=other,
        supplier_code="OTHER-S-1",
        name="Other synthetic supplier",
    )
    other_ap = PayableInvoice.objects.create(
        hospital=other,
        supplier=other_supplier,
        invoice_number="OTHER-AP-1",
        invoice_date=date(2026, 4, 1),
        due_date=date(2026, 4, 30),
        description="Other synthetic supplier invoice",
        amount=Decimal("80.00"),
        status=SubledgerStatus.POSTED,
    )
    other_receipt = FinanceVoucher.objects.create(
        hospital=other,
        voucher_number="OTHER-RCPT-1",
        voucher_type="receipt",
        voucher_date=date(2026, 4, 2),
        period=other_period,
        purpose="Synthetic isolation test",
        amount=Decimal("100.00"),
        debit_account=ledger.cash,
        credit_account=ledger.revenue,
        status=FinanceVoucherStatus.POSTED,
    )
    other_allocation = SubledgerAllocation.objects.create(
        hospital=other,
        side="receivable",
        voucher=other_receipt,
        receivable_invoice=other_ar,
        amount=Decimal("20.00"),
    )

    debtor_list = finance_api_client.get("/api/v1/finance/subledger/ar/accounts/")
    assert debtor_list.status_code == 200
    assert all(row["id"] != str(other_debtor.id) for row in debtor_list.data["data"])
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ar/accounts/{other_debtor.id}/"
        ).status_code
        == 404
    )
    assert (
        finance_api_client.get("/api/v1/finance/subledger/ar/invoices/").data["meta"][
            "pagination"
        ]["count"]
        == 0
    )
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ar/invoices/{other_ar.id}/"
        ).status_code
        == 404
    )
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ar/statements/{other_debtor.id}/"
        ).status_code
        == 404
    )
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ap/statements/{other_supplier.id}/"
        ).status_code
        == 404
    )
    assert (
        finance_api_client.get("/api/v1/finance/subledger/ap/suppliers/").data["data"]
        == []
    )
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ap/suppliers/{other_supplier.id}/"
        ).status_code
        == 404
    )
    assert (
        finance_api_client.get("/api/v1/finance/subledger/ap/invoices/").data["meta"][
            "pagination"
        ]["count"]
        == 0
    )
    assert (
        finance_api_client.get(
            f"/api/v1/finance/subledger/ap/invoices/{other_ap.id}/"
        ).status_code
        == 404
    )
    report = finance_api_client.get(
        "/api/v1/finance/subledger/ar/ageing/",
        {"party_id": str(other_debtor.id)},
    )
    assert report.status_code == 200
    assert report.data["meta"]["pagination"]["count"] == 0
    allocate = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {
            "voucher_id": str(other_receipt.id),
            "invoice_id": str(other_ar.id),
            "amount": "10.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert allocate.status_code == 400
    reverse = finance_api_client.post(
        "/api/v1/finance/subledger/allocations/reverse/",
        {"allocation_id": str(other_allocation.id), "reason": "synthetic test"},
        format="json",
    )
    assert reverse.status_code == 404


@pytest.mark.django_db
def test_subledger_route_permissions_are_granular_and_enforced_by_backend(
    ledger, finance_api_client
):
    role = ledger.actor.user_roles.get().role
    routes = (
        ("GET", "ar/accounts", "debtor_account", "view"),
        ("POST", "ar/accounts", "debtor_account", "create"),
        ("GET", "ar/invoices", "ar_invoice", "view"),
        ("POST", "ar/invoices", "ar_invoice", "create"),
        ("POST", "ar/approve", "ar_invoice", "approve"),
        ("POST", "ar/post", "ar_invoice", "release"),
        ("POST", "ar/cancel", "ar_invoice", "cancel"),
        ("GET", "ap/suppliers", "supplier_invoice", "view"),
        ("GET", "ap/invoices", "ap_invoice", "view"),
        ("POST", "ap/invoices", "ap_invoice", "create"),
        ("POST", "ap/submit", "ap_invoice", "submit"),
        ("POST", "ap/approve", "ap_invoice", "approve"),
        ("POST", "ap/reject", "ap_invoice", "reject"),
        ("POST", "ap/post", "ap_invoice", "release"),
        ("POST", "ap/cancel", "ap_invoice", "cancel"),
        ("POST", "ar/allocate", "receipt_allocation", "allocate"),
        ("POST", "ap/allocate", "payment_allocation", "allocate"),
        ("POST", "allocations/reverse", "subledger_allocation", "reverse"),
        ("GET", "ar/reconciliation", "report", "view"),
        ("GET", "ap/reconciliation", "report", "view"),
    )
    for method, resource, resource_code, action in routes:
        permission = Permission.objects.get(
            module_code="FR-FIN", resource_code=resource_code, action=action
        )
        RolePermission.objects.filter(role=role, permission=permission).delete()
        path = f"/api/v1/finance/subledger/{resource}/"
        response = (
            finance_api_client.get(path)
            if method == "GET"
            else finance_api_client.post(path, {}, format="json")
        )
        assert response.status_code == 403, (
            f"{method} {resource} ignored {resource_code}:{action}"
        )


@pytest.mark.django_db
def test_invoice_creator_cannot_approve_own_receivable(finance_api_client, ledger):
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="MAKER-D-1", name="Synthetic maker debtor"
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="MAKER-AR-1",
        invoice_date=date(2026, 6, 1),
        due_date=date(2026, 6, 30),
        description="Maker checker test invoice",
        amount=Decimal("25.00"),
        created_by_id=ledger.actor.id,
    )
    response = finance_api_client.post(
        "/api/v1/finance/subledger/ar/approve/",
        {
            "invoice_id": str(invoice.id),
            "reason": "Synthetic approval attempt",
        },
        format="json",
    )
    assert response.status_code == 400
    invoice.refresh_from_db()
    assert invoice.status == SubledgerStatus.DRAFT


@pytest.mark.django_db
def test_ar_posting_allocation_and_reversal_preserve_journal_and_balances(
    ledger, finance_api_client, finance_approver_client
):
    from apps.finance.models import FinanceVoucherType

    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital,
        code="INTEGRITY-D-1",
        name="Synthetic integrity debtor",
    )
    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="INTEGRITY-AR",
        name="Synthetic AR control",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=control,
        credit_account=ledger.revenue,
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="INTEGRITY-AR-1",
        invoice_date=date(2026, 8, 1),
        due_date=date(2026, 8, 31),
        description="Synthetic integrity invoice",
        amount=Decimal("100.00"),
        created_by_id=ledger.actor.id,
    )
    approve = finance_approver_client.post(
        "/api/v1/finance/subledger/ar/approve/",
        {"invoice_id": str(invoice.id), "reason": "Independent synthetic review"},
        format="json",
    )
    assert approve.status_code == 200
    post = finance_approver_client.post(
        "/api/v1/finance/subledger/ar/post/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert post.status_code == 200
    invoice.refresh_from_db()
    journal = invoice.journal_entry
    assert journal.status == JournalEntryStatus.POSTED
    assert journal.total_debit == journal.total_credit == Decimal("100.00")
    assert list(
        journal.lines.order_by("account__code").values_list(
            "account_id", "debit", "credit"
        )
    ) == [
        (control.id, Decimal("100.00"), Decimal("0.00")),
        (ledger.revenue.id, Decimal("0.00"), Decimal("100.00")),
    ]
    assert AuditEvent.objects.filter(
        resource_id=invoice.id,
        action="finance.receivable.approved",
        reason="Independent synthetic review",
    ).exists()
    posted_count = JournalEntry.objects.filter(hospital=ledger.hospital).count()
    replay_post = finance_approver_client.post(
        "/api/v1/finance/subledger/ar/post/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert replay_post.status_code == 200
    invoice.refresh_from_db()
    assert invoice.journal_entry_id == journal.id
    assert JournalEntry.objects.filter(hospital=ledger.hospital).count() == posted_count
    before_alloc_journals = JournalEntry.objects.filter(
        hospital=ledger.hospital
    ).count()

    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "INTEGRITY-RCPT-1",
            "voucher_type": FinanceVoucherType.RECEIPT,
            "voucher_date": date(2026, 8, 10),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic payer",
            "payment_mode": "manual reference",
            "purpose": "Synthetic allocation integrity receipt",
            "amount": Decimal("40.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": control.id,
        },
    )
    voucher = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=voucher.id,
        actor=ledger.actor,
        request=None,
    )
    after_voucher_journals = JournalEntry.objects.filter(
        hospital=ledger.hospital
    ).count()
    allocation_payload = {
        "voucher_id": str(voucher.id),
        "invoice_id": str(invoice.id),
        "amount": "40.00",
        "idempotency_key": str(uuid.uuid4()),
    }
    allocate = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        allocation_payload,
        format="json",
    )
    assert allocate.status_code == 201
    allocation_id = allocate.data["data"]["id"]
    replay = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        allocation_payload,
        format="json",
    )
    assert replay.status_code == 200
    assert replay.data["data"]["replayed"] is True
    assert (
        SubledgerAllocation.objects.filter(
            voucher=voucher, reversed_at__isnull=True
        ).count()
        == 1
    )
    outstanding_allocated = SubledgerAllocation.objects.filter(
        receivable_invoice=invoice, reversed_at__isnull=True
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    assert invoice.amount - outstanding_allocated == Decimal("60.00")
    assert (
        JournalEntry.objects.filter(hospital=ledger.hospital).count()
        == after_voucher_journals
    )
    reverse = finance_approver_client.post(
        "/api/v1/finance/subledger/allocations/reverse/",
        {"allocation_id": allocation_id, "reason": "Synthetic allocation correction"},
        format="json",
    )
    assert reverse.status_code == 200
    outstanding_allocated = SubledgerAllocation.objects.filter(
        receivable_invoice=invoice, reversed_at__isnull=True
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    assert invoice.amount - outstanding_allocated == Decimal("100.00")
    assert (
        JournalEntry.objects.filter(hospital=ledger.hospital).count()
        == after_voucher_journals
    )
    allocation = SubledgerAllocation.objects.get(id=allocation_id)
    assert allocation.reversed_at is not None
    assert allocation.reversal_reason == "Synthetic allocation correction"
    assert AuditEvent.objects.filter(
        resource_id=allocation.id, action="finance.subledger.allocation_reversed"
    ).exists()
    assert after_voucher_journals == before_alloc_journals + 1


@pytest.mark.django_db
def test_ap_posting_and_payment_allocation_preserve_accounting_and_balances(
    ledger, finance_api_client, finance_approver_client
):
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code="INTEGRITY-S-1",
        name="Synthetic integrity supplier",
    )
    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="INTEGRITY-AP",
        name="Synthetic AP control",
        account_type=AccountType.LIABILITY,
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="INTEGRITY-EXP",
        name="Synthetic expense",
        account_type=AccountType.EXPENSE,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ap_invoice",
        debit_account=expense,
        credit_account=control,
    )
    invoice = PayableInvoice.objects.create(
        hospital=ledger.hospital,
        supplier=supplier,
        invoice_number="INTEGRITY-AP-1",
        invoice_date=date(2026, 8, 1),
        due_date=date(2026, 8, 31),
        description="Synthetic AP integrity invoice",
        amount=Decimal("100.00"),
        created_by_id=ledger.actor.id,
    )
    submitted = finance_api_client.post(
        "/api/v1/finance/subledger/ap/submit/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert submitted.status_code == 200
    approved = finance_approver_client.post(
        "/api/v1/finance/subledger/ap/approve/",
        {"invoice_id": str(invoice.id), "reason": "Independent synthetic review"},
        format="json",
    )
    assert approved.status_code == 200
    posted = finance_approver_client.post(
        "/api/v1/finance/subledger/ap/post/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert posted.status_code == 200
    invoice.refresh_from_db()
    journal = invoice.journal_entry
    assert journal.status == JournalEntryStatus.POSTED
    assert journal.total_debit == journal.total_credit == Decimal("100.00")
    assert list(
        journal.lines.order_by("account__code").values_list(
            "account_id", "debit", "credit"
        )
    ) == [
        (control.id, Decimal("0.00"), Decimal("100.00")),
        (expense.id, Decimal("100.00"), Decimal("0.00")),
    ]
    assert AuditEvent.objects.filter(
        resource_id=invoice.id,
        action="finance.payable.approved",
        reason="Independent synthetic review",
    ).exists()
    posted_count = JournalEntry.objects.filter(hospital=ledger.hospital).count()
    replay_post = finance_approver_client.post(
        "/api/v1/finance/subledger/ap/post/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert replay_post.status_code == 200
    invoice.refresh_from_db()
    assert invoice.journal_entry_id == journal.id
    assert JournalEntry.objects.filter(hospital=ledger.hospital).count() == posted_count

    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "INTEGRITY-PAY-1",
            "voucher_type": "payment",
            "voucher_date": date(2026, 8, 10),
            "period_id": ledger.period.id,
            "counterparty": supplier.name,
            "payment_mode": "manual reference",
            "purpose": "Synthetic AP allocation integrity",
            "amount": Decimal("30.00"),
            "debit_account_id": control.id,
            "credit_account_id": ledger.cash.id,
        },
    )
    voucher = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=voucher.id,
        actor=ledger.actor,
        request=None,
    )
    journal_count = JournalEntry.objects.filter(hospital=ledger.hospital).count()
    allocation = finance_api_client.post(
        "/api/v1/finance/subledger/ap/allocate/",
        {
            "voucher_id": str(voucher.id),
            "invoice_id": str(invoice.id),
            "amount": "30.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert allocation.status_code == 201
    assert (
        JournalEntry.objects.filter(hospital=ledger.hospital).count() == journal_count
    )
    active_total = SubledgerAllocation.objects.filter(
        payable_invoice=invoice, reversed_at__isnull=True
    ).aggregate(total=Sum("amount"))["total"]
    assert invoice.amount - active_total == Decimal("70.00")
    reversed_response = finance_approver_client.post(
        "/api/v1/finance/subledger/allocations/reverse/",
        {
            "allocation_id": allocation.data["data"]["id"],
            "reason": "Synthetic supplier payment correction",
        },
        format="json",
    )
    assert reversed_response.status_code == 200
    active_total = SubledgerAllocation.objects.filter(
        payable_invoice=invoice, reversed_at__isnull=True
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    assert invoice.amount - active_total == Decimal("100.00")
    assert (
        JournalEntry.objects.filter(hospital=ledger.hospital).count() == journal_count
    )


@pytest.mark.django_db
def test_ar_ap_reconciliation_accounts_for_unallocated_advances_and_reversals(
    ledger, finance_api_client, finance_approver_client
):
    from apps.finance.models import FinanceVoucherType

    ar_control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="RECON-AR",
        name="Synthetic AR reconciliation control",
        account_type=AccountType.ASSET,
    )
    ap_control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="RECON-AP",
        name="Synthetic AP reconciliation control",
        account_type=AccountType.LIABILITY,
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="RECON-EXP",
        name="Synthetic reconciliation expense",
        account_type=AccountType.EXPENSE,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=ar_control,
        credit_account=ledger.revenue,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ap_invoice",
        debit_account=expense,
        credit_account=ap_control,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="RECON-D-1", name="Synthetic recon debtor"
    )
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code="RECON-S-1",
        name="Synthetic recon supplier",
    )
    ar_invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="RECON-AR-1",
        invoice_date=date(2026, 10, 1),
        due_date=date(2026, 10, 31),
        description="Synthetic AR reconciliation",
        amount=Decimal("200.00"),
        status=SubledgerStatus.APPROVED,
    )
    ap_invoice = PayableInvoice.objects.create(
        hospital=ledger.hospital,
        supplier=supplier,
        invoice_number="RECON-AP-1",
        invoice_date=date(2026, 10, 1),
        due_date=date(2026, 10, 31),
        description="Synthetic AP reconciliation",
        amount=Decimal("120.00"),
        status=SubledgerStatus.APPROVED,
    )

    def post_control_journal(number, amount, debit, credit):
        entry = create_journal_entry(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "period_id": ledger.period.id,
                "entry_number": number,
                "entry_date": date(2026, 10, 1),
                "description": "Synthetic control reconciliation test",
                "lines": [
                    {"account_id": debit.id, "debit": str(amount)},
                    {"account_id": credit.id, "credit": str(amount)},
                ],
            },
        )
        return post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )

    def balance(side, as_of_date="2026-10-31"):
        response = finance_api_client.get(
            f"/api/v1/finance/subledger/{side}/reconciliation/",
            {"as_of_date": as_of_date},
        )
        assert response.status_code == 200
        return response.data["data"]

    assert balance("ar")["gl_control_balance"] == "0.00"
    assert balance("ap")["gl_control_balance"] == "0.00"
    ar_invoice.journal_entry = post_control_journal(
        "RECON-AR-JE", Decimal("200.00"), ar_control, ledger.revenue
    )
    ar_invoice.status = SubledgerStatus.POSTED
    ar_invoice.save(update_fields=["journal_entry", "status"])
    ap_invoice.journal_entry = post_control_journal(
        "RECON-AP-JE", Decimal("120.00"), expense, ap_control
    )
    ap_invoice.status = SubledgerStatus.POSTED
    ap_invoice.save(update_fields=["journal_entry", "status"])
    assert (
        balance("ar")["gl_control_balance"]
        == balance("ar")["subledger_balance"]
        == "200.00"
    )
    assert (
        balance("ap")["gl_control_balance"]
        == balance("ap")["subledger_balance"]
        == "120.00"
    )

    receipt = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "RECON-RCPT-1",
            "voucher_type": FinanceVoucherType.RECEIPT,
            "voucher_date": date(2026, 10, 2),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic customer",
            "payment_mode": "manual reference",
            "purpose": "Synthetic customer advance",
            "amount": Decimal("50.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ar_control.id,
        },
    )
    receipt = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=receipt.id,
        actor=ledger.actor,
        request=None,
    )
    payment = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "RECON-PAY-1",
            "voucher_type": FinanceVoucherType.PAYMENT,
            "voucher_date": date(2026, 10, 2),
            "period_id": ledger.period.id,
            "counterparty": supplier.name,
            "payment_mode": "manual reference",
            "purpose": "Synthetic supplier advance",
            "amount": Decimal("30.00"),
            "debit_account_id": ap_control.id,
            "credit_account_id": ledger.cash.id,
        },
    )
    payment = post_finance_voucher(
        hospital_id=ledger.hospital.id,
        voucher_id=payment.id,
        actor=ledger.actor,
        request=None,
    )
    ar_before_apply = balance("ar")
    ap_before_apply = balance("ap")
    assert (
        ar_before_apply["gl_control_balance"]
        == ar_before_apply["subledger_balance"]
        == "150.00"
    )
    assert ar_before_apply["unallocated_control_vouchers"] == "50.00"
    assert (
        ap_before_apply["gl_control_balance"]
        == ap_before_apply["subledger_balance"]
        == "90.00"
    )
    assert ap_before_apply["unallocated_control_vouchers"] == "30.00"

    allocations = []
    for side, voucher, invoice, amount in (
        ("ar", receipt, ar_invoice, "50.00"),
        ("ap", payment, ap_invoice, "30.00"),
    ):
        response = finance_api_client.post(
            f"/api/v1/finance/subledger/{side}/allocate/",
            {
                "voucher_id": str(voucher.id),
                "invoice_id": str(invoice.id),
                "amount": amount,
                "idempotency_key": str(uuid.uuid4()),
            },
            format="json",
        )
        assert response.status_code == 201
        allocations.append(response.data["data"]["id"])
    for side in ("ar", "ap"):
        reconciled = balance(side)
        assert reconciled["difference"] == "0.00"
        assert reconciled["gl_control_balance"] == reconciled["subledger_balance"]
        assert reconciled["unallocated_control_vouchers"] == "0.00"

    for allocation_id in allocations:
        response = finance_approver_client.post(
            "/api/v1/finance/subledger/allocations/reverse/",
            {
                "allocation_id": allocation_id,
                "reason": "Synthetic reconciliation reversal",
            },
            format="json",
        )
        assert response.status_code == 200
    ar_after_reversal = balance("ar", as_of_date="2026-12-31")
    ap_after_reversal = balance("ap", as_of_date="2026-12-31")
    assert (
        ar_after_reversal["gl_control_balance"]
        == ar_after_reversal["subledger_balance"]
        == "150.00"
    )
    assert ar_after_reversal["unallocated_control_vouchers"] == "50.00"
    assert (
        ap_after_reversal["gl_control_balance"]
        == ap_after_reversal["subledger_balance"]
        == "90.00"
    )
    assert ap_after_reversal["unallocated_control_vouchers"] == "30.00"


@pytest.mark.django_db(transaction=True)
def test_concurrent_allocations_cannot_overdraw_posted_receipt(
    ledger, finance_api_client
):
    from threading import Barrier

    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="RACE-AR",
        name="Synthetic race AR control",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=control,
        credit_account=ledger.revenue,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="RACE-D-1", name="Synthetic race debtor"
    )
    invoices = [
        ReceivableInvoice.objects.create(
            hospital=ledger.hospital,
            debtor=debtor,
            invoice_number=f"RACE-AR-{index}",
            invoice_date=date(2026, 9, 1),
            due_date=date(2026, 9, 30),
            description="Synthetic concurrent allocation invoice",
            amount=Decimal("100.00"),
            status=SubledgerStatus.POSTED,
        )
        for index in (1, 2)
    ]
    voucher = FinanceVoucher.objects.create(
        hospital=ledger.hospital,
        voucher_number="RACE-RCPT-1",
        voucher_type="receipt",
        voucher_date=date(2026, 9, 2),
        period=ledger.period,
        purpose="Synthetic concurrent allocation",
        amount=Decimal("150.00"),
        debit_account=ledger.cash,
        credit_account=control,
        status=FinanceVoucherStatus.POSTED,
    )
    session = UserSession.objects.get(user=ledger.actor)
    barrier = Barrier(2)

    def allocate(invoice):
        close_old_connections()
        try:
            client = APIClient()
            client.force_authenticate(user=ledger.actor, token=session)
            barrier.wait(timeout=10)
            response = client.post(
                "/api/v1/finance/subledger/ar/allocate/",
                {
                    "voucher_id": str(voucher.id),
                    "invoice_id": str(invoice.id),
                    "amount": "100.00",
                    "idempotency_key": str(uuid.uuid4()),
                },
                format="json",
            )
            return response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(allocate, invoices))
    assert sorted(statuses) == [201, 400]
    allocated_total = SubledgerAllocation.objects.filter(
        voucher=voucher, reversed_at__isnull=True
    ).aggregate(total=Sum("amount"))["total"]
    assert allocated_total == Decimal("100.00")
    outstanding_total = sum(
        invoice.amount
        - (
            SubledgerAllocation.objects.filter(
                receivable_invoice=invoice, reversed_at__isnull=True
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        for invoice in invoices
    )
    assert outstanding_total == Decimal("100.00")


def _create_ap_maker_invoice(ledger, number, status=SubledgerStatus.DRAFT):
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code=f"{number}-SUP",
        name="Synthetic AP maker supplier",
    )
    return PayableInvoice.objects.create(
        hospital=ledger.hospital,
        supplier=supplier,
        invoice_number=number,
        invoice_date=date(2026, 11, 1),
        due_date=date(2026, 11, 30),
        description="AP maker checker test",
        amount=Decimal("50.00"),
        status=status,
        created_by_id=ledger.actor.id,
    )


@pytest.mark.django_db
def test_ap_creator_cannot_approve_own_invoice(ledger, finance_api_client):
    invoice = _create_ap_maker_invoice(ledger, "MAKER-AP-APPROVE")
    assert finance_api_client.post(
        "/api/v1/finance/subledger/ap/submit/",
        {"invoice_id": str(invoice.id)},
        format="json",
    ).status_code == 200
    approval = finance_api_client.post(
        "/api/v1/finance/subledger/ap/approve/",
        {"invoice_id": str(invoice.id), "reason": "Self approval attempt"},
        format="json",
    )
    assert approval.status_code == 400
    invoice.refresh_from_db()
    assert invoice.status == SubledgerStatus.SUBMITTED


@pytest.mark.django_db
def test_ap_creator_cannot_reject_own_invoice(ledger, finance_api_client):
    invoice = _create_ap_maker_invoice(ledger, "MAKER-AP-REJECT")
    assert finance_api_client.post(
        "/api/v1/finance/subledger/ap/submit/",
        {"invoice_id": str(invoice.id)},
        format="json",
    ).status_code == 200
    rejection = finance_api_client.post(
        "/api/v1/finance/subledger/ap/reject/",
        {"invoice_id": str(invoice.id), "reason": "Self rejection attempt"},
        format="json",
    )
    assert rejection.status_code == 400
    invoice.refresh_from_db()
    assert invoice.status == SubledgerStatus.SUBMITTED


@pytest.mark.django_db
def test_ap_creator_cannot_post_own_invoice(ledger, finance_api_client):
    invoice = _create_ap_maker_invoice(
        ledger, "MAKER-AP-POST", status=SubledgerStatus.APPROVED
    )
    posting = finance_api_client.post(
        "/api/v1/finance/subledger/ap/post/",
        {"invoice_id": str(invoice.id)},
        format="json",
    )
    assert posting.status_code == 400
    invoice.refresh_from_db()
    assert invoice.status == SubledgerStatus.APPROVED
    assert invoice.journal_entry_id is None


@pytest.mark.django_db
def test_posted_payable_invoice_financial_fields_are_immutable(ledger):
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code="IMMUTABLE-AP-SUP",
        name="Synthetic immutable supplier",
    )
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "IMMUTABLE-AP-JE",
            "entry_date": date(2026, 11, 1),
            "description": "Synthetic AP invoice journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "75.00"},
                {"account_id": ledger.revenue.id, "credit": "75.00"},
            ],
        },
    )
    entry = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    invoice = PayableInvoice.objects.create(
        hospital=ledger.hospital,
        supplier=supplier,
        invoice_number="IMMUTABLE-AP-1",
        invoice_date=date(2026, 11, 1),
        due_date=date(2026, 11, 30),
        description="Original posted invoice",
        amount=Decimal("75.00"),
        status=SubledgerStatus.POSTED,
        journal_entry=entry,
    )
    invoice.description = "Attempted alteration"
    with pytest.raises(PermissionError, match="immutable"):
        invoice.save()
    invoice.refresh_from_db()
    assert invoice.description == "Original posted invoice"


@pytest.mark.django_db
def test_ar_and_ap_ageing_pagination_first_last_and_out_of_range(ledger):
    from rest_framework.request import Request

    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="PAGE-AR", name="Synthetic paged customer"
    )
    supplier = Supplier.objects.create(
        hospital=ledger.hospital,
        supplier_code="PAGE-AP",
        name="Synthetic paged supplier",
    )
    for index in range(3):
        common = {
            "hospital": ledger.hospital,
            "invoice_number": f"PAGE-{index + 1}",
            "invoice_date": date(2026, 10, index + 1),
            "due_date": date(2026, 11, index + 1),
            "description": "Synthetic pagination row",
            "amount": Decimal("10.00"),
            "status": SubledgerStatus.POSTED,
        }
        ReceivableInvoice.objects.create(debtor=debtor, **common)
        PayableInvoice.objects.create(supplier=supplier, **common)

    view = FinanceSubledgerView()
    for side in ("receivable", "payable"):
        for page, expected_rows in ((1, 2), (2, 1)):
            request = Request(
                APIRequestFactory().get(
                    f"/api/v1/finance/subledger/{side}/ageing/",
                    {"as_of_date": "2026-12-31", "page_size": 2, "page": page},
                )
            )
            response = view._outstanding_report(request, ledger.hospital.id, side)
            assert len(response.data["data"]) == expected_rows
            assert response.data["meta"]["pagination"]["count"] == 3

        request = Request(
            APIRequestFactory().get(
                f"/api/v1/finance/subledger/{side}/ageing/",
                {"as_of_date": "2026-12-31", "page_size": 2, "page": 3},
            )
        )
        with pytest.raises(NotFound):
            view._outstanding_report(request, ledger.hospital.id, side)


@pytest.mark.django_db
def test_allocation_idempotency_key_reuse_with_different_payload_is_rejected(
    ledger, finance_api_client
):
    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="IDEMP-AR",
        name="Synthetic idempotency AR control",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=control,
        credit_account=ledger.revenue,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital,
        code="IDEMP-D-1",
        name="Synthetic idempotency debtor",
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="IDEMP-AR-1",
        invoice_date=date(2026, 11, 1),
        due_date=date(2026, 11, 30),
        description="Synthetic idempotency invoice",
        amount=Decimal("100.00"),
        status=SubledgerStatus.POSTED,
    )
    voucher = FinanceVoucher.objects.create(
        hospital=ledger.hospital,
        voucher_number="IDEMP-RCPT-1",
        voucher_type="receipt",
        voucher_date=date(2026, 11, 2),
        period=ledger.period,
        purpose="Synthetic idempotency receipt",
        amount=Decimal("100.00"),
        debit_account=ledger.cash,
        credit_account=control,
        status=FinanceVoucherStatus.POSTED,
    )
    payload = {
        "voucher_id": str(voucher.id),
        "invoice_id": str(invoice.id),
        "amount": "40.00",
        "idempotency_key": str(uuid.uuid4()),
    }
    first = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/", payload, format="json"
    )
    assert first.status_code == 201
    mismatched = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {**payload, "amount": "39.00"},
        format="json",
    )
    assert mismatched.status_code == 400
    allocations = SubledgerAllocation.objects.filter(
        hospital=ledger.hospital, voucher=voucher, reversed_at__isnull=True
    )
    assert allocations.count() == 1
    assert allocations.get().amount == Decimal("40.00")


@pytest.mark.django_db
def test_allocation_cannot_exceed_invoice_outstanding_across_vouchers(
    ledger, finance_api_client
):
    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="OUTSTANDING-AR",
        name="Synthetic outstanding AR control",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=control,
        credit_account=ledger.revenue,
    )
    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital,
        code="OUTSTANDING-D-1",
        name="Synthetic outstanding debtor",
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="OUTSTANDING-AR-1",
        invoice_date=date(2026, 11, 1),
        due_date=date(2026, 11, 30),
        description="Synthetic outstanding invoice",
        amount=Decimal("50.00"),
        status=SubledgerStatus.POSTED,
    )
    vouchers = [
        FinanceVoucher.objects.create(
            hospital=ledger.hospital,
            voucher_number=f"OUTSTANDING-RCPT-{number}",
            voucher_type="receipt",
            voucher_date=date(2026, 11, number),
            period=ledger.period,
            purpose="Synthetic outstanding allocation test",
            amount=amount,
            debit_account=ledger.cash,
            credit_account=control,
            status=FinanceVoucherStatus.POSTED,
        )
        for number, amount in ((2, Decimal("30.00")), (3, Decimal("50.00")))
    ]
    first = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {
            "voucher_id": str(vouchers[0].id),
            "invoice_id": str(invoice.id),
            "amount": "30.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert first.status_code == 201
    excess = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {
            "voucher_id": str(vouchers[1].id),
            "invoice_id": str(invoice.id),
            "amount": "21.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert excess.status_code == 400
    invoice.refresh_from_db()
    active = SubledgerAllocation.objects.filter(
        hospital=ledger.hospital, receivable_invoice=invoice, reversed_at__isnull=True
    )
    assert active.count() == 1
    assert active.get().amount == Decimal("30.00")
    assert invoice.amount - active.aggregate(total=Sum("amount"))["total"] == Decimal(
        "20.00"
    )


@pytest.mark.django_db
def test_voucher_cannot_be_allocated_across_parties_by_api_or_demo_seed(
    ledger, finance_api_client
):
    from django.core.management.base import CommandError

    from apps.finance.management.commands.seed_finance_demo import Command

    control = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="PARTY-AR",
        name="Synthetic party-bound AR control",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=control,
        credit_account=ledger.revenue,
    )
    first_debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="PARTY-D-1", name="Synthetic payer one"
    )
    second_debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="PARTY-D-2", name="Synthetic payer two"
    )
    invoices = [
        ReceivableInvoice.objects.create(
            hospital=ledger.hospital,
            debtor=debtor,
            invoice_number=f"PARTY-AR-{index}",
            invoice_date=date(2026, 11, 1),
            due_date=date(2026, 11, 30),
            description="Synthetic party allocation test",
            amount=Decimal("50.00"),
            status=SubledgerStatus.POSTED,
        )
        for index, debtor in ((1, first_debtor), (2, second_debtor))
    ]
    voucher = FinanceVoucher.objects.create(
        hospital=ledger.hospital,
        voucher_number="PARTY-RCPT-1",
        voucher_type="receipt",
        voucher_date=date(2026, 11, 2),
        period=ledger.period,
        counterparty=first_debtor.name,
        purpose="Synthetic one-party receipt",
        amount=Decimal("50.00"),
        debit_account=ledger.cash,
        credit_account=control,
        status=FinanceVoucherStatus.POSTED,
    )
    first = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {
            "voucher_id": str(voucher.id),
            "invoice_id": str(invoices[0].id),
            "amount": "10.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert first.status_code == 201
    second = finance_api_client.post(
        "/api/v1/finance/subledger/ar/allocate/",
        {
            "voucher_id": str(voucher.id),
            "invoice_id": str(invoices[1].id),
            "amount": "10.00",
            "idempotency_key": str(uuid.uuid4()),
        },
        format="json",
    )
    assert second.status_code == 400
    with pytest.raises(CommandError, match="another party"):
        Command()._ensure_demo_allocation(
            hospital=ledger.hospital,
            invoice=invoices[1],
            voucher=voucher,
            side="receivable",
            amount=Decimal("10.00"),
            user=ledger.actor,
        )
    assert SubledgerAllocation.objects.filter(
        hospital=ledger.hospital, voucher=voucher, reversed_at__isnull=True
    ).count() == 1


@pytest.mark.django_db
def test_demo_seed_allocation_is_audited_idempotent_and_balance_bounded(ledger):
    from django.core.management.base import CommandError

    from apps.finance.management.commands.seed_finance_demo import Command

    debtor = DebtorAccount.objects.create(
        hospital=ledger.hospital, code="SEED-ALLOC-D", name="Synthetic seed debtor"
    )
    invoice = ReceivableInvoice.objects.create(
        hospital=ledger.hospital,
        debtor=debtor,
        invoice_number="SEED-ALLOC-AR-1",
        invoice_date=date(2026, 11, 1),
        due_date=date(2026, 11, 30),
        description="Synthetic seed allocation test",
        amount=Decimal("50.00"),
        status=SubledgerStatus.POSTED,
    )
    voucher = FinanceVoucher.objects.create(
        hospital=ledger.hospital,
        voucher_number="SEED-ALLOC-RCPT-1",
        voucher_type="receipt",
        voucher_date=date(2026, 11, 2),
        period=ledger.period,
        counterparty=debtor.name,
        purpose="Synthetic seed allocation test",
        amount=Decimal("50.00"),
        debit_account=ledger.cash,
        credit_account=ledger.revenue,
        status=FinanceVoucherStatus.POSTED,
    )
    command = Command()
    allocation = command._ensure_demo_allocation(
        hospital=ledger.hospital,
        invoice=invoice,
        voucher=voucher,
        side="receivable",
        amount=Decimal("30.00"),
        user=ledger.actor,
    )
    replay = command._ensure_demo_allocation(
        hospital=ledger.hospital,
        invoice=invoice,
        voucher=voucher,
        side="receivable",
        amount=Decimal("30.00"),
        user=ledger.actor,
    )
    assert replay.id == allocation.id
    assert SubledgerAllocation.objects.filter(
        hospital=ledger.hospital, voucher=voucher
    ).count() == 1
    assert AuditEvent.objects.filter(
        resource_id=allocation.id,
        action="finance.receivable.allocation_created",
        after_snapshot__source="FIN demo initializer",
    ).exists()
    with pytest.raises(CommandError, match="differs from the fixture"):
        command._ensure_demo_allocation(
            hospital=ledger.hospital,
            invoice=invoice,
            voucher=voucher,
            side="receivable",
            amount=Decimal("31.00"),
            user=ledger.actor,
        )
