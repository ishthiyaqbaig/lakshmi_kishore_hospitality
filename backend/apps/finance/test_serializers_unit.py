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
