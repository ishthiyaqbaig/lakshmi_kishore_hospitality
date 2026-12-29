"""Hospital-scoped AP documents and payment planning. No payment execution."""

import hashlib
import logging
from io import BytesIO

from django.conf import settings
from django.db import connection, transaction
from django.http import FileResponse
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError

from apps.common.audit import record_audit_event
from apps.iam.permissions import check_portal_permission

from .attachment_services import _validate_attachment
from .models import PayableDocument, PayableInvoice, PaymentPlanRevision
from .views import FinanceScopedView, api_success

logger = logging.getLogger(__name__)


def log(request, invoice, action, **snapshot):
    record_audit_event(
        request=request,
        actor_user=request.user if request else None,
        module_code="FR-FIN",
        resource_type="PayableInvoice",
        resource_id=invoice.pk,
        action="finance.payable." + action,
        after_snapshot=snapshot,
    )


class SupportView(FinanceScopedView):
    required_permissions = [("FR-FIN", "ap_invoice", "view")]
    resource = "ap_document"

    def invoice(self, request, pk):
        write = request.method == "POST"
        check_portal_permission(
            request,
            required_permissions=[
                ("FR-FIN", self.resource, self.write_action if write else "view")
            ],
            allowed_workspaces=self.allowed_workspaces,
            audit_module_code="FR-FIN",
        )
        qs = PayableInvoice.objects.filter(pk=pk, hospital_id=self.hospital_id(request))
        row = (qs.select_for_update() if write else qs).first()
        if not row:
            raise NotFound()
        return row


class PlanInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    planned_date = serializers.DateField(allow_null=True)
    reason = serializers.CharField(max_length=500)


class PaymentPlanView(SupportView):
    resource = "ap_payment_plan"
    write_action = "update"

    def get(self, request, pk):
        row = self.invoice(request, pk)
        return api_success(
            list(
                row.payment_plans.values(
                    "version", "planned_date", "reason", "created_at"
                )
            ),
            request=request,
        )

    @transaction.atomic
    def post(self, request, pk):
        row = self.invoice(request, pk)
        form = PlanInput(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        if row.status not in ("draft", "approved", "posted", "partial"):
            raise ValidationError(
                "Cannot change a settled, cancelled, rejected or in-review plan."
            )
        latest = row.payment_plans.first()
        if values["version"] != (latest.version if latest else 0):
            raise ValidationError("Plan changed. Reload before editing.")
        target = values["planned_date"]
        if target and target < row.invoice_date:
            raise ValidationError("Payment cannot precede the invoice.")
        previous = latest.planned_date if latest else row.planned_payment_date
        if target == previous:
            raise ValidationError("The schedule is unchanged.")
        revision = PaymentPlanRevision.objects.create(
            invoice=row,
            version=values["version"] + 1,
            planned_date=target,
            reason=values["reason"],
            created_by_id=request.user.pk,
            updated_by_id=request.user.pk,
        )
        log(
            request,
            row,
            "plan_changed",
            version=revision.version,
            previous=str(previous or ""),
            planned_date=str(target or ""),
            reason=revision.reason,
        )
        return api_success({"version": revision.version}, request=request, status=201)


def enqueue(pk):
    try:
        from .tasks import scan_payable_document_task

        scan_payable_document_task.delay(str(pk))
    except Exception:
        logger.exception(
            "AP document remains quarantined", extra={"document_id": str(pk)}
        )


def scan_document(pk):
    row = PayableDocument.objects.filter(pk=pk, status="quarantined").first()
    if not row:
        return "not_pending"
    path = getattr(settings, "FINANCE_ATTACHMENT_SCANNER", "").strip()
    if not path:
        return "scanner_unconfigured"
    content = bytes(row.content)
    if hashlib.sha256(content).hexdigest() != row.sha256_checksum:
        raise ValueError("Document checksum mismatch.")
    verdict = import_string(path)(BytesIO(content), row)
    if verdict not in ("clean", "infected"):
        raise ValueError("Unrecognized scanner response.")
    state = "safe" if verdict == "clean" else "rejected"
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('nextcare.finance.ap_scan', %s, true)", [str(pk)])
        changed = PayableDocument.objects.filter(pk=pk, status="quarantined").update(
            status=state, scanned_at=timezone.now()
        )
        if changed:
            log(None, row.invoice, "document_scanned", document=str(pk), status=state)
    return state if changed else "not_pending"


class DocumentsView(SupportView):
    write_action = "create"

    def get(self, request, pk):
        row = self.invoice(request, pk)
        return api_success(
            list(
                row.documents.order_by("-created_at").values(
                    "id",
                    "original_filename",
                    "file_size_bytes",
                    "status",
                    "created_at",
                    "scanned_at",
                )
            ),
            request=request,
        )

    @transaction.atomic
    def post(self, request, pk):
        row = self.invoice(request, pk)
        if row.status != "draft":
            raise ValidationError("Only draft invoices accept new evidence.")
        upload = request.FILES.get("file")
        name, mime, digest = _validate_attachment(
            upload, evidence_label="supplier invoice"
        )
        existing = (
            row.documents.filter(sha256_checksum=digest)
            .values_list("pk", flat=True)
            .first()
        )
        if existing:
            return api_success({"id": str(existing), "replayed": True}, request=request)
        doc = PayableDocument.objects.create(
            invoice=row,
            content=upload.read(),
            original_filename=name,
            mime_type=mime,
            sha256_checksum=digest,
            file_size_bytes=upload.size,
            created_by_id=request.user.pk,
            updated_by_id=request.user.pk,
        )
        log(request, row, "document_uploaded", document=str(doc.pk), checksum=digest)
        transaction.on_commit(lambda: enqueue(doc.pk))
        return api_success(
            {"id": str(doc.pk), "replayed": False}, request=request, status=201
        )


class RescanView(SupportView):
    write_action = "create"

    @transaction.atomic
    def post(self, request, pk, document_id):
        row = self.invoice(request, pk)
        if not row.documents.filter(pk=document_id, status="quarantined").exists():
            raise NotFound()
        log(request, row, "document_rescan_requested", document=str(document_id))
        transaction.on_commit(lambda: enqueue(document_id))
        return api_success({"requested": True}, request=request, status=202)


class DownloadView(SupportView):
    def get(self, request, pk, document_id):
        row = self.invoice(request, pk)
        doc = row.documents.filter(pk=document_id, status="safe").first()
        if not doc:
            raise NotFound()
        content = bytes(doc.content)
        if hashlib.sha256(content).hexdigest() != doc.sha256_checksum:
            raise ValidationError("Document checksum mismatch.")
        log(request, row, "document_downloaded", document=str(document_id))
        result = FileResponse(
            BytesIO(content),
            as_attachment=True,
            filename=doc.original_filename,
            content_type="application/octet-stream",
        )
        result["Cache-Control"] = "private, no-store"
        result["X-Content-Type-Options"] = "nosniff"
        return result
