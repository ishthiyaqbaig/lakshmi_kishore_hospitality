from django.db.models import Q
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import AuditEvent, AuditOutcome
from .serializers import AuditEventReadSerializer


class AuditEventListView(APIView):
    """Read-only redacted audit trail viewer (`GET /api/v1/audit/events/`)."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-SYS", "audit", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-15")
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"
    audit_resource_type = "AuditEvent"

    @extend_schema(
        summary="List redacted immutable audit events (FR-SYS)",
        parameters=[
            OpenApiParameter(name="module_code", required=False, type=str),
            OpenApiParameter(name="action", required=False, type=str),
            OpenApiParameter(name="preset", required=False, type=str),
            OpenApiParameter(name="outcome", required=False, type=str),
            OpenApiParameter(name="actor", required=False, type=str),
            OpenApiParameter(name="resource_type", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: AuditEventReadSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Audit"],
    )
    def get(self, request):
        from apps.common.audit import record_audit_event

        page_resp = paginate_queryset(self.filtered_queryset(request), request, AuditEventReadSerializer)
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="sys.audit.viewed",
            module_code="FR-SYS",
            resource_type="AuditEvent",
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "preset": request.query_params.get("preset") or "",
                "page": request.query_params.get("page") or "1",
            },
        )
        return page_resp

    def filtered_queryset(self, request):
        from apps.administration.models import HospitalProfile
        from apps.administration.services import active_hospital_for_grant
        hospital = active_hospital_for_grant(request.active_grant)
        queryset = AuditEvent.objects.select_related("actor_user").order_by("-event_time", "id")
        scope = Q(hospital_id=hospital.id)
        # Legacy unscoped records are only visible when there is a single hospital.
        if HospitalProfile.objects.count() == 1:
            scope |= Q(hospital_id__isnull=True)
        queryset = queryset.filter(scope).exclude(
            Q(module_code="FR-IAM", action__startswith="break_glass.") |
            Q(resource_type="BreakGlassEvent")
        )

        module_code = (request.query_params.get("module_code") or "").strip().upper()
        if module_code:
            queryset = queryset.filter(module_code__iexact=module_code)

        # Presets narrow the same authorized ledger for both list and export.
        preset = (request.query_params.get("preset") or "").strip()
        presets = {
            "login": Q(module_code="FR-IAM", action__in=("auth.login", "auth.login_failed", "auth.logout")),
            "clinical": (
                Q(module_code__in=("FR-EMR", "FR-MRD", "FR-RX"), action__endswith=".viewed")
                | Q(module_code="FR-RX", action="prescription.pdf_viewed")
                | Q(module_code="FR-EMR", action__in=("emr.radiology_pdf.downloaded",
                    "emr.discharge_summary_pdf.downloaded", "emr.clinical_record_pdf.downloaded"))
                | Q(module_code="FR-MRD", action__in=("mrd.document.download_requested", "mrd.record.exported"))
                | Q(module_code="FR-OPD", action__in=("opd.certificate_pdf.downloaded", "opd.consultation_summary_pdf.downloaded"))
                | Q(module_code="FR-IPD", action="ipd.discharge_summary_pdf.downloaded")
                | Q(module_code="FR-POR", action__in=("fr_por.clinical_records.viewed",
                    "fr_por.consultations.viewed", "fr_por.prescription.pdf_viewed",
                    "fr_por.lab_report.pdf_viewed", "fr_por.discharge_summary_pdf.viewed",
                    "fr_por.certificate_pdf.viewed", "fr_por.ipd_discharge_summary_pdf.viewed"))
            ),
            "financial": Q(module_code__in=("FR-FIN", "FR-BIL", "FR-PAY"))
                | Q(module_code="FR-POR", action__in=("fr_por.invoice.pdf_viewed", "fr_por.payment.receipt.pdf_viewed")),
            "permissions": Q(module_code="FR-IAM", action__in=("iam.role_permission.changed",
                "iam.user_role_assigned", "iam.user_role_revoked", "iam.grant_granted",
                "iam.grant_updated", "iam.grant_revoked", "iam.grant_deleted",
                "break_glass.eligibility_granted", "break_glass.eligibility_revoked")),
            "exports": Q(action__icontains="export"),
            "documents": Q(action__endswith="pdf_viewed") | Q(action__endswith="pdf.downloaded")
                | Q(action__endswith="_pdf.downloaded") | Q(action__endswith="_pdf.viewed") | Q(action__in=("mrd.document.download_requested",
                    "finance.expense.evidence_downloaded", "finance.journal_attachment.downloaded",
                    "hr.employee_document.downloaded")),
            "system_failures": Q(module_code="FR-SYS", outcome="failure"),
        }
        if preset:
            if preset not in presets:
                raise ValidationError({"preset": "Unsupported audit preset."})
            queryset = queryset.filter(presets[preset])

        action = (request.query_params.get("action") or "").strip()
        if action:
            queryset = queryset.filter(action__icontains=action)

        outcome = (request.query_params.get("outcome") or "").strip().lower()
        if outcome:
            if outcome not in AuditOutcome.values:
                raise ValidationError({"outcome": f"Unsupported outcome '{outcome}'."})
            queryset = queryset.filter(outcome=outcome)

        actor = (request.query_params.get("actor") or "").strip()
        if actor:
            queryset = queryset.filter(
                Q(actor_user__username__icontains=actor)
                | Q(actor_role_code__icontains=actor)
            )
        department_id = request.query_params.get("department_id")
        if department_id:
            from uuid import UUID
            try:
                department_id = UUID(department_id)
            except ValueError:
                raise ValidationError({"department_id": "Use a valid UUID."}) from None
            queryset = queryset.filter(department_id=department_id)
        resource_type = (request.query_params.get("resource_type") or "").strip()
        if resource_type:
            queryset = queryset.filter(resource_type__icontains=resource_type)
        date_from = (request.query_params.get("date_from") or "").strip()
        date_to = (request.query_params.get("date_to") or "").strip()
        if date_from:
            parsed = parse_date(date_from)
            if parsed is None:
                raise ValidationError({"date_from": "Use YYYY-MM-DD."})
            queryset = queryset.filter(event_time__date__gte=parsed)
        if date_to:
            parsed = parse_date(date_to)
            if parsed is None:
                raise ValidationError({"date_to": "Use YYYY-MM-DD."})
            queryset = queryset.filter(event_time__date__lte=parsed)

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(action__icontains=search)
                | Q(module_code__icontains=search)
                | Q(resource_type__icontains=search)
                | Q(actor_role_code__icontains=search)
                | Q(actor_user__username__icontains=search)
            )

        return queryset


class AuditEventExportView(AuditEventListView):
    required_permissions = [("FR-SYS", "audit", PermissionAction.EXPORT)]

    def get(self, request):
        import csv

        from django.http import HttpResponse
        from rest_framework.exceptions import ValidationError

        from apps.common.audit import record_audit_event

        # Both read and export privileges are required.
        from apps.iam.services import has_scoped_permission
        if not has_scoped_permission(request.user, request.active_grant, module_code="FR-SYS",
                resource_code="audit", action=PermissionAction.VIEW):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Audit view permission is required.")
        rows = list(self.filtered_queryset(request)[:10001])
        if len(rows) > 10000:
            raise ValidationError("Narrow the filters to at most 10,000 events.")
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit-events.csv"'
        writer = csv.writer(response)
        fields = ("event_time", "actor_username", "actor_role_code", "module_code", "action", "resource_type", "outcome")
        writer.writerow(fields)
        for row in AuditEventReadSerializer(rows, many=True).data:
            values = [str(row.get(field) or "") for field in fields]
            writer.writerow(["'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value for value in values])
        record_audit_event(request=request, action="sys.audit.exported", module_code="FR-SYS",
            resource_type="AuditEvent", after_snapshot={"format": "csv", "count": len(rows)})
        return response



class OperationalErrorListView(AuditEventListView):
    """Read-only redacted system error log viewer (`GET /api/v1/audit/errors/`)."""

    audit_resource_type = "OperationalError"

    @extend_schema(
        summary="List redacted system operational errors (FR-SYS)",
        parameters=[
            OpenApiParameter(name="category", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: AuditEventReadSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Audit"],
    )
    def get(self, request):
        qs = self.filtered_queryset(request).filter(
            module_code="FR-SYS",
            outcome=AuditOutcome.FAILURE,
        )
        category = (request.query_params.get("category") or "").strip()
        if category:
            qs = qs.filter(after_snapshot__category__icontains=category)
        return paginate_queryset(qs, request, AuditEventReadSerializer)
