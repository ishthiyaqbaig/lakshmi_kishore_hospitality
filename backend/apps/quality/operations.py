"""Quality-owned operational discovery, protected history and report adapters."""
from django.db.models import Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.views import APIView

from apps.administration.models import Department
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import AccountState, IdentityType, PermissionAction, User
from apps.iam.services import has_scoped_permission

from . import serializers as ser
from . import services as svc
from . import views as existing
from .models import QualityStatusHistory
from .permissions import (
    QLT_READ_ROLE_CODES,
    QLT_READ_WORKSPACES,
    QualityPortalPermission,
)

RESOURCES = {
    "incidents": ("incident", svc.list_incidents_queryset, ser.QualityIncidentSerializer),
    "grievances": ("grievance", svc.list_grievances_queryset, ser.QualityGrievanceSerializer),
    "infections": ("infection_control", svc.list_infections_queryset, ser.InfectionControlRecordSerializer),
    "capas": ("capa", svc.list_capas_queryset, ser.QualityCapaActionSerializer),
    "checklists/runs": ("audit_checklist", svc.list_audit_runs_queryset, ser.QualityAuditRunSerializer),
}
# Reuse the actual endpoint permission contract; metadata never grants permission.
FORMS = {
    "incidents": (ser.QualityIncidentCreateSerializer, existing.QualityIncidentCollectionView),
    "incidents/assign": (ser.QualityIncidentAssignSerializer, existing.QualityIncidentAssignView),
    "incidents/investigate": (ser.QualityIncidentInvestigateSerializer, existing.QualityIncidentInvestigateView),
    "incidents/close": (ser.QualityIncidentCloseSerializer, existing.QualityIncidentCloseView),
    "grievances": (ser.QualityGrievanceCreateSerializer, existing.QualityGrievanceCollectionView),
    "grievances/assign": (ser.QualityGrievanceAssignSerializer, existing.QualityGrievanceAssignView),
    "grievances/resolve": (ser.QualityGrievanceResolveSerializer, existing.QualityGrievanceResolveView),
    "grievances/close": (ser.QualityGrievanceCloseSerializer, existing.QualityGrievanceCloseView),
    "infections": (ser.InfectionControlCreateSerializer, existing.InfectionControlCollectionView),
    "infections/status": (ser.InfectionControlStatusUpdateSerializer, existing.InfectionControlStatusUpdateView),
    "capas": (ser.QualityCapaCreateSerializer, existing.QualityCapaCollectionView),
    "capas/status": (ser.QualityCapaStatusUpdateSerializer, existing.QualityCapaStatusUpdateView),
    "categories": (ser.QualityCategoryUpsertSerializer, existing.QualityCategoryCollectionView),
    "checklists/templates": (ser.QualityAuditTemplateUpsertSerializer, existing.QualityAuditTemplateCollectionView),
    "checklists/runs": (ser.QualityAuditRunCreateSerializer, existing.QualityAuditRunCollectionView),
}


def field_contract(name, field):
    result = {"name": name, "label": str(field.label or name.replace("_", " ").capitalize()), "required": field.required}
    if isinstance(field, serializers.ListSerializer):
        result.update(type="items", fields=[field_contract(n, f) for n, f in field.child.fields.items()])
    elif isinstance(field, serializers.ChoiceField):
        result.update(type="choice", choices=[{"value": str(v), "label": str(label)} for v, label in field.choices.items()])
    else:
        result["type"] = "boolean" if isinstance(field, serializers.BooleanField) else "datetime-local" if isinstance(field, serializers.DateTimeField) else "date" if isinstance(field, serializers.DateField) else "number" if isinstance(field, serializers.IntegerField) else "textarea" if (getattr(field, "max_length", 0) or 0) > 300 else "text"
    if field.default is not serializers.empty and not callable(field.default):
        result["default"] = field.default
    for attr in ("max_length", "min_value", "max_value"):
        if getattr(field, attr, None) is not None:
            result[attr] = getattr(field, attr)
    return result


