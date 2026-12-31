import uuid

from django.apps import apps as django_apps
from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.audit.models import AuditEvent, AuditOutcome
from apps.audit.serializers import AuditEventReadSerializer
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import (
    paginate_queryset,
    parse_bool_param,
    parse_ordering_param,
)
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission, check_portal_permission
from apps.integration.models import IntegrationInbox, IntegrationOutbox

from .access import (
    billing_permission_department,
    rejected_inbox_for_hospital,
    request_hospital_id,
)
from .models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    InvoiceType,
)
from .pdf import render_invoice_pdf
from .serializers import (
    BillingChargeCreateSerializer,
    BillingChargeSerializer,
    InboxReplayRequestSerializer,
    InboxReplayResponseSerializer,
    InvoiceCancelSerializer,
    InvoiceCreateSerializer,
    InvoiceDetailSerializer,
    InvoiceFinalizeSerializer,
    InvoiceItemAddSerializer,
    InvoiceItemSerializer,
    InvoiceListSerializer,
    RejectedInboxSerializer,
)
from .services import (
    add_charge_to_draft_invoice,
    cancel_invoice,
    configure_outpatient_payer_selection,
    create_draft_invoice,
    create_manual_charge,
    finalize_invoice,
    get_unresolved_rejected_inbox_queryset,
    replay_rejected_inbox_item,
)


def _parse_uuid_query_param(raw_val: str | None, *, param_name: str) -> uuid.UUID | None:
    if raw_val is None or not raw_val.strip():
        return None
    try:
        return uuid.UUID(raw_val.strip())
    except ValueError as exc:
        raise ValidationError({param_name: f"Invalid UUID for query parameter '{param_name}'."}) from exc


def _audit_billing_read(request, *, action, resource_type, resource_id=None):
    """Audit financial-record reads without copying patient or monetary data."""
    record_audit_event(
        request=request,
        actor_user=request.user,
        action=action,
        module_code="FR-BIL",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.SUCCESS,
    )


def _audit_billing_denial(request, *, resource_type, resource_id=None, reason):
    record_audit_event(
        request=request,
        actor_user=request.user,
        action="billing.resource_access_denied",
        module_code="FR-BIL",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.DENIED,
        reason=reason,
    )


def _billing_resource_not_found(request, *, resource_type, resource_id):
    """Return indistinguishable 404s for absent and cross-hospital resources."""
    _audit_billing_denial(
        request,
        resource_type=resource_type,
        resource_id=resource_id,
        reason="resource_missing_or_outside_hospital_scope",
    )
    raise NextCareApiError(
        code="RESOURCE_NOT_FOUND",
        message="The requested billing resource was not found.",
        status_code=404,
    )


class OutpatientPayerSelectionSerializer(serializers.Serializer):
    self_pay = serializers.BooleanField(required=False, default=False)
    insurance_policy_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        if bool(attrs.get("self_pay")) == bool(attrs.get("insurance_policy_id")):
            raise serializers.ValidationError("Choose exactly one explicit self-pay selection or active insurance policy.")
        return attrs


class OutpatientPayerSelectionView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-BIL", "payer_selection", PermissionAction.CONFIGURE)]}
    allowed_workspaces = ("billing", "insurance")
    allowed_role_codes = ("R-01", "R-10")
    audit_module_code = "FR-BIL"
    audit_resource_type = "OutpatientPayerSelection"

    @extend_schema(request=OutpatientPayerSelectionSerializer, responses={200: dict, 400: dict, 403: dict, 422: dict}, tags=["Billing"])
    def post(self, request, encounter_id):
        serializer = OutpatientPayerSelectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        selection = configure_outpatient_payer_selection(
            hospital_id=request_hospital_id(request), encounter_id=encounter_id,
            actor_user=request.user, **serializer.validated_data,
        )
        return api_success({"id": str(selection.id), "encounter_id": str(selection.encounter_id),
            "payer_category": selection.payer_category,
            "insurance_policy_id": str(selection.insurance_policy_id) if selection.insurance_policy_id else None}, request=request)


