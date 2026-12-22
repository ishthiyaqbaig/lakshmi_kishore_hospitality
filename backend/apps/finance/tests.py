import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import (
    DatabaseError,
    close_old_connections,
    connection,
    connections,
    transaction,
)
from django.db.models import Sum
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.test import APIClient, APIRequestFactory

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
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
from apps.integration.models import IntegrationInbox, IntegrationOutbox, OutboxStatus
from apps.payroll.models import (
    AccountingBatchStatus,
    PayrollAccountingBatch,
    PayrollPeriod,
    PayrollRun,
    PayrollRunStatus,
)
from apps.procurement.models import Supplier

from .attachment_services import (
    scan_expense_evidence,
    scan_journal_attachment,
    upload_journal_attachment,
)
from .models import (
    AccountType,
    DebtorAccount,
    FinanceAccount,
    FinanceAttachmentStatus,
    FinanceBankAccount,
    FinanceBankStatementImport,
    FinanceBankStatementLine,
    FinanceContraVoucher,
    FinanceCostCentre,
    FinanceExpenseApprovalAttempt,
    FinanceExpenseApprovalAuthority,
    FinanceExpenseApprovalDecision,
    FinanceExpenseApprovalStage,
    FinanceExpenseCategory,
    FinanceExpenseDecision,
    FinanceExpenseDraft,
    FinanceExpenseDraftStatus,
    FinanceFinancialAdjustment,
    FinanceExpenseEvidence,
    FinanceExpenseEvidencePolicy,
    FinanceExpensePayout,
    FinancePaymentVoucher,
    FinancePettyCashCustodianAssignment,
    FinancePettyCashFund,
    FinancePettyCashMovement,
    FinancePostingMapping,
    FinanceReceiptVoucher,
    FinanceVoucher,
    FinanceVoucherStatus,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerStatus,
)
from .serializers import FinanceBankAccountSerializer
from .services import (
    _parse_bank_statement_csv,
    approve_journal_entry,
    close_financial_period,
    close_fiscal_year,
    consume_settlement_outbox,
    create_expense_accounting_entry,
    create_finance_voucher,
    create_financial_adjustment,
    create_petty_cash_movement,
    decide_finance_voucher,
    create_fiscal_year,
    create_journal_entry,
    decide_expense,
    import_bank_statement,
    match_bank_statement_line,
    post_finance_voucher,
    post_financial_adjustment,
    post_petty_cash_movement,
    submit_finance_voucher,
    submit_specialized_voucher,
    transition_petty_cash_movement,
    post_journal_entry,
    post_payroll_accounting_batch,
    reconcile_bank_statement_line,
    reject_journal_entry,
    request_expense_payout,
    reverse_journal_entry,
    submit_journal_entry,
    update_draft_journal_entry,
    update_expense_payout,
)
from .views import FinanceSubledgerView, GeneralLedgerView


def clean_finance_attachment_scanner(binary_file, attachment):
    assert binary_file.read(5) == b"%PDF-"
    assert attachment.file_size_bytes > 0
    return "clean"


def infected_finance_attachment_scanner(binary_file, attachment):
    binary_file.read(1)
    return "infected"


@pytest.fixture
def ledger():
    hospital = HospitalProfile.objects.create(
        hospital_code="FIN-T", hospital_name="Finance test hospital"
    )
    department = Department.objects.create(
        hospital=hospital,
        code="FIN-TEST",
        name="Finance test department",
        is_clinical=False,
    )
    actor = User.objects.create_user(
        "finance-test",
        "StrongPass123!",
        first_name="Finance",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    reviewer = User.objects.create_user(
        "finance-reviewer",
        "StrongPass456!",
        first_name="Finance Reviewer",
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
        reviewer=reviewer,
        period=period,
        cash=cash,
        revenue=revenue,
    )


def _finance_dashboard_api_client(
    *, user, hospital, grant_report_permission=True, extra_permissions=()
):
    """Build a real session-authenticated Finance API client with a hospital grant."""
    now = timezone.now()
    suffix = uuid.uuid4().hex[:12]
    department = Department.objects.create(
        hospital=hospital,
        code=f"FIN-DASH-{suffix}",
        name=f"Finance dashboard test {suffix}",
    )
    role = Role.objects.create(
        code=f"FIN-DASH-{suffix}", name=f"Finance dashboard test {suffix}"
    )
    workspace, _ = Workspace.objects.get_or_create(
        slug="finance",
        defaults={
            "portal_index": 16,
            "name": "Finance",
            "audience": "staff",
        },
    )
    permission_specs = list(extra_permissions)
    if grant_report_permission:
        permission_specs.append(("report", PermissionAction.VIEW))
    for resource_code, action in permission_specs:
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code=resource_code,
            action=action,
        )
        RolePermission.objects.get_or_create(
            role=role,
            permission=permission,
            scope_type=ScopeType.HOSPITAL,
        )
    user_role = UserRole.objects.create(
        user=user,
        role=role,
        department=department,
        valid_from=now,
        assigned_by=user,
        is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=workspace,
        valid_from=now,
        approved_by=user,
    )
    raw_token = f"finance-dashboard-{uuid.uuid4()}"
    UserSession.objects.create(
        user=user,
        session_hash=hash_session_token(raw_token),
        active_grant=grant,
        expires_at=now + timedelta(hours=2),
    )
    client = APIClient()
    client.force_login(user)
    session = client.session
    session["nc_session_token"] = raw_token
    session["active_grant_id"] = str(grant.id)
    session["active_workspace_slug"] = workspace.slug
    session.save()
    return client


def _dashboard_journal_lines(
    *, cash, revenue, expense=None, income, expenses=Decimal("0.00")
):
    lines = []
    if income:
        lines.extend(
            [
                {"account_id": cash.id, "debit": str(income)},
                {"account_id": revenue.id, "credit": str(income)},
            ]
        )
    if expenses:
        assert expense is not None
        lines.extend(
            [
                {"account_id": expense.id, "debit": str(expenses)},
                {"account_id": cash.id, "credit": str(expenses)},
            ]
        )
    return lines


def _post_dashboard_journal(
    *,
    hospital,
    period,
    actor,
    reviewer,
    entry_number,
    entry_date,
    lines,
    description="Synthetic dashboard movement",
    source_system="manual",
):
    entry = create_journal_entry(
        hospital_id=hospital.id,
        actor=actor,
        request=None,
        data={
            "period_id": period.id,
            "entry_number": entry_number,
            "entry_date": entry_date,
            "description": description,
            "source_system": source_system,
            "lines": lines,
        },
    )
    entry = submit_journal_entry(
        hospital_id=hospital.id, entry_id=entry.id, actor=actor, request=None
    )
    entry = approve_journal_entry(
        hospital_id=hospital.id, entry_id=entry.id, actor=reviewer, request=None
    )
    return post_journal_entry(
        hospital_id=hospital.id, entry_id=entry.id, actor=actor, request=None
    )


def _approve_and_post_entry(ledger, entry, *, hospital_id=None):
    hospital_id = hospital_id or ledger.hospital.id
    entry = submit_journal_entry(
        hospital_id=hospital_id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=hospital_id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    return post_journal_entry(
        hospital_id=hospital_id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )


def _approve_and_post_voucher(ledger, voucher):
    voucher = submit_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.actor, request=None,
    )
    voucher = decide_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.reviewer, request=None, approved=True,
    )
    return post_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.actor, request=None,
    )


def _posted_invoice_test_journal(ledger, *, entry_number, amount):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": entry_number,
            "entry_date": date(2026, 12, 1),
            "description": entry_number,
            "lines": [
                {"account_id": ledger.cash.id, "debit": str(amount)},
                {"account_id": ledger.revenue.id, "credit": str(amount)},
            ],
        },
    )
    return _approve_and_post_entry(ledger, entry)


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
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(ValidationError, match="cannot approve"):
        approve_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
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
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM fin_journal_entries WHERE id = %s", [posted.id])
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.bulk_create(
            [
                JournalEntry(
                    hospital=ledger.hospital,
                    period=ledger.period,
                    entry_number="FIN-POSTED-INSERT",
                    entry_date=date(2026, 4, 1),
                    description="Must not insert as posted",
                    status=JournalEntryStatus.POSTED,
                )
            ]
        )
    line = JournalLine.objects.filter(entry=posted).first()
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(id=line.id).update(description="bypass model guard")
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(id=line.id).delete()
    draft = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-TEST-MOVE",
        entry_date=date(2026, 4, 2),
        description="Draft destination",
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(id=line.id).update(entry=draft)
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.bulk_create(
            [
                JournalLine(
                    entry=posted,
                    account=ledger.cash,
                    debit=Decimal("1.00"),
                    credit=Decimal("0.00"),
                )
            ]
        )


