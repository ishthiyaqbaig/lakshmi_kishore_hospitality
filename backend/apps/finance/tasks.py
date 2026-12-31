from celery import shared_task

from apps.integration.models import IntegrationOutbox, OutboxStatus

from .attachment_services import scan_expense_evidence, scan_journal_attachment
from .services import consume_inventory_outbox, consume_settlement_outbox


@shared_task(
    name="apps.finance.tasks.consume_pending_settlement_outbox", ignore_result=True
)
def consume_pending_settlement_outbox(limit=50, outbox_id=None):
    rows = IntegrationOutbox.objects.filter(
        event_type__in=("ins.claim.settled.v1", "gov.claim.settled.v1"),
        status=OutboxStatus.PENDING,
    )
    ids = (
        [outbox_id]
        if outbox_id
        else list(
            rows.order_by("available_at").values_list("id", flat=True)[
                : max(1, int(limit))
            ]
        )
    )
    results = {"processed": 0, "idempotent": 0, "pending": 0}
    for event_id in ids:
        result = consume_settlement_outbox(event_id)
        results[result] = results.get(result, 0) + 1
    return results


@shared_task(
    name="apps.finance.tasks.consume_pending_inventory_outbox", ignore_result=True
)
def consume_pending_inventory_outbox(limit=50, outbox_id=None):
    rows = IntegrationOutbox.objects.filter(
        event_type__in=("inventory.stock_consumed.v1", "inventory.stock_disposed.v1"),
        status=OutboxStatus.PENDING,
    )
    ids = (
        [outbox_id]
        if outbox_id
        else list(
            rows.order_by("available_at").values_list("id", flat=True)[
                : max(1, int(limit))
            ]
        )
    )
    results = {"processed": 0, "idempotent": 0, "pending": 0}
    for event_id in ids:
        result = consume_inventory_outbox(event_id)
        results[result] = results.get(result, 0) + 1
    return results


@shared_task(
    name="apps.finance.tasks.scan_finance_journal_attachment", ignore_result=True
)
def scan_finance_journal_attachment_task(attachment_id=None, limit=50):
    """Scan quarantined attachments, or one ID, through the configured adapter."""
    from .attachment_services import FinanceAttachmentScannerUnavailable
    from .models import FinanceAttachmentStatus, FinanceJournalAttachment

    ids = (
        [attachment_id]
        if attachment_id
        else list(
            FinanceJournalAttachment.objects.filter(
                status=FinanceAttachmentStatus.QUARANTINED
            )
            .order_by("created_at", "id")
            .values_list("id", flat=True)[: max(1, int(limit))]
        )
    )
    results = {"safe": 0, "rejected": 0, "scanner_unavailable": 0, "other": 0}
    for current_id in ids:
        try:
            result = scan_journal_attachment(attachment_id=current_id)
        except FinanceAttachmentScannerUnavailable:
            result = "scanner_unavailable"
        results[
            result if result in {"safe", "rejected", "scanner_unavailable"} else "other"
        ] += 1
    return results


@shared_task(
    name="apps.finance.tasks.scan_finance_expense_evidence", ignore_result=True
)
def scan_finance_expense_evidence_task(evidence_id=None, limit=50):
    """Scan quarantined expense evidence attachments, or one ID, through the configured adapter."""
    from .attachment_services import FinanceAttachmentScannerUnavailable
    from .models import FinanceAttachmentStatus, FinanceExpenseEvidence

    ids = (
        [evidence_id]
        if evidence_id
        else list(
            FinanceExpenseEvidence.objects.filter(
                status=FinanceAttachmentStatus.QUARANTINED
            )
            .order_by("created_at", "id")
            .values_list("id", flat=True)[: max(1, int(limit))]
        )
    )
    results = {"safe": 0, "rejected": 0, "scanner_unavailable": 0, "other": 0}
    for current_id in ids:
        try:
            result = scan_expense_evidence(evidence_id=current_id)
        except FinanceAttachmentScannerUnavailable:
            result = "scanner_unavailable"
        results[
            result if result in {"safe", "rejected", "scanner_unavailable"} else "other"
        ] += 1
    return results
