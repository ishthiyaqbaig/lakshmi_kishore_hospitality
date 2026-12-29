import hashlib
import logging
import re

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import connection, transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework.exceptions import ValidationError

from apps.common.audit import record_audit_event

from .models import (
    FinanceAttachmentStatus,
    FinanceExpenseDraft,
    FinanceExpenseEvidence,
    FinanceExpenseEvidenceType,
    FinanceExpenseType,
    FinanceJournalAttachment,
    JournalEntry,
)

logger = logging.getLogger("nextcare.finance.attachments")
MAX_FINANCE_ATTACHMENT_BYTES = 10 * 1024 * 1024
ALLOWED_FINANCE_ATTACHMENT_FORMATS = {
    "pdf": ({"application/pdf"}, (b"%PDF-",)),
    "png": ({"image/png"}, (b"\x89PNG\r\n\x1a\n",)),
    "jpg": ({"image/jpeg"}, (b"\xff\xd8\xff",)),
    "jpeg": ({"image/jpeg"}, (b"\xff\xd8\xff",)),
    "docx": (
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",
            "application/octet-stream",
        },
        (b"PK\x03\x04",),
    ),
}


class FinanceAttachmentScannerUnavailable(RuntimeError):
    pass


def scan_with_clamav(binary_file, attachment):
    """Opt-in local scanner adapter. Only a positive clean response releases evidence."""
    import subprocess
    from pathlib import Path

    executable = Path(getattr(settings, "FINANCE_CLAMSCAN_PATH", ""))
    if not executable.is_absolute() or not executable.is_file():
        raise FinanceAttachmentScannerUnavailable("An absolute clamscan path is required.")
    content = binary_file.read(MAX_FINANCE_ATTACHMENT_BYTES + 1)
    if (not content or len(content) > MAX_FINANCE_ATTACHMENT_BYTES
            or hashlib.sha256(content).hexdigest() != attachment.sha256_checksum):
        raise FinanceAttachmentScannerUnavailable("Attachment size or digest mismatch.")
    try:
        result = subprocess.run(
            [str(executable), "--no-summary", "--alert-exceeds-max=yes", "--alert-encrypted=yes", "-"],
            input=content, capture_output=True, timeout=60, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FinanceAttachmentScannerUnavailable("Scanner unavailable.") from exc
    if result.returncode == 1:
        return "infected"
    if result.returncode == 0 and not result.stderr.strip() and result.stdout.strip() == b"stdin: OK":
        return "clean"
    raise FinanceAttachmentScannerUnavailable("No conclusive scan verdict.")


def _safe_original_filename(uploaded_file):
    name = str(getattr(uploaded_file, "name", "") or "attachment")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:255] or "attachment"


def _validate_attachment(uploaded_file, *, evidence_label="journal attachment"):
    if uploaded_file is None:
        raise ValidationError({"file": f"A {evidence_label} file is required."})
    if uploaded_file.size <= 0 or uploaded_file.size > MAX_FINANCE_ATTACHMENT_BYTES:
        raise ValidationError({"file": "File size must be between 1 byte and 10 MB."})

    original_filename = _safe_original_filename(uploaded_file)
    extension = (
        original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else ""
    )
    allowed_types = ALLOWED_FINANCE_ATTACHMENT_FORMATS.get(extension)
    if allowed_types is None:
        raise ValidationError(
            {"file": f"Allowed {evidence_label} types are PDF, PNG, JPEG and DOCX."}
        )

    allowed_mimes, magic_prefixes = allowed_types
    mime_type = (
        (getattr(uploaded_file, "content_type", "") or "")
        .split(";", 1)[0]
        .strip()
        .lower()
    )
    if mime_type and mime_type not in allowed_mimes:
        raise ValidationError(
            {"file": "File content type does not match its extension."}
        )
    header = uploaded_file.read(16)
    uploaded_file.seek(0)
    if not any(header.startswith(prefix) for prefix in magic_prefixes):
        raise ValidationError(
            {"file": "File signature does not match its declared type."}
        )

    hasher = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        hasher.update(chunk)
    uploaded_file.seek(0)
    mime_type = mime_type or next(iter(allowed_mimes))
    return original_filename, mime_type, hasher.hexdigest()


def _enqueue_attachment_scan(attachment_id):
    try:
        from .tasks import scan_finance_journal_attachment_task

        scan_finance_journal_attachment_task.delay(str(attachment_id))
    except Exception:
        # The file stays quarantined and cannot be downloaded if the broker or
        # scanner worker is unavailable. A later explicit task run can retry it.
        logger.exception(
            "Finance journal attachment scan could not be queued",
            extra={"attachment_id": str(attachment_id)},
        )


