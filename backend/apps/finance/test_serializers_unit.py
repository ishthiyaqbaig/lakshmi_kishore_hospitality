"""Database-free request validation tests for Finance voucher drafts."""

import pytest

from .serializers import (
    FinanceContraVoucherSerializer,
    FinanceExpenseDraftSerializer,
    FinancePaymentVoucherSerializer,
    FinanceReceiptVoucherSerializer,
)


@pytest.mark.parametrize(
    ("serializer_class", "payload"),
    [
        (
            FinanceReceiptVoucherSerializer,
            {
                "received_from": "Synthetic payer",
                "received_on": "2026-04-12",
                "payment_mode": "cash",
            },
        ),
        (
            FinancePaymentVoucherSerializer,
            {
                "payee_name": "Synthetic payee",
                "payment_date": "2026-04-12",
            },
        ),
        (
            FinanceContraVoucherSerializer,
            {"transfer_date": "2026-04-12"},
        ),
    ],
)
@pytest.mark.parametrize("amount", ["0.00", "-1.00", "1.001"])
def test_voucher_serializers_reject_invalid_amounts_without_database(
    serializer_class, payload, amount
):
    serializer = serializer_class(data={**payload, "amount": amount})

    assert serializer.is_valid() is False
    assert "amount" in serializer.errors


@pytest.mark.parametrize(
    "serializer_class,payload",
    [
        (
            FinanceReceiptVoucherSerializer,
            {
                "received_from": "Synthetic payer",
                "received_on": "2026-04-12",
                "amount": "1.00",
                "payment_mode": "cash",
            },
        ),
        (
            FinancePaymentVoucherSerializer,
            {
                "payee_name": "Synthetic payee",
                "payment_date": "2026-04-12",
                "amount": "1.00",
            },
        ),
        (
            FinanceContraVoucherSerializer,
            {"transfer_date": "2026-04-12", "amount": "1.00"},
        ),
    ],
)
def test_voucher_serializers_reject_client_controlled_status_without_database(
    serializer_class, payload
):
    serializer = serializer_class(data={**payload, "status": "posted"})

    assert serializer.is_valid() is False
    assert "status" in serializer.errors


@pytest.mark.parametrize(
    "payload",
    [
        {"expense_date": "2026-04-12", "payee_name": " ", "description": "Meal", "amount": "10.00"},
        {"expense_date": "2026-04-12", "payee_name": "Vendor", "description": " ", "amount": "10.00"},
        {"expense_date": "2026-04-12", "payee_name": "Vendor", "description": "Meal", "amount": "0.00"},
        {"expense_date": "2026-04-12", "payee_name": "Vendor", "description": "Meal", "amount": "-1.00"},
        {"expense_date": "2026-04-12", "payee_name": "Vendor", "description": "Meal", "amount": "1.001"},
        {"expense_date": "invalid", "payee_name": "Vendor", "description": "Meal", "amount": "10.00"},
    ],
)
def test_expense_draft_serializer_rejects_invalid_capture_without_database(payload):
    serializer = FinanceExpenseDraftSerializer(
        data=payload,
        context={"hospital_id": "00000000-0000-0000-0000-000000000001"},
    )

    assert serializer.is_valid() is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "posted"),
        ("currency_code", "USD"),
        ("account_id", "00000000-0000-0000-0000-000000000001"),
        ("journal_entry_id", "00000000-0000-0000-0000-000000000001"),
        ("tax_rate", "18.00"),
        ("is_active", False),
        ("created_by_id", "00000000-0000-0000-0000-000000000001"),
        ("cost_centre", "00000000-0000-0000-0000-000000000001"),
        ("unexpected_field", "ignored fields must not be accepted"),
    ],
)
def test_expense_draft_serializer_rejects_unapproved_fields_without_database(field, value):
    payload = {
        "expense_date": "2026-04-12",
        "payee_name": "Synthetic payee",
        "description": "Synthetic expense",
        "amount": "10.00",
        field: value,
    }
    serializer = FinanceExpenseDraftSerializer(
        data=payload,
        context={"hospital_id": "00000000-0000-0000-0000-000000000001"},
    )

    assert serializer.is_valid() is False
    assert field in serializer.errors



def test_enqueue_attachment_scan_imports_existing_journal_task(monkeypatch):
    """FIN-011/019: _enqueue_attachment_scan must invoke scan_finance_journal_attachment_task."""
    from . import attachment_services, tasks

    called = []
    monkeypatch.setattr(
        tasks.scan_finance_journal_attachment_task,
        "delay",
        lambda attachment_id: called.append(attachment_id),
    )
    attachment_services._enqueue_attachment_scan("att-123")
    assert called == ["att-123"]