class QualityOperationalMetadataView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-06", "R-10", "R-15")
    required_permissions = [("FR-QLT", key, PermissionAction.VIEW) for key in ("incident", "grievance", "infection_control", "capa", "audit_checklist", "category")]

    @extend_schema(summary="Discover canonical Quality form fields and permitted operations", responses={200: dict}, tags=["Quality"])
    def get(self, request):
        actor = svc.resolve_quality_actor_context(request, required_permissions=self.required_permissions)
        forms = {}
        for name, (serializer, view) in FORMS.items():
            permissions = getattr(view, "permission_map", {}).get("POST", getattr(view, "required_permissions", []))
            roles = getattr(view, "allowed_role_codes_map", {}).get("POST", getattr(view, "allowed_role_codes", ("R-01", "R-02")))
            workspaces = getattr(view, "allowed_workspaces_map", {}).get("POST", getattr(view, "allowed_workspaces", ("quality", "administration", "management")))
            if actor.role_code in roles and actor.workspace_slug in workspaces and any(has_scoped_permission(actor.user, actor.grant, module_code=m, resource_code=r, action=a, department_id=actor.department_id) for m, r, a in permissions):
                forms[name] = [field_contract(n, f) for n, f in serializer().fields.items()]
        from .workflows import QualityInvestigationInput, QualityReviewInput
        for name, code, action, serializer in [("incidents/start", "incident", PermissionAction.UPDATE, QualityReviewInput), ("incidents/review", "incident", PermissionAction.APPROVE, QualityReviewInput), ("grievances/investigate", "grievance", PermissionAction.UPDATE, QualityInvestigationInput), ("checklists/runs/complete", "audit_checklist", PermissionAction.APPROVE, QualityReviewInput)]:
            if has_scoped_permission(actor.user,actor.grant,module_code="FR-QLT",resource_code=code,action=action,department_id=actor.department_id):
                forms[name]=[field_contract(n,f) for n,f in serializer().fields.items()]
        departments = Department.objects.filter(hospital=actor.hospital, is_active=True)
        if not actor.is_hospital_scoped:
            departments = departments.filter(id=actor.department_id)
        exports = [name for name,(code,_,_) in RESOURCES.items() if has_scoped_permission(actor.user,actor.grant,module_code="FR-QLT",resource_code=code,action=PermissionAction.EXPORT,department_id=actor.department_id)]
        staff = []
        if forms:
            candidates=User.objects.filter(is_active=True,account_state=AccountState.ACTIVE,identity_type=IdentityType.STAFF).order_by("username")
            for user in candidates[:250]:
                try:
                    svc._resolve_hospital_staff_user(actor.hospital,user.id)
                except svc.NextCareApiError:
                    continue
                staff.append({"id":str(user.id),"name":user.full_name or user.username})
        return api_success({"forms": forms, "exports": exports, "staff": staff, "departments": list(departments.values("id", "name")), "user_id": actor.user.id}, request=request)


class QualityEntityHistoryView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_READ_ROLE_CODES + ("R-03", "R-04", "R-05", "R-06")

    @extend_schema(summary="Read protected Quality record history", responses={200: ser.QualityStatusHistorySerializer(many=True)}, tags=["Quality"])
    def get(self, request, resource, record_id):
        if resource not in RESOURCES:
            raise NotFound()
        _, factory, _ = RESOURCES[resource]
        record = factory(request).filter(id=svc.parse_uuid_or_404(record_id)).first()
        if record is None:
            raise NotFound()
        qs = QualityStatusHistory.objects.filter(hospital=record.hospital, entity_type=type(record).__name__, entity_id=record.id).order_by("occurred_at", "id")
        return paginate_queryset(qs, request, ser.QualityStatusHistorySerializer)