@transaction.atomic
def upload_journal_attachment(*, hospital_id, entry_id, actor, request, uploaded_file):
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise ValidationError({"entry_id": "Journal entry was not found."})
    original_filename, mime_type, checksum = _validate_attachment(uploaded_file)

    attachment = FinanceJournalAttachment(
        entry=entry,
        original_filename=original_filename,
        mime_type=mime_type,
        file_size_bytes=uploaded_file.size,
        sha256_checksum=checksum,
        status=FinanceAttachmentStatus.QUARANTINED,
        uploaded_by_id=actor.id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    try:
        with transaction.atomic():
            attachment.file.save(original_filename, uploaded_file, save=False)
            attachment.save()
            record_audit_event(
                request=request,
                actor_user=actor,
                action="finance.journal_attachment.uploaded",
                module_code="FR-FIN",
                resource_type="FinanceJournalAttachment",
                resource_id=attachment.id,
                after_snapshot={
                    "entry_id": str(entry.id),
                    "file_size_bytes": attachment.file_size_bytes,
                    "sha256_checksum": attachment.sha256_checksum,
                    "status": attachment.status,
                },
            )
            transaction.on_commit(
                lambda attachment_id=attachment.id: _enqueue_attachment_scan(
                    attachment_id
                )
            )
    except Exception:
        if attachment.file.name:
            default_storage.delete(attachment.file.name)
        raise
    return attachment


@transaction.atomic
def scan_journal_attachment(*, attachment_id):
    attachment = (
        FinanceJournalAttachment.objects.select_for_update()
        .filter(id=attachment_id)
        .first()
    )
    if attachment is None:
        return "not_found"
    if attachment.status != FinanceAttachmentStatus.QUARANTINED:
        return attachment.status

    scanner_path = getattr(settings, "FINANCE_ATTACHMENT_SCANNER", "").strip()
    if not scanner_path:
        return "scanner_unconfigured"
    try:
        scanner = import_string(scanner_path)
        with attachment.file.open("rb") as binary_file:
            verdict = scanner(binary_file, attachment)
    except Exception as exc:
        logger.warning(
            "Finance journal attachment scanner unavailable; attachment remains quarantined",
            extra={"attachment_id": str(attachment.id)},
            exc_info=True,
        )
        raise FinanceAttachmentScannerUnavailable(
            "Configured attachment scanner failed."
        ) from exc

    if verdict not in {"clean", "infected"}:
        raise FinanceAttachmentScannerUnavailable(
            "Scanner must return 'clean' or 'infected'."
        )
    status = (
        FinanceAttachmentStatus.SAFE
        if verdict == "clean"
        else FinanceAttachmentStatus.REJECTED
    )
    scanned_at = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.attachment_scan', %s, true)",
            [str(attachment.id)],
        )
    updated = FinanceJournalAttachment.objects.filter(
        id=attachment.id, status=FinanceAttachmentStatus.QUARANTINED
    ).update(status=status, scanned_at=scanned_at, updated_at=scanned_at)
    if updated:
        record_audit_event(
            request=None,
            actor_role_code="FINANCE_ATTACHMENT_SCANNER",
            action="finance.journal_attachment.scanned",
            module_code="FR-FIN",
            resource_type="FinanceJournalAttachment",
            resource_id=attachment.id,
            after_snapshot={"status": status, "scanned_at": scanned_at.isoformat()},
        )
    return status


def _enqueue_expense_evidence_scan(evidence_id):
    try:
        from .tasks import scan_finance_expense_evidence_task

        scan_finance_expense_evidence_task.delay(str(evidence_id))
    except Exception:
        logger.exception(
            "Finance expense evidence scan could not be queued; evidence remains quarantined",
            extra={"evidence_id": str(evidence_id)},
        )


