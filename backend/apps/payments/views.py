import uuid
from datetime import datetime, timedelta
from datetime import time as dt_time

from django.apps import apps
from django.db.models import Q
from django.http import HttpResponse
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.billing.access import billing_permission_department, request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset, parse_ordering_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission, check_portal_permission

from .models import Payment, PaymentMethod, PaymentStatus, Refund, RefundStatus
from .pdf import render_payment_receipt_pdf, render_refund_acknowledgement_pdf
from .serializers import (
    CollectionsSummarySerializer,
    PaymentCreateSerializer,
    PaymentSerializer,
    RefundApproveSerializer,
    RefundCompleteSerializer,
    RefundCreateSerializer,
    RefundRejectSerializer,
    RefundSerializer,
)
from .services import (
    IST_ZONE,
    approve_refund,
    complete_refund,
    compute_collections_summary,
    record_payment,
    reject_refund,
    request_refund,
)


def _parse_uuid_param(raw_val: str | None, *, name: str) -> uuid.UUID | None:
    if raw_val is None or not raw_val.strip():
        return None
    try:
        return uuid.UUID(raw_val.strip())
    except ValueError as exc:
        raise ValidationError({name: f"Invalid UUID for query parameter '{name}'."}) from exc


def _apply_ist_date_window(
    queryset,
    *,
    field_name: str,
    from_raw: str | None,
    to_raw: str | None,
    from_param_name: str,
    to_param_name: str,
):
    from_clean = (from_raw or "").strip()
    if from_clean:
        parsed_dt = parse_datetime(from_clean)
        if parsed_dt is not None:
            queryset = queryset.filter(**{f"{field_name}__gte": parsed_dt})
        else:
            parsed_d = parse_date(from_clean)
            if parsed_d is None:
                raise ValidationError(
                    {from_param_name: f"Invalid ISO date/datetime for '{from_param_name}'."}
                )
            queryset = queryset.filter(
                **{
                    f"{field_name}__gte": datetime.combine(
                        parsed_d, dt_time.min, tzinfo=IST_ZONE
                    )
                }
            )

    to_clean = (to_raw or "").strip()
    if to_clean:
        parsed_dt = parse_datetime(to_clean)
        if parsed_dt is not None:
            queryset = queryset.filter(**{f"{field_name}__lte": parsed_dt})
        else:
            parsed_d = parse_date(to_clean)
            if parsed_d is None:
                raise ValidationError(
                    {to_param_name: f"Invalid ISO date/datetime for '{to_param_name}'."}
                )
            queryset = queryset.filter(
                **{
                    f"{field_name}__lt": datetime.combine(
                        parsed_d + timedelta(days=1), dt_time.min, tzinfo=IST_ZONE
                    )
                }
            )
    return queryset


