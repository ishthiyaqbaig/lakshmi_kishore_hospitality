from celery import shared_task

from apps.integration.models import IntegrationOutbox, OutboxStatus

from .attachment_services import scan_expense_evidence, scan_journal_attachment
from .services import consume_inventory_outbox, consume_settlement_outbox


@shared_task(ignore_result=True)
def scan_finance_expense_evidence_task(evidence_id):
    from .attachment_services import scan_expense_evidence

    return scan_expense_evidence(evidence_id=evidence_id)


@shared_task(ignore_result=True)
def scan_payable_document_task(document_id):
    from .payable_support import scan_document

    return scan_document(document_id)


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


@shared_task(name="apps.finance.tasks.receive_billing", ignore_result=True)
def receive_billing(limit=25):
    """Consume released invoices only. No service account, approval or release is implicit."""
    import logging
    from datetime import date
    from uuid import UUID

    from django.conf import settings
    from django.db import transaction
    from django.utils import timezone
    from rest_framework.exceptions import APIException

    from apps.administration.models import HospitalProfile
    from apps.billing.access import hospital_id_for_grant
    from apps.common.exceptions import NextCareApiError
    from apps.iam.models import WorkspaceGrant
    from apps.iam.services import active_grants_for_user, has_scoped_permission

    from .configuration import binding
    from .source_controls import import_final_invoice

    logger = logging.getLogger(__name__)
    for tenant, schedule in settings.FINANCE_INTAKE_SCHEDULES.items():
        if schedule.get("enabled") is not True or not schedule.get("reference"):
            continue
        try:
            hospital = UUID(tenant)
            grant_id = UUID(schedule["grant"])
            if not date.fromisoformat(schedule["from"]) <= timezone.localdate() <= date.fromisoformat(schedule["until"]):
                continue
            rules = binding(hospital, "billing")
            keys = [UUID(k) for k, v in rules.items() if isinstance(v, dict)
                    and v.get("automatic") is True and v.get("approved") is True
                    and str(UUID(k)) == k and v.get("grant") == str(grant_id) and v.get("schedule") == schedule["reference"]]
        except (APIException, KeyError, TypeError, AttributeError, ValueError):
            logger.warning("Billing intake configuration requires review")
            continue
        pending = IntegrationOutbox.objects.filter(event_type="billing.invoice.finalized.v1",
            aggregate_type="billing_invoice", schema_version=1, status="pending",
            payload__hospital_id=str(hospital), aggregate_id__in=keys, available_at__lte=timezone.now())
        for pk, invoice_id in list(pending.order_by("attempt_count", "available_at", "pk")
                                   .values_list("pk", "aggregate_id")[:limit]):
            try:
                with transaction.atomic():
                    HospitalProfile.objects.select_for_update().get(pk=hospital)
                    grant = WorkspaceGrant.objects.select_for_update().select_related("user_role__user").get(pk=grant_id)
                    actor = grant.user_role.user
                    if (hospital_id_for_grant(grant) != hospital
                            or not active_grants_for_user(actor).filter(pk=grant.pk, workspace__slug="finance").exists()
                            or not all(has_scoped_permission(actor, grant, module_code="FR-FIN",
                                resource_code="ar_invoice", action=action) for action in ("view", "create"))
                            or binding(hospital, "billing").get(str(invoice_id)) != rules[str(invoice_id)]):
                        raise ValueError("Release or grant changed.")
                    if pending.filter(pk=pk).exists():
                        import_final_invoice(hospital, invoice_id, actor)
            except (APIException, NextCareApiError, ValueError, KeyError, WorkspaceGrant.DoesNotExist):
                from django.db.models import F

                pending.filter(pk=pk).update(attempt_count=F("attempt_count") + 1,
                                             last_error_code="FINANCE_INTAKE_REVIEW")
                logger.warning("Billing intake requires review for event %s", pk)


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
