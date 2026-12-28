from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import RolePermission, ScopeType
from apps.iam.permissions import PortalPermission
from apps.iam.services import active_grants_for_user
from apps.opd.models import EncounterStatus
from apps.opd.services import get_authorized_encounter_for_doctor

from .models import BloodRequest

ALLOWED_PRIORITIES = ("routine", "urgent")
ALLOWED_STATUSES = ("pending_review",)
ALLOWED_QUEUE_ROLES = ("R-01", "R-17")

QUEUE_QUERY_PARAMETERS = [
    OpenApiParameter(name="search", required=False, type=str),
    OpenApiParameter(name="priority", required=False, type=str, enum=list(ALLOWED_PRIORITIES)),
    OpenApiParameter(name="status", required=False, type=str, enum=list(ALLOWED_STATUSES)),
    OpenApiParameter(name="page", required=False, type=int),
    OpenApiParameter(name="page_size", required=False, type=int),
]


class BloodRequestInput(serializers.Serializer):
    """Validated clinician input for OPD blood component intake."""

    component = serializers.CharField(max_length=120, trim_whitespace=True)
    quantity = serializers.IntegerField(min_value=1, max_value=32767)
    indication = serializers.CharField(max_length=4000, trim_whitespace=True)
    priority = serializers.ChoiceField(choices=list(ALLOWED_PRIORITIES))
    submission_id = serializers.UUIDField()

    def validate_component(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Requested component cannot be blank.")
        return cleaned

    def validate_indication(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Clinical indication cannot be blank.")
        return cleaned


class BloodRequestTrackingOutput(serializers.Serializer):
    """Read-only workflow tracking snapshot derived strictly from approved intake state."""

    current_stage = serializers.CharField()
    intake_recorded_at = serializers.DateTimeField()
    fulfillment_blocked = serializers.BooleanField()
    next_gate = serializers.CharField()
    blocked_gates = serializers.ListField(child=serializers.CharField())


class BloodRequestOutput(serializers.ModelSerializer):
    """Read-only blood request representation.

    Fulfillment transitions remain fail-closed pending transfusion governance,
    so every intake record intentionally reports the `pending_review` queue state.
    """

    encounter_id = serializers.UUIDField(source="encounter.id", read_only=True)
    patient_uhid = serializers.CharField(source="encounter.patient.uhid", read_only=True)
    encounter_number = serializers.CharField(
        source="encounter.encounter_number", read_only=True
    )
    encounter_status = serializers.CharField(source="encounter.status", read_only=True)
    department_code = serializers.CharField(
        source="encounter.department.code", read_only=True
    )
    department_name = serializers.CharField(
        source="encounter.department.name", read_only=True
    )
    clinician = serializers.CharField(source="requested_by.full_name", read_only=True)
    status = serializers.SerializerMethodField()
    tracking = serializers.SerializerMethodField()

    def get_status(self, obj) -> str:
        return "pending_review"

    @extend_schema_field(BloodRequestTrackingOutput)
    def get_tracking(self, obj) -> dict:
        return {
            "current_stage": "intake_recorded",
            "intake_recorded_at": obj.created_at,
            "fulfillment_blocked": True,
            "next_gate": "clinical_governance_and_lab_screening",
            "blocked_gates": [
                "inventory_custody_unavailable",
                "fr_lab_screening_contract_unavailable",
                "transfusion_release_policy_pending",
            ],
        }

    class Meta:
        model = BloodRequest
        fields = (
            "id",
            "encounter_id",
            "patient_uhid",
            "encounter_number",
            "encounter_status",
            "department_code",
            "department_name",
            "clinician",
            "component",
            "quantity",
            "indication",
            "priority",
            "status",
            "tracking",
            "created_at",
            "updated_at",
        )


class BloodBankView(APIView):
    permission_classes = [PortalPermission]
    audit_module_code = "FR-BBK"
    audit_resource_type = "BloodRequest"

    def get_permission_department_id(self, request):
        grant_id = getattr(request.auth, "active_grant_id", None)
        if grant_id is None or not request.user.is_authenticated:
            return None
        grant = active_grants_for_user(request.user).filter(id=grant_id).first()
        return grant.user_role.department_id if grant else None


def request_rows():
    return BloodRequest.objects.select_related(
        "encounter__patient",
        "encounter__department",
        "requested_by",
    )


def _filter_requests(queryset, request):
    """Apply validated search, priority, and status filters without widening tenant scope."""
    search = (request.query_params.get("search") or "").strip()
    if search:
        queryset = queryset.filter(
            Q(encounter__patient__uhid__icontains=search)
            | Q(encounter__encounter_number__icontains=search)
            | Q(encounter__department__code__icontains=search)
            | Q(encounter__department__name__icontains=search)
            | Q(component__icontains=search)
            | Q(indication__icontains=search)
            | Q(requested_by__first_name__icontains=search)
            | Q(requested_by__last_name__icontains=search)
        )
    priority = (request.query_params.get("priority") or "").strip().lower()
    if priority:
        if priority not in ALLOWED_PRIORITIES:
            raise ValidationError(
                {"priority": "Priority must be 'routine' or 'urgent'."}
            )
        queryset = queryset.filter(priority=priority)
    status_filter = (request.query_params.get("status") or "").strip().lower()
    if status_filter and status_filter not in ALLOWED_STATUSES:
        raise ValidationError(
            {"status": "Status must be 'pending_review'."}
        )
    return queryset


def _resolve_hospital_id_for_queue(user_role):
    """Resolve hospital scope safely for department-bound and hospital-wide BBK grants.

    Seeded R-17 (Blood Bank Officer) and R-01 (Hospital Administrator) grants may
    omit a department in single-hospital deployments. Multi-hospital deployments
    fail closed whenever `user_role.department` is unset.
    """
    department = user_role.department
    if department is not None:
        if not HospitalProfile.objects.filter(
            id=department.hospital_id, is_active=True
        ).exists():
            raise PermissionDenied("An active hospital-linked department is required.")
        return department.hospital_id

    active_hospital_ids = list(
        HospitalProfile.objects.filter(is_active=True)
        .order_by("created_at")
        .values_list("id", flat=True)[:2]
    )
    if len(active_hospital_ids) != 1:
        raise PermissionDenied(
            "Hospital scope could not be resolved; a hospital-linked department is required."
        )
    return active_hospital_ids[0]


class EncounterBloodRequestsView(BloodBankView):
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    permission_map = {
        "GET": [("FR-OPD", "encounter", "view")],
        "POST": [("FR-OPD", "encounter", "update")],
    }

    @extend_schema(
        parameters=QUEUE_QUERY_PARAMETERS,
        responses=BloodRequestOutput(many=True),
        tags=["Blood Bank"],
    )
    def get(self, request, encounter_id):
        encounter, _ = get_authorized_encounter_for_doctor(
            encounter_id, request=request
        )
        if encounter.patient.hospital_id != encounter.department.hospital_id:
            raise PermissionDenied("Patient and encounter hospital must match.")
        rows = _filter_requests(request_rows().filter(encounter=encounter), request)
        return paginate_queryset(rows, request, BloodRequestOutput)

    @extend_schema(
        request=BloodRequestInput,
        responses={201: BloodRequestOutput, 200: BloodRequestOutput},
        tags=["Blood Bank"],
    )
    @transaction.atomic
    def post(self, request, encounter_id):
        serializer = BloodRequestInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        encounter, _ = get_authorized_encounter_for_doctor(
            encounter_id,
            request=request,
            for_update=True,
            required_permissions=(("FR-OPD", "encounter", "update"),),
        )
        if encounter.patient.hospital_id != encounter.department.hospital_id:
            raise PermissionDenied("Patient and encounter hospital must match.")
        key = data.pop("submission_id")
        lookup = {
            "encounter": encounter,
            "requested_by": request.user,
            "submission_id": key,
        }
        existing = BloodRequest.objects.filter(**lookup).first()
        if existing is not None:
            if any(getattr(existing, field) != value for field, value in data.items()):
                raise NextCareApiError(
                    code="IDEMPOTENCY_CONFLICT",
                    message="Submission ID already used.",
                    status_code=409,
                )
            return api_success(BloodRequestOutput(existing).data, request=request)
        if encounter.status != EncounterStatus.IN_PROGRESS:
            raise NextCareApiError(
                code="ENCOUNTER_NOT_ACTIVE",
                message="An in-progress consultation is required.",
                status_code=409,
            )
        row = BloodRequest.objects.create(**lookup, **data)
        record_audit_event(
            request=request,
            action="bbk.request.created",
            module_code="FR-BBK",
            resource_type="BloodRequest",
            resource_id=row.id,
        )
        return api_success(BloodRequestOutput(row).data, request=request, status=201)


class BloodBankQueueView(BloodBankView):
    allowed_workspaces = ("blood-bank",)
    allowed_role_codes = ALLOWED_QUEUE_ROLES
    required_permissions = [("FR-BBK", "blood_request", "view")]

    @extend_schema(
        parameters=QUEUE_QUERY_PARAMETERS,
        responses=BloodRequestOutput(many=True),
        tags=["Blood Bank"],
    )
    def get(self, request):
        user_role = request.active_grant.user_role
        if not RolePermission.objects.filter(
            role=user_role.role,
            permission__module_code="FR-BBK",
            permission__resource_code="blood_request",
            permission__action="view",
            scope_type=ScopeType.HOSPITAL,
        ).exists():
            raise PermissionDenied(
                "Hospital-scoped blood request review permission is required."
            )
        hospital_id = _resolve_hospital_id_for_queue(user_role)
        rows = request_rows().filter(
            encounter__department__hospital_id=hospital_id,
            encounter__patient__hospital_id=hospital_id,
        )
        rows = _filter_requests(rows, request)
        return paginate_queryset(rows, request, BloodRequestOutput)