class PaymentListCreateView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAY", "payment", PermissionAction.VIEW)],
        "POST": [("FR-PAY", "payment", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("billing", "finance", "management"),
        "POST": ("billing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-10", "R-11", "R-15"),
        "POST": ("R-10",),
    }
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    @extend_schema(
        summary="List recorded payment transactions",
        responses={200: PaymentSerializer(many=True), 401: dict, 403: dict},
        tags=["Payments"],
    )
    def get(self, request):
        queryset = (
            Payment.objects.select_related("invoice", "recorded_by")
            .prefetch_related("refunds")
            .filter(invoice__hospital_id=request_hospital_id(request))
        )

        invoice_uuid = _parse_uuid_param(
            request.query_params.get("invoice_id"), name="invoice_id"
        )
        if invoice_uuid is not None:
            queryset = queryset.filter(invoice_id=invoice_uuid)

        invoice_number = (request.query_params.get("invoice_number") or "").strip()
        if invoice_number:
            queryset = queryset.filter(invoice__invoice_number__iexact=invoice_number)

        patient_uuid = _parse_uuid_param(
            request.query_params.get("patient_id"), name="patient_id"
        )
        if patient_uuid is not None:
            queryset = queryset.filter(patient_id=patient_uuid)

        uhid = (request.query_params.get("uhid") or "").strip()
        if uhid:
            if apps.is_installed("apps.patients"):
                PatientModel = apps.get_model("patients", "Patient")
                matching_ids = PatientModel.objects.filter(
                    uhid__iexact=uhid
                ).values_list("id", flat=True)
                queryset = queryset.filter(patient_id__in=matching_ids)
            else:
                queryset = queryset.none()

        payment_number = (request.query_params.get("payment_number") or "").strip()
        if payment_number:
            queryset = queryset.filter(payment_number__iexact=payment_number)

        method = (request.query_params.get("payment_method") or "").strip().lower()
        if method:
            if method not in PaymentMethod.values:
                raise ValidationError(
                    {"payment_method": f"Invalid payment_method '{method}'."}
                )
            queryset = queryset.filter(payment_method=method)

        status_param = (request.query_params.get("status") or "").strip().lower()
        if status_param:
            if status_param not in PaymentStatus.values:
                raise ValidationError({"status": f"Invalid payment status '{status_param}'."})
            queryset = queryset.filter(status=status_param)

        queryset = _apply_ist_date_window(
            queryset,
            field_name="paid_at",
            from_raw=request.query_params.get("from"),
            to_raw=request.query_params.get("to"),
            from_param_name="from",
            to_param_name="to",
        )

        search = (request.query_params.get("search") or "").strip()
        if search:
            search_q = (
                Q(payment_number__icontains=search)
                | Q(receipt_number__icontains=search)
                | Q(invoice__invoice_number__icontains=search)
                | Q(transaction_reference__icontains=search)
            )
            if apps.is_installed("apps.patients"):
                PatientModel = apps.get_model("patients", "Patient")
                patient_ids = PatientModel.objects.filter(
                    uhid__icontains=search
                ).values_list("id", flat=True)
                search_q |= Q(patient_id__in=patient_ids)
            queryset = queryset.filter(search_q)

        ordering = parse_ordering_param(
            request,
            allowed=("-paid_at", "paid_at", "-amount", "amount", "-created_at"),
            default="-paid_at",
        )
        return paginate_queryset(
            queryset.order_by(ordering, "-created_at"),
            request,
            PaymentSerializer,
        )

    @extend_schema(
        summary="Record a manual Cash, Card, or UPI payment against a finalized invoice",
        request=PaymentCreateSerializer,
        responses={
            201: PaymentSerializer,
            200: PaymentSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Payments"],
    )
    def post(self, request):
        raw_payload = dict(request.data) if isinstance(request.data, dict) else request.data

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-PAY", "payment", PermissionAction.CREATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-PAY",
                audit_resource_type="Payment",
            )

        def _work():
            serializer = PaymentCreateSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            payment = record_payment(
                invoice_id=data["invoice_id"],
                amount=data["amount"],
                payment_method=data["payment_method"],
                transaction_reference=data.get("transaction_reference", ""),
                notes=data.get("notes", ""),
                patient_id=data.get("patient_id"),
                actor_user=request.user,
                request=request,
            )
            return 201, PaymentSerializer(payment).data

        resp_status, body, is_replay = execute_idempotent_operation(
            scope="payments.create",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        if is_replay and resp_status == 201:
            resp_status = 200
        return api_success(body, request=request, status=resp_status)


class PaymentDetailView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "payment", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    @extend_schema(
        summary="Get payment details and transaction-time invoice balance snapshot",
        responses={200: PaymentSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Payments"],
    )
    def get(self, request, payment_id):
        payment = (
            Payment.objects.select_related("invoice", "recorded_by")
            .prefetch_related("refunds")
            .filter(id=payment_id, invoice__hospital_id=request_hospital_id(request))
            .first()
        )
        if payment is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Payment was not found.",
                status_code=404,
            )
        return api_success(PaymentSerializer(payment).data, request=request)


class PaymentReceiptPdfView(APIView):
    permission_classes = [PortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-PAY", "payment", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    @extend_schema(
        summary="Download or view an immutable payment receipt PDF",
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
        tags=["Payments"],
    )
    def get(self, request, payment_id):
        payment = (
            Payment.objects.select_related("invoice", "recorded_by")
            .filter(id=payment_id, invoice__hospital_id=request_hospital_id(request))
            .first()
        )
        if payment is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Payment was not found.",
                status_code=404,
            )

        pdf_bytes = render_payment_receipt_pdf(payment)
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="payment.receipt.pdf_viewed",
            module_code="FR-PAY",
            resource_type="Payment",
            resource_id=payment.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "payment_number": payment.payment_number,
                "receipt_number": payment.receipt_number,
                "invoice_number": payment.invoice.invoice_number,
                "amount": str(payment.amount),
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
        response["Content-Disposition"] = f'{disposition}; filename="{payment.receipt_number}.pdf"'
        response["Cache-Control"] = "no-store"
        return response


class CollectionsSummaryView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "payment", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15", "R-FIN-LOCAL-DEMO")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    @extend_schema(
        summary="Get IST daily or date-range gross, refunded, and net collections summary",
        parameters=[
            OpenApiParameter("date", OpenApiTypes.DATE, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("from", OpenApiTypes.DATE, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("to", OpenApiTypes.DATE, OpenApiParameter.QUERY, required=False),
        ],
        responses={200: CollectionsSummarySerializer, 400: dict, 401: dict, 403: dict},
        tags=["Payments"],
    )
    def get(self, request):
        date_raw = (request.query_params.get("date") or "").strip()
        from_raw = (request.query_params.get("from") or "").strip()
        to_raw = (request.query_params.get("to") or "").strip()

        from_d = None
        to_d = None
        if date_raw:
            from_d = parse_date(date_raw)
            if from_d is None:
                raise ValidationError({"date": "Invalid date format (expected YYYY-MM-DD)."})
            to_d = from_d
        if from_raw:
            from_d = parse_date(from_raw)
            if from_d is None:
                raise ValidationError({"from": "Invalid date format (expected YYYY-MM-DD)."})
        if to_raw:
            to_d = parse_date(to_raw)
            if to_d is None:
                raise ValidationError({"to": "Invalid date format (expected YYYY-MM-DD)."})

        summary = compute_collections_summary(from_date=from_d, to_date=to_d)
        return api_success(CollectionsSummarySerializer(summary).data, request=request)


class RefundListCreateView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAY", "refund", PermissionAction.VIEW)],
        "POST": [("FR-PAY", "refund", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("billing", "finance", "management"),
        "POST": ("billing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-10", "R-11", "R-15"),
        "POST": ("R-10",),
    }
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="List refund requests and completed refunds",
        responses={200: RefundSerializer(many=True), 401: dict, 403: dict},
        tags=["Payments"],
    )
    def get(self, request):
        queryset = Refund.objects.select_related(
            "payment",
            "invoice",
            "requested_by",
            "approved_by",
            "rejected_by",
            "completed_by",
        ).filter(invoice__hospital_id=request_hospital_id(request))

        refund_number = (request.query_params.get("refund_number") or "").strip()
        if refund_number:
            queryset = queryset.filter(refund_number__iexact=refund_number)

        payment_uuid = _parse_uuid_param(
            request.query_params.get("payment_id"), name="payment_id"
        )
        if payment_uuid is not None:
            queryset = queryset.filter(payment_id=payment_uuid)

        invoice_uuid = _parse_uuid_param(
            request.query_params.get("invoice_id"), name="invoice_id"
        )
        if invoice_uuid is not None:
            queryset = queryset.filter(invoice_id=invoice_uuid)

        invoice_number = (request.query_params.get("invoice_number") or "").strip()
        if invoice_number:
            queryset = queryset.filter(invoice__invoice_number__iexact=invoice_number)

        patient_uuid = _parse_uuid_param(
            request.query_params.get("patient_id"), name="patient_id"
        )
        if patient_uuid is not None:
            queryset = queryset.filter(patient_id=patient_uuid)

        status_param = (request.query_params.get("status") or "").strip().lower()
        if status_param:
            if status_param not in RefundStatus.values:
                raise ValidationError({"status": f"Invalid refund status '{status_param}'."})
            queryset = queryset.filter(status=status_param)

        queryset = _apply_ist_date_window(
            queryset,
            field_name="requested_at",
            from_raw=request.query_params.get("requested_from"),
            to_raw=request.query_params.get("requested_to"),
            from_param_name="requested_from",
            to_param_name="requested_to",
        )
        queryset = _apply_ist_date_window(
            queryset,
            field_name="completed_at",
            from_raw=request.query_params.get("completed_from"),
            to_raw=request.query_params.get("completed_to"),
            from_param_name="completed_from",
            to_param_name="completed_to",
        )

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(refund_number__icontains=search)
                | Q(payment__payment_number__icontains=search)
                | Q(payment__receipt_number__icontains=search)
                | Q(invoice__invoice_number__icontains=search)
                | Q(reason__icontains=search)
                | Q(transaction_reference__icontains=search)
            )

        ordering = parse_ordering_param(
            request,
            allowed=(
                "-requested_at",
                "requested_at",
                "-completed_at",
                "completed_at",
                "-amount",
                "amount",
                "-created_at",
            ),
            default="-requested_at",
        )
        return paginate_queryset(
            queryset.order_by(ordering, "-created_at"),
            request,
            RefundSerializer,
        )

    @extend_schema(
        summary="Create an authorized refund request against a completed payment",
        request=RefundCreateSerializer,
        responses={
            201: RefundSerializer,
            200: RefundSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Payments"],
    )
    def post(self, request):
        raw_payload = dict(request.data) if isinstance(request.data, dict) else request.data

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-PAY", "refund", PermissionAction.CREATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-PAY",
                audit_resource_type="Refund",
            )

        def _work():
            serializer = RefundCreateSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            refund = request_refund(
                payment_id=data["payment_id"],
                amount=data["amount"],
                reason=data["reason"],
                notes=data.get("notes", ""),
                actor_user=request.user,
                request=request,
            )
            return 201, RefundSerializer(refund).data

        resp_status, body, is_replay = execute_idempotent_operation(
            scope="payments.refunds.create",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        if is_replay and resp_status == 201:
            resp_status = 200
        return api_success(body, request=request, status=resp_status)


class RefundDetailView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "refund", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="Get refund details and lifecycle trail",
        responses={200: RefundSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Payments"],
    )
    def get(self, request, refund_id):
        refund = (
            Refund.objects.select_related(
                "payment",
                "invoice",
                "requested_by",
                "approved_by",
                "rejected_by",
                "completed_by",
            )
            .filter(id=refund_id, invoice__hospital_id=request_hospital_id(request))
            .first()
        )
        if refund is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Refund request was not found.",
                status_code=404,
            )
        return api_success(RefundSerializer(refund).data, request=request)


class RefundApproveView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "refund", PermissionAction.APPROVE)]
    allowed_workspaces = ("finance",)
    allowed_role_codes = ("R-11",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="Independently approve a requested refund (accountant SoD enforced)",
        request=RefundApproveSerializer,
        responses={
            200: RefundSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Payments"],
    )
    def post(self, request, refund_id):
        raw_payload = dict(request.data) if isinstance(request.data, dict) else (request.data or {})

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-PAY", "refund", PermissionAction.APPROVE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("finance",),
                allowed_role_codes=("R-11",),
                audit_module_code="FR-PAY",
                audit_resource_type="Refund",
            )

        def _work():
            serializer = RefundApproveSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            refund = approve_refund(
                refund_id=refund_id,
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
                request=request,
            )
            return 200, RefundSerializer(refund).data

        try:
            resp_status, body, _ = execute_idempotent_operation(
                scope=f"payments.refunds.approve:{refund_id}",
                actor_user=request.user,
                raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
                payload=raw_payload,
                work_fn=_work,
                pre_replay_check=_pre_replay_auth,
            )
        except NextCareApiError as exc:
            if exc.code == "SELF_APPROVAL_NOT_ALLOWED":
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="refund.approval_denied_self",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund_id,
                    outcome=AuditOutcome.DENIED,
                    reason=exc.message,
                )
            raise
        return api_success(body, request=request, status=resp_status)


