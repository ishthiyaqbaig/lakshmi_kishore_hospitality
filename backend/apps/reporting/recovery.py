"""Aggregate only, under the existing hospital financial report permission."""
from django.db.models import Count

from apps.insurance.reversals import CONSUMER
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.refund_dispatch import EVENT


def recovery_summary(hospital, start, end):
    events = IntegrationOutbox.objects.filter(payload__hospital_id=str(hospital),
        occurred_at__gte=start, occurred_at__lt=end, event_type__in=[
            EVENT, "billing.balance.approved.v1", "billing.invoice.finalized.v1",
            "billing.invoice.cancelled.v1", "payments.receipt.completed.v1",
            "payments.refund.completed.v1", "payments.advance.collected.v1", "payments.advance.refunded.v1"])
    receipts = IntegrationInbox.objects.filter(consumer_name=CONSUMER, payload__hospital=str(hospital),
        received_at__gte=start, received_at__lt=end)
    return {"delivery": list(events.values("event_type", "status", "last_error_code").annotate(
        count=Count("id")).order_by("event_type", "status", "last_error_code")),
        "payer_offsets": list(receipts.values("payload__source", "status").annotate(
            count=Count("id")).order_by("payload__source", "status")),
        "awaiting_counter_confirmation": events.filter(event_type=EVENT, status="published").exclude(
            aggregate_id__in=completed_payouts(hospital)).count()}


def completed_payouts(hospital):
    from apps.payments.models import AdvanceCashMovement

    return AdvanceCashMovement.objects.filter(session__hospital_id=hospital,
        refund__isnull=False).values("refund_id")
