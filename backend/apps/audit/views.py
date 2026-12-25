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
        queryset = AuditEvent.objects.select_related("actor_user").order_by("-event_time", "id")

        module_code = (request.query_params.get("module_code") or "").strip().upper()
        if module_code:
            queryset = queryset.filter(module_code__iexact=module_code)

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

        return paginate_queryset(queryset, request, AuditEventReadSerializer)