class RefundRejectView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "refund", PermissionAction.REJECT)]
    allowed_workspaces = ("finance",)
    allowed_role_codes = ("R-11",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="Independently reject a requested refund with mandatory reason",
        request=RefundRejectSerializer,
        responses={
            200: RefundSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Payments"],
    )
    def post(self, request, refund_id):
        raw_payload = dict(request.data) if isinstance(request.data, dict) else (request.data or {})

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-PAY", "refund", PermissionAction.REJECT)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("finance",),
                allowed_role_codes=("R-11",),
                audit_module_code="FR-PAY",
                audit_resource_type="Refund",
            )

        def _work():
            serializer = RefundRejectSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            refund = reject_refund(
                refund_id=refund_id,
                rejection_reason=serializer.validated_data["rejection_reason"],
                actor_user=request.user,
                request=request,
            )
            return 200, RefundSerializer(refund).data

        try:
            resp_status, body, _ = execute_idempotent_operation(
                scope=f"payments.refunds.reject:{refund_id}",
                actor_user=request.user,
                raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
                payload=raw_payload,
                work_fn=_work,
                pre_replay_check=_pre_replay_auth,
            )
        except NextCareApiError as exc:
            if exc.code == "SELF_DECISION_NOT_ALLOWED":
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="refund.rejection_denied_self",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund_id,
                    outcome=AuditOutcome.DENIED,
                    reason=exc.message,
                )
            raise
        return api_success(body, request=request, status=resp_status)