class QualityExportView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_READ_ROLE_CODES

    @extend_schema(summary="Export authorized Quality records as PDF or Excel", responses={200: OpenApiTypes.BINARY}, tags=["Quality"])
    def get(self, request, resource):
        if resource not in RESOURCES:
            raise NotFound()
        code, factory, _ = RESOURCES[resource]
        actor = svc.resolve_quality_actor_context(request, required_permissions=[("FR-QLT", code, PermissionAction.EXPORT)])
        qs = factory(request)  # requires VIEW as well as EXPORT, same scope and predicates as list
        if qs.count() > 10000:
            raise ValidationError("Narrow the report to at most 10,000 records.")
        fmt = request.query_params.get("file_type", "pdf")
        if fmt not in ("pdf", "xlsx"):
            raise ValidationError("file_type must be pdf or xlsx.")
        from apps.reporting.exports import build_reporting_pdf, build_reporting_xlsx
        fields = {f.name for f in qs.model._meta.fields}
        columns = [x for x in ("incident_number", "grievance_number", "surveillance_number", "capa_number", "audit_run_number", "title", "subject", "status", "severity", "occurred_at", "detected_at", "due_date") if x in fields]
        rows = [[str(getattr(obj, c, "") or "") for c in columns] for obj in qs]
        reference = str(__import__("uuid").uuid4())
        kwargs = dict(hospital_name=actor.hospital.hospital_name, report_title="Quality " + resource.replace("/", " "), export_reference=reference, metadata_rows=[("Filters", request.query_params.urlencode()), ("Record count", str(len(rows)))], sections=[{"title": "Authorized records", "headers": [x.replace("_", " ").title() for x in columns], "rows": rows}], privacy_notice="Confidential. Authorized hospital use only.")
        data = build_reporting_pdf(**kwargs, hospital_lines=[]) if fmt == "pdf" else build_reporting_xlsx(**kwargs)
        record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code, action="qlt.report.exported", module_code="FR-QLT", resource_type=qs.model.__name__, outcome=AuditOutcome.SUCCESS, after_snapshot={"reference": reference, "format": fmt, "count": len(rows)})
        response = HttpResponse(data, content_type="application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="quality-{resource.replace("/", "-")}.{fmt}"'
        response["Cache-Control"] = "no-store"
        return response

class QualityFeedbackSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    feedback_number = serializers.CharField()
    rating = serializers.IntegerField()
    category = serializers.CharField()
    comments = serializers.CharField()
    submitted_at = serializers.DateTimeField()
    patient_id = serializers.UUIDField()
    encounter_id = serializers.UUIDField(allow_null=True)
    linked_grievance_id = serializers.SerializerMethodField()
    linked_grievance_number = serializers.SerializerMethodField()
    linked_grievance_status = serializers.SerializerMethodField()

    def _linked_grievance(self, obj):
        cache = self.context.setdefault("_grievance_cache", {})
        if obj.id not in cache:
            from .models import QualityGrievance

            cache[obj.id] = (
                QualityGrievance.objects.filter(source_portal_feedback_id=obj.id)
                .only("id", "grievance_number", "status")
                .first()
            )
        return cache[obj.id]

    def get_linked_grievance_id(self, obj) -> str | None:
        g = self._linked_grievance(obj)
        return str(g.id) if g else None

    def get_linked_grievance_number(self, obj) -> str | None:
        g = self._linked_grievance(obj)
        return g.grievance_number if g else None

    def get_linked_grievance_status(self, obj) -> str | None:
        g = self._linked_grievance(obj)
        return g.status if g else None


class QualityFeedbackCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    rating = serializers.IntegerField(min_value=1, max_value=5)
    category = serializers.CharField(max_length=60)
    comments = serializers.CharField(max_length=2000, allow_blank=True, default="")


class QualityFeedbackView(APIView):
    permission_classes = [QualityPortalPermission]
    allowed_workspaces = ("quality", "administration", "management")
    allowed_role_codes = QLT_READ_ROLE_CODES
    permission_map = {
        "GET": [("FR-QLT", "grievance", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "grievance", PermissionAction.CREATE)],
    }

    @extend_schema(summary="Read authorized canonical Patient Portal feedback for Quality follow-up", responses={200:QualityFeedbackSerializer(many=True)}, tags=["Quality"])
    def get(self,request):
        actor=svc.resolve_quality_actor_context(request,required_permissions=[("FR-QLT", "grievance", PermissionAction.VIEW)])
        qs=svc.PatientPortalFeedback.objects.filter(hospital=actor.hospital)
        if not actor.is_hospital_scoped:
            qs=qs.filter(encounter__department_id=actor.department_id) if actor.department_id else qs.none()
        from .list_filters import apply_list_filters
        qs=apply_list_filters(qs,request,actor,department_fields=["encounter__department_id"],dates={"date":"submitted_at"},priorities={})
        if term:=request.query_params.get("search","").strip():
            qs=qs.filter(Q(feedback_number__icontains=term)|Q(comments__icontains=term))
        return paginate_queryset(qs.order_by("-submitted_at","id"),request,QualityFeedbackSerializer)

    @extend_schema(summary="Register patient feedback captured by authorized Quality staff (GOV-018)", request=QualityFeedbackCreateSerializer, responses={201: QualityFeedbackSerializer}, tags=["Quality"])
    def post(self, request):
        from django.utils import timezone

        from apps.administration.services import allocate_sequence_number
        from apps.patients.models import Patient

        actor = svc.resolve_quality_actor_context(request, required_permissions=[("FR-QLT", "grievance", PermissionAction.CREATE)])
        form = QualityFeedbackCreateSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        patient = Patient.objects.filter(id=data["patient_id"]).first()
        if patient is None:
            raise NotFound("Patient not found.")
        number, _, _ = allocate_sequence_number("POR_FEEDBACK", default_prefix="FB", default_padding=6)
        obj = svc.PatientPortalFeedback.objects.create(
            hospital=actor.hospital,
            patient=patient,
            encounter_id=data.get("encounter_id"),
            feedback_number=number,
            rating=data["rating"],
            category=data["category"],
            comments=data.get("comments", ""),
            submitted_at=timezone.now(),
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.feedback.registered",
            module_code="FR-QLT",
            resource_type="PatientPortalFeedback",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"feedback_number": obj.feedback_number, "category": obj.category},
        )
        return api_success(QualityFeedbackSerializer(obj).data, request=request, status=201)
