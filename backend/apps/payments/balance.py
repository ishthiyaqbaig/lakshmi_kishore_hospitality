from decimal import Decimal

from .models import InvoiceBalanceEntry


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