class BillingChargeListCreateView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "charge", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "charge", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("billing", "finance", "management"),
        "POST": ("billing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-10", "R-11", "R-15"),
        "POST": ("R-10",),
    }
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingChargeRequest"

    @extend_schema(
        summary="List billing charge requests",
        responses={200: BillingChargeSerializer(many=True), 401: dict, 403: dict},
        tags=["Billing"],
    )
    def get(self, request):
        hospital_id = request_hospital_id(request)
        queryset = BillingChargeRequest.objects.filter(hospital_id=hospital_id)

        status_param = (request.query_params.get("status") or "").strip()
        if status_param:
            if status_param not in BillingChargeStatus.values:
                raise ValidationError({"status": f"Invalid charge status '{status_param}'."})
            queryset = queryset.filter(status=status_param)

        patient_uuid = _parse_uuid_query_param(
            request.query_params.get("patient_id"), param_name="patient_id"
        )
        if patient_uuid is not None:
            queryset = queryset.filter(patient_id=patient_uuid)

        source_module = (request.query_params.get("source_module") or "").strip()
        if source_module:
            queryset = queryset.filter(source_module=source_module)

        charge_key = (request.query_params.get("charge_key") or "").strip()
        if charge_key:
            queryset = queryset.filter(charge_key=charge_key)

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(service_code__icontains=search)
                | Q(charge_key__icontains=search)
                | Q(description__icontains=search)
                | Q(source_module__icontains=search)
            )

        ordering = parse_ordering_param(
            request,
            allowed=("-performed_at", "performed_at", "-created_at", "created_at"),
            default="-performed_at",
        )
        _audit_billing_read(
            request,
            action="billing.charge.listed",
            resource_type="BillingChargeRequest",
        )
        return paginate_queryset(
            queryset.order_by(ordering, "-created_at"),
            request,
            BillingChargeSerializer,
        )

    @extend_schema(
        summary="Create manual billing charge request",
        request=BillingChargeCreateSerializer,
        responses={
            201: BillingChargeSerializer,
            200: BillingChargeSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Billing"],
    )
    def post(self, request):
        hospital_id = request_hospital_id(request)
        raw_payload = dict(request.data) if isinstance(request.data, dict) else request.data

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-BIL", "charge", PermissionAction.CREATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-BIL",
                audit_resource_type="BillingChargeRequest",
            )

        def _work():
            serializer = BillingChargeCreateSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            try:
                charge = create_manual_charge(
                    validated_data=dict(serializer.validated_data),
                    actor_user=request.user,
                    hospital_id=hospital_id,
                    request=request,
                )
            except NextCareApiError as exc:
                if exc.code in {"HOSPITAL_SCOPE_MISMATCH", "RESOURCE_NOT_FOUND"}:
                    _audit_billing_denial(
                        request,
                        resource_type="BillingChargeRequest",
                        reason="patient_or_charge_outside_hospital_scope_or_missing",
                    )
                raise
            return 201, BillingChargeSerializer(charge).data

        resp_status, body, is_replay = execute_idempotent_operation(
            scope=f"billing.charges.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        if is_replay and resp_status == 201:
            resp_status = 200
        return api_success(body, request=request, status=resp_status)


class BillingReconciliationRejectedListView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "reconciliation", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "administration")
    allowed_role_codes = ("R-10", "R-01")
    audit_module_code = "FR-BIL"
    audit_resource_type = "IntegrationInbox"

    @extend_schema(
        summary="List unresolved rejected integration inbox charges awaiting reconciliation",
        responses={200: RejectedInboxSerializer(many=True), 401: dict, 403: dict},
        tags=["Billing"],
    )
    def get(self, request):
        hospital_id = request_hospital_id(request)
        queryset = rejected_inbox_for_hospital(
            get_unresolved_rejected_inbox_queryset(), hospital_id
        )

        consumer_name = (request.query_params.get("consumer_name") or "").strip()
        if consumer_name:
            queryset = queryset.filter(consumer_name=consumer_name)

        event_type = (request.query_params.get("event_type") or "").strip()
        if event_type:
            queryset = queryset.filter(event_type=event_type)

        source_module = (request.query_params.get("source_module") or "").strip()
        if source_module:
            queryset = queryset.filter(payload__source_module=source_module)

        ordering = parse_ordering_param(
            request,
            allowed=("-received_at", "received_at", "attempt_count", "-attempt_count"),
            default="-received_at",
        )
        _audit_billing_read(
            request,
            action="billing.reconciliation.queue_viewed",
            resource_type="IntegrationInbox",
        )
        return paginate_queryset(
            queryset.order_by(ordering, "id"),
            request,
            RejectedInboxSerializer,
        )