class RefundCompleteView(APIView):
    def get_permission_department_id(self, request):
        return billing_permission_department(request)

    permission_classes = [PortalPermission]
    required_permissions = [("FR-PAY", "refund", PermissionAction.UPDATE)]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="Record authorized manual refund completion and reconcile invoice balance",
        request=RefundCompleteSerializer,
        responses={
            200: RefundSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Payments"],
    )
    def post(self, request, refund_id):
        raw_payload = dict(request.data) if isinstance(request.data, dict) else (request.data or {})

        def _pre_replay_auth():
            check_portal_permission(
                request,
                required_permissions=[("FR-PAY", "refund", PermissionAction.UPDATE)],
                department_id=billing_permission_department(request),
                allowed_workspaces=("billing",),
                allowed_role_codes=("R-10",),
                audit_module_code="FR-PAY",
                audit_resource_type="Refund",
            )

        def _work():
            serializer = RefundCompleteSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            refund = complete_refund(
                refund_id=refund_id,
                completion_confirmed=data["completion_confirmed"],
                refund_method=data["refund_method"],
                transaction_reference=data.get("transaction_reference", ""),
                notes=data.get("notes", ""),
                actor_user=request.user,
                request=request,
            )
            return 200, RefundSerializer(refund).data

        resp_status, body, _ = execute_idempotent_operation(
            scope=f"payments.refunds.complete:{refund_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=_work,
            pre_replay_check=_pre_replay_auth,
        )
        return api_success(body, request=request, status=resp_status)