@pytest.mark.django_db
def test_journal_line_trigger_rejects_direct_insert_and_move_into_posted_entry(ledger):
    draft = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-TRIGGER-MOVE-SOURCE",
        entry_date=date(2026, 4, 3),
        description="Draft source for reassignment regression",
        created_by_id=ledger.actor.id,
    )
    movable_line = JournalLine.objects.create(
        entry=draft,
        account=ledger.cash,
        debit=Decimal("5.00"),
        credit=Decimal("0.00"),
    )
    assert (
        JournalLine.objects.filter(id=movable_line.id).update(
            description="Draft line update remains allowed"
        )
        == 1
    )
    movable_line.refresh_from_db()
    assert movable_line.description == "Draft line update remains allowed"
    deletable_line = JournalLine.objects.create(
        entry=draft,
        account=ledger.revenue,
        debit=Decimal("0.00"),
        credit=Decimal("5.00"),
    )
    deletable_line_id = deletable_line.id
    deletable_line.delete()
    assert not JournalLine.objects.filter(id=deletable_line_id).exists()

    posted = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TRIGGER-POSTED-TARGET",
            "entry_date": date(2026, 4, 3),
            "description": "Balanced target for trigger regression",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "5.00"},
                {"account_id": ledger.revenue.id, "credit": "5.00"},
            ],
        },
    )
    posted = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=posted.id,
        actor=ledger.actor,
        request=None,
    )
    posted = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=posted.id,
        actor=ledger.reviewer,
        request=None,
    )
    posted = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=posted.id,
        actor=ledger.actor,
        request=None,
    )
    assert posted.status == JournalEntryStatus.POSTED

    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(id=movable_line.id).update(entry_id=posted.id)

    now = timezone.now()
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            """
            INSERT INTO fin_journal_lines
                (id, created_at, updated_at, is_active, description,
                 entry_id, account_id, debit, credit)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                uuid.uuid4(),
                now,
                now,
                True,
                "Direct SQL insert must be blocked",
                posted.id,
                ledger.cash.id,
                Decimal("1.00"),
                Decimal("0.00"),
            ],
        )


@pytest.mark.django_db
def test_finance_account_hierarchy_rejects_cross_hospital_parent_and_cycles(ledger):
    parent = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="TREE-1",
        name="Root",
        account_type=AccountType.ASSET,
    )
    child = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="TREE-2",
        name="Child",
        account_type=AccountType.ASSET,
        parent=parent,
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-TREE-OTHER", hospital_name="Other hierarchy"
    )
    foreign_parent = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="TREE-FOREIGN",
        name="Foreign root",
        account_type=AccountType.ASSET,
    )
    with pytest.raises(PermissionError, match="same hospital"):
        FinanceAccount.objects.create(
            hospital=ledger.hospital,
            code="TREE-3",
            name="Invalid child",
            account_type=AccountType.ASSET,
            parent=foreign_parent,
        )
    parent.parent = child
    with pytest.raises(PermissionError, match="cannot contain cycles"):
        parent.save(update_fields=["parent"])
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceAccount.objects.filter(id=parent.id).update(parent_id=child.id)


@pytest.mark.django_db
def test_finance_account_database_hierarchy_guard_rejects_cross_hospital_parent(
    ledger,
):
    child = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="TREE-DB-CHILD",
        name="Local child",
        account_type=AccountType.ASSET,
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-TREE-DB-OTHER", hospital_name="Other DB hierarchy"
    )
    foreign_parent = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="TREE-DB-FOREIGN",
        name="Foreign parent",
        account_type=AccountType.ASSET,
    )

    # QuerySet.update bypasses FinanceAccount.save(); the database trigger must
    # still reject the cross-hospital relationship.
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceAccount.objects.filter(id=child.id).update(parent_id=foreign_parent.id)

    child.refresh_from_db()
    assert child.parent_id is None


@pytest.mark.django_db
def test_finance_account_identity_cannot_change_after_journal_use(ledger):
    create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-ACCOUNT-LOCK",
            "entry_date": date(2026, 4, 1),
            "description": "Account identity fixture",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "7.00"},
                {"account_id": ledger.revenue.id, "credit": "7.00"},
            ],
        },
    )
    ledger.cash.name = "Cash renamed"
    with pytest.raises(
        PermissionError, match="cannot change its code, name, type, or normal balance"
    ):
        ledger.cash.save(update_fields=["name"])
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_accounts SET account_type = %s WHERE id = %s",
            ["liability", ledger.cash.id],
        )


@pytest.mark.django_db
def test_submitted_and_approved_journals_cannot_be_hard_deleted(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-NO-DELETE",
            "entry_date": date(2026, 4, 1),
            "description": "Workflow history is retained",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "5.00"},
                {"account_id": ledger.revenue.id, "credit": "5.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(PermissionError, match="cannot be hard-deleted"):
        entry.delete()
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM fin_journal_entries WHERE id = %s", [entry.id])
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    with pytest.raises(PermissionError, match="cannot be hard-deleted"):
        entry.delete()
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM fin_journal_entries WHERE id = %s", [entry.id])


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status",
    [
        JournalEntryStatus.SUBMITTED,
        JournalEntryStatus.APPROVED,
        JournalEntryStatus.REJECTED,
        JournalEntryStatus.POSTED,
    ],
)
def test_database_rejects_journal_creation_outside_draft(status, ledger):
    with pytest.raises(PermissionError, match="created as drafts"):
        JournalEntry.objects.create(
            hospital=ledger.hospital,
            period=ledger.period,
            entry_number=f"FIN-NON-DRAFT-{status}",
            entry_date=date(2026, 4, 1),
            description="Must use the lifecycle",
            status=status,
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.bulk_create(
            [
                JournalEntry(
                    hospital=ledger.hospital,
                    period=ledger.period,
                    entry_number=f"FIN-BULK-NON-DRAFT-{status}",
                    entry_date=date(2026, 4, 1),
                    description="Must use the database lifecycle",
                    status=status,
                )
            ]
        )


@pytest.mark.django_db
def test_database_posting_trigger_enforces_approval_balance_and_open_period(ledger):
    unbalanced = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DB-UNBALANCED",
            "entry_date": date(2026, 4, 1),
            "description": "Unbalanced system journal",
            "source_system": "FR-PRL",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "9.00"},
                {"account_id": ledger.revenue.id, "credit": "8.00"},
            ],
        },
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=unbalanced.id).update(
            status=JournalEntryStatus.POSTED,
            posted_at=timezone.now(),
            total_debit=Decimal("9.00"),
            total_credit=Decimal("8.00"),
        )

    forged_system_source = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DB-FORGED-SOURCE",
            "entry_date": date(2026, 4, 1),
            "description": "A source label is not integration authority",
            "source_system": "FR-PRL",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "6.00"},
                {"account_id": ledger.revenue.id, "credit": "6.00"},
            ],
        },
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=forged_system_source.id).update(
            status=JournalEntryStatus.POSTED,
            posted_at=timezone.now(),
            total_debit=Decimal("6.00"),
            total_credit=Decimal("6.00"),
        )

    manual = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DB-MANUAL",
            "entry_date": date(2026, 4, 1),
            "description": "Manual journal requires approval",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "4.00"},
                {"account_id": ledger.revenue.id, "credit": "4.00"},
            ],
        },
    )
    with pytest.raises(ValidationError, match="trusted system-generated"):
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=manual.id,
            actor=ledger.actor,
            request=None,
            system_generated=True,
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=manual.id).update(
            status=JournalEntryStatus.POSTED,
            posted_at=timezone.now(),
            total_debit=Decimal("4.00"),
            total_credit=Decimal("4.00"),
        )

    closed_period_entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DB-CLOSED-PERIOD",
            "entry_date": date(2026, 4, 1),
            "description": "Closed period posting blocked",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "3.00"},
                {"account_id": ledger.revenue.id, "credit": "3.00"},
            ],
        },
    )
    closed_period_entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=closed_period_entry.id,
        actor=ledger.actor,
        request=None,
    )
    closed_period_entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=closed_period_entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    FinancialPeriod.objects.filter(id=ledger.period.id).update(status="closed")
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=closed_period_entry.id).update(
            status=JournalEntryStatus.POSTED,
            posted_at=timezone.now(),
            total_debit=Decimal("3.00"),
            total_credit=Decimal("3.00"),
        )


@pytest.mark.django_db
def test_database_approval_trigger_rejects_creator_as_checker(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DB-SELF-CHECK",
            "entry_date": date(2026, 4, 1),
            "description": "Creator cannot approve",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "2.00"},
                {"account_id": ledger.revenue.id, "credit": "2.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=entry.id).update(
            status=JournalEntryStatus.APPROVED,
            approved_by_id=ledger.actor.id,
            approved_at=timezone.now(),
        )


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
        submit_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
    assert JournalEntry.objects.get(id=entry.id).status == JournalEntryStatus.DRAFT
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-OTHER", hospital_name="Other hospital"
    )
    with pytest.raises(NotFound, match="Journal entry was not found"):
        post_journal_entry(
            hospital_id=other_hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )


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
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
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
    assert JournalEntry.objects.get(id=entry.id).status == JournalEntryStatus.APPROVED


@pytest.mark.django_db
def test_rejected_journal_cannot_be_posted_and_reviewer_is_separate(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-REJECT",
            "entry_date": date(2026, 4, 1),
            "description": "Reject workflow",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "3.00"},
                {"account_id": ledger.revenue.id, "credit": "3.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(ValidationError, match="cannot reject"):
        reject_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            reason="same maker",
            request=None,
        )
    entry = reject_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        reason="Supporting reference is missing",
        request=None,
    )
    assert entry.status == JournalEntryStatus.REJECTED
    with pytest.raises(ValidationError, match="approved"):
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.reviewer,
            request=None,
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=entry.id).update(
            status=JournalEntryStatus.POSTED
        )


@pytest.mark.django_db
def test_database_freezes_journal_lines_and_content_after_submission(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-FROZEN",
            "entry_date": date(2026, 4, 1),
            "description": "Submitted content",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "2.00"},
                {"account_id": ledger.revenue.id, "credit": "2.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalEntry.objects.filter(id=entry.id).update(
            description="bypass submitted-state service"
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.bulk_create(
            [
                JournalLine(
                    entry=entry,
                    account=ledger.cash,
                    debit=Decimal("2.00"),
                    credit=Decimal("0.00"),
                )
            ]
        )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.filter(entry_id=entry.id).update(
            description="bypass approved-state service"
        )
    assert entry.status == JournalEntryStatus.APPROVED


@pytest.mark.django_db
def test_reversal_creates_linked_opposite_draft_and_is_idempotent(ledger):
    original = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-TEST-REV",
            "entry_date": date(2026, 4, 1),
            "description": "Original",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "17.25"},
                {"account_id": ledger.revenue.id, "credit": "17.25"},
            ],
        },
    )
    original = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.actor,
        request=None,
    )
    original = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.reviewer,
        request=None,
    )
    original = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.actor,
        request=None,
    )
    reversal = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.actor,
        request=None,
        period_id=ledger.period.id,
        reversal_date=date(2026, 5, 1),
        reason="Correct the source amount",
    )
    replay = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        actor=ledger.actor,
        request=None,
        period_id=ledger.period.id,
        reversal_date=date(2026, 5, 1),
        reason="Correct the source amount",
    )
    assert replay.id == reversal.id
    assert reversal.reversal_of_id == original.id
    assert reversal.status == JournalEntryStatus.DRAFT
    assert reversal.reversal_reason == "Correct the source amount"
    assert list(
        reversal.lines.order_by("account_id").values_list(
            "account_id", "debit", "credit"
        )
    ) == list(
        original.lines.order_by("account_id").values_list(
            "account_id", "credit", "debit"
        )
    )


@pytest.mark.django_db
def test_fiscal_year_rejects_overlap_and_closes_only_after_periods(ledger):
    year = create_fiscal_year(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "name": "FY 2026",
            "starts_on": date(2026, 1, 1),
            "ends_on": date(2026, 12, 31),
        },
    )
    with pytest.raises(ValidationError, match="after its start date"):
        create_fiscal_year(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "name": "Zero length",
                "starts_on": date(2027, 1, 1),
                "ends_on": date(2027, 1, 1),
            },
        )
    with pytest.raises(ValidationError, match="may not overlap"):
        create_fiscal_year(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "name": "Overlapping",
                "starts_on": date(2026, 7, 1),
                "ends_on": date(2027, 6, 30),
            },
        )
    ledger.period.fiscal_year = year
    ledger.period.save(update_fields=["fiscal_year"])
    with pytest.raises(ValidationError, match="periods.*must be closed"):
        close_fiscal_year(
            hospital_id=ledger.hospital.id,
            fiscal_year_id=year.id,
            actor=ledger.actor,
            request=None,
        )


@pytest.mark.django_db
def test_general_ledger_opening_running_and_trial_balance_reconcile(
    ledger, monkeypatch
):
    from .views import GeneralLedgerView, TrialBalanceView

    for number, entry_date, debit_account, credit_account, amount in (
        ("FIN-LEDGER-1", date(2026, 4, 1), ledger.cash, ledger.revenue, "10.00"),
        ("FIN-LEDGER-2", date(2026, 4, 2), ledger.revenue, ledger.cash, "2.00"),
    ):
        entry = create_journal_entry(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "period_id": ledger.period.id,
                "entry_number": number,
                "entry_date": entry_date,
                "description": number,
                "lines": [
                    {"account_id": debit_account.id, "debit": amount},
                    {"account_id": credit_account.id, "credit": amount},
                ],
            },
        )
        submit_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )
        approve_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.reviewer,
            request=None,
        )
        post_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
        )

    monkeypatch.setattr(GeneralLedgerView, "permission_classes", [])
    monkeypatch.setattr(
        GeneralLedgerView, "hospital_id", lambda _self, _request: ledger.hospital.id
    )
    request = APIRequestFactory().get(
        "/api/v1/finance/ledger/", {"from": "2026-04-02", "to": "2026-04-02"}
    )
    ledger_response = GeneralLedgerView.as_view()(request, account_id=ledger.cash.id)
    assert ledger_response.status_code == 200
    ledger_data = ledger_response.data["data"]
    assert ledger_data["opening_balance"] == "10.00"
    assert ledger_data["entries"][0]["running_balance"] == "8.00"
    assert ledger_data["closing_balance"] == "8.00"
    search_request = APIRequestFactory().get(
        "/api/v1/finance/ledger/",
        {"from": "2026-04-01", "to": "2026-04-02", "journal_reference": "FIN-LEDGER-2"},
    )
    searched = GeneralLedgerView.as_view()(
        search_request, account_id=ledger.cash.id
    ).data["data"]
    assert len(searched["entries"]) == 1
    assert searched["entries"][0]["running_balance"] == "8.00"
    assert searched["closing_balance"] == "8.00"

    monkeypatch.setattr(TrialBalanceView, "permission_classes", [])
    monkeypatch.setattr(
        TrialBalanceView, "hospital_id", lambda _self, _request: ledger.hospital.id
    )
    tb_request = APIRequestFactory().get("/api/v1/finance/trial-balance/")
    tb_response = TrialBalanceView.as_view()(tb_request)
    assert tb_response.status_code == 200
    tb_data = tb_response.data["data"]
    assert tb_data["is_balanced"] is True
    assert tb_data["total_debit"] == tb_data["total_credit"] == "8.00"


@pytest.mark.django_db
def test_payroll_batch_requires_explicit_account_mapping_and_is_idempotent(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-PRL-OTHER",
        hospital_name="Other active payroll hospital",
    )
    assert other_hospital.is_active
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
        hospital=ledger.hospital,
        payroll_run=run,
        journal_lines=[
            {"account_code": "FIN-WAGES", "debit": "100.00", "credit": "0.00"},
            {"account_code": "FIN-PAYABLE", "debit": "0.00", "credit": "100.00"},
        ],
        total_debit=Decimal("100.00"),
        total_credit=Decimal("100.00"),
    )
    with pytest.raises(ValidationError, match="not found"):
        post_payroll_accounting_batch(
            hospital_id=other_hospital.id,
            batch_id=batch.id,
            actor=ledger.actor,
            request=None,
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
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-MAP-OTHER",
        hospital_name="Other active mapping hospital",
    )
    assert other_hospital.is_active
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
        hospital=ledger.hospital,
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
def test_finance_dashboard_and_statements_are_derived_from_posted_lines(
    ledger, monkeypatch
):
    from .views import BalanceSheetView, FinanceDashboardView, ProfitAndLossView

    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-REPORT-EXP",
        name="Synthetic report expense",
        account_type=AccountType.EXPENSE,
    )

    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-REPORT-1",
            "entry_date": date(2026, 4, 1),
            "description": "Synthetic report fixture",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "60.00"},
                {"account_id": expense.id, "debit": "10.00"},
                {"account_id": ledger.revenue.id, "credit": "70.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )

    for view in (FinanceDashboardView, ProfitAndLossView, BalanceSheetView):
        monkeypatch.setattr(view, "permission_classes", [])
        monkeypatch.setattr(
            view, "hospital_id", lambda _self, _request: ledger.hospital.id
        )
    dashboard = FinanceDashboardView.as_view()(
        APIRequestFactory().get("/api/v1/finance/dashboard/")
    )
    assert dashboard.data["data"]["income"] == "70.00"
    assert dashboard.data["data"]["expenses"] == "10.00"
    assert dashboard.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-04", "income": "70.00", "expenses": "10.00"}
    ]
    assert dashboard.data["data"]["cash_and_bank_balances"] is None
    out_of_range = FinanceDashboardView.as_view()(
        APIRequestFactory().get(
            "/api/v1/finance/dashboard/",
            {"from": "2026-05-01", "to": "2026-05-31"},
        )
    )
    assert out_of_range.data["data"]["revenue_expense_trends"] == []
    profit = ProfitAndLossView.as_view()(
        APIRequestFactory().get("/api/v1/finance/reports/profit-and-loss/")
    )
    assert profit.data["data"]["net_result"] == "60.00"
    assert profit.data["data"]["complete"] is False
    balance = BalanceSheetView.as_view()(
        APIRequestFactory().get(
            "/api/v1/finance/reports/balance-sheet/", {"to": "2026-12-31"}
        )
    )
    assert balance.data["data"]["assets"] == "60.00"
    assert balance.data["data"]["opening_balances_complete"] is False


@pytest.mark.django_db
def test_finance_dashboard_api_accepts_authenticated_report_reader(ledger):
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get("/api/v1/finance/dashboard/")

    assert response.status_code == 200
    assert response.data["data"]["revenue_expense_trends"] == []


@pytest.mark.django_db
def test_finance_dashboard_api_rejects_unauthenticated_request():
    response = APIClient().get("/api/v1/finance/dashboard/")

    assert response.status_code == 401


@pytest.mark.django_db
def test_finance_dashboard_api_rejects_authenticated_user_without_report_permission(
    ledger,
):
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )

    response = client.get("/api/v1/finance/dashboard/")

    assert response.status_code == 403


@pytest.mark.django_db
def test_finance_dashboard_api_filters_dates_and_aggregates_calendar_months(ledger):
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-DASH-DATE-EXP",
        name="Dashboard date test expense",
        account_type=AccountType.EXPENSE,
    )
    movements = [
        ("FIN-DASH-DATE-OUT", date(2026, 1, 10), Decimal("100.00"), Decimal("10.00")),
        ("FIN-DASH-DATE-JAN1", date(2026, 1, 20), Decimal("20.10"), Decimal("2.35")),
        ("FIN-DASH-DATE-JAN2", date(2026, 1, 28), Decimal("0.15"), Decimal("0.10")),
        ("FIN-DASH-DATE-FEB", date(2026, 2, 2), Decimal("30.00"), Decimal("3.20")),
    ]
    for entry_number, entry_date, income, expenses in movements:
        _post_dashboard_journal(
            hospital=ledger.hospital,
            period=ledger.period,
            actor=ledger.actor,
            reviewer=ledger.reviewer,
            entry_number=entry_number,
            entry_date=entry_date,
            lines=_dashboard_journal_lines(
                cash=ledger.cash,
                revenue=ledger.revenue,
                expense=expense,
                income=income,
                expenses=expenses,
            ),
        )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get(
        "/api/v1/finance/dashboard/",
        {"from": "2026-01-15", "to": "2026-02-28"},
    )

    assert response.status_code == 200
    assert response.data["data"]["income"] == "50.25"
    assert response.data["data"]["expenses"] == "5.65"
    assert response.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-01", "income": "20.25", "expenses": "2.45"},
        {"month": "2026-02", "income": "30.00", "expenses": "3.20"},
    ]


@pytest.mark.django_db
def test_finance_dashboard_api_filters_by_period_and_fiscal_year(ledger):
    fiscal_year_2026 = FiscalYear.objects.create(
        hospital=ledger.hospital,
        name="Dashboard FY 2026",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    ledger.period.fiscal_year = fiscal_year_2026
    ledger.period.save(update_fields=["fiscal_year"])
    fiscal_year_2027 = FiscalYear.objects.create(
        hospital=ledger.hospital,
        name="Dashboard FY 2027",
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    period_2027 = FinancialPeriod.objects.create(
        hospital=ledger.hospital,
        fiscal_year=fiscal_year_2027,
        name="Dashboard period 2027",
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-DASH-FY-EXP",
        name="Dashboard fiscal year test expense",
        account_type=AccountType.EXPENSE,
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=ledger.period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-FY-2026",
        entry_date=date(2026, 4, 15),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            expense=expense,
            income=Decimal("25.05"),
            expenses=Decimal("3.15"),
        ),
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=period_2027,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-FY-2027",
        entry_date=date(2027, 4, 15),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            expense=expense,
            income=Decimal("90.70"),
            expenses=Decimal("8.40"),
        ),
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    period_response = client.get(
        "/api/v1/finance/dashboard/", {"period_id": ledger.period.id}
    )
    fiscal_year_response = client.get(
        "/api/v1/finance/dashboard/",
        {"fiscal_year_id": fiscal_year_2027.id},
    )

    assert period_response.status_code == 200
    assert period_response.data["data"]["income"] == "25.05"
    assert period_response.data["data"]["expenses"] == "3.15"
    assert period_response.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-04", "income": "25.05", "expenses": "3.15"}
    ]
    assert fiscal_year_response.status_code == 200
    assert fiscal_year_response.data["data"]["income"] == "90.70"
    assert fiscal_year_response.data["data"]["expenses"] == "8.40"
    assert fiscal_year_response.data["data"]["revenue_expense_trends"] == [
        {"month": "2027-04", "income": "90.70", "expenses": "8.40"}
    ]


@pytest.mark.django_db
def test_finance_dashboard_api_isolates_journal_data_by_hospital(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-DASH-OTHER",
        hospital_name="Other synthetic dashboard hospital",
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Other hospital dashboard period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    other_cash = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-DASH-OTHER-CASH",
        name="Other hospital cash",
        account_type=AccountType.ASSET,
    )
    other_revenue = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-DASH-OTHER-REV",
        name="Other hospital revenue",
        account_type=AccountType.REVENUE,
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=ledger.period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-HOSPITAL-OWN",
        entry_date=date(2026, 4, 1),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            income=Decimal("12.34"),
        ),
    )
    _post_dashboard_journal(
        hospital=other_hospital,
        period=other_period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-HOSPITAL-OTHER",
        entry_date=date(2026, 4, 1),
        lines=_dashboard_journal_lines(
            cash=other_cash,
            revenue=other_revenue,
            income=Decimal("999.99"),
        ),
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get("/api/v1/finance/dashboard/")

    assert response.status_code == 200
    assert response.data["data"]["income"] == "12.34"
    assert response.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-04", "income": "12.34", "expenses": "0.00"}
    ]


@pytest.mark.django_db
def test_finance_dashboard_api_excludes_opening_and_unposted_entries_and_tracks_reversal(
    ledger,
):
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-DASH-REV-EXP",
        name="Dashboard reversal test expense",
        account_type=AccountType.EXPENSE,
    )
    liability = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-DASH-OPEN-LIAB",
        name="Dashboard synthetic opening liability",
        account_type=AccountType.LIABILITY,
    )
    posted = _post_dashboard_journal(
        hospital=ledger.hospital,
        period=ledger.period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-REV-ORIGINAL",
        entry_date=date(2026, 6, 15),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            expense=expense,
            income=Decimal("50.00"),
            expenses=Decimal("8.00"),
        ),
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=ledger.period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DASH-OPENING",
        entry_date=date(2026, 1, 1),
        description="Synthetic opening balance fixture",
        source_system="FR-FIN-OPENING",
        lines=[
            {"account_id": ledger.cash.id, "debit": "500.00"},
            {"account_id": liability.id, "credit": "500.00"},
        ],
    )
    draft = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DASH-UNPOSTED-DRAFT",
            "entry_date": date(2026, 6, 16),
            "description": "Synthetic unposted draft",
            "lines": _dashboard_journal_lines(
                cash=ledger.cash,
                revenue=ledger.revenue,
                expense=expense,
                income=Decimal("200.00"),
                expenses=Decimal("30.00"),
            ),
        },
    )
    unposted = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-DASH-UNPOSTED-APPROVED",
            "entry_date": date(2026, 6, 17),
            "description": "Synthetic approved but unposted entry",
            "lines": _dashboard_journal_lines(
                cash=ledger.cash,
                revenue=ledger.revenue,
                expense=expense,
                income=Decimal("300.00"),
                expenses=Decimal("40.00"),
            ),
        },
    )
    submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=unposted.id,
        actor=ledger.actor,
        request=None,
    )
    approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=unposted.id,
        actor=ledger.reviewer,
        request=None,
    )
    unposted.refresh_from_db()
    reversal = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=posted.id,
        actor=ledger.actor,
        request=None,
        period_id=ledger.period.id,
        reversal_date=date(2026, 7, 2),
        reason="Synthetic dashboard reversal",
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    before_reversal_post = client.get("/api/v1/finance/dashboard/")

    assert draft.status == JournalEntryStatus.DRAFT
    assert unposted.status == JournalEntryStatus.APPROVED
    assert reversal.status == JournalEntryStatus.DRAFT
    assert before_reversal_post.data["data"]["income"] == "50.00"
    assert before_reversal_post.data["data"]["expenses"] == "8.00"
    assert before_reversal_post.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-06", "income": "50.00", "expenses": "8.00"}
    ]

    reversal = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=reversal.id,
        actor=ledger.actor,
        request=None,
    )
    approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=reversal.id,
        actor=ledger.reviewer,
        request=None,
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=reversal.id,
        actor=ledger.actor,
        request=None,
    )
    after_reversal_post = client.get("/api/v1/finance/dashboard/")

    assert after_reversal_post.status_code == 200
    assert after_reversal_post.data["data"]["income"] == "0.00"
    assert after_reversal_post.data["data"]["expenses"] == "0.00"
    assert after_reversal_post.data["data"]["revenue_expense_trends"] == [
        {"month": "2026-06", "income": "50.00", "expenses": "8.00"},
        {"month": "2026-07", "income": "-50.00", "expenses": "-8.00"},
    ]


@pytest.mark.django_db
def test_finance_dashboard_api_returns_empty_movement_for_empty_period(ledger):
    empty_period = FinancialPeriod.objects.create(
        hospital=ledger.hospital,
        name="Empty dashboard test period",
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get("/api/v1/finance/dashboard/", {"period_id": empty_period.id})

    assert response.status_code == 200
    assert response.data["data"]["income"] == "0.00"
    assert response.data["data"]["expenses"] == "0.00"
    assert response.data["data"]["revenue_expense_trends"] == []


@pytest.mark.django_db
def test_department_revenue_expense_report_reconciles_attributed_and_unattributed(
    ledger,
):
    fiscal_year = FiscalYear.objects.create(
        hospital=ledger.hospital,
        name="Department report test FY",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    ledger.period.fiscal_year = fiscal_year
    ledger.period.starts_on = date(2026, 4, 1)
    ledger.period.ends_on = date(2026, 4, 30)
    ledger.period.save(update_fields=["fiscal_year", "starts_on", "ends_on"])
    later_period = FinancialPeriod.objects.create(
        hospital=ledger.hospital,
        fiscal_year=fiscal_year,
        name="Department report later period",
        starts_on=date(2026, 5, 1),
        ends_on=date(2026, 12, 31),
    )
    next_fiscal_year = FiscalYear.objects.create(
        hospital=ledger.hospital,
        name="Department report next FY",
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    next_period = FinancialPeriod.objects.create(
        hospital=ledger.hospital,
        fiscal_year=next_fiscal_year,
        name="Department report next period",
        starts_on=date(2027, 1, 1),
        ends_on=date(2027, 12, 31),
    )
    department = Department.objects.create(
        hospital=ledger.hospital,
        code="FIN-DEPT-REPORT-1",
        name="Synthetic department one",
    )
    cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=department,
        code="FIN-CC-REPORT-1",
        name="Synthetic department one centre",
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="FIN-DEPT-REPORT-EXP",
        name="Synthetic department expense",
        account_type=AccountType.EXPENSE,
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=ledger.period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DEPT-REPORT-POSTED",
        entry_date=date(2026, 4, 10),
        lines=[
            {"account_id": ledger.cash.id, "debit": "120.00"},
            {
                "account_id": ledger.revenue.id,
                "credit": "100.00",
                "cost_centre_id": cost_centre.id,
            },
            {"account_id": ledger.revenue.id, "credit": "20.00"},
            {
                "account_id": expense.id,
                "debit": "20.00",
                "cost_centre_id": cost_centre.id,
            },
            {"account_id": expense.id, "debit": "5.00"},
            {"account_id": ledger.cash.id, "credit": "25.00"},
        ],
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=later_period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DEPT-REPORT-OUT-OF-RANGE",
        entry_date=date(2026, 5, 1),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            income=Decimal("10.00"),
        ),
    )
    _post_dashboard_journal(
        hospital=ledger.hospital,
        period=next_period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DEPT-REPORT-NEXT-FY",
        entry_date=date(2027, 1, 1),
        lines=_dashboard_journal_lines(
            cash=ledger.cash,
            revenue=ledger.revenue,
            income=Decimal("30.00"),
        ),
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get(
        "/api/v1/finance/reports/department-revenue-expense/",
        {
            "period_id": ledger.period.id,
            "fiscal_year_id": fiscal_year.id,
            "from": "2026-04-01",
            "to": "2026-04-30",
        },
    )

    assert response.status_code == 200
    report = response.data["data"]
    assert report["source"] == "posted_journal_lines"
    assert report["complete"] is False
    assert report["reconciles_to_posted_movement"] is True
    assert report["totals"] == {
        "revenue": "120.00",
        "expenses": "25.00",
        "net_result": "95.00",
    }
    assert report["attributed"] == {"revenue": "100.00", "expenses": "20.00"}
    assert report["unattributed"] == {"revenue": "20.00", "expenses": "5.00"}
    assert report["departments"] == [
        {
            "department_id": str(department.id),
            "department_code": department.code,
            "department_name": department.name,
            "revenue": "100.00",
            "expenses": "20.00",
            "net_result": "80.00",
        }
    ]

    period_filtered = client.get(
        "/api/v1/finance/reports/department-revenue-expense/",
        {"period_id": ledger.period.id},
    )
    assert period_filtered.status_code == 200
    assert period_filtered.data["data"]["totals"] == {
        "revenue": "120.00",
        "expenses": "25.00",
        "net_result": "95.00",
    }

    fiscal_year_filtered = client.get(
        "/api/v1/finance/reports/department-revenue-expense/",
        {"fiscal_year_id": fiscal_year.id},
    )
    assert fiscal_year_filtered.status_code == 200
    assert fiscal_year_filtered.data["data"]["totals"] == {
        "revenue": "130.00",
        "expenses": "25.00",
        "net_result": "105.00",
    }

    filtered = client.get(
        "/api/v1/finance/reports/department-revenue-expense/",
        {
            "department_id": department.id,
            "from": "2026-04-01",
            "to": "2026-04-30",
            "fiscal_year_id": fiscal_year.id,
        },
    )
    assert filtered.status_code == 200
    assert filtered.data["data"]["totals"] == {
        "revenue": "100.00",
        "expenses": "20.00",
        "net_result": "80.00",
    }
    assert filtered.data["data"]["unattributed"] == {
        "revenue": "0.00",
        "expenses": "0.00",
    }


@pytest.mark.django_db
def test_department_revenue_expense_report_is_hospital_scoped_and_permissioned(
    ledger,
):
    Department.objects.create(
        hospital=ledger.hospital,
        code="FIN-DEPT-REPORT-SCOPE",
        name="Scoped department",
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-DEPT-OTHER",
        hospital_name="Other synthetic department hospital",
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Other department report period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    other_department = Department.objects.create(
        hospital=other_hospital,
        code="FIN-DEPT-REPORT-OTHER",
        name="Other hospital department",
    )
    other_centre = FinanceCostCentre.objects.create(
        hospital=other_hospital,
        department=other_department,
        code="FIN-CC-REPORT-OTHER",
        name="Other hospital centre",
    )
    other_cash = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-DEPT-OTHER-CASH",
        name="Other hospital cash",
        account_type=AccountType.ASSET,
    )
    other_revenue = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-DEPT-OTHER-REV",
        name="Other hospital revenue",
        account_type=AccountType.REVENUE,
    )
    _post_dashboard_journal(
        hospital=other_hospital,
        period=other_period,
        actor=ledger.actor,
        reviewer=ledger.reviewer,
        entry_number="FIN-DEPT-OTHER-POSTED",
        entry_date=date(2026, 4, 10),
        lines=[
            {"account_id": other_cash.id, "debit": "999.99"},
            {
                "account_id": other_revenue.id,
                "credit": "999.99",
                "cost_centre_id": other_centre.id,
            },
        ],
    )
    client = _finance_dashboard_api_client(user=ledger.actor, hospital=ledger.hospital)

    response = client.get("/api/v1/finance/reports/department-revenue-expense/")
    cross_hospital_department = client.get(
        "/api/v1/finance/reports/department-revenue-expense/",
        {"department_id": other_department.id},
    )
    denied_client = _finance_dashboard_api_client(
        user=ledger.reviewer,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )
    denied = denied_client.get("/api/v1/finance/reports/department-revenue-expense/")

    assert response.status_code == 200
    assert response.data["data"]["totals"] == {
        "revenue": "0.00",
        "expenses": "0.00",
        "net_result": "0.00",
    }
    assert response.data["data"]["departments"] == []
    assert cross_hospital_department.status_code == 404
    assert denied.status_code == 403


@pytest.mark.django_db
def test_journal_post_api_requires_release_permission(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-API-NO-RELEASE",
            "entry_date": date(2026, 5, 1),
            "description": "Synthetic API permission journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "25.00"},
                {"account_id": ledger.revenue.id, "credit": "25.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )

    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )
    response = client.post(f"/api/v1/finance/journal-entries/{entry.id}/post/")

    assert response.status_code == 403
    entry.refresh_from_db()
    assert entry.status == JournalEntryStatus.APPROVED


@pytest.mark.django_db
def test_journal_approve_api_rejects_creator_even_with_approval_permission(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-API-SELF-APPROVE",
            "entry_date": date(2026, 5, 2),
            "description": "Synthetic API maker-checker journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "40.00"},
                {"account_id": ledger.revenue.id, "credit": "40.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=(("journal_entry", PermissionAction.APPROVE),),
    )

    response = client.post(f"/api/v1/finance/journal-entries/{entry.id}/approve/")

    assert response.status_code == 400
    entry.refresh_from_db()
    assert entry.status == JournalEntryStatus.SUBMITTED
    assert entry.approved_by_id is None


@pytest.mark.django_db
def test_period_creation_overlap_includes_legacy_unlinked_periods(ledger, monkeypatch):
    from .views import FinancialPeriodListCreateView

    hospital = HospitalProfile.objects.create(
        hospital_code="FIN-PERIOD-T", hospital_name="Period test hospital"
    )
    year = create_fiscal_year(
        hospital_id=hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "name": "Period Test FY",
            "starts_on": date(2026, 1, 1),
            "ends_on": date(2026, 12, 31),
        },
    )
    FinancialPeriod.objects.create(
        hospital=hospital,
        name="Legacy without fiscal year",
        starts_on=date(2026, 2, 1),
        ends_on=date(2026, 2, 28),
    )
    monkeypatch.setattr(FinancialPeriodListCreateView, "permission_classes", [])
    monkeypatch.setattr(
        FinancialPeriodListCreateView,
        "hospital_id",
        lambda _self, _request: hospital.id,
    )
    view = FinancialPeriodListCreateView.as_view()
    overlap = APIRequestFactory().post(
        "/api/v1/finance/periods/",
        {
            "fiscal_year": str(year.id),
            "name": "Overlapping",
            "starts_on": "2026-02-15",
            "ends_on": "2026-03-15",
        },
        format="json",
    )
    from rest_framework.test import force_authenticate

    force_authenticate(overlap, user=ledger.actor)
    assert view(overlap).status_code == 400
    adjacent = APIRequestFactory().post(
        "/api/v1/finance/periods/",
        {
            "fiscal_year": str(year.id),
            "name": "Adjacent",
            "starts_on": "2026-03-01",
            "ends_on": "2026-03-31",
        },
        format="json",
    )
    force_authenticate(adjacent, user=ledger.actor)
    assert view(adjacent).status_code == 201


@pytest.mark.django_db
def test_period_update_overlap_includes_legacy_unlinked_periods(ledger, monkeypatch):
    from .views import FinancialPeriodDetailView

    hospital = HospitalProfile.objects.create(
        hospital_code="FIN-PERIOD-PATCH-T", hospital_name="Period patch test hospital"
    )
    year = create_fiscal_year(
        hospital_id=hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "name": "Period Patch Test FY",
            "starts_on": date(2026, 1, 1),
            "ends_on": date(2026, 12, 31),
        },
    )
    FinancialPeriod.objects.create(
        hospital=hospital,
        name="Legacy unlinked period",
        starts_on=date(2026, 2, 1),
        ends_on=date(2026, 2, 28),
    )
    target = FinancialPeriod.objects.create(
        hospital=hospital,
        fiscal_year=year,
        name="March period",
        starts_on=date(2026, 3, 1),
        ends_on=date(2026, 3, 31),
    )
    monkeypatch.setattr(FinancialPeriodDetailView, "permission_classes", [])
    monkeypatch.setattr(
        FinancialPeriodDetailView,
        "hospital_id",
        lambda _self, _request: hospital.id,
    )
    request = APIRequestFactory().patch(
        f"/api/v1/finance/periods/{target.id}/",
        {"starts_on": "2026-02-15", "ends_on": "2026-03-15"},
        format="json",
    )
    from rest_framework.test import force_authenticate

    force_authenticate(request, user=ledger.actor)
    response = FinancialPeriodDetailView.as_view()(request, period_id=target.id)

    assert response.status_code == 400
    target.refresh_from_db()
    assert target.starts_on == date(2026, 3, 1)
    assert target.ends_on == date(2026, 3, 31)


@pytest.mark.django_db
def test_database_rejects_cross_hospital_journal_line_account_or_cost_centre(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-OTHER", hospital_name="Other Finance hospital"
    )
    other_account = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="OTHER-CASH",
        name="Other cash",
        account_type=AccountType.ASSET,
    )
    other_cost_centre = FinanceCostCentre.objects.create(
        hospital=other_hospital,
        code="OTHER-CC",
        name="Other cost centre",
    )
    entry = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-SCOPE-1",
        entry_date=date(2026, 4, 1),
        description="Scope test",
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.create(
            entry=entry,
            account=other_account,
            debit=Decimal("1.00"),
            credit=Decimal("0.00"),
        )
    with pytest.raises(DatabaseError), transaction.atomic():
        JournalLine.objects.create(
            entry=entry,
            account=ledger.cash,
            cost_centre=other_cost_centre,
            debit=Decimal("1.00"),
            credit=Decimal("0.00"),
        )


@pytest.mark.django_db
def test_cost_centre_identity_cannot_change_after_journal_attribution(ledger):
    from .serializers import FinanceCostCentreSerializer

    cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital, code="WARD-A", name="Ward A"
    )
    create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-COST-CENTRE-LOCK",
            "entry_date": date(2026, 4, 1),
            "description": "Attributed line",
            "lines": [
                {
                    "account_id": ledger.cash.id,
                    "debit": "6.00",
                    "cost_centre_id": str(cost_centre.id),
                },
                {"account_id": ledger.revenue.id, "credit": "6.00"},
            ],
        },
    )
    serializer = FinanceCostCentreSerializer(
        cost_centre,
        data={"name": "Ward A renamed"},
        partial=True,
        context={"hospital_id": ledger.hospital.id},
    )
    with pytest.raises(ValidationError, match="cannot be renamed"):
        serializer.is_valid(raise_exception=True)
    cost_centre.name = "Ward A renamed"
    with pytest.raises(PermissionError, match="cannot change its code or name"):
        cost_centre.save(update_fields=["name"])
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_cost_centres SET name = %s WHERE id = %s",
            ["Ward A renamed", cost_centre.id],
        )


@pytest.mark.django_db
def test_database_preserves_bank_statement_hospital_and_batch_scope(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-BANK-OTHER", hospital_name="Other bank hospital"
    )
    other_ledger_account = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="OTHER-BANK-CASH",
        name="Other bank cash",
        account_type=AccountType.ASSET,
    )
    foreign_bank_account = FinanceBankAccount.objects.create(
        hospital=other_hospital,
        finance_account=other_ledger_account,
        code="FOREIGN-BANK",
        name="Foreign bank",
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceBankStatementImport.objects.create(
            hospital=ledger.hospital,
            bank_account=foreign_bank_account,
            original_filename="foreign.csv",
            file_sha256="f" * 64,
            row_count=0,
        )
    bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-1",
        name="Test bank",
    )
    batch = FinanceBankStatementImport.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        original_filename="test.csv",
        file_sha256="a" * 64,
        row_count=1,
    )
    other_bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-2",
        name="Second test bank",
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceBankStatementLine.objects.create(
            hospital_id=ledger.hospital.id,
            bank_account=other_bank_account,
            import_batch=batch,
            transaction_date=date(2026, 4, 1),
            description="Wrong batch bank",
            debit=Decimal("1.00"),
            row_sha256="b" * 64,
        )
    statement = FinanceBankStatementLine.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        import_batch=batch,
        transaction_date=date(2026, 4, 1),
        description="Valid statement row",
        debit=Decimal("1.00"),
        row_sha256="c" * 64,
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceBankAccount.objects.filter(id=bank_account.id).update(
            hospital_id=other_hospital.id
        )
    statement.refresh_from_db()
    assert statement.hospital_id == ledger.hospital.id


@pytest.mark.django_db
def test_database_makes_reconciled_bank_statement_lines_immutable(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-BANK-MATCH-1",
            "entry_date": date(2026, 4, 1),
            "description": "Bank reconciliation fixture",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "25.00"},
                {"account_id": ledger.revenue.id, "credit": "25.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    journal_line = entry.lines.get(account=ledger.cash)
    bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-RECON",
        name="Reconciled bank",
        statement_debit_journal_side="debit",
    )
    batch = FinanceBankStatementImport.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        original_filename="reconciled.csv",
        file_sha256="d" * 64,
        row_count=1,
    )
    statement = FinanceBankStatementLine.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        import_batch=batch,
        transaction_date=date(2026, 4, 1),
        description="Matched statement row",
        debit=Decimal("25.00"),
        row_sha256="e" * 64,
        status="reconciled",
        matched_journal_line=journal_line,
        matched_at=timezone.now(),
        matched_by_id=ledger.reviewer.id,
        reconciled_at=timezone.now(),
        reconciled_by_id=ledger.actor.id,
        reconciliation_reason="Reviewed",
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceBankStatementLine.objects.filter(id=statement.id).update(
            reconciliation_reason="Changed after reconciliation"
        )


@pytest.mark.django_db
def test_bank_statement_import_matching_and_reconciliation_are_idempotent_and_audited(
    ledger,
):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-BANK-SVC-1",
            "entry_date": date(2026, 4, 1),
            "description": "Bank service fixture",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "25.00"},
                {"account_id": ledger.revenue.id, "credit": "25.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    journal_line = entry.lines.get(account=ledger.cash)
    bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-SVC",
        name="Bank service fixture",
        statement_debit_journal_side="debit",
    )
    csv_data = (
        b"date,reference,description,debit,credit\n2026-04-01,R-SVC,Deposit,25.00,0\n"
    )
    first_batch, created = import_bank_statement(
        hospital_id=ledger.hospital.id,
        bank_account_id=bank_account.id,
        actor=ledger.actor,
        request=None,
        upload=SimpleUploadedFile("first.csv", csv_data),
    )
    replay_batch, replay_created = import_bank_statement(
        hospital_id=ledger.hospital.id,
        bank_account_id=bank_account.id,
        actor=ledger.actor,
        request=None,
        upload=SimpleUploadedFile("replay.csv", csv_data),
    )
    assert created and not replay_created and first_batch.id == replay_batch.id
    assert (
        FinanceBankStatementLine.objects.filter(bank_account=bank_account).count() == 1
    )
    statement = FinanceBankStatementLine.objects.get(bank_account=bank_account)
    matched = match_bank_statement_line(
        hospital_id=ledger.hospital.id,
        statement_line_id=statement.id,
        journal_line_id=journal_line.id,
        actor=ledger.reviewer,
        request=None,
    )
    reconciled = reconcile_bank_statement_line(
        hospital_id=ledger.hospital.id,
        statement_line_id=matched.id,
        actor=ledger.actor,
        reason="Statement reviewed",
        request=None,
    )
    assert reconciled.status == "reconciled"
    assert reconciled.matched_journal_line_id == journal_line.id
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_id=first_batch.id,
        action="finance.bank_statement.imported",
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_id=statement.id,
        action="finance.bank_statement.matched",
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_id=statement.id,
        action="finance.bank_statement.reconciled",
    ).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("statement_side", "mapped_debit_side", "journal_side", "should_match"),
    [
        ("debit", "debit", "debit", True),
        ("credit", "debit", "credit", True),
        ("debit", "debit", "credit", False),
        ("credit", "credit", "debit", True),
        ("debit", "", "debit", False),
    ],
)
def test_bank_statement_matching_requires_configured_direction(
    ledger, statement_side, mapped_debit_side, journal_side, should_match
):
    if journal_side == "debit":
        lines = [
            {"account_id": ledger.cash.id, "debit": "30.00"},
            {"account_id": ledger.revenue.id, "credit": "30.00"},
        ]
    else:
        lines = [
            {"account_id": ledger.revenue.id, "debit": "30.00"},
            {"account_id": ledger.cash.id, "credit": "30.00"},
        ]
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": f"FIN-BANK-DIR-{statement_side}-{journal_side}",
            "entry_date": date(2026, 4, 1),
            "description": "Direction match fixture",
            "lines": lines,
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
    )
    post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    journal_line = entry.lines.get(account=ledger.cash)
    bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-DIRECTION",
        name="Direction fixture",
        statement_debit_journal_side=mapped_debit_side,
    )
    batch = FinanceBankStatementImport.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        original_filename="direction.csv",
        file_sha256="1" * 64,
        row_count=1,
    )
    statement = FinanceBankStatementLine.objects.create(
        hospital=ledger.hospital,
        bank_account=bank_account,
        import_batch=batch,
        transaction_date=date(2026, 4, 1),
        description="Direction statement line",
        debit=Decimal("30.00") if statement_side == "debit" else Decimal("0.00"),
        credit=Decimal("30.00") if statement_side == "credit" else Decimal("0.00"),
        row_sha256="2" * 64,
    )
    if should_match:
        matched = match_bank_statement_line(
            hospital_id=ledger.hospital.id,
            statement_line_id=statement.id,
            journal_line_id=journal_line.id,
            actor=ledger.reviewer,
            request=None,
        )
        assert matched.status == "matched"
        direction_update = FinanceBankAccountSerializer(
            bank_account,
            data={
                "statement_debit_journal_side": (
                    "credit" if mapped_debit_side == "debit" else "debit"
                )
            },
            partial=True,
            context={"hospital_id": ledger.hospital.id},
        )
        with pytest.raises(ValidationError, match="after a statement line is matched"):
            direction_update.is_valid(raise_exception=True)
        with pytest.raises(ValidationError, match="Only unmatched"):
            match_bank_statement_line(
                hospital_id=ledger.hospital.id,
                statement_line_id=statement.id,
                journal_line_id=journal_line.id,
                actor=ledger.reviewer,
                request=None,
            )
    else:
        with pytest.raises(ValidationError):
            match_bank_statement_line(
                hospital_id=ledger.hospital.id,
                statement_line_id=statement.id,
                journal_line_id=journal_line.id,
                actor=ledger.reviewer,
                request=None,
            )


def test_bank_statement_csv_parser_preserves_identical_transaction_rows():
    upload = SimpleUploadedFile(
        "statement.csv",
        b"date,reference,description,debit,credit\n2026-04-01,R1,Deposit,0,25.00\n2026-04-01,R1,Deposit,0,25.00\n",
    )
    file_hash, rows = _parse_bank_statement_csv(upload)
    assert len(file_hash) == 64
    assert len(rows) == 2
    assert rows[0]["row_sha256"] != rows[1]["row_sha256"]
    assert rows[0]["credit"] == Decimal("25.00")


@pytest.mark.django_db
def test_bank_statement_import_preserves_identical_rows_but_exact_file_replay_is_idempotent(
    ledger,
):
    bank_account = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=ledger.cash,
        code="BANK-DUP-ROWS",
        name="Duplicate row fixture",
        statement_debit_journal_side="debit",
    )
    csv_data = (
        b"date,reference,description,debit,credit\n"
        b"2026-04-01,R1,Repeated transaction,0,25.00\n"
        b"2026-04-01,R1,Repeated transaction,0,25.00\n"
    )
    batch, created = import_bank_statement(
        hospital_id=ledger.hospital.id,
        bank_account_id=bank_account.id,
        actor=ledger.actor,
        request=None,
        upload=SimpleUploadedFile("duplicate-rows.csv", csv_data),
    )
    assert created
    assert batch.row_count == 2
    assert batch.imported_count == 2
    assert FinanceBankStatementLine.objects.filter(import_batch=batch).count() == 2
    direction_update = FinanceBankAccountSerializer(
        bank_account,
        data={"statement_debit_journal_side": "credit"},
        partial=True,
        context={"hospital_id": ledger.hospital.id},
    )
    direction_update.is_valid(raise_exception=True)

    replay, replay_created = import_bank_statement(
        hospital_id=ledger.hospital.id,
        bank_account_id=bank_account.id,
        actor=ledger.actor,
        request=None,
        upload=SimpleUploadedFile("replay.csv", csv_data),
    )
    assert not replay_created
    assert replay.id == batch.id
    assert (
        FinanceBankStatementLine.objects.filter(bank_account=bank_account).count() == 2
    )


@pytest.mark.parametrize(
    "csv_content",
    [
        b"date,reference,description,debit,credit\n2026-04-01,R1,Invalid,-1,0\n",
        b"date,reference,description,debit,credit\n2026-04-01,R1,Invalid,1,1\n",
        b"date,reference,description,debit,credit\n2026-04-01,R1,Invalid,0.001,0\n",
    ],
)
def test_bank_statement_csv_parser_rejects_invalid_amounts(csv_content):
    upload = SimpleUploadedFile("invalid.csv", csv_content)
    with pytest.raises(ValidationError):
        _parse_bank_statement_csv(upload)


@pytest.mark.django_db
def test_journal_attachment_is_private_quarantined_then_scanner_cleared(
    ledger, tmp_path
):
    entry = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-ATTACHMENT-001",
        entry_date=date(2026, 4, 1),
        description="Attachment test journal",
        created_by_id=ledger.actor.id,
    )
    with override_settings(MEDIA_ROOT=tmp_path, FINANCE_ATTACHMENT_SCANNER=""):
        attachment = upload_journal_attachment(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
            uploaded_file=SimpleUploadedFile(
                "..\\evidence.pdf",
                b"%PDF-1.4\nprivate evidence\n",
                content_type="application/pdf",
            ),
        )
        assert attachment.status == FinanceAttachmentStatus.QUARANTINED
        assert attachment.file.name.startswith(f"private/finance/journals/{entry.id}/")
        assert attachment.original_filename == "evidence.pdf"
        assert attachment.file.storage.exists(attachment.file.name)
        assert (
            scan_journal_attachment(attachment_id=attachment.id)
            == "scanner_unconfigured"
        )
        attachment.refresh_from_db()
        assert attachment.status == FinanceAttachmentStatus.QUARANTINED

        with override_settings(
            FINANCE_ATTACHMENT_SCANNER="apps.finance.tests.clean_finance_attachment_scanner"
        ):
            assert (
                scan_journal_attachment(attachment_id=attachment.id)
                == FinanceAttachmentStatus.SAFE
            )
        attachment.refresh_from_db()
        assert attachment.status == FinanceAttachmentStatus.SAFE
        assert attachment.scanned_at is not None


@pytest.mark.django_db
def test_journal_attachment_rejects_bad_file_and_infected_scan(ledger, tmp_path):
    entry = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-ATTACHMENT-002",
        entry_date=date(2026, 4, 1),
        description="Attachment scan test journal",
        created_by_id=ledger.actor.id,
    )
    with override_settings(
        MEDIA_ROOT=tmp_path,
        FINANCE_ATTACHMENT_SCANNER="apps.finance.tests.infected_finance_attachment_scanner",
    ):
        with pytest.raises(ValidationError, match="signature"):
            upload_journal_attachment(
                hospital_id=ledger.hospital.id,
                entry_id=entry.id,
                actor=ledger.actor,
                request=None,
                uploaded_file=SimpleUploadedFile(
                    "fake.pdf", b"not a PDF", content_type="application/pdf"
                ),
            )
        attachment = upload_journal_attachment(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
            uploaded_file=SimpleUploadedFile(
                "infected.pdf",
                b"%PDF-1.4\nmalware sample\n",
                content_type="application/pdf",
            ),
        )
        assert (
            scan_journal_attachment(attachment_id=attachment.id)
            == FinanceAttachmentStatus.REJECTED
        )
        attachment.refresh_from_db()
        assert attachment.status == FinanceAttachmentStatus.REJECTED
        assert attachment.scanned_at is not None


@pytest.mark.django_db
def test_journal_attachment_database_protection_is_append_only(ledger, tmp_path):
    entry = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-ATTACHMENT-003",
        entry_date=date(2026, 4, 1),
        description="Append-only attachment test journal",
        created_by_id=ledger.actor.id,
    )
    with override_settings(MEDIA_ROOT=tmp_path):
        attachment = upload_journal_attachment(
            hospital_id=ledger.hospital.id,
            entry_id=entry.id,
            actor=ledger.actor,
            request=None,
            uploaded_file=SimpleUploadedFile(
                "append-only.pdf",
                b"%PDF-1.4\ncontents\n",
                content_type="application/pdf",
            ),
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_journal_attachments SET original_filename = %s WHERE id = %s",
            ["changed.pdf", attachment.id],
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_journal_attachments SET status = 'safe', scanned_at = %s WHERE id = %s",
            [timezone.now(), attachment.id],
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "DELETE FROM fin_journal_attachments WHERE id = %s", [attachment.id]
        )


def _receipt_voucher_payload(**overrides):
    return {
        "received_from": "Synthetic outpatient payer",
        "received_on": "2026-04-12",
        "amount": "125.50",
        "payment_mode": "bank transfer",
        "reference_number": "SYN-RECEIPT-001",
        "narration": "Synthetic unposted receipt draft",
        **overrides,
    }


@pytest.mark.django_db
def test_receipt_voucher_draft_is_idempotent_audited_and_listable(ledger):
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("journal_entry", PermissionAction.VIEW),
            ("journal_entry", PermissionAction.CREATE),
            ("journal_entry", PermissionAction.UPDATE),
        ],
    )
    payload = _receipt_voucher_payload()
    headers = {"HTTP_IDEMPOTENCY_KEY": "receipt-draft-test-001"}

    created = client.post(
        "/api/v1/finance/receipt-vouchers/",
        payload,
        format="json",
        **headers,
    )
    replayed = client.post(
        "/api/v1/finance/receipt-vouchers/",
        payload,
        format="json",
        **headers,
    )
    conflict = client.post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(amount="126.50"),
        format="json",
        **headers,
    )
    missing_key = client.post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(reference_number="SYN-RECEIPT-NO-KEY"),
        format="json",
    )

    assert created.status_code == 201
    assert replayed.status_code == 200
    assert conflict.status_code == 409
    assert missing_key.status_code == 400
    voucher_id = created.data["data"]["id"]
    assert replayed.data["data"]["id"] == voucher_id
    assert FinanceReceiptVoucher.objects.filter(hospital=ledger.hospital).count() == 1
    voucher = FinanceReceiptVoucher.objects.get(id=voucher_id)
    assert voucher.status == "draft"
    assert voucher.journal_entry_id is None
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            action="finance.receipt_voucher.draft_created",
            resource_id=voucher.id,
        ).count()
        == 1
    )

    listed = client.get(
        "/api/v1/finance/receipt-vouchers/",
        {
            "search": "SYN-RECEIPT-001",
            "from": "2026-04-01",
            "to": "2026-04-30",
            "payment_mode": "BANK TRANSFER",
            "status": "draft",
        },
    )
    assert listed.status_code == 200
    assert listed.data["data"][0]["id"] == voucher_id

    detail = client.get(f"/api/v1/finance/receipt-vouchers/{voucher_id}/")
    assert detail.status_code == 200
    assert detail.data["data"]["journal_entry"] is None
    assert len(detail.data["data"]["audit_history"]) == 1
    assert (
        client.post(
            f"/api/v1/finance/receipt-vouchers/{voucher_id}/post/",
            {},
            format="json",
        ).status_code
        == 404
    )

    updated = client.patch(
        f"/api/v1/finance/receipt-vouchers/{voucher_id}/",
        {"narration": "Corrected draft narration"},
        format="json",
    )
    assert updated.status_code == 200
    assert updated.data["data"]["narration"] == "Corrected draft narration"
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            action="finance.receipt_voucher.draft_updated",
            resource_id=voucher.id,
        ).count()
        == 1
    )


@pytest.mark.django_db
@pytest.mark.parametrize("amount", ["0", "-1.00", "1.001"])
def test_receipt_voucher_rejects_invalid_amount_without_persisting(ledger, amount):
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("journal_entry", PermissionAction.CREATE)],
    )
    response = client.post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(amount=amount),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"receipt-invalid-{amount}",
    )
    assert response.status_code == 400
    assert not FinanceReceiptVoucher.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "blocked_fields",
    [
        {"status": "posted"},
        {"journal_entry": str(uuid.uuid4())},
        {"account_id": str(uuid.uuid4())},
        {"period_id": str(uuid.uuid4())},
        {"hospital_id": str(uuid.uuid4())},
    ],
)
def test_receipt_voucher_rejects_posting_and_scope_fields(ledger, blocked_fields):
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("journal_entry", PermissionAction.CREATE)],
    )
    response = client.post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(**blocked_fields),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"receipt-blocked-{uuid.uuid4()}",
    )
    assert response.status_code == 400
    assert not FinanceReceiptVoucher.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_receipt_voucher_enforces_permission_and_hospital_isolation(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-RECEIPT-OTHER",
        hospital_name="Other synthetic receipt hospital",
    )
    other_voucher = FinanceReceiptVoucher.objects.create(
        hospital=other_hospital,
        received_from="Other synthetic payer",
        received_on=date(2026, 4, 12),
        amount=Decimal("10.00"),
        payment_mode="other",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("journal_entry", PermissionAction.VIEW)],
    )
    assert client.get("/api/v1/finance/receipt-vouchers/").data["data"] == []
    hidden = client.get(f"/api/v1/finance/receipt-vouchers/{other_voucher.id}/")
    assert hidden.status_code == 404

    no_permission = _finance_dashboard_api_client(
        user=ledger.reviewer,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )
    unauthenticated = APIClient().post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(),
        format="json",
        HTTP_IDEMPOTENCY_KEY="receipt-unauthenticated-001",
    )
    assert unauthenticated.status_code == 401
    denied = no_permission.post(
        "/api/v1/finance/receipt-vouchers/",
        _receipt_voucher_payload(),
        format="json",
        HTTP_IDEMPOTENCY_KEY="receipt-permission-denied-001",
    )
    assert denied.status_code == 403


@pytest.mark.django_db
def test_receipt_voucher_status_and_delete_are_database_protected(ledger):
    voucher = FinanceReceiptVoucher.objects.create(
        hospital=ledger.hospital,
        received_from="Synthetic retention test",
        received_on=date(2026, 4, 12),
        amount=Decimal("12.00"),
        payment_mode="other",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_receipt_vouchers SET status = 'posted' WHERE id = %s",
            [voucher.id],
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("DELETE FROM fin_receipt_vouchers WHERE id = %s", [voucher.id])
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-RECEIPT-MOVE",
        hospital_name="Receipt scope guard target",
    )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_receipt_vouchers SET hospital_id = %s WHERE id = %s",
            [other_hospital.id, voucher.id],
        )
    journal = JournalEntry.objects.create(
        hospital=ledger.hospital,
        period=ledger.period,
        entry_number="FIN-RECEIPT-DRAFT-NO-JOURNAL",
        entry_date=date(2026, 4, 12),
        description="Draft journal must not link to receipt capture",
        created_by_id=ledger.actor.id,
    )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_receipt_vouchers SET journal_entry_id = %s WHERE id = %s",
            [journal.id, voucher.id],
        )


def _payment_voucher_payload(**overrides):
    return {
        "payee_name": "Synthetic laboratory vendor",
        "payee_type": "supplier",
        "payment_date": "2026-04-15",
        "amount": "875.25",
        "payment_mode": "bank_transfer",
        "reference_number": "SYN-PAY-001",
        "narration": "Proposed unposted payment draft",
        **overrides,
    }


def _payment_voucher_client(ledger, *, user=None, permissions=None):
    if permissions is None:
        permissions = [
            ("journal_entry", PermissionAction.VIEW),
            ("journal_entry", PermissionAction.CREATE),
            ("journal_entry", PermissionAction.UPDATE),
        ]
    return _finance_dashboard_api_client(
        user=user or ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=permissions,
    )


@pytest.mark.django_db
def test_payment_voucher_draft_create_replay_audit_list_and_edit(ledger):
    client = _payment_voucher_client(ledger)
    payload = _payment_voucher_payload()
    key = {"HTTP_IDEMPOTENCY_KEY": "payment-voucher-create-001"}
    created = client.post(
        "/api/v1/finance/payment-vouchers/", payload, format="json", **key
    )
    replay = client.post(
        "/api/v1/finance/payment-vouchers/", payload, format="json", **key
    )
    conflict = client.post(
        "/api/v1/finance/payment-vouchers/",
        _payment_voucher_payload(amount="876.00"),
        format="json",
        **key,
    )
    assert created.status_code == 201
    assert replay.status_code == 200
    assert conflict.status_code == 409
    voucher_id = created.data["data"]["id"]
    assert replay.data["data"]["id"] == voucher_id
    voucher = FinancePaymentVoucher.objects.get(id=voucher_id)
    assert voucher.status == "draft"
    assert voucher.currency_code == "INR"
    assert voucher.amount == Decimal("875.25")
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            action="finance.payment_voucher.draft_created",
            resource_id=voucher.id,
        ).count()
        == 1
    )
    listed = client.get(
        "/api/v1/finance/payment-vouchers/",
        {
            "search": "SYN-PAY-001",
            "from": "2026-04-01",
            "to": "2026-04-30",
            "status": "draft",
        },
    )
    assert listed.status_code == 200
    assert listed.data["data"][0]["id"] == voucher_id
    detail = client.get(f"/api/v1/finance/payment-vouchers/{voucher_id}/")
    assert detail.status_code == 200
    assert len(detail.data["data"]["audit_history"]) == 1
    edited = client.patch(
        f"/api/v1/finance/payment-vouchers/{voucher_id}/",
        {"narration": "Updated proposed payment"},
        format="json",
    )
    assert edited.status_code == 200
    assert edited.data["data"]["narration"] == "Updated proposed payment"
    assert (
        AuditEvent.objects.filter(
            action="finance.payment_voucher.draft_updated", resource_id=voucher.id
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_payment_voucher_detail_preserves_existing_response_without_expense_attempts(ledger):
    voucher = FinancePaymentVoucher.objects.create(
        hospital=ledger.hospital,
        payee_name="Synthetic laboratory vendor",
        payment_date=date(2026, 4, 15),
        amount=Decimal("875.25"),
        payment_mode="bank_transfer",
        reference_number="SYN-PAY-DETAIL-REGRESSION",
        narration="Proposed unposted payment draft",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    client = _payment_voucher_client(ledger)

    response = client.get(f"/api/v1/finance/payment-vouchers/{voucher.id}/")

    assert response.status_code == 200
    data = response.data["data"]
    assert data["id"] == str(voucher.id)
    assert data["payee_name"] == voucher.payee_name
    assert data["amount"] == "875.25"
    assert data["status"] == "draft"
    assert "audit_history" in data
    assert "approval_attempts" not in data


@pytest.mark.django_db
@pytest.mark.parametrize(
    "payload",
    [
        {"amount": "0"},
        {"amount": "-1.00"},
        {"amount": "1.001"},
        {"payee_name": "   "},
        {"payment_date": "not-a-date"},
        {"payment_mode": "wire_magic"},
        {"currency_code": "USD"},
        {"status": "posted"},
    ],
)
def test_payment_voucher_rejects_invalid_or_server_owned_fields(ledger, payload):
    client = _payment_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.CREATE)]
    )
    response = client.post(
        "/api/v1/finance/payment-vouchers/",
        _payment_voucher_payload(**payload),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"payment-voucher-invalid-{uuid.uuid4()}",
    )
    assert response.status_code == 400
    assert not FinancePaymentVoucher.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_payment_voucher_supplier_and_cost_centre_must_be_active_and_hospital_scoped(
    ledger,
):
    supplier = Supplier.objects.create(
        hospital=ledger.hospital, supplier_code="FIN-PAY-SUP-1", name="Synthetic vendor"
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-PAY-OTHER", hospital_name="Other payment hospital"
    )
    other_supplier = Supplier.objects.create(
        hospital=other_hospital, supplier_code="FIN-PAY-SUP-2", name="Other vendor"
    )
    own_cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital, code="PAY-CC-1", name="Payment test centre"
    )
    other_cost_centre = FinanceCostCentre.objects.create(
        hospital=other_hospital, code="PAY-CC-2", name="Other centre"
    )
    client = _payment_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.CREATE)]
    )
    own = client.post(
        "/api/v1/finance/payment-vouchers/",
        _payment_voucher_payload(
            supplier_id=str(supplier.id), cost_centre_id=str(own_cost_centre.id)
        ),
        format="json",
        HTTP_IDEMPOTENCY_KEY="payment-voucher-own-supplier",
    )
    assert own.status_code == 201
    assert own.data["data"]["supplier_id"] == str(supplier.id)
    for field, value in (
        ("supplier_id", other_supplier.id),
        ("cost_centre_id", other_cost_centre.id),
    ):
        rejected = client.post(
            "/api/v1/finance/payment-vouchers/",
            _payment_voucher_payload(**{field: str(value)}),
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"payment-voucher-cross-{field}",
        )
        assert rejected.status_code == 400
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "INSERT INTO fin_payment_vouchers (id, created_at, updated_at, created_by_id, updated_by_id, is_active, payee_name, payee_type, payment_date, amount, currency_code, payment_mode, reference_number, narration, status, hospital_id, supplier_id, cost_centre_id) VALUES (%s, NOW(), NOW(), %s, %s, TRUE, 'Cross tenant', '', '2026-04-15', 1.00, 'INR', '', '', '', 'draft', %s, %s, NULL)",
            [
                uuid.uuid4(),
                ledger.actor.id,
                ledger.actor.id,
                ledger.hospital.id,
                other_supplier.id,
            ],
        )


@pytest.mark.django_db
def test_payment_voucher_permissions_hospital_isolation_and_missing_records(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-PAY-HIDDEN", hospital_name="Hidden payment hospital"
    )
    hidden = FinancePaymentVoucher.objects.create(
        hospital=other_hospital,
        payee_name="Hidden vendor",
        payment_date=date(2026, 4, 15),
        amount=Decimal("10.00"),
        created_by_id=ledger.actor.id,
    )
    viewer = _payment_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.VIEW)]
    )
    assert viewer.get("/api/v1/finance/payment-vouchers/").data["data"] == []
    assert (
        viewer.get(f"/api/v1/finance/payment-vouchers/{hidden.id}/").status_code == 404
    )
    assert (
        viewer.patch(
            f"/api/v1/finance/payment-vouchers/{hidden.id}/",
            {"payee_name": "Leak"},
            format="json",
        ).status_code
        == 403
    )
    editor = _payment_voucher_client(ledger)
    assert (
        editor.patch(
            f"/api/v1/finance/payment-vouchers/{hidden.id}/",
            {"payee_name": "Leak"},
            format="json",
        ).status_code
        == 404
    )
    assert (
        viewer.get(f"/api/v1/finance/payment-vouchers/{uuid.uuid4()}/").status_code
        == 404
    )
    denied = _payment_voucher_client(ledger, user=ledger.reviewer, permissions=[])
    assert (
        denied.post(
            "/api/v1/finance/payment-vouchers/",
            _payment_voucher_payload(),
            format="json",
            HTTP_IDEMPOTENCY_KEY="payment-voucher-no-grant",
        ).status_code
        == 403
    )
    assert (
        APIClient()
        .post(
            "/api/v1/finance/payment-vouchers/",
            _payment_voucher_payload(),
            format="json",
            HTTP_IDEMPOTENCY_KEY="payment-voucher-unauthenticated",
        )
        .status_code
        == 401
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sql", "mutation"),
    [
        ("UPDATE fin_payment_vouchers SET status = 'posted' WHERE id = %s", "status"),
        ("UPDATE fin_payment_vouchers SET hospital_id = %s WHERE id = %s", "hospital"),
        ("DELETE FROM fin_payment_vouchers WHERE id = %s", "delete"),
    ],
)
def test_payment_voucher_database_guards_status_identity_and_deletion(
    ledger, sql, mutation
):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'fin_payment_vouchers'::regclass AND NOT tgisinternal"
        )
        trigger_names = {row[0] for row in cursor.fetchall()}
    assert "fin_payment_voucher_draft_guard" in trigger_names
    voucher = FinancePaymentVoucher.objects.create(
        hospital=ledger.hospital,
        payee_name="Protected vendor",
        payment_date=date(2026, 4, 15),
        amount=Decimal("20.00"),
        created_by_id=ledger.actor.id,
    )
    params = [uuid.uuid4(), voucher.id] if mutation == "hospital" else [voucher.id]
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql, params)


def _contra_voucher_payload(**overrides):
    return {
        "transfer_date": "2026-04-18",
        "amount": "450.00",
        "reference_number": "SYN-CONTRA-001",
        "narration": "Proposed internal transfer; not executed",
        **overrides,
    }


def _contra_voucher_client(ledger, *, user=None, permissions=None):
    if permissions is None:
        permissions = [
            ("journal_entry", PermissionAction.VIEW),
            ("journal_entry", PermissionAction.CREATE),
            ("journal_entry", PermissionAction.UPDATE),
        ]
    return _finance_dashboard_api_client(
        user=user or ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=permissions,
    )


def _contra_bank_accounts(hospital, *, suffix="A"):
    first_account = FinanceAccount.objects.create(
        hospital=hospital,
        code=f"CONTRA-{suffix}-GL-1",
        name="Synthetic bank one",
        account_type=AccountType.ASSET,
    )
    second_account = FinanceAccount.objects.create(
        hospital=hospital,
        code=f"CONTRA-{suffix}-GL-2",
        name="Synthetic bank two",
        account_type=AccountType.ASSET,
    )
    first = FinanceBankAccount.objects.create(
        hospital=hospital,
        finance_account=first_account,
        code=f"CONTRA-{suffix}-BANK-1",
        name="Synthetic bank one",
    )
    second = FinanceBankAccount.objects.create(
        hospital=hospital,
        finance_account=second_account,
        code=f"CONTRA-{suffix}-BANK-2",
        name="Synthetic bank two",
    )
    return first, second


@pytest.mark.django_db
def test_contra_voucher_draft_is_idempotent_audited_filterable_and_editable(ledger):
    source, destination = _contra_bank_accounts(ledger.hospital, suffix="OWN")
    client = _contra_voucher_client(ledger)
    payload = _contra_voucher_payload(
        source_bank_account_id=str(source.id),
        destination_bank_account_id=str(destination.id),
    )
    key = {"HTTP_IDEMPOTENCY_KEY": "contra-voucher-create-001"}
    created = client.post(
        "/api/v1/finance/contra-vouchers/", payload, format="json", **key
    )
    replay = client.post(
        "/api/v1/finance/contra-vouchers/", payload, format="json", **key
    )
    conflict = client.post(
        "/api/v1/finance/contra-vouchers/",
        _contra_voucher_payload(
            amount="451.00",
            source_bank_account_id=str(source.id),
            destination_bank_account_id=str(destination.id),
        ),
        format="json",
        **key,
    )
    assert created.status_code == 201
    assert replay.status_code == 200
    assert conflict.status_code == 409
    voucher_id = created.data["data"]["id"]
    assert replay.data["data"]["id"] == voucher_id
    voucher = FinanceContraVoucher.objects.get(id=voucher_id)
    assert voucher.status == "draft"
    assert voucher.currency_code == "INR"
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            action="finance.contra_voucher.draft_created",
            resource_id=voucher.id,
        ).count()
        == 1
    )
    listed = client.get(
        "/api/v1/finance/contra-vouchers/",
        {
            "search": "SYN-CONTRA-001",
            "from": "2026-04-01",
            "to": "2026-04-30",
            "source_bank_account_id": str(source.id),
            "destination_bank_account_id": str(destination.id),
            "status": "draft",
        },
    )
    assert listed.status_code == 200
    assert listed.data["data"][0]["id"] == voucher_id
    detail = client.get(f"/api/v1/finance/contra-vouchers/{voucher_id}/")
    assert detail.status_code == 200
    assert len(detail.data["data"]["audit_history"]) == 1
    edited = client.patch(
        f"/api/v1/finance/contra-vouchers/{voucher_id}/",
        {"narration": "Updated internal transfer proposal"},
        format="json",
    )
    assert edited.status_code == 200
    assert edited.data["data"]["narration"] == "Updated internal transfer proposal"
    assert (
        AuditEvent.objects.filter(
            action="finance.contra_voucher.draft_updated", resource_id=voucher.id
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_contra_voucher_allows_unassigned_accounts_as_incomplete_draft(ledger):
    client = _contra_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.CREATE)]
    )
    response = client.post(
        "/api/v1/finance/contra-vouchers/",
        _contra_voucher_payload(),
        format="json",
        HTTP_IDEMPOTENCY_KEY="contra-voucher-unassigned-001",
    )
    assert response.status_code == 201
    assert response.data["data"]["source_bank_account_id"] is None
    assert response.data["data"]["destination_bank_account_id"] is None
    assert response.data["data"]["status"] == "draft"
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "payload",
    [
        {"amount": "0"},
        {"amount": "-1"},
        {"amount": "1.001"},
        {"transfer_date": "not-a-date"},
        {"status": "posted"},
        {"currency_code": "USD"},
    ],
)
def test_contra_voucher_rejects_invalid_or_server_owned_fields(ledger, payload):
    client = _contra_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.CREATE)]
    )
    response = client.post(
        "/api/v1/finance/contra-vouchers/",
        _contra_voucher_payload(**payload),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"contra-invalid-{uuid.uuid4()}",
    )
    assert response.status_code == 400
    assert not FinanceContraVoucher.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_contra_voucher_rejects_invalid_same_and_cross_hospital_accounts(ledger):
    source, destination = _contra_bank_accounts(ledger.hospital, suffix="VALID")
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-CONTRA-OTHER", hospital_name="Other contra hospital"
    )
    other_source, other_destination = _contra_bank_accounts(
        other_hospital, suffix="OTHER"
    )
    inactive_gl = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="CONTRA-INACTIVE-GL",
        name="Inactive GL",
        account_type=AccountType.ASSET,
    )
    inactive_gl.is_active = False
    inactive_gl.save(update_fields=["is_active"])
    inactive_bank = FinanceBankAccount.objects.create(
        hospital=ledger.hospital,
        finance_account=inactive_gl,
        code="CONTRA-INACTIVE-BANK",
        name="Inactive bank",
    )
    inactive_bank.is_active = False
    inactive_bank.save(update_fields=["is_active"])
    client = _contra_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.CREATE)]
    )
    invalid_pairs = [
        (str(source.id), str(source.id)),
        (str(source.id), str(other_destination.id)),
        (str(other_source.id), str(other_destination.id)),
        (str(source.id), str(inactive_bank.id)),
        (str(uuid.uuid4()), str(destination.id)),
    ]
    for index, (source_id, destination_id) in enumerate(invalid_pairs):
        response = client.post(
            "/api/v1/finance/contra-vouchers/",
            _contra_voucher_payload(
                source_bank_account_id=source_id,
                destination_bank_account_id=destination_id,
            ),
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"contra-invalid-pair-{index}",
        )
        assert response.status_code == 400
    one_account = client.post(
        "/api/v1/finance/contra-vouchers/",
        _contra_voucher_payload(source_bank_account_id=str(source.id)),
        format="json",
        HTTP_IDEMPOTENCY_KEY="contra-one-account-invalid",
    )
    assert one_account.status_code == 400
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "INSERT INTO fin_contra_vouchers (id, created_at, updated_at, created_by_id, updated_by_id, is_active, transfer_date, amount, currency_code, reference_number, narration, status, hospital_id, source_bank_account_id, destination_bank_account_id) VALUES (%s, NOW(), NOW(), %s, %s, TRUE, '2026-04-18', 1.00, 'INR', '', '', 'draft', %s, %s, %s)",
            [
                uuid.uuid4(),
                ledger.actor.id,
                ledger.actor.id,
                ledger.hospital.id,
                source.id,
                other_destination.id,
            ],
        )


@pytest.mark.django_db
def test_contra_voucher_permissions_hospital_isolation_and_missing_records(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-CONTRA-HIDDEN", hospital_name="Hidden contra hospital"
    )
    hidden = FinanceContraVoucher.objects.create(
        hospital=other_hospital,
        transfer_date=date(2026, 4, 18),
        amount=Decimal("5.00"),
        created_by_id=ledger.actor.id,
    )
    viewer = _contra_voucher_client(
        ledger, permissions=[("journal_entry", PermissionAction.VIEW)]
    )
    assert viewer.get("/api/v1/finance/contra-vouchers/").data["data"] == []
    assert (
        viewer.get(f"/api/v1/finance/contra-vouchers/{hidden.id}/").status_code == 404
    )
    assert (
        viewer.patch(
            f"/api/v1/finance/contra-vouchers/{hidden.id}/",
            {"narration": "Leak"},
            format="json",
        ).status_code
        == 403
    )
    editor = _contra_voucher_client(ledger)
    assert (
        editor.patch(
            f"/api/v1/finance/contra-vouchers/{hidden.id}/",
            {"narration": "Leak"},
            format="json",
        ).status_code
        == 404
    )
    denied = _contra_voucher_client(ledger, user=ledger.reviewer, permissions=[])
    assert (
        denied.post(
            "/api/v1/finance/contra-vouchers/",
            _contra_voucher_payload(),
            format="json",
            HTTP_IDEMPOTENCY_KEY="contra-no-permission",
        ).status_code
        == 403
    )
    assert (
        APIClient()
        .post(
            "/api/v1/finance/contra-vouchers/",
            _contra_voucher_payload(),
            format="json",
            HTTP_IDEMPOTENCY_KEY="contra-unauthenticated",
        )
        .status_code
        == 401
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sql", "mutation"),
    [
        ("UPDATE fin_contra_vouchers SET status = 'posted' WHERE id = %s", "status"),
        ("UPDATE fin_contra_vouchers SET hospital_id = %s WHERE id = %s", "hospital"),
        ("DELETE FROM fin_contra_vouchers WHERE id = %s", "delete"),
    ],
)
def test_contra_voucher_database_guards_lifecycle_and_history(ledger, sql, mutation):
    voucher = FinanceContraVoucher.objects.create(
        hospital=ledger.hospital,
        transfer_date=date(2026, 4, 18),
        amount=Decimal("20.00"),
        created_by_id=ledger.actor.id,
    )
    params = [uuid.uuid4(), voucher.id] if mutation == "hospital" else [voucher.id]
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql, params)


@pytest.mark.django_db
def test_journal_lifecycle_actions_require_each_backend_permission(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": f"FIN-DENIED-{uuid.uuid4().hex[:10]}",
            "entry_date": date(2026, 6, 1),
            "description": "Synthetic authorization regression",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "20.00"},
                {"account_id": ledger.revenue.id, "credit": "20.00"},
            ],
        },
    )
    client = _finance_dashboard_api_client(
        user=ledger.reviewer,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("journal_entry", PermissionAction.VIEW)],
    )
    base = f"/api/v1/finance/journal-entries/{entry.id}"

    requests = [
        ("post", f"{base}/submit/", {}),
        ("post", f"{base}/approve/", {}),
        ("post", f"{base}/reject/", {"reason": "Synthetic test rejection"}),
        (
            "post",
            f"{base}/reverse/",
            {
                "period_id": str(ledger.period.id),
                "reversal_date": "2026-06-02",
                "reason": "Synthetic test reversal",
            },
        ),
        ("post", f"{base}/post/", {}),
    ]
    for method, path, payload in requests:
        response = getattr(client, method)(path, payload, format="json")
        assert response.status_code == 403, path

    entry.refresh_from_db()
    assert entry.status == JournalEntryStatus.DRAFT
    assert entry.approved_by_id is None
    assert entry.posted_at is None


@pytest.mark.django_db
def test_journal_read_and_lifecycle_endpoints_hide_other_hospital_entry(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-JOURNAL-OTHER",
        hospital_name="Other synthetic journal hospital",
    )
    other_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Other hospital period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    other_cash = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-JOURNAL-OTHER-CASH",
        name="Other synthetic cash",
        account_type=AccountType.ASSET,
    )
    other_revenue = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-JOURNAL-OTHER-REV",
        name="Other synthetic revenue",
        account_type=AccountType.REVENUE,
    )
    hidden = create_journal_entry(
        hospital_id=other_hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": other_period.id,
            "entry_number": f"FIN-OTHER-{uuid.uuid4().hex[:10]}",
            "entry_date": date(2026, 6, 1),
            "description": "Other hospital synthetic journal",
            "lines": [
                {"account_id": other_cash.id, "debit": "20.00"},
                {"account_id": other_revenue.id, "credit": "20.00"},
            ],
        },
    )
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("journal_entry", PermissionAction.VIEW),
            ("journal_entry", PermissionAction.SUBMIT),
            ("journal_entry", PermissionAction.APPROVE),
            ("journal_entry", PermissionAction.REJECT),
            ("journal_entry", PermissionAction.RELEASE),
            ("journal_entry", PermissionAction.REVERSE),
        ],
    )
    base = f"/api/v1/finance/journal-entries/{hidden.id}"

    listed = client.get("/api/v1/finance/journal-entries/")
    assert listed.status_code == 200
    assert all(row["id"] != str(hidden.id) for row in listed.data["data"])
    assert client.get(f"{base}/").status_code == 404

    requests = [
        ("post", f"{base}/submit/", {}),
        ("post", f"{base}/approve/", {}),
        ("post", f"{base}/reject/", {"reason": "Synthetic test rejection"}),
        (
            "post",
            f"{base}/reverse/",
            {
                "period_id": str(ledger.period.id),
                "reversal_date": "2026-06-02",
                "reason": "Synthetic test reversal",
            },
        ),
        ("post", f"{base}/post/", {}),
    ]
    for method, path, payload in requests:
        response = getattr(client, method)(path, payload, format="json")
        assert response.status_code == 404, path

    hidden.refresh_from_db()
    assert hidden.status == JournalEntryStatus.DRAFT


@pytest.mark.django_db
def test_account_and_period_apis_enforce_hospital_scope_and_permissions(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-RESOURCE-OTHER",
        hospital_name="Other synthetic resource hospital",
    )
    hidden_account = FinanceAccount.objects.create(
        hospital=other_hospital,
        code="FIN-RESOURCE-HIDDEN",
        name="Hidden synthetic account",
        account_type=AccountType.ASSET,
    )
    hidden_period = FinancialPeriod.objects.create(
        hospital=other_hospital,
        name="Hidden synthetic period",
        starts_on=date(2026, 1, 1),
        ends_on=date(2026, 12, 31),
    )
    viewer = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("account", PermissionAction.VIEW),
            ("period", PermissionAction.VIEW),
        ],
    )

    accounts = viewer.get("/api/v1/finance/accounts/")
    periods = viewer.get("/api/v1/finance/periods/")
    assert accounts.status_code == 200
    assert periods.status_code == 200
    assert all(row["id"] != str(hidden_account.id) for row in accounts.data["data"])
    assert all(row["id"] != str(hidden_period.id) for row in periods.data["data"])
    assert (
        viewer.get(f"/api/v1/finance/accounts/{hidden_account.id}/").status_code == 404
    )
    assert viewer.get(f"/api/v1/finance/periods/{hidden_period.id}/").status_code == 404

    denied = _finance_dashboard_api_client(
        user=ledger.reviewer,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )
    assert denied.get("/api/v1/finance/accounts/").status_code == 403
    assert denied.get("/api/v1/finance/periods/").status_code == 403


@pytest.mark.django_db
def test_finance_audit_history_excludes_other_hospital_resources(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-AUDIT-OTHER",
        hospital_name="Other synthetic audit hospital",
    )
    own_voucher = FinanceReceiptVoucher.objects.create(
        hospital=ledger.hospital,
        received_from="Own synthetic payer",
        received_on=date(2026, 6, 1),
        amount=Decimal("10.00"),
        payment_mode="cash",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    other_voucher = FinanceReceiptVoucher.objects.create(
        hospital=other_hospital,
        received_from="Other synthetic payer",
        received_on=date(2026, 6, 1),
        amount=Decimal("15.00"),
        payment_mode="cash",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    AuditEvent.objects.create(
        actor_user=ledger.actor,
        action="finance.receipt_voucher.draft_created",
        module_code="FR-FIN",
        resource_type="FinanceReceiptVoucher",
        resource_id=own_voucher.id,
    )
    AuditEvent.objects.create(
        actor_user=ledger.actor,
        action="finance.receipt_voucher.draft_created",
        module_code="FR-FIN",
        resource_type="FinanceReceiptVoucher",
        resource_id=other_voucher.id,
    )
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        extra_permissions=[("report", PermissionAction.VIEW)],
    )

    response = client.get(
        "/api/v1/finance/audit-history/?resource_type=FinanceReceiptVoucher"
    )

    assert response.status_code == 200
    resource_ids = {str(row["resource_id"]) for row in response.data["data"]}
    assert str(own_voucher.id) in resource_ids
    assert str(other_voucher.id) not in resource_ids


def _expense_draft_payload(**overrides):
    return {
        "expense_date": "2026-06-18",
        "payee_name": "Synthetic office supplier",
        "description": "Synthetic office supplies",
        "expense_type": "vendor_expense",
        "amount": "125.50",
        "reference_number": "SYN-EXP-001",
        **overrides,
    }


def _expense_draft_client(ledger, *, user=None, permissions=None):
    if permissions is None:
        permissions = [
            ("expense_draft", PermissionAction.VIEW),
            ("expense_draft", PermissionAction.CREATE),
            ("expense_draft", PermissionAction.UPDATE),
            ("expense_category", PermissionAction.VIEW),
        ]
    return _finance_dashboard_api_client(
        user=user or ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=permissions,
    )


@pytest.mark.django_db
def test_expense_category_view_does_not_grant_draft_create_or_update(ledger):
    draft = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Synthetic permission vendor",
        description="Permission boundary test draft",
        amount=Decimal("25.00"),
        created_by_id=ledger.actor.id,
    )
    category_reader = _expense_draft_client(
        ledger, permissions=[("expense_category", PermissionAction.VIEW)]
    )

    create = category_reader.post(
        "/api/v1/finance/expenses/",
        _expense_draft_payload(reference_number="SYN-EXP-PERMISSION"),
        format="json",
    )
    update = category_reader.patch(
        f"/api/v1/finance/expenses/{draft.id}/",
        {"description": "Unauthorized category-only update"},
        format="json",
    )

    assert create.status_code == 403
    assert update.status_code == 403
    draft.refresh_from_db()
    assert draft.description == "Permission boundary test draft"


@pytest.mark.django_db
def test_expense_category_master_uses_dedicated_permissions_and_audits(ledger):
    view_client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("expense_category", PermissionAction.VIEW)],
    )
    denied = view_client.post(
        "/api/v1/finance/expense-categories/",
        {"name": "Administration"},
        format="json",
    )
    assert denied.status_code == 403
    denied_events = AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_type="FinanceExpenseCategory",
        action="auth.permission_denied",
    )
    assert denied_events.count() == 1
    denied_event = denied_events.get()
    assert denied_event.outcome == "denied"
    assert (
        denied_event.reason
        == "missing_permission:FR-FIN:expense_category:configure"
    )

    category_audit_count_before_get = AuditEvent.objects.filter(
        module_code="FR-FIN", resource_type="FinanceExpenseCategory"
    ).count()
    assert view_client.get("/api/v1/finance/expense-categories/").status_code == 200
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN", resource_type="FinanceExpenseCategory"
        ).count()
        == category_audit_count_before_get
    )

    configure_client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("expense_category", PermissionAction.CONFIGURE)],
    )
    created = configure_client.post(
        "/api/v1/finance/expense-categories/",
        {"name": "Administration"},
        format="json",
    )
    assert created.status_code == 201
    category_id = created.data["data"]["id"]
    subcategory = configure_client.post(
        "/api/v1/finance/expense-categories/",
        {"name": "Office supplies", "parent_id": category_id},
        format="json",
    )
    assert subcategory.status_code == 201
    deactivated = configure_client.patch(
        f"/api/v1/finance/expense-categories/{subcategory.data['data']['id']}/",
        {"is_active": False},
        format="json",
    )
    assert deactivated.status_code == 200
    mutation_events = AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_type="FinanceExpenseCategory",
        action__in=[
            "finance.expense_category.created",
            "finance.expense_category.updated",
        ],
    )
    assert mutation_events.count() == 3
    assert {
        (action, str(resource_id))
        for action, resource_id in mutation_events.values_list(
            "action", "resource_id"
        )
    } == {
        ("finance.expense_category.created", category_id),
        (
            "finance.expense_category.created",
            subcategory.data["data"]["id"],
        ),
        (
            "finance.expense_category.updated",
            subcategory.data["data"]["id"],
        ),
    }


@pytest.mark.django_db
def test_petty_cash_fund_register_is_scoped_permissioned_and_audited(ledger):
    denied = _finance_dashboard_api_client(
        user=ledger.actor, hospital=ledger.hospital, grant_report_permission=False
    )
    assert denied.get("/api/v1/finance/petty-cash-funds/").status_code == 403

    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("petty_cash_fund", PermissionAction.VIEW),
            ("petty_cash_fund", PermissionAction.CONFIGURE),
        ],
    )
    created = client.post(
        "/api/v1/finance/petty-cash-funds/",
        {"code": "WARD-A", "name": "Ward A fund"},
        format="json",
    )
    assert created.status_code == 201
    fund_id = created.data["data"]["id"]
    assert created.data["data"]["is_active"] is True
    duplicate = client.post(
        "/api/v1/finance/petty-cash-funds/",
        {"code": "ward-a", "name": "Duplicate"},
        format="json",
    )
    assert duplicate.status_code == 400
    deactivated = client.patch(
        f"/api/v1/finance/petty-cash-funds/{fund_id}/",
        {"is_active": False},
        format="json",
    )
    assert deactivated.status_code == 200
    assert deactivated.data["data"]["is_active"] is False
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_type="FinancePettyCashFund",
        action="finance.petty_cash_fund.created",
    ).count() == 1
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_type="FinancePettyCashFund",
        action="finance.petty_cash_fund.updated",
    ).count() == 1


@pytest.mark.django_db
def test_petty_cash_configuration_and_custodian_history_are_scoped_and_audited(ledger):
    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("petty_cash_fund", PermissionAction.VIEW),
            ("petty_cash_fund", PermissionAction.CONFIGURE),
            ("petty_cash_custodian", PermissionAction.VIEW),
            ("petty_cash_custodian", PermissionAction.CREATE),
            ("petty_cash_custodian", PermissionAction.UPDATE),
        ],
    )
    centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        code="PC-CENTRE",
        name="Petty cash centre",
        department=ledger.department,
    )
    created = client.post(
        "/api/v1/finance/petty-cash-funds/",
        {
            "code": "PC-FUND",
            "name": "Clinic cash",
            "ledger_account": str(ledger.cash.id),
            "cost_centre": str(centre.id),
        },
        format="json",
    )
    assert created.status_code == 201
    fund = FinancePettyCashFund.objects.get(id=created.data["data"]["id"])
    assert fund.ledger_account_id == ledger.cash.id
    assert fund.cost_centre_id == centre.id

    inactive_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        code="PC-INACTIVE",
        name="Inactive petty cash centre",
        is_active=False,
    )
    invalid_centre = client.post(
        "/api/v1/finance/petty-cash-funds/",
        {
            "code": "PC-INACTIVE-FUND",
            "name": "Invalid inactive centre",
            "cost_centre": str(inactive_centre.id),
        },
        format="json",
    )
    assert invalid_centre.status_code == 400
    expense_account = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="PC-NOT-CASH",
        name="Not a cash asset",
        account_type=AccountType.EXPENSE,
    )
    invalid_account = client.post(
        "/api/v1/finance/petty-cash-funds/",
        {
            "code": "PC-NON-ASSET",
            "name": "Invalid non-asset account",
            "ledger_account": str(expense_account.id),
        },
        format="json",
    )
    assert invalid_account.status_code == 400

    custodian = User.objects.create_user(
        "petty-cash-custodian",
        "StrongPass789!",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    _finance_dashboard_api_client(
        user=custodian,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("report", PermissionAction.VIEW)],
    )
    assignment_response = client.post(
        f"/api/v1/finance/petty-cash-funds/{fund.id}/custodians/",
        {"custodian": str(custodian.id)},
        format="json",
    )
    assert assignment_response.status_code == 201
    assignment_id = assignment_response.data["data"]["id"]
    duplicate = client.post(
        f"/api/v1/finance/petty-cash-funds/{fund.id}/custodians/",
        {"custodian": str(custodian.id)},
        format="json",
    )
    assert duplicate.status_code == 400
    revoked = client.post(
        f"/api/v1/finance/petty-cash-funds/{fund.id}/custodians/{assignment_id}/revoke/",
        {"reason": "Custodian role ended"},
        format="json",
    )
    assert revoked.status_code == 200
    assert revoked.data["data"]["is_active"] is False
    assert revoked.data["data"]["revocation_reason"] == "Custodian role ended"
    history = client.get(
        f"/api/v1/finance/petty-cash-funds/{fund.id}/custodians/"
    )
    assert history.status_code == 200
    assert len(history.data["data"]) == 1
    assignment = FinancePettyCashCustodianAssignment.objects.get(id=assignment_id)
    assert not assignment.is_active
    assert AuditEvent.objects.filter(
        resource_type="FinancePettyCashCustodianAssignment",
        resource_id=assignment.id,
        action="finance.petty_cash_custodian.assigned",
    ).exists()
    assert AuditEvent.objects.filter(
        resource_type="FinancePettyCashCustodianAssignment",
        resource_id=assignment.id,
        action="finance.petty_cash_custodian.revoked",
    ).exists()


@pytest.mark.django_db
def test_petty_cash_active_master_associations_cannot_be_invalidated_by_db_update(ledger):
    centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        code="PC-GUARD",
        name="Petty cash trigger guard",
        department=ledger.department,
    )
    fund = FinancePettyCashFund.objects.create(
        hospital=ledger.hospital,
        code="PC-GUARD-FUND",
        name="Protected petty cash fund",
        ledger_account=ledger.cash,
        cost_centre=centre,
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )

    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceAccount.objects.filter(id=ledger.cash.id).update(is_active=False)
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceAccount.objects.filter(id=ledger.cash.id).update(is_postable=False)
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceCostCentre.objects.filter(id=centre.id).update(is_active=False)
    with pytest.raises(DatabaseError), transaction.atomic():
        FinanceCostCentre.objects.filter(id=centre.id).update(department=None)

    fund.refresh_from_db()
    assert fund.is_active is True
    assert fund.ledger_account.is_active is True
    assert fund.ledger_account.is_postable is True
    assert fund.cost_centre.is_active is True
    assert fund.cost_centre.department_id == ledger.department.id


@pytest.mark.django_db
def test_financial_period_close_requires_dedicated_permission_and_blocks_new_posting(
    ledger,
):
    denied = _finance_dashboard_api_client(
        user=ledger.actor, hospital=ledger.hospital, grant_report_permission=False
    )
    path = f"/api/v1/finance/periods/{ledger.period.id}/close/"
    assert denied.post(path, {}, format="json").status_code == 403
    ledger.period.refresh_from_db()
    assert ledger.period.status == "open"

    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("period_close", PermissionAction.APPROVE)],
    )
    closed = client.post(path, {}, format="json")
    assert closed.status_code == 200
    ledger.period.refresh_from_db()
    assert ledger.period.status == "closed"
    assert AuditEvent.objects.filter(
        module_code="FR-FIN",
        resource_type="FinancialPeriod",
        resource_id=ledger.period.id,
        action="finance.period.closed",
    ).count() == 1

    with pytest.raises(ValidationError, match="open financial period"):
        create_journal_entry(
            hospital_id=ledger.hospital.id,
            actor=ledger.actor,
            request=None,
            data={
                "period_id": ledger.period.id,
                "entry_number": "FIN-CLOSED-PERIOD-CREATE",
                "entry_date": date(2026, 5, 1),
                "description": "Closed period posting denial",
                "lines": [
                    {"account_id": ledger.cash.id, "debit": "10.00"},
                    {"account_id": ledger.revenue.id, "credit": "10.00"},
                ],
            },
        )


@pytest.mark.django_db
def test_financial_period_close_rejects_unresolved_journals(ledger):
    entry = create_journal_entry(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "entry_number": "FIN-CLOSE-UNRESOLVED",
            "entry_date": date(2026, 5, 1),
            "description": "Synthetic unresolved journal",
            "lines": [
                {"account_id": ledger.cash.id, "debit": "10.00"},
                {"account_id": ledger.revenue.id, "credit": "10.00"},
            ],
        },
    )

    with pytest.raises(ValidationError, match="Unresolved journal entries"):
        close_financial_period(
            hospital_id=ledger.hospital.id,
            period_id=ledger.period.id,
            actor=ledger.actor,
            request=None,
        )
    ledger.period.refresh_from_db()
    assert ledger.period.status == "open"
    assert entry.status == JournalEntryStatus.DRAFT


@pytest.mark.django_db
def test_fiscal_year_close_requires_dedicated_permission(ledger):
    year = create_fiscal_year(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "name": "FY 2026 close permission",
            "starts_on": date(2026, 1, 1),
            "ends_on": date(2026, 12, 31),
        },
    )
    ledger.period.fiscal_year = year
    ledger.period.save(update_fields=["fiscal_year"])
    close_financial_period(
        hospital_id=ledger.hospital.id,
        period_id=ledger.period.id,
        actor=ledger.actor,
        request=None,
    )

    path = f"/api/v1/finance/fiscal-years/{year.id}/close/"
    denied = _finance_dashboard_api_client(
        user=ledger.actor, hospital=ledger.hospital, grant_report_permission=False
    )
    assert denied.post(path, {}, format="json").status_code == 403
    year.refresh_from_db()
    assert year.status == "open"

    authorized = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[("period_close", PermissionAction.APPROVE)],
    )
    response = authorized.post(path, {}, format="json")
    assert response.status_code == 200
    year.refresh_from_db()
    assert year.status == "closed"
@pytest.mark.django_db
def test_expense_evidence_upload_is_quarantined_append_only_and_permissioned(ledger):
    expense = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Synthetic supplier",
        description="Synthetic invoice evidence test",
        expense_type="vendor_expense",
        amount=Decimal("25.00"),
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    denied_client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
    )
    denied = denied_client.post(
        f"/api/v1/finance/expenses/{expense.id}/evidence/",
        {
            "document_reference": "INV-SYN-001",
            "evidence_type": "supplier_invoice_bill",
            "file": SimpleUploadedFile(
                "invoice.pdf", b"%PDF-synthetic", content_type="application/pdf"
            ),
        },
        format="multipart",
    )
    assert denied.status_code == 403

    client = _finance_dashboard_api_client(
        user=ledger.actor,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=[
            ("expense_evidence", PermissionAction.VIEW),
            ("expense_evidence", PermissionAction.CREATE),
        ],
    )
    uploaded = client.post(
        f"/api/v1/finance/expenses/{expense.id}/evidence/",
        {
            "document_reference": "INV-SYN-001",
            "evidence_type": "supplier_invoice_bill",
            "file": SimpleUploadedFile(
                "invoice.pdf", b"%PDF-synthetic", content_type="application/pdf"
            ),
        },
        format="multipart",
    )
    assert uploaded.status_code == 201
    evidence_id = uploaded.data["data"]["id"]
    evidence = FinanceExpenseEvidence.objects.get(id=evidence_id)
    assert evidence.status == "quarantined"
    assert evidence.file.name.startswith(f"private/finance/expenses/{expense.id}/")
    listed = client.get(f"/api/v1/finance/expenses/{expense.id}/evidence/")
    assert listed.status_code == 200
    assert listed.data["data"][0]["document_reference"] == "INV-SYN-001"
    assert (
        client.get(
            f"/api/v1/finance/expense-evidence/{evidence.id}/download/"
        ).status_code
        == 403
    )
    assert AuditEvent.objects.filter(
        action="finance.expense.evidence_uploaded", resource_id=evidence.id
    ).exists()


@pytest.mark.django_db
def test_expense_draft_create_replay_audit_filter_and_edit(ledger):
    cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=ledger.department,
        code="EXP-CC-1",
        name="Synthetic expense centre",
    )
    category = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital, name="Administration"
    )
    subcategory = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital, parent=category, name="Office supplies"
    )
    client = _expense_draft_client(ledger)
    payload = _expense_draft_payload(
        cost_centre_id=str(cost_centre.id),
        category_id=str(category.id),
        subcategory_id=str(subcategory.id),
    )
    key = {"HTTP_IDEMPOTENCY_KEY": "finance-expense-draft-create-001"}

    created = client.post("/api/v1/finance/expenses/", payload, format="json", **key)
    replay = client.post("/api/v1/finance/expenses/", payload, format="json", **key)
    conflict = client.post(
        "/api/v1/finance/expenses/",
        _expense_draft_payload(
            amount="126.00",
            cost_centre_id=str(cost_centre.id),
            category_id=str(category.id),
            subcategory_id=str(subcategory.id),
        ),
        format="json",
        **key,
    )

    assert created.status_code == 201
    assert replay.status_code == 200
    assert conflict.status_code == 409
    expense_id = created.data["data"]["id"]
    assert replay.data["data"]["id"] == expense_id
    expense = FinanceExpenseDraft.objects.get(id=expense_id)
    assert expense.status == "draft"
    assert expense.amount == Decimal("125.50")
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()
    assert (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            action="finance.expense.draft_created",
            resource_id=expense.id,
        ).count()
        == 1
    )

    listed = client.get(
        "/api/v1/finance/expenses/",
        {
            "search": "SYN-EXP-001",
            "from": "2026-06-01",
            "to": "2026-06-30",
            "cost_centre_id": str(cost_centre.id),
            "status": "draft",
        },
    )
    assert listed.status_code == 200
    assert listed.data["data"][0]["id"] == expense_id
    detail = client.get(f"/api/v1/finance/expenses/{expense_id}/")
    assert detail.status_code == 200
    assert len(detail.data["data"]["audit_history"]) == 1
    edited = client.patch(
        f"/api/v1/finance/expenses/{expense_id}/",
        {"description": "Updated synthetic expense"},
        format="json",
    )
    assert edited.status_code == 200
    assert edited.data["data"]["description"] == "Updated synthetic expense"
    assert edited.data["data"]["category_id"] == str(category.id)
    assert edited.data["data"]["subcategory_id"] == str(subcategory.id)
    assert (
        AuditEvent.objects.filter(
            action="finance.expense.draft_updated",
            resource_id=expense.id,
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_expense_detail_returns_ordered_approval_attempts_and_decisions(ledger):
    expense = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Synthetic office supplier",
        description="Synthetic office supplies",
        amount=Decimal("125.50"),
        reference_number="SYN-EXP-DETAIL-APPROVAL",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    first_attempt = FinanceExpenseApprovalAttempt.objects.create(
        expense=expense,
        attempt_number=1,
        submitted_by_id=ledger.actor.id,
        submitted_at=timezone.now(),
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    decision = FinanceExpenseApprovalDecision.objects.create(
        attempt=first_attempt,
        stage="department",
        decision="approved",
        decided_by_id=ledger.reviewer.id,
        decided_at=timezone.now(),
        created_by_id=ledger.reviewer.id,
        updated_by_id=ledger.reviewer.id,
    )
    second_attempt = FinanceExpenseApprovalAttempt.objects.create(
        expense=expense,
        attempt_number=2,
        submitted_by_id=ledger.actor.id,
        submitted_at=timezone.now(),
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    client = _expense_draft_client(ledger)

    response = client.get(f"/api/v1/finance/expenses/{expense.id}/")

    assert response.status_code == 200
    data = response.data["data"]
    assert data["id"] == str(expense.id)
    assert len(data["audit_history"]) == 0
    assert [attempt["attempt_number"] for attempt in data["approval_attempts"]] == [1, 2]
    assert data["approval_attempts"][0]["id"] == str(first_attempt.id)
    decisions = data["approval_attempts"][0]["decisions"]
    assert len(decisions) == 1
    assert decisions[0]["id"] == str(decision.id)
    assert str(decisions[0]["attempt_id"]) == str(first_attempt.id)
    assert decisions[0]["stage"] == "department"
    assert decisions[0]["decision"] == "approved"
    assert decisions[0]["decided_by_id"] == str(ledger.reviewer.id)
    assert decisions[0]["reason"] == ""
    assert data["approval_attempts"][1]["id"] == str(second_attempt.id)
    assert data["approval_attempts"][1]["decisions"] == []


def _expense_workflow_case(ledger, *, reference_number="SYN-WF-001", amount="125.50"):
    department = Department.objects.create(
        hospital=ledger.hospital,
        code=f"WF-{uuid.uuid4().hex[:10]}",
        name="Expense workflow department",
    )
    cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=department,
        code=f"WF-CC-{uuid.uuid4().hex[:8]}",
        name="Expense workflow cost centre",
    )
    category = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital, name=f"Workflow category {uuid.uuid4().hex[:8]}"
    )
    subcategory = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital,
        parent=category,
        name=f"Workflow subcategory {uuid.uuid4().hex[:8]}",
    )
    expense = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Synthetic workflow supplier",
        description="Synthetic workflow expense",
        expense_type="vendor_expense",
        amount=Decimal(amount),
        settlement_method="bank_transfer",
        reference_number=reference_number,
        cost_centre=cost_centre,
        category=category,
        subcategory=subcategory,
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    return SimpleNamespace(
        department=department,
        cost_centre=cost_centre,
        category=category,
        subcategory=subcategory,
        expense=expense,
    )


def _expense_workflow_policy(case, evidence_type="supplier_invoice_bill"):
    return FinanceExpenseEvidencePolicy.objects.create(
        hospital=case.expense.hospital,
        category=case.category,
        evidence_type=evidence_type,
    )


def _expense_workflow_evidence(
    case, tmp_path, *, evidence_type="supplier_invoice_bill", scan_clean=False
):
    content = b"%PDF-synthetic workflow evidence"
    with override_settings(
        MEDIA_ROOT=tmp_path,
        FINANCE_ATTACHMENT_SCANNER=(
            "apps.finance.tests.clean_finance_attachment_scanner" if scan_clean else ""
        ),
    ):
        evidence = FinanceExpenseEvidence.objects.create(
            expense=case.expense,
            file=ContentFile(content, name="workflow-evidence.pdf"),
            original_filename="workflow-evidence.pdf",
            document_reference=f"WF-EVID-{uuid.uuid4().hex[:10]}",
            evidence_type=evidence_type,
            mime_type="application/pdf",
            file_size_bytes=len(content),
            sha256_checksum=hashlib.sha256(content).hexdigest(),
            status=FinanceAttachmentStatus.QUARANTINED,
            uploaded_by_id=case.expense.created_by_id,
            created_by_id=case.expense.created_by_id,
            updated_by_id=case.expense.created_by_id,
        )
        if scan_clean:
            assert scan_expense_evidence(evidence_id=evidence.id) == "safe"
        evidence.refresh_from_db()
        return evidence


def _expense_workflow_authorities(
    case,
    *,
    department_approver,
    finance_approver,
    department_limit=Decimal("1000.00"),
    finance_limit=Decimal("1000.00"),
):
    authorities = []
    if department_approver is not None:
        authorities.append(
            FinanceExpenseApprovalAuthority.objects.create(
                hospital=case.expense.hospital,
                approver=department_approver,
                stage=FinanceExpenseApprovalStage.DEPARTMENT,
                department=case.department,
                maximum_amount=department_limit,
            )
        )
    if finance_approver is not None:
        if department_approver is not None and finance_approver.id == department_approver.id:
            finance_approver = User.objects.create_user(
                f"expense-finance-approver-{uuid.uuid4().hex[:10]}",
                "StrongFinance789!",
                first_name="Independent Finance Approver",
                identity_type=IdentityType.STAFF,
                account_state=AccountState.ACTIVE,
                is_active=True,
            )
        authorities.append(
            FinanceExpenseApprovalAuthority.objects.create(
                hospital=case.expense.hospital,
                approver=finance_approver,
                stage=FinanceExpenseApprovalStage.FINANCE,
                maximum_amount=finance_limit,
            )
        )
    return authorities


def _expense_workflow_client(ledger, user, *permissions):
    return _finance_dashboard_api_client(
        user=user,
        hospital=ledger.hospital,
        grant_report_permission=False,
        extra_permissions=list(permissions),
    )


def _submit_workflow_expense(ledger, case, *, user=None, exception_reason=None):
    permissions = [("expense_approval", PermissionAction.SUBMIT)]
    path = f"/api/v1/finance/expenses/{case.expense.id}/submit/"
    if exception_reason is not None:
        path = f"/api/v1/finance/expenses/{case.expense.id}/submit-with-evidence-exception/"
        permissions.append(
            ("expense_evidence_exception", PermissionAction.APPROVE)
        )
    client = _expense_workflow_client(ledger, user or ledger.actor, *permissions)
    if exception_reason is not None:
        return client.post(path, {"reason": exception_reason}, format="json")
    return client.post(path, {}, format="json")


def _decide_workflow_expense(
    ledger, case, *, user, stage="department", decision="approve", reason=""
):
    request = APIRequestFactory().post(
        f"/api/v1/finance/expenses/{case.expense.id}/decision/",
        {"stage": stage, "reason": reason},
        format="json",
    )
    request.user = user
    return decide_expense(
        hospital_id=ledger.hospital.id,
        expense_id=case.expense.id,
        actor=user,
        stage=stage,
        decision=(
            FinanceExpenseDecision.REJECTED
            if decision == "reject"
            else FinanceExpenseDecision.APPROVED
        ),
        reason=reason,
        request=request,
    )


def _decide_workflow_expense_api(
    ledger, case, *, user, stage="department", decision="approve", reason=""
):
    action = PermissionAction.REJECT if decision == "reject" else PermissionAction.APPROVE
    endpoint = "reject" if decision == "reject" else "approve"
    resource = (
        "expense_department_approval"
        if stage == FinanceExpenseApprovalStage.DEPARTMENT
        else "expense_finance_approval"
    )
    if stage == FinanceExpenseApprovalStage.FINANCE:
        department_decision = FinanceExpenseApprovalDecision.objects.filter(
            attempt__expense=case.expense,
            stage=FinanceExpenseApprovalStage.DEPARTMENT,
            decision=FinanceExpenseDecision.APPROVED,
        ).first()
        if department_decision is not None and department_decision.decided_by_id == user.id:
            authority = FinanceExpenseApprovalAuthority.objects.filter(
                hospital=case.expense.hospital,
                stage=FinanceExpenseApprovalStage.FINANCE,
                is_active=True,
                maximum_amount__gte=case.expense.amount,
            ).exclude(approver_id=user.id).first()
            if authority is not None:
                user = authority.approver
    client = _expense_workflow_client(ledger, user, (resource, action))
    return client.post(
        f"/api/v1/finance/expenses/{case.expense.id}/{endpoint}/",
        {"stage": stage, "reason": reason},
        format="json",
    )


def _set_approval_client_scope(client, *, scope_type, department):
    grant = WorkspaceGrant.objects.select_related("user_role__role").get(
        id=client.session["active_grant_id"]
    )
    permission = Permission.objects.get(
        module_code="FR-FIN",
        resource_code="expense_department_approval",
        action=PermissionAction.APPROVE,
    )
    binding = RolePermission.objects.get(
        role=grant.user_role.role, permission=permission
    )
    binding.scope_type = scope_type
    binding.save(update_fields=["scope_type"])
    grant.user_role.department = department
    grant.user_role.save(update_fields=["department"])


@pytest.mark.django_db
def test_expense_approval_api_rejects_missing_or_invalid_hospital_grant(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    client = _expense_workflow_client(
        ledger,
        ledger.reviewer,
        ("expense_department_approval", PermissionAction.APPROVE),
    )
    session_token = client.session["nc_session_token"]
    UserSession.objects.filter(
        user=ledger.reviewer,
        session_hash=hash_session_token(session_token),
    ).update(active_grant=None)

    response = client.post(
        f"/api/v1/finance/expenses/{case.expense.id}/approve/",
        {"stage": "department"}, format="json",
    )

    assert response.status_code == 403
    case.expense.refresh_from_db()
    assert case.expense.status == "submitted"
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()


@pytest.mark.django_db
def test_expense_approval_api_rejects_wrong_department_scope(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    other_department = Department.objects.create(
        hospital=ledger.hospital,
        code=f"WF-OTHER-{uuid.uuid4().hex[:8]}",
        name="Other approval department",
    )
    client = _expense_workflow_client(
        ledger,
        ledger.reviewer,
        ("expense_department_approval", PermissionAction.APPROVE),
    )
    _set_approval_client_scope(
        client, scope_type=ScopeType.DEPARTMENT, department=other_department
    )

    response = client.post(
        f"/api/v1/finance/expenses/{case.expense.id}/approve/",
        {"stage": "department"}, format="json",
    )

    assert response.status_code == 403
    case.expense.refresh_from_db()
    assert case.expense.status == "submitted"
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()


@pytest.mark.django_db
def test_department_scoped_expense_creator_cannot_select_other_department_cost_centre(
    ledger,
):
    own_department = Department.objects.create(
        hospital=ledger.hospital,
        code=f"EXP-OWN-{uuid.uuid4().hex[:8]}",
        name="Own expense department",
    )
    own_cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=own_department,
        code=f"EXP-OWN-CC-{uuid.uuid4().hex[:6]}",
        name="Own expense centre",
    )
    other_department = Department.objects.create(
        hospital=ledger.hospital,
        code=f"EXP-OTHER-{uuid.uuid4().hex[:8]}",
        name="Other expense department",
    )
    other_cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=other_department,
        code=f"EXP-OTHER-CC-{uuid.uuid4().hex[:6]}",
        name="Other expense centre",
    )
    category = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital, name=f"Scoped expense {uuid.uuid4().hex[:6]}"
    )
    subcategory = FinanceExpenseCategory.objects.create(
        hospital=ledger.hospital,
        parent=category,
        name=f"Scoped subcategory {uuid.uuid4().hex[:6]}",
    )
    client = _expense_draft_client(ledger)
    grant = WorkspaceGrant.objects.select_related("user_role").get(
        id=client.session["active_grant_id"]
    )
    grant.user_role.department = own_department
    grant.user_role.save(update_fields=["department"])
    create_binding = RolePermission.objects.get(
        role=grant.user_role.role,
        permission__module_code="FR-FIN",
        permission__resource_code="expense_draft",
        permission__action=PermissionAction.CREATE,
    )
    create_binding.scope_type = ScopeType.DEPARTMENT
    create_binding.save(update_fields=["scope_type"])
    payload = _expense_draft_payload(
        cost_centre_id=str(other_cost_centre.id),
        category_id=str(category.id),
        subcategory_id=str(subcategory.id),
    )

    denied = client.post(
        "/api/v1/finance/expenses/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"expense-denied-{uuid.uuid4()}",
    )

    assert denied.status_code == 400
    assert not FinanceExpenseDraft.objects.filter(
        hospital=ledger.hospital, reference_number="SYN-EXP-001"
    ).exists()
    payload["cost_centre_id"] = str(own_cost_centre.id)
    allowed = client.post(
        "/api/v1/finance/expenses/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"expense-allowed-{uuid.uuid4()}",
    )
    assert allowed.status_code == 201


@pytest.mark.django_db
def test_expense_authority_request_independent_review_and_full_lifecycle(ledger):
    approver = User.objects.create_user(
        f"expense-nominated-{uuid.uuid4().hex[:8]}",
        "StrongApprover789!",
        first_name="Nominated Finance Approver",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    reviewer = User.objects.create_user(
        f"expense-authority-reviewer-{uuid.uuid4().hex[:8]}",
        "StrongReviewer789!",
        first_name="Independent Finance Reviewer",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    requester_client = _expense_workflow_client(
        ledger, ledger.actor, ("expense_approval_authority", PermissionAction.CONFIGURE)
    )
    reviewer_client = _expense_workflow_client(
        ledger, reviewer, ("expense_authority_review", PermissionAction.APPROVE)
    )
    nominated = requester_client.post(
        "/api/v1/finance/expense-approval-authorities/",
        {
            "action": "nominate",
            "stage": "finance",
            "approver_id": str(approver.id),
            "maximum_amount": "500.00",
        },
        format="json",
    )
    assert nominated.status_code == 202
    request_id = nominated.data["data"]["id"]
    self_review = _expense_workflow_client(
        ledger, ledger.actor, ("expense_authority_review", PermissionAction.APPROVE)
    ).post(
        f"/api/v1/finance/expense-authority-requests/{request_id}/approve/",
        {},
        format="json",
    )
    assert self_review.status_code == 400
    assert reviewer_client.post(
        f"/api/v1/finance/expense-authority-requests/{request_id}/approve/",
        {},
        format="json",
    ).status_code == 200
    authority = FinanceExpenseApprovalAuthority.objects.get(
        hospital=ledger.hospital,
        approver=approver,
        stage=FinanceExpenseApprovalStage.FINANCE,
    )
    assert authority.is_active
    assert authority.maximum_amount == Decimal("500.00")

    lifecycle_requests = [
        ("maximum_amount", "900.00", Decimal("900.00"), True),
        ("is_active", False, Decimal("900.00"), False),
        ("is_active", True, Decimal("900.00"), True),
    ]
    for field, value, expected_limit, expected_active in lifecycle_requests:
        change = requester_client.patch(
            f"/api/v1/finance/expense-approval-authorities/{authority.id}/",
            {field: value},
            format="json",
        )
        assert change.status_code == 202
        request_id = change.data["data"]["id"]
        decision = reviewer_client.post(
            f"/api/v1/finance/expense-authority-requests/{request_id}/approve/",
            {},
            format="json",
        )
        assert decision.status_code == 200
        authority.refresh_from_db()
        assert authority.maximum_amount == expected_limit
        assert authority.is_active is expected_active

    assert AuditEvent.objects.filter(
        action="finance.expense_authority.approved",
        resource_type="FinanceExpenseAuthorityRequest",
    ).count() == 4


@pytest.mark.django_db
def test_approved_expense_accounting_and_payout_use_balanced_mapped_journals(
    ledger, tmp_path
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    assert (
        _decide_workflow_expense_api(ledger, case, user=ledger.reviewer).status_code
        == 200
    )
    assert (
        _decide_workflow_expense_api(
            ledger, case, user=ledger.reviewer, stage="finance"
        ).status_code
        == 200
    )

    expense_account = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="EXPENSE-ACCRUAL-TEST",
        name="Synthetic expense accrual",
        account_type=AccountType.EXPENSE,
    )
    liability = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="EXPENSE-PAYABLE-TEST",
        name="Synthetic expense payable",
        account_type=AccountType.LIABILITY,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN-EXPENSE",
        component="expense_accrual",
        debit_account=expense_account,
        credit_account=liability,
    )
    accrual = create_expense_accounting_entry(
        hospital_id=ledger.hospital.id,
        expense_id=case.expense.id,
        actor=ledger.actor,
        request=None,
    )
    assert accrual.total_debit == accrual.total_credit == case.expense.amount
    assert list(accrual.lines.values_list("cost_centre_id", flat=True)) == [
        case.cost_centre.id,
        case.cost_centre.id,
    ]
    accrual = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=accrual.id,
        actor=ledger.actor,
        request=None,
    )
    accrual = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=accrual.id,
        actor=ledger.reviewer,
        request=None,
    )
    accrual = post_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=accrual.id,
        actor=ledger.actor,
        request=None,
    )
    assert accrual.status == JournalEntryStatus.POSTED

    payout_asset = FinanceAccount.objects.create(
        hospital=ledger.hospital,
        code="EXPENSE-PAYOUT-ASSET",
        name="Synthetic payout bank",
        account_type=AccountType.ASSET,
    )
    FinancePostingMapping.objects.create(
        hospital=ledger.hospital,
        source_system="FR-FIN-EXPENSE",
        component="expense_payout",
        debit_account=liability,
        credit_account=payout_asset,
    )
    payout = request_expense_payout(
        hospital_id=ledger.hospital.id,
        expense_id=case.expense.id,
        actor=ledger.actor,
        request=None,
    )
    assert payout.status == "queued"
    assert IntegrationOutbox.objects.filter(
        event_type="finance.expense.payout.requested.v1",
        aggregate_id=payout.id,
    ).exists()
    payout = update_expense_payout(
        hospital_id=ledger.hospital.id,
        payout_id=payout.id,
        actor=ledger.actor,
        status="submitted",
        provider_reference="SYN-PAYOUT-001",
        request=None,
    )
    payout = update_expense_payout(
        hospital_id=ledger.hospital.id,
        payout_id=payout.id,
        actor=ledger.actor,
        status="paid",
        provider_reference="SYN-PAYOUT-001",
        request=None,
    )
    payout.payment_journal.refresh_from_db()
    assert payout.status == "paid"
    assert payout.payment_journal.total_debit == payout.payment_journal.total_credit
    assert payout.payment_journal.total_debit == payout.amount


@pytest.mark.django_db
def test_expense_approval_api_rejects_missing_approval_permission(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    client = _expense_workflow_client(ledger, ledger.reviewer)

    response = client.post(
        f"/api/v1/finance/expenses/{case.expense.id}/approve/",
        {"stage": "department"}, format="json",
    )

    assert response.status_code == 403
    case.expense.refresh_from_db()
    assert case.expense.status == "submitted"
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()


@pytest.mark.django_db
def test_expense_submission_creates_attempt_and_stops_before_accounting(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    evidence = _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )

    response = _submit_workflow_expense(ledger, case)

    assert response.status_code == 200
    case.expense.refresh_from_db()
    attempt = FinanceExpenseApprovalAttempt.objects.get(expense=case.expense)
    assert case.expense.status == "submitted"
    assert attempt.attempt_number == 1
    assert attempt.submitted_by_id == ledger.actor.id
    assert attempt.evidence_exception_reason == ""
    assert evidence.status == FinanceAttachmentStatus.SAFE
    event = AuditEvent.objects.get(
        action="finance.expense.submitted", resource_id=case.expense.id
    )
    assert event.actor_user_id == ledger.actor.id
    assert not FinancePaymentVoucher.objects.filter(hospital=ledger.hospital).exists()
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("invalid_case", "expected_error"),
    [
        ("missing_details", "description"),
        ("inactive_category", "category_id"),
        ("inactive_subcategory", "category_id"),
        ("unlinked_cost_centre", "cost_centre_id"),
        ("inactive_creator", "created_by_id"),
        ("missing_settlement", "settlement_method"),
        ("no_evidence_policy", "evidence"),
        ("missing_evidence", "evidence"),
        ("quarantined_evidence", "evidence"),
        ("incompatible_evidence_policy", "evidence_policy"),
    ],
)
def test_expense_submission_validation_keeps_invalid_expense_as_draft(
    ledger, tmp_path, invalid_case, expected_error
):
    case = _expense_workflow_case(ledger)
    policy_type = (
        "recurring_period_invoice"
        if invalid_case == "incompatible_evidence_policy"
        else "supplier_invoice_bill"
    )
    if invalid_case != "no_evidence_policy":
        _expense_workflow_policy(case, evidence_type=policy_type)
    if invalid_case == "quarantined_evidence":
        _expense_workflow_evidence(case, tmp_path, scan_clean=False)
    elif invalid_case == "incompatible_evidence_policy":
        _expense_workflow_evidence(
            case, tmp_path, evidence_type=policy_type, scan_clean=True
        )
    elif invalid_case == "missing_details":
        FinanceExpenseDraft.objects.filter(id=case.expense.id).update(
            description="", payee_name="", reference_number=""
        )
    elif invalid_case in {"inactive_category", "inactive_subcategory"}:
        if invalid_case == "inactive_category":
            case.subcategory.is_active = False
            case.subcategory.save(update_fields=["is_active"])
            case.category.is_active = False
            case.category.save(update_fields=["is_active"])
        else:
            case.subcategory.is_active = False
            case.subcategory.save(update_fields=["is_active"])
    elif invalid_case == "unlinked_cost_centre":
        unlinked = FinanceCostCentre.objects.create(
            hospital=ledger.hospital,
            code=f"WF-UNLINKED-{uuid.uuid4().hex[:8]}",
            name="Unlinked workflow cost centre",
        )
        FinanceExpenseDraft.objects.filter(id=case.expense.id).update(
            cost_centre=unlinked
        )
    elif invalid_case == "inactive_creator":
        User.objects.filter(id=ledger.actor.id).update(is_active=False)
    elif invalid_case == "missing_settlement":
        FinanceExpenseDraft.objects.filter(id=case.expense.id).update(
            settlement_method=""
        )
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    submitter = ledger.reviewer if invalid_case == "inactive_creator" else ledger.actor

    response = _submit_workflow_expense(ledger, case, user=submitter)

    assert response.status_code == 400
    assert expected_error in response.data["error"]["field_errors"]
    case.expense.refresh_from_db()
    assert case.expense.status == "draft"
    assert not FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).exists()
    assert not AuditEvent.objects.filter(
        action="finance.expense.submitted", resource_id=case.expense.id
    ).exists()


@pytest.mark.django_db
def test_expense_draft_rejects_invalid_settlement_method(ledger):
    client = _expense_draft_client(ledger)
    response = client.post(
        "/api/v1/finance/expenses/",
        _expense_draft_payload(settlement_method="wire_magic"),
        format="json",
        HTTP_IDEMPOTENCY_KEY="expense-invalid-settlement-method",
    )
    assert response.status_code == 400
    assert not FinanceExpenseDraft.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_expense_submission_requires_submit_permission(ledger):
    case = _expense_workflow_case(ledger)
    client = _expense_workflow_client(ledger, ledger.actor)

    response = client.post(
        f"/api/v1/finance/expenses/{case.expense.id}/submit/", {}, format="json"
    )

    assert response.status_code == 403
    case.expense.refresh_from_db()
    assert case.expense.status == "draft"
    assert not FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).exists()
    assert AuditEvent.objects.filter(
        action="auth.permission_denied", actor_user=ledger.actor
    ).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("missing_stage", ["department", "finance"])
def test_expense_submission_requires_authority_at_both_stages(
    ledger, tmp_path, missing_stage
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case,
        department_approver=(
            ledger.reviewer if missing_stage != "department" else None
        ),
        finance_approver=(
            ledger.reviewer if missing_stage != "finance" else None
        ),
    )

    response = _submit_workflow_expense(ledger, case)

    assert response.status_code == 400
    case.expense.refresh_from_db()
    assert case.expense.status == "draft"
    assert not FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).exists()


@pytest.mark.django_db
def test_expense_submission_rejects_amount_above_authority_limit(ledger, tmp_path):
    case = _expense_workflow_case(ledger, amount="125.50")
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case,
        department_approver=ledger.reviewer,
        finance_approver=ledger.reviewer,
        department_limit=Decimal("100.00"),
    )

    response = _submit_workflow_expense(ledger, case)

    assert response.status_code == 400
    case.expense.refresh_from_db()
    assert case.expense.status == "draft"
    assert not FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).exists()


@pytest.mark.django_db
def test_expense_approval_routes_department_then_finance_without_posting(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200

    premature_finance = _decide_workflow_expense_api(
        ledger, case, user=ledger.reviewer, stage="finance"
    )
    assert premature_finance.status_code == 400
    case.expense.refresh_from_db()
    assert case.expense.status == "submitted"
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()

    department_approved = _decide_workflow_expense_api(
        ledger, case, user=ledger.reviewer, stage="department"
    )
    assert department_approved.status_code == 200
    case.expense.refresh_from_db()
    assert case.expense.status == "department_approved"
    department_decision = FinanceExpenseApprovalDecision.objects.get(
        attempt__expense=case.expense, stage="department"
    )
    assert department_decision.decided_by_id == ledger.reviewer.id
    assert department_decision.decision == FinanceExpenseDecision.APPROVED

    finance_approved = _decide_workflow_expense_api(
        ledger, case, user=ledger.reviewer, stage="finance"
    )
    assert finance_approved.status_code == 200
    case.expense.refresh_from_db()
    assert case.expense.status == "approved"
    finance_decision = FinanceExpenseApprovalDecision.objects.get(
        attempt__expense=case.expense, stage="finance"
    )
    assert finance_decision.decided_by_id != department_decision.decided_by_id
    assert finance_decision.decision == FinanceExpenseDecision.APPROVED
    assert AuditEvent.objects.filter(
        action="finance.expense.department.approved",
        resource_id=case.expense.id,
        actor_user=ledger.reviewer,
    ).exists()
    assert AuditEvent.objects.filter(
        action="finance.expense.finance.approved",
        resource_id=case.expense.id,
        actor_user_id=finance_decision.decided_by_id,
    ).exists()
    assert not FinancePaymentVoucher.objects.filter(hospital=ledger.hospital).exists()
    assert not FinanceExpensePayout.objects.filter(hospital=ledger.hospital).exists()
    assert not IntegrationOutbox.objects.filter(
        event_type="finance.expense.payout.requested.v1"
    ).exists()
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_expense_department_approver_cannot_approve_at_finance_stage(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    FinanceExpenseApprovalAuthority.objects.create(
        hospital=ledger.hospital,
        approver=ledger.reviewer,
        stage=FinanceExpenseApprovalStage.DEPARTMENT,
        department=case.department,
        maximum_amount=Decimal("1000.00"),
    )
    FinanceExpenseApprovalAuthority.objects.create(
        hospital=ledger.hospital,
        approver=ledger.reviewer,
        stage=FinanceExpenseApprovalStage.FINANCE,
        maximum_amount=Decimal("1000.00"),
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    assert (
        _decide_workflow_expense(
            ledger, case, user=ledger.reviewer, stage=FinanceExpenseApprovalStage.DEPARTMENT
        ).status
        == FinanceExpenseDraftStatus.DEPARTMENT_APPROVED
    )

    with pytest.raises(ValidationError, match="other than the Department approver"):
        _decide_workflow_expense(
            ledger, case, user=ledger.reviewer, stage=FinanceExpenseApprovalStage.FINANCE
        )

    case.expense.refresh_from_db()
    assert case.expense.status == FinanceExpenseDraftStatus.DEPARTMENT_APPROVED
    assert FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense, stage=FinanceExpenseApprovalStage.FINANCE
    ).count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_expense_department_approval_allows_only_one_decision(
    ledger, tmp_path
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    start_together = Barrier(2)

    def approve_once():
        close_old_connections()
        try:
            actor = User.objects.get(id=ledger.reviewer.id)
            start_together.wait(timeout=10)
            try:
                result = _decide_workflow_expense(
                    ledger, case, user=actor, stage="department"
                )
                return ("approved", result.id)
            except ValidationError as exc:
                return ("rejected", str(exc))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: approve_once(), range(2)))

    case.expense.refresh_from_db()
    decisions = list(
        FinanceExpenseApprovalDecision.objects.filter(
            attempt__expense=case.expense, stage="department"
        )
    )
    assert sum(outcome[0] == "approved" for outcome in outcomes) == 1
    assert sum(outcome[0] == "rejected" for outcome in outcomes) == 1
    assert case.expense.status == "department_approved"
    assert len(decisions) == 1
    assert decisions[0].decided_by_id == ledger.reviewer.id
    assert AuditEvent.objects.filter(
        action="finance.expense.department.approved", resource_id=case.expense.id
    ).count() == 1
    assert not FinancePaymentVoucher.objects.filter(hospital=ledger.hospital).exists()
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_expense_decision_requires_assigned_authority_and_current_limit(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    authorities = _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    unauthorized_user = User.objects.create_user(
        "expense-unassigned-approver",
        "StrongPass789!",
        first_name="Unassigned Approver",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )

    unauthorized = _decide_workflow_expense_api(
        ledger, case, user=unauthorized_user, stage="department"
    )
    assert unauthorized.status_code == 400
    configuration = _expense_workflow_client(
        ledger, ledger.actor, ("expense_approval_authority", PermissionAction.CONFIGURE)
    )
    change = configuration.patch(
        f"/api/v1/finance/expense-approval-authorities/{authorities[0].id}/",
        {"maximum_amount": "100.00"},
        format="json",
    )
    assert change.status_code == 202
    reviewer = User.objects.create_user(
        "expense-authority-independent-reviewer",
        "StrongReviewer789!",
        first_name="Independent Authority Reviewer",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    review_client = _expense_workflow_client(
        ledger, reviewer, ("expense_authority_review", PermissionAction.APPROVE)
    )
    reviewed = review_client.post(
        f"/api/v1/finance/expense-authority-requests/{change.data['data']['id']}/approve/",
        {},
        format="json",
    )
    assert reviewed.status_code == 200

    over_limit = _decide_workflow_expense_api(
        ledger, case, user=ledger.reviewer, stage="department"
    )
    assert over_limit.status_code == 400
    case.expense.refresh_from_db()
    assert case.expense.status == "submitted"
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()


@pytest.mark.django_db
def test_expense_rejection_requires_reason_and_records_decision_and_audit(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200

    missing_reason = _decide_workflow_expense_api(
        ledger, case, user=ledger.reviewer, decision="reject", reason="   "
    )
    assert missing_reason.status_code == 400
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()

    rejected = _decide_workflow_expense_api(
        ledger,
        case,
        user=ledger.reviewer,
        decision="reject",
        reason="Invoice details need correction",
    )
    assert rejected.status_code == 200
    case.expense.refresh_from_db()
    decision = FinanceExpenseApprovalDecision.objects.get(
        attempt__expense=case.expense, stage="department"
    )
    assert case.expense.status == "rejected"
    assert decision.decision == FinanceExpenseDecision.REJECTED
    assert decision.decided_by_id == ledger.reviewer.id
    assert decision.reason == "Invoice details need correction"
    event = AuditEvent.objects.get(
        action="finance.expense.department.rejected", resource_id=case.expense.id
    )
    assert event.actor_user_id == ledger.reviewer.id
    assert not FinancePaymentVoucher.objects.filter(hospital=ledger.hospital).exists()
    assert not JournalEntry.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("stage", ["department", "finance"])
def test_expense_creator_cannot_approve_own_expense_at_any_stage(
    ledger, tmp_path, stage
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.actor, finance_approver=ledger.actor
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200

    response = _decide_workflow_expense_api(
        ledger, case, user=ledger.actor, stage=stage
    )
    assert response.status_code == 400
    assert not FinanceExpenseApprovalDecision.objects.filter(
        attempt__expense=case.expense
    ).exists()


@pytest.mark.django_db
def test_rejected_expense_can_be_edited_and_resubmitted_with_history_preserved(
    ledger, tmp_path
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )
    assert _submit_workflow_expense(ledger, case).status_code == 200
    rejected = _decide_workflow_expense_api(
        ledger,
        case,
        user=ledger.reviewer,
        decision="reject",
        reason="Correct the description",
    )
    assert rejected.status_code == 200
    first_attempt = FinanceExpenseApprovalAttempt.objects.get(
        expense=case.expense, attempt_number=1
    )
    first_decision = FinanceExpenseApprovalDecision.objects.get(attempt=first_attempt)

    editor = _expense_workflow_client(
        ledger,
        ledger.actor,
        ("expense_draft", PermissionAction.UPDATE),
        ("expense_category", PermissionAction.VIEW),
    )
    edited = editor.patch(
        f"/api/v1/finance/expenses/{case.expense.id}/",
        {"description": "Corrected workflow expense"},
        format="json",
    )
    assert edited.status_code == 200
    assert _submit_workflow_expense(ledger, case).status_code == 200

    case.expense.refresh_from_db()
    attempts = list(
        FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).order_by(
            "attempt_number"
        )
    )
    first_decision.refresh_from_db()
    assert case.expense.status == "submitted"
    assert case.expense.id == first_attempt.expense_id
    assert case.expense.description == "Corrected workflow expense"
    assert [attempt.attempt_number for attempt in attempts] == [1, 2]
    assert first_decision.reason == "Correct the description"
    assert first_decision.decided_by_id == ledger.reviewer.id
    assert FinanceExpenseApprovalDecision.objects.filter(attempt=first_attempt).count() == 1
    history = _expense_workflow_client(
        ledger, ledger.actor, ("expense_draft", PermissionAction.VIEW)
    ).get(f"/api/v1/finance/expenses/{case.expense.id}/")
    assert history.status_code == 200
    assert [row["attempt_number"] for row in history.data["data"]["approval_attempts"]] == [1, 2]
    assert history.data["data"]["approval_attempts"][0]["decisions"][0]["reason"] == "Correct the description"


@pytest.mark.django_db
def test_expense_exception_is_rejected_when_all_required_evidence_is_clean(
    ledger, tmp_path
):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_evidence(case, tmp_path, scan_clean=True)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )

    response = _submit_workflow_expense(
        ledger, case, exception_reason="Finance-approved exception note"
    )

    assert response.status_code == 400
    case.expense.refresh_from_db()
    assert case.expense.status == "draft"
    assert not FinanceExpenseApprovalAttempt.objects.filter(expense=case.expense).exists()


@pytest.mark.django_db
def test_expense_missing_evidence_exception_requires_privilege_and_reason(ledger, tmp_path):
    case = _expense_workflow_case(ledger)
    _expense_workflow_policy(case)
    _expense_workflow_authorities(
        case, department_approver=ledger.reviewer, finance_approver=ledger.reviewer
    )

    denied = _expense_workflow_client(
        ledger, ledger.actor, ("expense_approval", PermissionAction.SUBMIT)
    ).post(
        f"/api/v1/finance/expenses/{case.expense.id}/submit-with-evidence-exception/",
        {"reason": "supplier evidence unavailable"},
        format="json",
    )
    assert denied.status_code == 403

    submitted = _submit_workflow_expense(
        ledger, case, exception_reason="Supplier invoice is pending from vendor"
    )
    assert submitted.status_code == 200
    attempt = FinanceExpenseApprovalAttempt.objects.get(expense=case.expense)
    assert attempt.evidence_exception_reason == "Supplier invoice is pending from vendor"


@pytest.mark.django_db
def test_expense_register_returns_all_statuses_with_department_and_status_filters(ledger):
    other_department = Department.objects.create(
        hospital=ledger.hospital,
        code="FIN-EXP-OTHER-DEPT",
        name="Other expense register department",
    )
    visible_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=ledger.department,
        code="FIN-EXP-REGISTER-OWN",
        name="Own expense register centre",
    )
    hidden_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital,
        department=other_department,
        code="FIN-EXP-REGISTER-OTHER",
        name="Other expense register centre",
    )
    statuses = [
        FinanceExpenseDraftStatus.DRAFT,
        FinanceExpenseDraftStatus.SUBMITTED,
        FinanceExpenseDraftStatus.DEPARTMENT_APPROVED,
        FinanceExpenseDraftStatus.APPROVED,
        FinanceExpenseDraftStatus.REJECTED,
    ]
    visible = [
        FinanceExpenseDraft.objects.create(
            hospital=ledger.hospital,
            expense_date=date(2026, 6, 18),
            payee_name=f"Visible {index}",
            description=f"Visible status {status}",
            amount=Decimal("20.00"),
            cost_centre=visible_centre,
            created_by_id=ledger.actor.id,
        )
        for index, status in enumerate(statuses)
    ]
    transitions = {
        FinanceExpenseDraftStatus.DRAFT: (),
        FinanceExpenseDraftStatus.SUBMITTED: (FinanceExpenseDraftStatus.SUBMITTED,),
        FinanceExpenseDraftStatus.DEPARTMENT_APPROVED: (
            FinanceExpenseDraftStatus.SUBMITTED,
            FinanceExpenseDraftStatus.DEPARTMENT_APPROVED,
        ),
        FinanceExpenseDraftStatus.APPROVED: (
            FinanceExpenseDraftStatus.SUBMITTED,
            FinanceExpenseDraftStatus.DEPARTMENT_APPROVED,
            FinanceExpenseDraftStatus.APPROVED,
        ),
        FinanceExpenseDraftStatus.REJECTED: (
            FinanceExpenseDraftStatus.SUBMITTED,
            FinanceExpenseDraftStatus.REJECTED,
        ),
    }
    for expense, final_status in zip(visible, statuses, strict=True):
        for next_status in transitions[final_status]:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('nextcare.finance.expense_transition', %s, true)",
                    [f"{expense.id}:{next_status}"],
                )
                cursor.execute(
                    "UPDATE fin_expense_drafts SET status = %s WHERE id = %s",
                    [next_status, expense.id],
                )
    hidden = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Other department",
        description="Not visible to the active department grant",
        amount=Decimal("20.00"),
        cost_centre=hidden_centre,
        created_by_id=ledger.actor.id,
    )
    for next_status in (
        FinanceExpenseDraftStatus.SUBMITTED,
        FinanceExpenseDraftStatus.DEPARTMENT_APPROVED,
        FinanceExpenseDraftStatus.APPROVED,
    ):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('nextcare.finance.expense_transition', %s, true)",
                [f"{hidden.id}:{next_status}"],
            )
            cursor.execute(
                "UPDATE fin_expense_drafts SET status = %s WHERE id = %s",
                [next_status, hidden.id],
            )
    client = _expense_draft_client(
        ledger, permissions=[("expense_draft", PermissionAction.VIEW)]
    )
    grant = WorkspaceGrant.objects.select_related("user_role").get(
        id=client.session["active_grant_id"]
    )
    grant.user_role.department = ledger.department
    grant.user_role.save(update_fields=["department"])
    role_permission = RolePermission.objects.get(
        role=grant.user_role.role,
        permission__module_code="FR-FIN",
        permission__resource_code="expense_draft",
        permission__action=PermissionAction.VIEW,
    )
    role_permission.scope_type = ScopeType.DEPARTMENT
    role_permission.save(update_fields=["scope_type"])

    listed = client.get("/api/v1/finance/expenses/")
    assert listed.status_code == 200
    assert {row["id"] for row in listed.data["data"]} == {
        str(expense.id) for expense in visible
    }
    approved = client.get("/api/v1/finance/expenses/?status=approved")
    assert approved.status_code == 200
    assert [row["id"] for row in approved.data["data"]] == [str(visible[3].id)]
    assert str(hidden.id) not in {row["id"] for row in listed.data["data"]}


@pytest.mark.django_db
def test_expense_draft_rejects_unapproved_fields_and_cross_hospital_cost_centre(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-EXP-OTHER",
        hospital_name="Other synthetic expense hospital",
    )
    foreign_cost_centre = FinanceCostCentre.objects.create(
        hospital=other_hospital,
        code="EXP-FOREIGN-CC",
        name="Other hospital expense centre",
    )
    client = _expense_draft_client(
        ledger,
        permissions=[
            ("expense_draft", PermissionAction.CREATE),
            ("expense_category", PermissionAction.VIEW),
        ],
    )
    for field, value in (
        ("status", "posted"),
        ("currency_code", "USD"),
        ("account_id", str(uuid.uuid4())),
        ("tax_rate", "18.00"),
        ("is_active", False),
        ("created_by_id", str(uuid.uuid4())),
        ("cost_centre", str(uuid.uuid4())),
        ("unexpected_field", "ignored fields must not be accepted"),
        ("cost_centre_id", str(foreign_cost_centre.id)),
    ):
        response = client.post(
            "/api/v1/finance/expenses/",
            _expense_draft_payload(**{field: value}),
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"finance-expense-invalid-{field}",
        )
        assert response.status_code == 400
    assert not FinanceExpenseDraft.objects.filter(hospital=ledger.hospital).exists()


@pytest.mark.django_db
def test_expense_draft_permissions_hospital_isolation_and_database_guards(ledger):
    other_hospital = HospitalProfile.objects.create(
        hospital_code="FIN-EXP-HIDDEN",
        hospital_name="Hidden synthetic expense hospital",
    )
    hidden = FinanceExpenseDraft.objects.create(
        hospital=other_hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Hidden synthetic payee",
        description="Hidden synthetic expense",
        amount=Decimal("30.00"),
        created_by_id=ledger.actor.id,
    )
    viewer = _expense_draft_client(
        ledger,
        permissions=[("expense_draft", PermissionAction.VIEW)],
    )
    assert viewer.get("/api/v1/finance/expenses/").data["data"] == []
    assert viewer.get(f"/api/v1/finance/expenses/{hidden.id}/").status_code == 404
    own_expense = FinanceExpenseDraft.objects.create(
        hospital=ledger.hospital,
        expense_date=date(2026, 6, 18),
        payee_name="Synthetic own payee",
        description="Synthetic own expense",
        amount=Decimal("15.00"),
        created_by_id=ledger.actor.id,
    )
    assert (
        viewer.patch(
            f"/api/v1/finance/expenses/{own_expense.id}/",
            {"description": "Unauthorized change"},
            format="json",
        ).status_code
        == 403
    )
    assert (
        viewer.post(
            "/api/v1/finance/expenses/",
            _expense_draft_payload(),
            format="json",
            HTTP_IDEMPOTENCY_KEY="finance-expense-create-denied-001",
        ).status_code
        == 403
    )
    assert APIClient().get("/api/v1/finance/expenses/").status_code == 401
    denied = _expense_draft_client(ledger, user=ledger.reviewer, permissions=[])
    assert denied.get("/api/v1/finance/expenses/").status_code == 403

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'fin_expense_drafts'::regclass AND NOT tgisinternal"
        )
        trigger_names = {row[0] for row in cursor.fetchall()}
    assert "fin_expense_draft_guard" in trigger_names
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_expense_drafts SET hospital_id = %s WHERE id = %s",
            [ledger.hospital.id, hidden.id],
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "DELETE FROM fin_expense_drafts WHERE id = %s",
            [hidden.id],
        )
    with (
        pytest.raises(DatabaseError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE fin_expense_drafts SET status = 'posted' WHERE id = %s",
            [hidden.id],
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
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.actor,
        request=None,
    )
    entry = approve_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=entry.id,
        actor=ledger.reviewer,
        request=None,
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
    assert entry.status == JournalEntryStatus.APPROVED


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
    _approve_and_post_entry(ledger, entry)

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
        return _approve_and_post_entry(ledger, entry)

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
    _approve_and_post_entry(ledger, other_entry, hospital_id=other_hospital.id)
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
    _approve_and_post_entry(ledger, entry)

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
    assert pnl.json()["data"]["revenue"] == "125.00"
    assert pnl.json()["data"]["net_result"] == "125.00"

    balance_sheet = finance_api_client.get(
        "/api/v1/finance/reports/balance-sheet/?as_of_date=2026-04-30"
    )
    assert balance_sheet.status_code == 200
    assert balance_sheet.json()["data"]["assets"] == "125.00"
    assert balance_sheet.json()["data"]["complete"] is False

    invalid = finance_api_client.get(
        "/api/v1/finance/reports/profit-loss/?from=2026-05-01&to=2026-04-01"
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
    original = _approve_and_post_entry(ledger, original)
    reversal = reverse_journal_entry(
        hospital_id=ledger.hospital.id,
        entry_id=original.id,
        period_id=ledger.period.id,
        reversal_date=date(2026, 6, 2),
        reason="Synthetic correction",
        actor=ledger.actor,
        request=None,
    )
    original.refresh_from_db()
    assert reversal.status == JournalEntryStatus.DRAFT
    reversal = _approve_and_post_entry(ledger, reversal)
    assert reversal.status == JournalEntryStatus.POSTED
    assert reversal.reversal_of_id == original.id
    assert reversal.reversal_reason == "Synthetic correction"
    assert list(
        reversal.lines.order_by("account__code").values_list("debit", "credit")
    ) == [(Decimal("0.00"), Decimal("75.00")), (Decimal("75.00"), Decimal("0.00"))]
    with pytest.raises(ValidationError, match="already exists"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=original.id,
            period_id=ledger.period.id,
            reversal_date=date(2026, 6, 3),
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
    entry = _approve_and_post_entry(ledger, entry)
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
            reversal_date=date(2026, 6, 2),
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
    invoice_entry = _approve_and_post_entry(ledger, invoice_entry)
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
            "payment_mode": "cash",
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ar_control.id,
        },
    )
    voucher = _approve_and_post_voucher(ledger, voucher)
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
            reversal_date=date(2026, 6, 3),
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
            reversal_date=date(2026, 6, 3),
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
        reversal_date=date(2026, 6, 3),
        reason="All allocations reversed",
        actor=ledger.actor,
        request=None,
    )
    assert posted_reversal.status == JournalEntryStatus.DRAFT
    posted_reversal = _approve_and_post_entry(ledger, posted_reversal)
    assert posted_reversal.status == JournalEntryStatus.POSTED
    with pytest.raises(ValidationError, match="already exists"):
        reverse_journal_entry(
            hospital_id=ledger.hospital.id,
            entry_id=voucher.journal_entry_id,
            period_id=ledger.period.id,
            reversal_date=date(2026, 6, 4),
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
    posted = _approve_and_post_voucher(ledger, voucher)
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
def test_finance_voucher_requires_independent_approval_before_posting(ledger):
    voucher = create_finance_voucher(
        hospital_id=ledger.hospital.id,
        actor=ledger.actor,
        request=None,
        data={
            "voucher_number": "RCPT-APPROVAL-001",
            "voucher_type": "receipt",
            "voucher_date": date(2026, 7, 2),
            "period_id": ledger.period.id,
            "counterparty": "Synthetic payer",
            "purpose": "Approval workflow regression",
            "amount": Decimal("30.00"),
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ledger.revenue.id,
        },
    )
    with pytest.raises(ValidationError, match="independently approved"):
        post_finance_voucher(
            hospital_id=ledger.hospital.id, voucher_id=voucher.id,
            actor=ledger.actor, request=None,
        )
    voucher = submit_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.actor, request=None,
    )
    with pytest.raises(ValidationError, match="cannot decide"):
        decide_finance_voucher(
            hospital_id=ledger.hospital.id, voucher_id=voucher.id,
            actor=ledger.actor, request=None, approved=True,
        )
    voucher = decide_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.reviewer, request=None, approved=True,
    )
    assert voucher.status == FinanceVoucherStatus.APPROVED
    assert voucher.journal_entry_id is None
    posted = post_finance_voucher(
        hospital_id=ledger.hospital.id, voucher_id=voucher.id,
        actor=ledger.actor, request=None,
    )
    assert posted.status == FinanceVoucherStatus.POSTED
    assert posted.journal_entry.status == JournalEntryStatus.POSTED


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
    entry = _approve_and_post_entry(ledger, entry)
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
    voucher = _approve_and_post_voucher(ledger, voucher)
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
    first_entry = _posted_invoice_test_journal(
        ledger, entry_number="AGE-INV-JE-01", amount=Decimal("125.00")
    )
    second_entry = _posted_invoice_test_journal(
        ledger, entry_number="AGE-INV-JE-02", amount=Decimal("75.00")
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
        journal_entry=first_entry,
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
        journal_entry=second_entry,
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
    invoice_entry = _posted_invoice_test_journal(
        ledger, entry_number="STMT-INV-JE-01", amount=Decimal("210.00")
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
        journal_entry=invoice_entry,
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
    voucher = _approve_and_post_voucher(ledger, voucher)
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
    voucher = _approve_and_post_voucher(ledger, voucher)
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
        return _approve_and_post_entry(ledger, entry)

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
    receipt = _approve_and_post_voucher(ledger, receipt)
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
    payment = _approve_and_post_voucher(ledger, payment)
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
    entry = _approve_and_post_entry(ledger, entry)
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
    invoice_journals = [
        _posted_invoice_test_journal(
            ledger,
            entry_number=f"PAGE-INVOICE-JE-{index + 1}",
            amount=Decimal("10.00"),
        )
        for index in range(6)
    ]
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
        ReceivableInvoice.objects.create(
            debtor=debtor, journal_entry=invoice_journals[index], **common
        )
        PayableInvoice.objects.create(
            supplier=supplier, journal_entry=invoice_journals[index + 3], **common
        )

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


@pytest.mark.django_db
def test_financial_adjustment_uses_independent_approver_and_poster(ledger):
    original = _posted_invoice_test_journal(
        ledger, entry_number="ADJ-ORIGINAL", amount=Decimal("100.00")
    )
    expense = FinanceAccount.objects.create(
        hospital=ledger.hospital, code="ADJ-EXP", name="Adjustment expense",
        account_type=AccountType.EXPENSE,
    )
    adjustment = create_financial_adjustment(
        hospital_id=ledger.hospital.id, actor=ledger.actor, request=None,
        data={
            "original_journal_id": original.id,
            "entry_number": "ADJ-CORRECTION-1",
            "period_id": ledger.period.id,
            "entry_date": date(2026, 8, 1),
            "reason": "Synthetic authorized correction",
            "lines": [
                {"account_id": expense.id, "debit": "10.00"},
                {"account_id": ledger.cash.id, "credit": "10.00"},
            ],
        },
    )
    entry = submit_journal_entry(
        hospital_id=ledger.hospital.id, entry_id=adjustment.adjustment_journal_id,
        actor=ledger.actor, request=None,
    )
    with pytest.raises(ValidationError, match="cannot approve"):
        approve_journal_entry(
            hospital_id=ledger.hospital.id, entry_id=entry.id,
            actor=ledger.actor, request=None,
        )
    approve_journal_entry(
        hospital_id=ledger.hospital.id, entry_id=entry.id,
        actor=ledger.reviewer, request=None,
    )
    with pytest.raises(ValidationError, match="independent"):
        post_financial_adjustment(
            hospital_id=ledger.hospital.id, adjustment_id=adjustment.id,
            actor=ledger.reviewer, request=None,
        )
    poster = User.objects.create_user(
        "finance-adjustment-poster", "StrongPass789!",
        identity_type=IdentityType.STAFF, account_state=AccountState.ACTIVE,
        is_active=True,
    )
    posted = post_financial_adjustment(
        hospital_id=ledger.hospital.id, adjustment_id=adjustment.id,
        actor=poster, request=None,
    )
    original.refresh_from_db()
    assert original.status == JournalEntryStatus.POSTED
    assert original.total_debit == Decimal("100.00")
    assert posted.adjustment_journal.status == JournalEntryStatus.POSTED
    assert posted.posted_by_id == poster.id


@pytest.mark.django_db
def test_petty_cash_issue_requires_department_finance_and_separate_poster(ledger):
    cost_centre = FinanceCostCentre.objects.create(
        hospital=ledger.hospital, code="PC-CC", name="Petty cost centre",
        department=ledger.department,
    )
    fund = FinancePettyCashFund.objects.create(
        hospital=ledger.hospital, code="PC-TEST", name="Synthetic petty fund",
        ledger_account=ledger.cash, cost_centre=cost_centre,
    )
    advance = FinanceAccount.objects.create(
        hospital=ledger.hospital, code="PC-ADV", name="Staff advances",
        account_type=AccountType.ASSET,
    )
    assignment = FinancePettyCashCustodianAssignment.objects.create(
        hospital=ledger.hospital, fund=fund, custodian=ledger.actor,
        created_by_id=ledger.reviewer.id, updated_by_id=ledger.reviewer.id,
    )
    finance_approver = User.objects.create_user(
        "finance-petty-approver", "StrongPass789!",
        identity_type=IdentityType.STAFF, account_state=AccountState.ACTIVE,
        is_active=True,
    )
    poster = User.objects.create_user(
        "finance-petty-poster", "StrongPass101!",
        identity_type=IdentityType.STAFF, account_state=AccountState.ACTIVE,
        is_active=True,
    )
    movement = create_petty_cash_movement(
        hospital_id=ledger.hospital.id, actor=ledger.actor, request=None,
        data={
            "fund_id": fund.id, "movement_type": "issue",
            "transaction_date": date(2026, 8, 2), "period_id": ledger.period.id,
            "amount": Decimal("20.00"), "counterpart_account_id": advance.id,
            "custodian_assignment_id": assignment.id,
            "description": "Synthetic petty cash advance",
        },
    )
    movement = transition_petty_cash_movement(
        movement=movement, actor=ledger.actor, request=None, action="submit"
    )
    movement = transition_petty_cash_movement(
        movement=movement, actor=ledger.reviewer, request=None,
        action="department_approve",
    )
    with pytest.raises(ValidationError, match="independent"):
        transition_petty_cash_movement(
            movement=movement, actor=ledger.reviewer, request=None, action="approve"
        )
    movement = transition_petty_cash_movement(
        movement=movement, actor=finance_approver, request=None, action="approve"
    )
    with pytest.raises(ValidationError, match="independent"):
        post_petty_cash_movement(movement=movement, actor=finance_approver, request=None)
    posted = post_petty_cash_movement(movement=movement, actor=poster, request=None)
    assert posted.status == "posted"
    assert posted.journal_entry.status == JournalEntryStatus.POSTED
    assert FinancePettyCashMovement.objects.filter(fund=fund, status="posted").count() == 1


@pytest.mark.django_db
def test_specialized_receipt_links_to_controlled_voucher_without_posting(ledger):
    receipt = FinanceReceiptVoucher.objects.create(
        hospital=ledger.hospital,
        received_from="Synthetic payer",
        received_on=ledger.period.starts_on,
        amount=Decimal("25.00"),
        payment_mode="bank_transfer",
        created_by_id=ledger.actor.id,
        updated_by_id=ledger.actor.id,
    )
    workflow = submit_specialized_voucher(
        hospital_id=ledger.hospital.id,
        kind="receipt",
        voucher_id=receipt.id,
        actor=ledger.actor,
        request=None,
        data={
            "period_id": ledger.period.id,
            "debit_account_id": ledger.cash.id,
            "credit_account_id": ledger.revenue.id,
        },
    )
    receipt.refresh_from_db()
    assert receipt.workflow_voucher_id == workflow.id
    assert workflow.status == "draft"
    assert workflow.journal_entry_id is None
