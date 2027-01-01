from decimal import Decimal

from django.db.models import Sum

from .models import InvoiceBalanceEntry, Payment, PaymentStatus, Refund, RefundStatus


def net_patient_collections(invoice):
    """Retain refunded receipts in gross before deducting completed refunds once."""
    gross = Payment.objects.filter(
        invoice=invoice, status__in=(PaymentStatus.COMPLETED, PaymentStatus.REFUNDED)
    ).aggregate(total=Sum("amount", default=Decimal("0.00")))["total"]
    refunded = Refund.objects.filter(
        invoice=invoice, status=RefundStatus.COMPLETED
    ).aggregate(total=Sum("amount", default=Decimal("0.00")))["total"]
    return (gross - refunded).quantize(Decimal("0.01"))


def movements(invoice):
    totals = dict.fromkeys(("advance", "credit", "debit"), Decimal("0.00"))
    for row in InvoiceBalanceEntry.objects.filter(
        hospital_id=invoice.hospital_id, invoice=invoice, decision="approved"
    ).select_related("original"):
        if row.kind == "reversal":
            totals[row.original.kind] -= row.amount
        else:
            totals[row.kind] += row.amount
    return totals


def adjusted_net(invoice):
    amounts = movements(invoice)
    return invoice.net_amount + amounts["debit"] - amounts["credit"]


def collectible(invoice):
    amounts = movements(invoice)
    return invoice.net_amount + amounts["debit"] - amounts["credit"] - amounts["advance"]