class RefundAcknowledgementPdfView(APIView):
    permission_classes = [PortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-PAY", "refund", PermissionAction.VIEW)]
    allowed_workspaces = ("billing", "finance", "management")
    allowed_role_codes = ("R-10", "R-11", "R-15")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Refund"

    @extend_schema(
        summary="Download or view an authorized refund acknowledgement PDF",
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
        tags=["Payments"],
    )
    def get(self, request, refund_id):
        refund = (
            Refund.objects.select_related(
                "payment",
                "invoice",
                "requested_by",
                "approved_by",
                "rejected_by",
                "completed_by",
            )
            .filter(id=refund_id, invoice__hospital_id=request_hospital_id(request))
            .first()
        )
        if refund is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Refund request was not found.",
                status_code=404,
            )

        pdf_bytes = render_refund_acknowledgement_pdf(refund)
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="refund.acknowledgement.pdf_viewed",
            module_code="FR-PAY",
            resource_type="Refund",
            resource_id=refund.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "refund_number": refund.refund_number,
                "status": refund.status,
                "amount": str(refund.amount),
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
        response["Content-Disposition"] = f'{disposition}; filename="{refund.refund_number}.pdf"'
        response["Cache-Control"] = "no-store"
        return response


class SplitPaymentCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-PAY", "payment", PermissionAction.CREATE)]}
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    def post(self, request):
        from .serializers import SplitPaymentCreateSerializer
        from .services import record_split_payments

        serializer = SplitPaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        hospital = request_hospital_id(request)

        def check_scope():
            from apps.billing.models import Invoice

            if not Invoice.objects.filter(pk=data["invoice_id"], hospital_id=hospital).exists():
                from rest_framework.exceptions import NotFound

                raise NotFound("Invoice not found.")

        def collect():
            check_scope()
            payments = record_split_payments(
                invoice_id=data["invoice_id"], tenders=data["tenders"], actor_user=request.user, request=request,
            )
            return 201, PaymentSerializer(payments, many=True).data

        status, body, replay = execute_idempotent_operation(
            scope="payments.split." + str(hospital),
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=request.data, work_fn=collect, pre_replay_check=check_scope,
        )
        return api_success(body, request=request, status=200 if replay and status == 201 else status)