class BillingReconciliationReplayView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "reconciliation", PermissionAction.UPDATE)]
    allowed_workspaces = ("billing", "administration")
    allowed_role_codes = ("R-10", "R-01")
    audit_module_code = "FR-BIL"
    audit_resource_type = "IntegrationInbox"

    @extend_schema(
        summary="Replay a rejected integration inbox charge event",
        request=InboxReplayRequestSerializer,
        responses={
            200: InboxReplayResponseSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Billing"],
    )
    def post(self, request, inbox_id):
        hospital_id = request_hospital_id(request)
        raw_payload = (
            dict(request.data)
            if isinstance(request.data, dict)
            else (request.data or {})
        )

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[
                    ("FR-BIL", "reconciliation", PermissionAction.UPDATE)
                ],
                allowed_workspaces=("billing", "administration"),
                allowed_role_codes=("R-10", "R-01"),
                audit_module_code="FR-BIL",
                audit_resource_type="IntegrationInbox",
            )

        def _work():
            if not rejected_inbox_for_hospital(
                IntegrationInbox.objects.filter(consumer_name="FR-BIL"), hospital_id
            ).filter(id=inbox_id).exists():
                _billing_resource_not_found(
                    request, resource_type="IntegrationInbox", resource_id=inbox_id
                )
            serializer = InboxReplayRequestSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            replayed = replay_rejected_inbox_item(
                inbox_id=inbox_id,
                override_service_code=serializer.validated_data.get(
                    "override_service_code"
                ),
                actor_user=request.user,
                request=request,
            )
            return 200, InboxReplayResponseSerializer(replayed).data

        resp_status, body, _ = execute_idempotent_operation(
            scope=f"billing.reconciliation.replay:{hospital_id}:{inbox_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        return api_success(body, request=request, status=resp_status)


class BillingInvoiceListCreateView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "invoice", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("billing", "finance", "management"),
        "POST": ("billing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-10", "R-11", "R-15"),
        "POST": ("R-10",),
    }
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="List billing invoices",
        parameters=[
            OpenApiParameter(
                name="outstanding_only",
                type=bool,
                required=False,
                description=(
                    "When true, return only final or part-paid invoices with a positive "
                    "balance_due."
                ),
            )
        ],
        responses={200: InvoiceListSerializer(many=True), 401: dict, 403: dict},
        tags=["Billing"],
    )
    def get(self, request):
        hospital_id = request_hospital_id(request)
        queryset = Invoice.objects.filter(hospital_id=hospital_id)

        outstanding_only = parse_bool_param(request, "outstanding_only")
        if outstanding_only:
            queryset = queryset.filter(
                status__in=(InvoiceStatus.FINAL, InvoiceStatus.PART_PAID),
                balance_due__gt=0,
            )

        patient_uuid = _parse_uuid_query_param(
            request.query_params.get("patient_id"), param_name="patient_id"
        )
        if patient_uuid is not None:
            queryset = queryset.filter(patient_id=patient_uuid)

        status_param = (request.query_params.get("status") or "").strip()
        if status_param:
            if status_param not in InvoiceStatus.values:
                raise ValidationError({"status": f"Invalid invoice status '{status_param}'."})
            queryset = queryset.filter(status=status_param)

        inv_type = (request.query_params.get("invoice_type") or "").strip()
        if inv_type:
            if inv_type not in InvoiceType.values:
                raise ValidationError(
                    {"invoice_type": f"Invalid invoice_type '{inv_type}'."}
                )
            queryset = queryset.filter(invoice_type=inv_type)

        from_param = (request.query_params.get("from") or "").strip()
        if from_param:
            parsed_from = parse_datetime(from_param) or parse_date(from_param)
            if parsed_from is None:
                raise ValidationError({"from": "Invalid ISO date/datetime for 'from'."})
            if hasattr(parsed_from, "hour"):
                queryset = queryset.filter(created_at__gte=parsed_from)
            else:
                queryset = queryset.filter(created_at__date__gte=parsed_from)

        to_param = (request.query_params.get("to") or "").strip()
        if to_param:
            parsed_to = parse_datetime(to_param) or parse_date(to_param)
            if parsed_to is None:
                raise ValidationError({"to": "Invalid ISO date/datetime for 'to'."})
            if hasattr(parsed_to, "hour"):
                queryset = queryset.filter(created_at__lte=parsed_to)
            else:
                queryset = queryset.filter(created_at__date__lte=parsed_to)

        ordering = parse_ordering_param(
            request,
            allowed=("-created_at", "created_at", "invoice_number", "-invoice_number"),
            default="-created_at",
        )
        _audit_billing_read(
            request,
            action="billing.invoice.listed",
            resource_type="Invoice",
        )
        return paginate_queryset(
            queryset.order_by(ordering),
            request,
            InvoiceListSerializer,
        )

    @extend_schema(
        summary="Assemble pending billing charges into a draft invoice",
        request=InvoiceCreateSerializer,
        responses={
            201: InvoiceDetailSerializer,
            200: InvoiceDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Billing"],
    )
    def post(self, request):
        hospital_id = request_hospital_id(request)
        raw_payload = dict(request.data) if isinstance(request.data, dict) else request.data

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-BIL", "invoice", PermissionAction.CREATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-BIL",
                audit_resource_type="Invoice",
            )

        def _work():
            serializer = InvoiceCreateSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            try:
                invoice = create_draft_invoice(
                    patient_id=data["patient_id"],
                    invoice_type=data["invoice_type"],
                    charge_request_ids=data["charge_request_ids"],
                    consolidation_reason=data.get("consolidation_reason", ""),
                    actor_user=request.user,
                    hospital_id=hospital_id,
                    encounter_id=data.get("encounter_id"),
                    admission_id=data.get("admission_id"),
                    request=request,
                )
            except NextCareApiError as exc:
                if exc.code in {"HOSPITAL_SCOPE_MISMATCH", "RESOURCE_NOT_FOUND"}:
                    _audit_billing_denial(
                        request,
                        resource_type="Invoice",
                        reason="patient_or_charge_outside_hospital_scope_or_missing",
                    )
                raise
            return 201, InvoiceDetailSerializer(invoice).data

        resp_status, body, is_replay = execute_idempotent_operation(
            scope=f"billing.invoices.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        if is_replay and resp_status == 201:
            resp_status = 200
        return api_success(body, request=request, status=resp_status)


class BillingInvoiceDetailView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="Get billing invoice details and line items",
        responses={200: InvoiceDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Billing"],
    )
    def get(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        invoice = (
            Invoice.objects.select_related(
                "hospital", "created_by", "finalized_by", "cancelled_by"
            )
            .prefetch_related("items")
            .filter(id=invoice_id, hospital_id=hospital_id)
            .first()
        )
        if invoice is None:
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        _audit_billing_read(
            request,
            action="billing.invoice.viewed",
            resource_type="Invoice",
            resource_id=invoice.id,
        )
        return api_success(InvoiceDetailSerializer(invoice).data, request=request)


class BillingInvoiceFinanceHandoffView(APIView):
    """Read-only status for the versioned source event; never claims GL posting."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="Get Billing-to-Finance event handoff status",
        responses={200: dict, 401: dict, 403: dict, 404: dict},
        tags=["Billing"],
    )
    def get(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        invoice = Invoice.objects.filter(
            id=invoice_id, hospital_id=hospital_id
        ).first()
        if invoice is None:
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        event = (
            IntegrationOutbox.objects.filter(
                event_type="billing.invoice.finalized.v1",
                aggregate_type="billing_invoice",
                aggregate_id=invoice.id,
                payload__hospital_id=str(hospital_id),
            )
            .order_by("-occurred_at")
            .first()
        )
        if event is None:
            result = {
                "invoice_id": str(invoice.id),
                "event": None,
                "state": "not_emitted",
                "finance_acknowledged": False,
                "message": (
                    "No Finance event exists because the invoice is not finalized."
                    if invoice.status == InvoiceStatus.DRAFT
                    else "No Billing-to-Finance event was recorded for this invoice."
                ),
            }
        else:
            source_record = event.payload.get("source_record")
            if not isinstance(source_record, dict):
                source_record = {}
            result = {
                "invoice_id": str(invoice.id),
                "event": {
                    "event_id": str(event.event_id),
                    "event_type": event.event_type,
                    "schema_version": event.schema_version,
                    "source_invoice_version": source_record.get("invoice_version"),
                    "status": event.status,
                    "last_error_code": event.last_error_code or None,
                    "occurred_at": event.occurred_at,
                    "published_at": event.published_at,
                },
                "state": event.status,
                # Outbox publication alone does not prove that Finance posted a
                # journal. The current event contract has no durable journal ack.
                "finance_acknowledged": False,
                "message": (
                    "The source event was published, but no Finance journal acknowledgement is recorded."
                    if event.status == "published"
                    else "Awaiting authorized Finance receivable import."
                ),
            }
        from apps.finance.models import ReceivableInvoice

        matches = list(ReceivableInvoice.objects.filter(
            hospital_id=hospital_id, debtor__hospital_id=hospital_id,
            source_system="FR-BIL", source_reference=str(invoice.pk),
        ).select_related("journal_entry")[:2])
        ledger = "unmatched"
        if matches:
            ledger = "mismatch"
            ar = matches[0]
            if (len(matches) == 1 and ar.invoice_number == invoice.invoice_number
                    and ar.amount == invoice.net_amount and ar.currency == invoice.currency):
                ledger = "receivable_recorded"
                journal = ar.journal_entry
                if journal:
                    ledger = "journal_unverified"
                    if (journal.hospital_id == hospital_id and journal.status == "posted"
                            and journal.posted_at and not journal.reversal_of_id
                            and journal.source_system == "FR-FIN-SUBLEDGER"
                            and journal.source_reference == str(ar.pk)
                            and journal.total_debit == journal.total_credit == ar.amount
                            and ar.status in ("posted", "partial", "paid", "overdue", "cancelled")):
                        ledger = "original_journal_matched"
                        if type(journal).objects.filter(
                            hospital_id=hospital_id, reversal_of=journal, status="posted"
                        ).exists():
                            ledger = "journal_reversed"
                        elif ar.status == "cancelled":
                            ledger = "mismatch"
                        elif not journal.approved_at and not IntegrationInbox.objects.filter(
                            consumer_name="billing.finance.journal.v1", status="processed",
                            payload__hospital_id=str(hospital_id), payload__invoice_id=str(invoice.pk),
                            payload__journal_id=str(journal.pk), payload__state="posted",
                        ).exists():
                            ledger = "journal_unverified"
        result["ledger_match"] = ledger
        result["balance_review_required"] = invoice.balance_entries.filter(
            hospital_id=hospital_id, decision="approved"
        ).exists()
        if event and len(matches) == 1 and ledger != "mismatch":
            result["finance_acknowledged"] = IntegrationInbox.objects.filter(
                consumer_name="finance.billing.receivable.v1", event_id=event.event_id,
                status="processed", payload__hospital_id=str(hospital_id),
                payload__invoice_id=str(invoice.pk), payload__receivable_id=str(matches[0].pk),
            ).exists()
            result["message"] = (
                "Finance acknowledged receivable intake. Check journal status separately."
                if result["finance_acknowledged"] else "Finance intake has no recorded acknowledgement."
            )
        _audit_billing_read(
            request,
            action="billing.invoice.finance_handoff_viewed",
            resource_type="Invoice",
            resource_id=invoice.id,
        )
        return api_success(result, request=request)


class BillingInvoiceHistoryView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="List redacted invoice lifecycle and line-item history",
        parameters=[
            OpenApiParameter(name="page", type=int, required=False),
            OpenApiParameter(name="page_size", type=int, required=False),
        ],
        responses={
            200: inline_serializer(
                name="BillingInvoiceHistoryResponse",
                fields={
                    "data": AuditEventReadSerializer(many=True),
                    "meta": inline_serializer(
                        name="BillingInvoiceHistoryMeta",
                        fields={
                            "request_id": serializers.UUIDField(allow_null=True),
                            "timestamp": serializers.DateTimeField(),
                            "pagination": inline_serializer(
                                name="BillingInvoiceHistoryPagination",
                                fields={
                                    "page": serializers.IntegerField(),
                                    "page_size": serializers.IntegerField(),
                                    "count": serializers.IntegerField(),
                                    "total_pages": serializers.IntegerField(),
                                    "next": serializers.URLField(allow_null=True),
                                    "previous": serializers.URLField(allow_null=True),
                                },
                            ),
                        },
                    ),
                    "links": inline_serializer(
                        name="BillingInvoiceHistoryLinks",
                        fields={
                            "next": serializers.URLField(allow_null=True),
                            "previous": serializers.URLField(allow_null=True),
                        },
                    ),
                },
            ),
            401: dict,
            403: dict,
            404: dict,
        },
        tags=["Billing"],
    )
    def get(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        invoice = Invoice.objects.filter(
            id=invoice_id, hospital_id=hospital_id
        ).first()
        if invoice is None:
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )

        history_filter = Q(
            module_code="FR-BIL",
            resource_type="Invoice",
            resource_id=invoice.id,
            action__in=(
                "billing.invoice.created",
                "billing.invoice.finalized",
                "billing.invoice.cancelled",
            ),
        )
        history_filter |= Q(
            module_code="FR-BIL",
            resource_type="InvoiceItem",
            action="billing.invoice_item.created",
            after_snapshot__invoice_id=str(invoice.id),
        )
        invoice_charge_ids = InvoiceItem.objects.filter(
            invoice=invoice, charge_request_id__isnull=False
        ).values_list("charge_request_id", flat=True)
        history_filter |= Q(
            module_code="FR-BIL",
            resource_type="BillingChargeRequest",
            resource_id__in=invoice_charge_ids,
            action__in=("billing.charge.created", "billing.charge.accepted"),
        )
        if django_apps.is_installed("apps.payments"):
            history_filter |= Q(
                module_code="FR-PAY",
                resource_type="Payment",
                resource_id__in=invoice.payments.values_list("id", flat=True),
            ) | Q(
                module_code="FR-PAY",
                resource_type="Refund",
                resource_id__in=invoice.refunds.values_list("id", flat=True),
            )

        events = AuditEvent.objects.select_related("actor_user").filter(
            history_filter
        ).order_by("event_time", "id")
        _audit_billing_read(
            request,
            action="billing.invoice.history_viewed",
            resource_type="Invoice",
            resource_id=invoice_id,
        )
        return paginate_queryset(events, request, AuditEventReadSerializer)


class BillingInvoiceItemListCreateView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ("billing", "finance", "management"),
        "POST": ("billing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-10", "R-11", "R-15"),
        "POST": ("R-10",),
    }
    audit_module_code = "FR-BIL"
    audit_resource_type = "InvoiceItem"

    @extend_schema(
        operation_id="api_v1_billing_invoice_items_list",
        summary="List invoice line items",
        responses={200: InvoiceItemSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Billing"],
    )
    def get(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        if not Invoice.objects.filter(id=invoice_id, hospital_id=hospital_id).exists():
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        items = InvoiceItem.objects.filter(
            invoice_id=invoice_id, invoice__hospital_id=hospital_id
        ).order_by("line_number")
        _audit_billing_read(
            request,
            action="billing.invoice.items_viewed",
            resource_type="Invoice",
            resource_id=invoice_id,
        )
        return api_success(InvoiceItemSerializer(items, many=True).data, request=request)

    @extend_schema(
        operation_id="api_v1_billing_invoice_items_create",
        summary="Add an approved pending charge to a draft invoice",
        request=InvoiceItemAddSerializer,
        responses={
            201: InvoiceItemSerializer,
            200: InvoiceItemSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Billing"],
    )
    def post(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        if not Invoice.objects.filter(id=invoice_id, hospital_id=hospital_id).exists():
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        raw_payload = dict(request.data) if isinstance(request.data, dict) else request.data

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-BIL", "invoice", PermissionAction.UPDATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-BIL",
                audit_resource_type="InvoiceItem",
            )

        def _work():
            serializer = InvoiceItemAddSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            try:
                item = add_charge_to_draft_invoice(
                    invoice_id=invoice_id,
                    charge_request_id=serializer.validated_data["charge_request_id"],
                    consolidation_reason=serializer.validated_data.get("consolidation_reason", ""),
                    actor_user=request.user,
                    hospital_id=hospital_id,
                    request=request,
                )
            except NextCareApiError as exc:
                if exc.code == "RESOURCE_NOT_FOUND":
                    _audit_billing_denial(
                        request,
                        resource_type="InvoiceItem",
                        resource_id=invoice_id,
                        reason="invoice_or_charge_outside_hospital_scope_or_missing",
                    )
                raise
            return 201, InvoiceItemSerializer(item).data

        status_code, body, replayed = execute_idempotent_operation(
            scope=f"billing.invoice.items.create:{hospital_id}:{invoice_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        if replayed and status_code == 201:
            status_code = 200
        return api_success(body, request=request, status=status_code)


class BillingInvoiceFinalizeView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.UPDATE)]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="Finalize a draft billing invoice",
        request=InvoiceFinalizeSerializer,
        responses={
            200: InvoiceDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Billing"],
    )
    def post(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        if not Invoice.objects.filter(id=invoice_id, hospital_id=hospital_id).exists():
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        raw_payload = (
            dict(request.data)
            if isinstance(request.data, dict)
            else (request.data or {})
        )

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-BIL", "invoice", PermissionAction.UPDATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-BIL",
                audit_resource_type="Invoice",
            )

        def _work():
            serializer = InvoiceFinalizeSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            invoice = finalize_invoice(
                pricing_revision=serializer.validated_data.get("pricing_revision"),
                invoice_id=invoice_id,
                actor_user=request.user,
                hospital_id=hospital_id,
                request=request,
            )
            return 200, InvoiceDetailSerializer(invoice).data

        resp_status, body, _ = execute_idempotent_operation(
            scope=f"billing.invoices.finalize:{hospital_id}:{invoice_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        return api_success(body, request=request, status=resp_status)


class BillingInvoiceCancelView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.UPDATE)]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="Cancel a draft billing invoice with mandatory reason",
        request=InvoiceCancelSerializer,
        responses={
            200: InvoiceDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Billing"],
    )
    def post(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        if not Invoice.objects.filter(id=invoice_id, hospital_id=hospital_id).exists():
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )
        raw_payload = (
            dict(request.data)
            if isinstance(request.data, dict)
            else (request.data or {})
        )

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-BIL", "invoice", PermissionAction.UPDATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-BIL",
                audit_resource_type="Invoice",
            )

        def _work():
            serializer = InvoiceCancelSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            invoice = cancel_invoice(
                invoice_id=invoice_id,
                cancel_reason=serializer.validated_data["cancel_reason"],
                actor_user=request.user,
                hospital_id=hospital_id,
                request=request,
            )
            return 200, InvoiceDetailSerializer(invoice).data

        resp_status, body, _ = execute_idempotent_operation(
            scope=f"billing.invoices.cancel:{hospital_id}:{invoice_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        return api_success(body, request=request, status=resp_status)


class BillingInvoicePdfView(APIView):
    permission_classes = [PortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    @extend_schema(
        summary="Download or view an invoice PDF generated from stored invoice data",
        parameters=[
            OpenApiParameter(
                name="download",
                type=bool,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Set true/1 to request attachment Content-Disposition.",
            )
        ],
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            401: dict,
            403: dict,
            404: dict,
        },
        tags=["Billing"],
    )
    def get(self, request, invoice_id):
        hospital_id = request_hospital_id(request)
        invoice = (
            Invoice.objects.select_related(
                "hospital", "created_by", "finalized_by", "cancelled_by"
            )
            .prefetch_related("items")
            .filter(id=invoice_id, hospital_id=hospital_id)
            .first()
        )
        if invoice is None:
            _billing_resource_not_found(
                request, resource_type="Invoice", resource_id=invoice_id
            )

        pdf_bytes = render_invoice_pdf(invoice, language=request.query_params.get("language", "en"))
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="billing.invoice.pdf_viewed",
            module_code="FR-BIL",
            resource_type="Invoice",
            resource_id=invoice.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "invoice_number": invoice.invoice_number,
                "status": invoice.status,
                "byte_length": len(pdf_bytes),
            },
        )
        as_download = (request.query_params.get("download") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        disposition = "attachment" if as_download else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'{disposition}; filename="{invoice.invoice_number}.pdf"'
        response["Cache-Control"] = "no-store"
        return response


class BillingPackageListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "invoice", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {"GET": ("billing", "finance", "management"), "POST": ("billing", "administration")}
    allowed_role_codes_map = {"GET": ("R-10", "R-11", "R-15"), "POST": ("R-10", "R-01")}
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingPackage"

    def get(self, request):
        from .models import BillingPackage
        from .serializers import BillingPackageSerializer

        hospital_id = request_hospital_id(request)
        qs = BillingPackage.objects.filter(hospital_id=hospital_id).order_by("code")
        return api_success(BillingPackageSerializer(qs, many=True).data, request=request)

    def post(self, request):
        from .models import BillingPackage
        from .serializers import BillingPackageSerializer

        hospital_id = request_hospital_id(request)
        serializer = BillingPackageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        pkg = BillingPackage.objects.create(
            hospital_id=hospital_id,
            code=v["code"].strip(),
            name=v["name"].strip(),
            department_id=request.data.get("department_id"),
            package_price=v["package_price"],
            tax_code=v.get("tax_code", ""),
            effective_from=v["effective_from"],
            effective_to=v.get("effective_to"),
            is_active=v.get("is_active", True),
            is_hospital_approved=False,
        )
        return api_success(BillingPackageSerializer(pkg).data, request=request, status=201)


class BillingPackageApproveView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)]}
    allowed_workspaces = ("billing", "administration")
    allowed_role_codes = ("R-01", "R-10")
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingPackage"

    def post(self, request, package_id):
        from .serializers import BillingPackageSerializer
        from .services import approve_billing_package

        pkg = approve_billing_package(
            hospital_id=request_hospital_id(request),
            package_id=package_id,
            actor_user=request.user,
            request=request,
        )
        return api_success(BillingPackageSerializer(pkg).data, request=request)


class BillingInvoiceApplyPackageView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)]}
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-BIL"
    audit_resource_type = "Invoice"

    def post(self, request, invoice_id):
        from .services import apply_billing_package_to_invoice

        package_id = request.data.get("package_id")
        if not package_id:
            raise NextCareApiError(code="VALIDATION_ERROR", message="package_id is required.", status_code=400)
        inv = apply_billing_package_to_invoice(
            hospital_id=request_hospital_id(request),
            invoice_id=invoice_id,
            package_id=package_id,
            actor_user=request.user,
            request=request,
        )
        return api_success(InvoiceDetailSerializer(inv).data, request=request)


class BillingAdjustmentNoteListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {"GET": ("billing", "finance", "management"), "POST": ("billing",)}
    allowed_role_codes_map = {"GET": ("R-10", "R-11", "R-15"), "POST": ("R-10",)}
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingAdjustmentNote"

    def get(self, request, invoice_id):
        from .models import BillingAdjustmentNote
        from .serializers import BillingAdjustmentNoteSerializer

        qs = BillingAdjustmentNote.objects.filter(
            hospital_id=request_hospital_id(request), invoice_id=invoice_id
        ).order_by("-created_at")
        return api_success(BillingAdjustmentNoteSerializer(qs, many=True).data, request=request)

    def post(self, request, invoice_id):
        from .serializers import (
            BillingAdjustmentNoteCreateSerializer,
            BillingAdjustmentNoteSerializer,
        )
        from .services import create_adjustment_note

        serializer = BillingAdjustmentNoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        note = create_adjustment_note(
            hospital_id=request_hospital_id(request),
            invoice_id=invoice_id,
            note_type=serializer.validated_data["note_type"],
            amount=serializer.validated_data["amount"],
            reason=serializer.validated_data["reason"],
            actor_user=request.user,
            request=request,
        )
        return api_success(BillingAdjustmentNoteSerializer(note).data, request=request, status=201)


class BillingAdjustmentNoteApproveView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)]}
    allowed_workspaces = ("billing", "finance")
    allowed_role_codes = ("R-10", "R-11")
    audit_module_code = "FR-BIL"
    audit_resource_type = "BillingAdjustmentNote"

    def post(self, request, note_id):
        from .serializers import BillingAdjustmentNoteSerializer
        from .services import approve_adjustment_note

        note = approve_adjustment_note(
            hospital_id=request_hospital_id(request),
            note_id=note_id,
            actor_user=request.user,
            request=request,
        )
        return api_success(BillingAdjustmentNoteSerializer(note).data, request=request)