def test_financial_adjustment_urls_are_mounted():
    """FIN-017: Financial adjustment lifecycle URLs must resolve in Finance URLConf."""
    from django.urls import resolve

    assert resolve("/api/v1/finance/financial-adjustments/").url_name == "fin-financial-adjustments"
    adj_id = "00000000-0000-0000-0000-000000000001"
    assert resolve(f"/api/v1/finance/financial-adjustments/{adj_id}/submit/").url_name == "fin-financial-adjustment-submit"
    assert resolve(f"/api/v1/finance/financial-adjustments/{adj_id}/approve/").url_name == "fin-financial-adjustment-approve"
    assert resolve(f"/api/v1/finance/financial-adjustments/{adj_id}/reject/").url_name == "fin-financial-adjustment-reject"
    assert resolve(f"/api/v1/finance/financial-adjustments/{adj_id}/post/").url_name == "fin-financial-adjustment-post"


def test_enqueue_expense_evidence_scan_invokes_task(monkeypatch):
    """FIN-011: _enqueue_expense_evidence_scan must invoke scan_finance_expense_evidence_task."""
    from . import attachment_services, tasks

    called = []
    monkeypatch.setattr(
        tasks.scan_finance_expense_evidence_task,
        "delay",
        lambda evidence_id: called.append(evidence_id),
    )
    attachment_services._enqueue_expense_evidence_scan("ev-456")
    assert called == ["ev-456"]


def test_finance_expense_authority_payout_petty_cash_and_tax_urls_mounted():
    """FIN-011/012/018: Authority, payout, petty cash movement, and tax URLs resolve."""
    from django.urls import resolve

    uid = "00000000-0000-0000-0000-000000000001"
    assert resolve("/api/v1/finance/expense-authority-requests/").url_name == "fin-expense-authority-requests"
    assert resolve(f"/api/v1/finance/expense-authority-requests/{uid}/decide/").url_name == "fin-expense-authority-request-decide"
    assert resolve("/api/v1/finance/expense-payouts/").url_name == "fin-expense-payouts"
    assert resolve(f"/api/v1/finance/expenses/{uid}/payout/").url_name == "fin-expense-payout-request"
    assert resolve(f"/api/v1/finance/expense-payouts/{uid}/update/").url_name == "fin-expense-payout-update"
    assert resolve(f"/api/v1/finance/expense-payouts/{uid}/reconcile/").url_name == "fin-expense-payout-reconcile"
    assert resolve("/api/v1/finance/petty-cash-movements/").url_name == "fin-petty-cash-movements"
    assert resolve(f"/api/v1/finance/petty-cash-movements/{uid}/submit/").url_name == "fin-petty-cash-movement-submit"
    assert resolve(f"/api/v1/finance/petty-cash-movements/{uid}/department-approve/").url_name == "fin-petty-cash-movement-dept-approve"
    assert resolve(f"/api/v1/finance/petty-cash-movements/{uid}/approve/").url_name == "fin-petty-cash-movement-approve"
    assert resolve(f"/api/v1/finance/petty-cash-movements/{uid}/reject/").url_name == "fin-petty-cash-movement-reject"
    assert resolve(f"/api/v1/finance/petty-cash-movements/{uid}/post/").url_name == "fin-petty-cash-movement-post"
    assert resolve("/api/v1/finance/tax-configurations/").url_name == "fin-tax-configurations"
    assert resolve(f"/api/v1/finance/tax-configurations/{uid}/approve/").url_name == "fin-tax-configuration-approve"
    assert resolve("/api/v1/finance/tax-calculate/").url_name == "fin-tax-calculate"
    assert resolve("/api/v1/finance/reports/statutory-tax/").url_name == "fin-statutory-tax-report"


def test_tax_engine_rejects_missing_or_negative_without_database():
    """FIN-018: Tax engine must fail closed when tax_code is missing or taxable_amount < 0."""
    from decimal import Decimal

    from rest_framework.exceptions import ValidationError

    from .tax_engine import calculate_tax_amount

    try:
        calculate_tax_amount(hospital_id="00000000-0000-0000-0000-000000000001", tax_code="", taxable_amount=Decimal("100.00"))
        raise AssertionError("Expected ValidationError for blank tax_code")
    except ValidationError:
        pass

    try:
        calculate_tax_amount(hospital_id="00000000-0000-0000-0000-000000000001", tax_code="GST18", taxable_amount=Decimal("-1.00"))
        raise AssertionError("Expected ValidationError for negative taxable_amount")
    except ValidationError:
        pass