@transaction.atomic
def upload_expense_evidence(
    *, hospital_id, expense_id, actor, request, uploaded_file, document_reference,
    evidence_type,
):
    expense = (
        FinanceExpenseDraft.objects.select_for_update()
        .filter(id=expense_id, hospital_id=hospital_id)
        .first()
    )
    if expense is None:
        raise ValidationError({"expense_id": "Expense draft was not found."})
    if expense.status not in {"draft", "rejected"}:
        raise ValidationError(
            {"expense_id": "Evidence can only be attached to a draft or rejected expense."}
        )
    allowed_evidence_types = {
        FinanceExpenseType.VENDOR: {FinanceExpenseEvidenceType.SUPPLIER_INVOICE_BILL},
        FinanceExpenseType.EMPLOYEE_REIMBURSEMENT: {
            FinanceExpenseEvidenceType.EMPLOYEE_RECEIPT,
            FinanceExpenseEvidenceType.EMPLOYEE_CLAIM_DETAILS,
        },
        FinanceExpenseType.PETTY_CASH: {
            FinanceExpenseEvidenceType.PETTY_CASH_RECEIPT,
            FinanceExpenseEvidenceType.PETTY_CASH_EXCEPTION,
        },
        FinanceExpenseType.RECURRING: {FinanceExpenseEvidenceType.RECURRING_PERIOD_INVOICE},
        FinanceExpenseType.ADVANCE: {
            FinanceExpenseEvidenceType.APPROVED_ADVANCE_REQUEST,
            FinanceExpenseEvidenceType.ADVANCE_SETTLEMENT,
        },
        FinanceExpenseType.EMERGENCY: {FinanceExpenseEvidenceType.EMERGENCY_EXPENSE},
    }
    if not expense.expense_type:
        raise ValidationError(
            {"expense_id": "Set an expense type before uploading typed evidence."}
        )
    if evidence_type not in allowed_evidence_types.get(expense.expense_type, set()):
        raise ValidationError(
            {"evidence_type": "Evidence kind is not valid for this expense type."}
        )
    document_reference = str(document_reference or "").strip()
    if not document_reference:
        raise ValidationError({"document_reference": "Document reference is required."})
    original_filename, mime_type, checksum = _validate_attachment(
        uploaded_file, evidence_label="expense evidence"
    )
    evidence = FinanceExpenseEvidence(
        expense=expense,
        original_filename=original_filename,
        document_reference=document_reference[:120],
        evidence_type=evidence_type,
        mime_type=mime_type,
        file_size_bytes=uploaded_file.size,
        sha256_checksum=checksum,
        status=FinanceAttachmentStatus.QUARANTINED,
        uploaded_by_id=actor.id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    try:
        with transaction.atomic():
            evidence.file.save(original_filename, uploaded_file, save=False)
            evidence.save()
            record_audit_event(
                request=request,
                actor_user=actor,
                action="finance.expense.evidence_uploaded",
                module_code="FR-FIN",
                resource_type="FinanceExpenseEvidence",
                resource_id=evidence.id,
                after_snapshot={
                    "expense_id": str(expense.id),
                    "document_reference": evidence.document_reference,
                    "original_filename": evidence.original_filename,
                    "file_size_bytes": evidence.file_size_bytes,
                    "sha256_checksum": evidence.sha256_checksum,
                    "status": evidence.status,
                },
            )
            transaction.on_commit(
                lambda evidence_id=evidence.id: _enqueue_expense_evidence_scan(
                    evidence_id
                )
            )
    except Exception:
        if evidence.file.name:
            default_storage.delete(evidence.file.name)
        raise
    return evidence


@transaction.atomic
def scan_expense_evidence(*, evidence_id):
    evidence = (
        FinanceExpenseEvidence.objects.select_for_update()
        .filter(id=evidence_id)
        .first()
    )
    if evidence is None:
        return "not_found"
    if evidence.status != FinanceAttachmentStatus.QUARANTINED:
        return evidence.status
    scanner_path = getattr(settings, "FINANCE_ATTACHMENT_SCANNER", "").strip()
    if not scanner_path:
        return "scanner_unconfigured"
    try:
        scanner = import_string(scanner_path)
        with evidence.file.open("rb") as binary_file:
            verdict = scanner(binary_file, evidence)
    except Exception as exc:
        logger.warning(
            "Finance expense evidence scanner unavailable; evidence remains quarantined",
            extra={"evidence_id": str(evidence.id)},
            exc_info=True,
        )
        raise FinanceAttachmentScannerUnavailable(
            "Configured attachment scanner failed."
        ) from exc
    if verdict not in {"clean", "infected"}:
        raise FinanceAttachmentScannerUnavailable(
            "Scanner must return 'clean' or 'infected'."
        )
    status = (
        FinanceAttachmentStatus.SAFE
        if verdict == "clean"
        else FinanceAttachmentStatus.REJECTED
    )
    scanned_at = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.expense_evidence_scan', %s, true)",
            [str(evidence.id)],
        )
    updated = FinanceExpenseEvidence.objects.filter(
        id=evidence.id, status=FinanceAttachmentStatus.QUARANTINED
    ).update(status=status, scanned_at=scanned_at, updated_at=scanned_at)
    if updated:
        record_audit_event(
            request=None,
            actor_role_code="FINANCE_ATTACHMENT_SCANNER",
            action="finance.expense.evidence_scanned",
            module_code="FR-FIN",
            resource_type="FinanceExpenseEvidence",
            resource_id=evidence.id,
            after_snapshot={"status": status, "scanned_at": scanned_at.isoformat()},
        )
    return status
