"""Run synthetic Finance Chrome checks against a disposable, migrated test database only."""

import mimetypes
import os
import secrets
import subprocess
import threading
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import django
from django.conf import settings
from django.core.wsgi import get_wsgi_application
from django.db import connection
from django.utils import timezone


def main():
    if (
        __name__ != "__main__"
        or not __debug__
        or os.getenv("DJANGO_SETTINGS_MODULE") != "config.settings.test"
        or os.getenv("NEXTCARE_TEST_MODE") != "isolated"
    ):
        raise RuntimeError("Only run manually with isolated Django test settings.")
    config = settings.DATABASES["default"]
    if (
        config["HOST"] != "postgres-test"
        or config["OPTIONS"].get("hostaddr") != "127.0.0.1"
        or config["USER"] != "nextcare_test_runner"
        or config["TEST"]["NAME"] != "nextcare_test_run"
        or config["NAME"] != "nextcare_test"
    ):
        raise RuntimeError("Dedicated loopback PostgreSQL test instance required")
    if not Path("../frontend/dist/index.html").is_file():
        raise RuntimeError("Build the frontend and run from backend/")
    settings.DATABASES["default"]["NAME"] = "nextcare_test_run"
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    expense_mode = os.environ.get("FIN_EXPENSE_SMOKE") == "1"
    policy_mode = os.environ.get("FIN_POLICY_SMOKE") == "1"
    settings.FINANCE_ATTACHMENT_SCANNER = (
        "apps.finance.tests.clean_finance_attachment_scanner"
    )
    settings.CELERY_BROKER_URL = "memory://"
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }
    django.setup()
    from apps.administration.models import Department, HospitalProfile
    from apps.finance.models import (
        FinanceAccount,
        FinanceBankAccount,
        FinanceBankStatementLine,
        FinanceCostCentre,
        FinanceExpenseAuthorityRequest,
        FinanceExpenseCategory,
        FinanceExpenseDraft,
        FinanceExpenseEvidencePolicy,
        FinanceExpensePayout,
        FinanceFinancialAdjustment,
        FinancePettyCashCustodianAssignment,
        FinancePettyCashFund,
        FinancePettyCashMovement,
        FinancePostingMapping,
        FinanceVoucher,
        FinancialPeriod,
        JournalEntry,
        PayableInvoice,
        ReceivableInvoice,
        SubledgerAllocation,
    )
    from apps.finance.tests import (
        _approve_and_post_voucher,
        _finance_dashboard_api_client,
        _posted_invoice_test_journal,
        _synthetic_expense_authority,
        create_finance_voucher,
    )
    from apps.iam.models import User
    from apps.procurement.models import (
        AccountsPayableHandoff,
        PurchaseOrder,
        Supplier,
        SupplierInvoice,
    )

    assert (
        connection.settings_dict["OPTIONS"]["hostaddr"] == "127.0.0.1"
        and connection.settings_dict["NAME"] == "nextcare_test_run"
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(),host(inet_server_addr()),current_user"
        )
        if cursor.fetchone() != (
            "nextcare_test_run",
            "127.0.0.1",
            "nextcare_test_runner",
        ):
            raise RuntimeError("Unexpected PostgreSQL identity")
    h = HospitalProfile.objects.create(
        hospital_code=secrets.token_hex(5),
        hospital_name="Synthetic browser verification",
    )
    password = secrets.token_urlsafe(20)
    period = FinancialPeriod.objects.create(
        hospital=h,
        name="Synthetic browser closure",
        starts_on="2026-01-01",
        ends_on="2026-01-31",
        status="closed",
        closed_at=timezone.now(),
    )
    users = []
    for i, permissions in enumerate(
        [
            [
                ("finance_policy", "view"),
                ("finance_policy", "configure"),
                ("period", "view"),
                ("period", "configure"),
            ],
            [("period", "view"), ("period_reopen", "approve")],
            [],
            [],
        ]
    ):
        username = "fin" + secrets.token_hex(5)
        os.environ["SYNTH" + str(i)] = username
        u = User.objects.create_user(
            username,
            password,
            first_name="Synthetic",
            identity_type="staff",
            account_state="active",
            is_active=True,
        )
        users.append(u)
        permissions += [
            ("ap_invoice", "view"),
            ("supplier_invoice", "view"),
            ("account", "view"),
            ("bank_account", "view"),
            ("bank_statement", "view"),
            ("journal_entry", "view"),
            ("cost_centre", "view"),
            ("ap_document", "view"),
            ("ap_payment_plan", "view"),
        ]
        permissions += (
            [
                ("ap_invoice", "create"),
                ("ap_document", "create"),
                ("ap_payment_plan", "update"),
                ("cost_centre", "configure"),
                ("account", "configure"),
                ("voucher", "view"),
                ("voucher", "submit"),
                ("journal_entry", "create"),
                ("journal_entry", "submit"),
                ("ap_invoice", "submit"),
                ("bank_statement", "create"),
                ("bank_statement", "approve"),
                ("report", "export"),
            ]
            if not i
            else [
                ("ap_invoice", "approve"),
                ("journal_entry", "approve"),
                ("journal_entry", "release"),
                ("ap_invoice", "release"),
                ("ap_invoice", "reject"),
                ("bank_statement", "release"),
            ]
        )
        permissions += [("ar_invoice", "view"), ("debtor_account", "view")]
        permissions += (
            [("ar_invoice", "create"), ("debtor_account", "create")]
            if i == 0
            else [
                ("ar_invoice", "approve"),
                ("ar_invoice", "release"),
                ("receipt_allocation", "allocate"),
                ("payment_allocation", "allocate"),
                ("subledger_allocation", "reverse"),
            ]
        )
        if i >= 2:
            permissions = []
        permissions += [
            ("petty_cash_movement", "view"),
            ("financial_adjustment", "view"),
        ]
        permissions += [
            [
                ("petty_cash_movement", "create"),
                ("petty_cash_movement", "submit"),
                ("financial_adjustment", "create"),
                ("financial_adjustment", "submit"),
            ],
            [
                ("petty_cash_department_approval", "approve"),
                ("financial_adjustment_approval", "approve"),
            ],
            [
                ("petty_cash_finance_approval", "approve"),
                ("voucher", "view"),
                ("voucher_approval", "approve"),
                ("financial_adjustment_post", "approve"),
            ],
            [("petty_cash_post", "approve"), ("voucher", "view"), ("voucher_post", "approve")],
        ][i]
        if expense_mode:
            permissions = [
                ("expense_draft", "view"), ("expense_approval", "view"),
                ("expense_approval_authority", "view"), ("expense_evidence", "view"),
                ("journal_entry", "view"), ("account", "view"),
                ("cost_centre", "view"), ("period", "view"), ("expense_category", "view"),
            ] + [
                [("expense_draft", "create"), ("expense_draft", "update"),
                 ("expense_evidence", "create"), ("expense_approval", "submit"),
                 ("expense_evidence_policy", "view")],
                [("expense_approval", "approve"), ("expense_approval", "reject"),
                 ("journal_entry", "approve")],
                [("expense_authority_review", "approve"), ("expense_approval", "approve")],
                [("expense_authority", "release"), ("journal_entry", "release")],
            ][i]
        if policy_mode:
            permissions = [("finance_policy","view"),("period","view")] + [
                [("finance_policy","configure"),("tax_register","view"),("tax_register","create"),("ap_invoice","view")],
                [("policy_review","approve"),("policy_activation","release")],
                [("policy_legal","approve")],
                [("policy_owner","approve")],
            ][i]
        _finance_dashboard_api_client(user=u, hospital=h, extra_permissions=permissions)
    os.environ["SYNTH_PASS"] = password
    fixture = Supplier.objects.create(
        hospital=h, supplier_code=secrets.token_hex(6), name="Synthetic vendor", payment_terms_days=14
    )
    order = PurchaseOrder.objects.create(supplier=fixture, created_by=users[0])
    source_invoice = SupplierInvoice.objects.create(
        hospital=h, supplier=fixture, purchase_order=order, invoice_number="WEB-IMPORT",
        invoice_date=date(2026, 12, 2), submitted_amount=Decimal("25.00"),
        match_status="exact_match", recorded_by=users[0],
    )
    handoff = AccountsPayableHandoff.objects.create(
        hospital=h, supplier=fixture, purchase_order=order, supplier_invoice=source_invoice,
        handoff_number=secrets.token_hex(10), gross_invoice_amount=Decimal("25.00"),
        return_credit_amount=Decimal("3.00"), net_payable_amount=Decimal("22.00"),
        initiated_by=users[0],
    )
    os.environ["FIX_SUPPLIER"] = str(fixture.id)
    if policy_mode:
        import json

        from apps.finance.models import FinancePolicyEvent, FinanceTaxSnapshot
        from apps.finance.test_policy_tax import synthetic, terms

        today = timezone.localdate()
        tax_source = PayableInvoice.objects.create(hospital=h, supplier=fixture, invoice_number="WEB-TAX",
            invoice_date=today,due_date=today,amount=Decimal("107"),status="approved")
        settings.FINANCE_POLICY_AUTHORITIES, settings.FINANCE_TAX_SOURCES = synthetic(h, users, tax_source)
        os.environ.update(FIX_AP=str(tax_source.pk),FIX_DATE=today.isoformat(),FIX_TERMS=json.dumps(terms()))
    cash = FinanceAccount.objects.create(
        hospital=h, code="FIX-A", name="Synthetic asset", account_type="asset"
    )
    rev = FinanceAccount.objects.create(
        hospital=h, code="FIX-R", name="Synthetic income", account_type="revenue"
    )
    active = FinancialPeriod.objects.create(
        hospital=h, name="Active period", starts_on="2026-12-01", ends_on="2026-12-31"
    )
    expense = FinanceAccount.objects.create(
        hospital=h, code="FIX-E", name="Synthetic expense", account_type="expense"
    )
    control = FinanceAccount.objects.create(
        hospital=h, code="FIX-L", name="Synthetic control", account_type="liability"
    )
    FinancePostingMapping.objects.create(
        hospital=h,
        source_system="FR-FIN",
        component="ap_invoice",
        debit_account=expense,
        credit_account=control,
    )
    department = Department.objects.create(
        hospital=h, code="D-" + secrets.token_hex(4), name="Synthetic accounting"
    )
    os.environ["FIX_DEPARTMENT"] = str(department.pk)
    reserve = FinanceAccount.objects.create(
        hospital=h, code="FIX-Z", name="Synthetic reserve", account_type="asset"
    )
    destination = FinanceBankAccount.objects.create(
        hospital=h, finance_account=reserve, code="FIX-ZBANK",
        name="Synthetic reserve bank", statement_debit_journal_side="debit",
    )
    source = FinanceBankAccount.objects.create(
        hospital=h,
        finance_account=cash,
        code="FIX-BANK",
        name="Synthetic bank",
        statement_debit_journal_side="debit",
    )
    ledger = SimpleNamespace(
        hospital=h,
        actor=users[0],
        reviewer=users[1],
        cash=cash,
        revenue=rev,
        period=active,
    )
    for n in ["FIX-J1", "FIX-J2"]:
        original = _posted_invoice_test_journal(ledger, entry_number=n, amount="20.00")
    centre = FinanceCostCentre.objects.create(
        hospital=h, department=department, code="PETTY", name="Fixture petty cash"
    )
    if expense_mode:
        category = FinanceExpenseCategory.objects.create(hospital=h, name="Synthetic vendor")
        child = FinanceExpenseCategory.objects.create(hospital=h, parent=category, name="Synthetic supplies")
        FinanceExpenseEvidencePolicy.objects.create(
            hospital=h, category=category, evidence_type="supplier_invoice_bill"
        )
        _synthetic_expense_authority(
            hospital=h, stage="finance", approver=users[2], maximum_amount=Decimal("30.00")
        )
        nomination = FinanceExpenseAuthorityRequest.objects.create(
            hospital=h, approver=users[1], department=department, action="nominate",
            stage="department", maximum_amount=Decimal("25.00"), requested_by_id=users[0].pk,
            created_by_id=users[0].pk, updated_by_id=users[0].pk,
        )
        settings.FINANCE_AUTHORITY_RELEASES = {
            str(nomination.pk): {
                "hospital": str(h.pk), "reference": "SYNTHETIC-ONLY",
                "from": timezone.now() - timedelta(minutes=1),
                "until": timezone.now() + timedelta(hours=1),
            }
        }
        os.environ.update(FIX_CATEGORY=str(category.pk), FIX_SUBCATEGORY=str(child.pk),
                          FIX_CENTRE=str(centre.pk))
    petty = FinanceAccount.objects.create(
        hospital=h, code="FIX-PC", name="Synthetic petty cash", account_type="asset"
    )
    fund = FinancePettyCashFund.objects.create(
        hospital=h,
        ledger_account=petty,
        cost_centre=centre,
        code="PC",
        name="Synthetic petty cash",
    )
    custodian = FinancePettyCashCustodianAssignment.objects.create(
        hospital=h,
        fund=fund,
        custodian=users[0],
        assigned_by_id=users[1].pk,
        created_by_id=users[1].pk,
        updated_by_id=users[1].pk,
    )
    for key, obj in dict(
        FUND=fund,
        CUSTODIAN=custodian,
        PERIOD=active,
        CASH=cash,
        REV=rev,
        SOURCE=source,
        DESTINATION=destination,
        EXPENSE=expense,
        ORIGINAL=original,
    ).items():
        os.environ["FIX_" + key] = str(obj.pk)
    ar = FinanceAccount.objects.create(
        hospital=h, code="FIX-AR", name="Synthetic receivables", account_type="asset"
    )
    FinancePostingMapping.objects.create(
        hospital=h,
        source_system="FR-FIN",
        component="ar_invoice",
        debit_account=ar,
        credit_account=rev,
    )
    for kind, party, debit, credit in [
        ("payment", fixture.name, control, cash),
        ("receipt", "Synthetic customer", cash, ar),
    ]:
        voucher = create_finance_voucher(
            hospital_id=h.pk,
            actor=users[0],
            request=None,
            data=dict(
                voucher_number="TEST-" + kind,
                voucher_type=kind,
                voucher_date=date(2026, 12, 2),
                period_id=active.pk,
                counterparty=party,
                payment_mode="manual reference",
                purpose="Synthetic settlement",
                amount=Decimal("0.01"),
                debit_account_id=debit.pk,
                credit_account_id=credit.pk,
            ),
        )
        _approve_and_post_voucher(ledger, voucher)
    app = get_wsgi_application()
    root = Path("../frontend/dist").resolve()

    def serve(e, start):
        path = e["PATH_INFO"]
        if path.startswith("/api/"):
            return app(e, start)
        file = (root / path.lstrip("/")).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            file = root / "index.html"
        start(
            "200 OK",
            [
                (
                    "Content-Type",
                    mimetypes.guess_type(file.name)[0] or "application/octet-stream",
                )
            ],
        )
        return [file.read_bytes()]

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    class TestServer(WSGIServer):
        request_queue_size = 64

    with make_server(
        "127.0.0.1", 18764, serve, handler_class=Quiet, server_class=TestServer
    ) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        script = "finance-expense-isolated" if expense_mode else "finance-isolated"
        if policy_mode:
            script = "finance-policy-isolated"
        result = subprocess.run(["node", f"e2e/{script}.mjs"], cwd="../frontend", timeout=240)
        server.shutdown()
        if policy_mode and result.returncode == 0:
            snap = FinanceTaxSnapshot.objects.get(hospital=h)
            assert snap.source_id == tax_source.pk and snap.result["payable"] == "105.00"
            assert list(FinancePolicyEvent.objects.filter(proposal=snap.proposal).values_list(
                "created_by_id",flat=True)) == [users[i].pk for i in (0,1,2,3,1)]
            print("PASS independent review, legal, owner and release, one snapshot after replay")
            return
        if expense_mode and result.returncode == 0:
            nomination.refresh_from_db()
            assert nomination.reviewed_by_id == users[2].pk
            assert nomination.financeauthorityapplication.created_by_id == users[3].pk
            row = FinanceExpenseDraft.objects.get(hospital=h, reference_number="WEB-EXP")
            assert row.status == "approved" and row.approval_attempts.count() == 2
            assert row.approval_attempts.get(attempt_number=1).decisions.get().decision == "rejected"
            decisions = row.approval_attempts.get(attempt_number=2).decisions
            assert decisions.get(stage="department").decided_by_id == users[1].pk
            assert decisions.get(stage="finance").decided_by_id == users[2].pk
            payment = JournalEntry.objects.get(hospital=h, source_system="FR-FIN-EXPENSE")
            assert payment.status == "posted" and payment.source_reference == f"expense:{row.pk}"
            assert payment.approved_by_id == users[1].pk and payment.posted_by_id == users[3].pk
            assert payment.lines.get(account=expense, cost_centre=centre).debit == row.amount
            assert payment.lines.get(account=cash).credit == row.amount == Decimal("17.25")
            assert not FinanceExpensePayout.objects.filter(hospital=h).exists()
            print("PASS authority release, rejection, correction, two approvals and one posted journal")
            return
        if result.returncode == 0:
            imported = PayableInvoice.objects.get(hospital=h, source_reference=str(handoff.pk))
            assert imported.amount == Decimal("22.00") and imported.due_date == date(2026, 12, 16)
            assert imported.status == "draft" and imported.journal_entry_id is None
            assert imported.payment_plans.get().planned_date == date(2026, 12, 15)
            for kind, debit, credit in [
                ("receipt", cash, rev), ("payment", expense, cash), ("contra", reserve, cash)
            ]:
                item = FinanceVoucher.objects.get(hospital=h, reference_number="WEB-" + kind)
                assert item.status == "posted" and item.journal_entry.status == "posted"
                assert item.submitted_by_id == users[0].pk
                assert item.approved_by_id == users[2].pk and item.posted_by_id == users[3].pk
                assert item.journal_entry.lines.get(account=debit).debit == item.amount
                assert item.journal_entry.lines.get(account=credit).credit == item.amount
            adjustment = FinanceFinancialAdjustment.objects.get(hospital=h)
            assert (
                adjustment.adjustment_journal.status == "posted"
                and adjustment.posted_by_id == users[2].id
            )
            movement = FinancePettyCashMovement.objects.get(fund=fund)
            assert (
                movement.status == "posted"
                and movement.journal_entry.status == "posted"
            )
            assert movement.posted_by_id == users[3].pk
            journal = JournalEntry.objects.get(hospital=h, description="Chrome journal")
            assert journal.status == "posted"
            assert (
                journal.lines.get(account=rev).cost_centre.department_id
                == department.pk
            )
            invoice = PayableInvoice.objects.get(hospital=h, invoice_number="FIX-AP")
            assert (
                invoice.status == "paid"
                and invoice.journal_entry.status == "posted"
                and invoice.source_reference == "DOC-X"
            )
            assert (
                invoice.journal_entry.total_debit
                == invoice.journal_entry.total_credit
                == invoice.amount
            )
            assert ReceivableInvoice.objects.get(hospital=h).status == "paid"
            assert (
                SubledgerAllocation.objects.filter(
                    hospital=h, reversed_at__isnull=True
                ).count()
                == 2
            )
            assert (
                SubledgerAllocation.objects.filter(
                    hospital=h, reversed_at__isnull=False
                ).count()
                == 2
            )
            for side in ("receivable", "payable"):
                assert SubledgerAllocation.objects.filter(
                    hospital=h, side=side, reversed_at__isnull=False
                ).count() == 1
            assert (
                FinanceBankStatementLine.objects.get(hospital=h, reference="R123").status == "reconciled"
            )
            transfer = FinanceVoucher.objects.get(hospital=h, reference_number="WEB-contra")
            for bank, ref in [(source, "WEB-OUT"), (destination, "WEB-IN")]:
                leg = FinanceBankStatementLine.objects.get(hospital=h, bank_account=bank, reference=ref)
                assert leg.status == "reconciled" and leg.matched_journal_line.entry_id == transfer.journal_entry_id
                assert leg.matched_by_id == users[0].pk and leg.reconciled_by_id == users[1].pk
            period.refresh_from_db()
            assert period.status == "open"
            print("Period open confirmed in PostgreSQL")
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