class PaymentReverseView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-PAY", "refund", PermissionAction.APPROVE)]}
    allowed_workspaces = ("billing", "finance")
    allowed_role_codes = ("R-10", "R-11")
    audit_module_code = "FR-PAY"
    audit_resource_type = "Payment"

    def post(self, request, payment_id):
        from .serializers import PaymentReverseSerializer
        from .services import reverse_payment

        serializer = PaymentReverseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pmt = reverse_payment(
            hospital_id=request_hospital_id(request),
            payment_id=payment_id,
            reason=serializer.validated_data["reason"],
            actor_user=request.user,
            request=request,
        )
        return api_success(PaymentSerializer(pmt).data, request=request)


class AdvanceDepositListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAY", "payment", PermissionAction.VIEW)],
        "POST": [("FR-PAY", "payment", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {"GET": ("billing", "finance"), "POST": ("billing",)}
    allowed_role_codes_map = {"GET": ("R-10", "R-11", "R-15"), "POST": ("R-10",)}
    audit_module_code = "FR-PAY"
    audit_resource_type = "PatientAdvanceDeposit"

    def get(self, request):
        from .models import PatientAdvanceDeposit
        from .serializers import AdvanceDepositSerializer

        qs = PatientAdvanceDeposit.objects.filter(hospital_id=request_hospital_id(request)).order_by("-received_at")
        if pid := _parse_uuid_param(request.query_params.get("patient_id"), name="patient_id"):
            qs = qs.filter(patient_id=pid)
        return api_success(AdvanceDepositSerializer(qs, many=True).data, request=request)

    def post(self, request):
        from .serializers import (
            AdvanceDepositCreateSerializer,
            AdvanceDepositSerializer,
        )
        from .services import record_advance_deposit

        serializer = AdvanceDepositCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dep = record_advance_deposit(
            hospital_id=request_hospital_id(request),
            patient_id=serializer.validated_data["patient_id"],
            payment_method=serializer.validated_data["payment_method"],
            amount=serializer.validated_data["amount"],
            transaction_reference=serializer.validated_data.get("transaction_reference", ""),
            notes=serializer.validated_data.get("notes", ""),
            actor_user=request.user,
            request=request,
        )
        return api_success(AdvanceDepositSerializer(dep).data, request=request, status=201)


class AdvanceDepositApplyView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"POST": [("FR-PAY", "payment", PermissionAction.CREATE),
                               ("FR-BIL", "invoice", PermissionAction.UPDATE)]}
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-PAY"
    audit_resource_type = "PatientAdvanceDeposit"

    def post(self, request, advance_id):
        from .serializers import AdvanceApplySerializer
        from .services import apply_advance_to_invoice

        serializer = AdvanceApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        res = apply_advance_to_invoice(
            hospital_id=request_hospital_id(request),
            advance_id=advance_id,
            invoice_id=serializer.validated_data["invoice_id"],
            amount=serializer.validated_data["amount"],
            actor_user=request.user,
            request=request,
        )
        return api_success(res, request=request)
