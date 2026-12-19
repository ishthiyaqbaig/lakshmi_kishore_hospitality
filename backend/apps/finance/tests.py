import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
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

from .attachment_services import scan_journal_attachment, upload_journal_attachment
from .models import (
    AccountType,
    FinanceAccount,
    FinanceAttachmentStatus,
    FinanceBankAccount,
    FinanceBankStatementImport,
    FinanceBankStatementLine,
    FinanceCostCentre,
    FinancePostingMapping,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
)
from .serializers import FinanceBankAccountSerializer
from .services import (
    _parse_bank_statement_csv,
    approve_journal_entry,
    close_fiscal_year,
    consume_settlement_outbox,
    create_fiscal_year,
    create_journal_entry,
    import_bank_statement,
    match_bank_statement_line,
    post_journal_entry,
    post_payroll_accounting_batch,
    reconcile_bank_statement_line,
    reject_journal_entry,
    reverse_journal_entry,
    submit_journal_entry,
    update_draft_journal_entry,
)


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
    with pytest.raises(ValidationError, match="not found"):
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
    response = client.post(
        f"/api/v1/finance/journal-entries/{entry.id}/post/"
    )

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

    response = client.post(
        f"/api/v1/finance/journal-entries/{entry.id}/approve/"
    )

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
