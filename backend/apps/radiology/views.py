import uuid
from pathlib import Path

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.views import APIView

from apps.administration.models import Department
from apps.common.exceptions import NextCareApiError
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.responses import api_success
from apps.iam.services import active_grants_for_user
from apps.opd.models import Encounter
from apps.patients.models import Patient

from .models import (
    AttachmentStatus,
    ImagingAttachment,
    ImagingModality,
    ImagingOrder,
    ImagingProcedure,
    ImagingReport,
    ImagingReportStatus,
    ImagingReportVersion,
)
from .pdf import render_imaging_report_pdf
from .permissions import RadiologyPortalPermission
from .serializers import (
    AttachmentSerializer,
    AttachmentUploadSerializer,
    ImagingModalitySerializer,
    ImagingOrderCreateSerializer,
    ImagingOrderEventSerializer,
    ImagingOrderSerializer,
    ImagingProcedureSerializer,
    ImagingReportSerializer,
    PreparationSerializer,
    ReasonSerializer,
    ReportAmendSerializer,
    ReportDraftPatchSerializer,
    ReportDraftSerializer,
    ScheduleSerializer,
)
from .services import (
    amend_report,
    approve_report,
    create_order,
    create_report,
    hospital_id_for_grant,
    release_report,
    store_order_attachment,
    transition,
    update_draft_report,
)


def page(request, queryset, serializer, *, context=None):
    paginator = NextCarePageNumberPagination()
    result = paginator.paginate_queryset(queryset, request)
    return paginator.get_paginated_response(serializer(result, many=True, context=context or {}).data)


def _parse_optional_uuid(request, param_name):
    raw = (request.query_params.get(param_name) or "").strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise NextCareApiError(
            code="INVALID_UUID",
            message=f"Query parameter '{param_name}' must be a valid UUID.",
            status_code=400,
        ) from exc


class RadAPIView(APIView):
    permission_classes = [RadiologyPortalPermission]
    audit_module_code = "FR-RAD"

    def get_permission_department_id(self, request):
        user = getattr(request, "user", None)
        session = getattr(request, "auth", None)
        if not user or not getattr(user, "is_authenticated", False) or not session:
            return None
        grant = (
            active_grants_for_user(user)
            .filter(id=getattr(session, "active_grant_id", None))
            .first()
        )
        return grant.user_role.department_id if grant else None

    def grant(self):
        grant = getattr(self.request, "active_grant", None)
        if grant is None:
            grant = (
                active_grants_for_user(self.request.user)
                .filter(
                    id=getattr(
                        getattr(self.request, "auth", None), "active_grant_id", None
                    )
                )
                .first()
            )
        if grant is None:
            raise NextCareApiError(
                code="WORKSPACE_GRANT_REQUIRED",
                message="An active workspace grant is required.",
                status_code=403,
            )
        return grant

    def hospital_id(self):
        return hospital_id_for_grant(self.grant())

    def department_id(self):
        return self.grant().user_role.department_id

    def role(self):
        return self.grant().user_role.role.code

    def orders(self):
        qs = ImagingOrder.objects.filter(hospital_id=self.hospital_id()).select_related(
            "patient", "procedure__modality", "procedure__service", "encounter", "radiology_department", "ordered_by"
        )
        return (
            qs.filter(
                ordering_department_id=self.department_id(),
                ordered_by=self.request.user,
            )
            if self.role() == "R-03"
            else qs.filter(radiology_department_id=self.department_id())
        )


class ModalityListCreate(RadAPIView):
    allowed_workspaces_map = {
        "GET": ("radiology", "doctor", "administration"),
        "POST": ("radiology", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-03", "R-09"),
        "POST": ("R-01", "R-09"),
    }
    permission_map = {
        "GET": [("FR-RAD", "procedure", "view")],
        "POST": [("FR-RAD", "procedure", "configure")],
    }

    @extend_schema(responses={200: ImagingModalitySerializer(many=True)})
    def get(self, request):
        return page(
            request,
            ImagingModality.objects.filter(hospital_id=self.hospital_id()),
            ImagingModalitySerializer,
        )

    @extend_schema(request=ImagingModalitySerializer, responses={201: ImagingModalitySerializer})
    def post(self, request):
        s = ImagingModalitySerializer(data=request.data, context={"hospital_id": self.hospital_id()})
        s.is_valid(raise_exception=True)
        obj = s.save(hospital_id=self.hospital_id(), created_by=request.user)
        return api_success(
            ImagingModalitySerializer(obj).data, request=request, status=201
        )


class ProcedureListCreate(RadAPIView):
    allowed_workspaces_map = {
        "GET": ("radiology", "doctor", "administration"),
        "POST": ("radiology", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-03", "R-09"),
        "POST": ("R-01", "R-09"),
    }
    permission_map = {
        "GET": [("FR-RAD", "procedure", "view")],
        "POST": [("FR-RAD", "procedure", "configure")],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("modality", str),
            OpenApiParameter("active", bool),
        ],
        responses={200: ImagingProcedureSerializer(many=True)},
    )
    def get(self, request):
        qs = ImagingProcedure.objects.filter(hospital_id=self.hospital_id()).select_related("modality", "service")
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(code__icontains=search) | Q(name__icontains=search) | Q(modality__name__icontains=search))
        modality_id = _parse_optional_uuid(request, "modality")
        if modality_id:
            qs = qs.filter(modality_id=modality_id)
        if request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=request.query_params["active"] == "true")
        return page(request, qs, ImagingProcedureSerializer)

    @extend_schema(request=ImagingProcedureSerializer, responses={201: ImagingProcedureSerializer})
    def post(self, request):
        s = ImagingProcedureSerializer(data=request.data, context={"hospital_id": self.hospital_id()})
        s.is_valid(raise_exception=True)
        obj = s.save(hospital_id=self.hospital_id(), created_by=request.user)
        return api_success(
            ImagingProcedureSerializer(obj).data, request=request, status=201
        )


class ProcedureDetail(RadAPIView):
    allowed_workspaces_map = {
        "GET": ("radiology", "doctor", "administration"),
        "PATCH": ("radiology", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-03", "R-09"),
        "PATCH": ("R-01", "R-09"),
    }
    permission_map = {
        "GET": [("FR-RAD", "procedure", "view")],
        "PATCH": [("FR-RAD", "procedure", "configure")],
    }

    @extend_schema(responses={200: ImagingProcedureSerializer})
    def get(self, request, procedure_id):
        proc = get_object_or_404(
            ImagingProcedure.objects.select_related("modality", "service"),
            id=procedure_id,
            hospital_id=self.hospital_id(),
        )
        return api_success(ImagingProcedureSerializer(proc).data, request=request)

    @extend_schema(request=ImagingProcedureSerializer, responses={200: ImagingProcedureSerializer})
    def patch(self, request, procedure_id):
        proc = get_object_or_404(
            ImagingProcedure,
            id=procedure_id,
            hospital_id=self.hospital_id(),
        )
        s = ImagingProcedureSerializer(
            proc,
            data=request.data,
            partial=True,
            context={"hospital_id": self.hospital_id()},
        )
        s.is_valid(raise_exception=True)
        proc = s.save(updated_by=request.user)
        return api_success(ImagingProcedureSerializer(proc).data, request=request)


class OrderListCreate(RadAPIView):
    allowed_workspaces_map = {"GET": ("radiology", "doctor"), "POST": ("doctor",)}
    allowed_role_codes_map = {"GET": ("R-03", "R-09"), "POST": ("R-03",)}
    permission_map = {
        "GET": [("FR-RAD", "order", "view")],
        "POST": [("FR-RAD", "order", "create")],
    }

    @extend_schema(
        operation_id="radiology_order_list",
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("status", str),
            OpenApiParameter("priority", str),
            OpenApiParameter("encounter_id", str),
            OpenApiParameter("patient_id", str),
        ],
        responses={200: ImagingOrderSerializer(many=True)},
    )
    def get(self, request):
        qs = self.orders()
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(order_number__icontains=search)
                | Q(patient__uhid__icontains=search)
                | Q(patient__first_name__icontains=search)
                | Q(patient__last_name__icontains=search)
                | Q(procedure__name__icontains=search)
                | Q(procedure__code__icontains=search)
            )
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("priority"):
            qs = qs.filter(priority=request.query_params["priority"])
        encounter_id = _parse_optional_uuid(request, "encounter_id")
        if encounter_id:
            qs = qs.filter(encounter_id=encounter_id)
        patient_id = _parse_optional_uuid(request, "patient_id")
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        return page(request, qs, ImagingOrderSerializer)

    @extend_schema(request=ImagingOrderCreateSerializer, responses={201: ImagingOrderSerializer})
    def post(self, request):
        s = ImagingOrderCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        h = self.hospital_id()
        ordering_dept = self.grant().user_role.department
        patient = get_object_or_404(Patient, id=d["patient_id"], hospital_id=h)
        encounter = get_object_or_404(Encounter.objects.select_related("department", "doctor"), id=d["encounter_id"], patient=patient)
        if encounter.department.hospital_id != h:
            raise NextCareApiError(code="ENCOUNTER_HOSPITAL_MISMATCH", message="Encounter does not belong to the active hospital.", status_code=403)
        if ordering_dept and encounter.department_id != ordering_dept.id:
            raise NextCareApiError(code="ENCOUNTER_DEPARTMENT_MISMATCH", message="The order must originate from the encounter's department.", status_code=403)
        if encounter.doctor_id and encounter.doctor.user_id != request.user.id:
            raise NextCareApiError(code="ENCOUNTER_DOCTOR_MISMATCH", message="Only the assigned encounter clinician may place this order.", status_code=403)
        procedure = get_object_or_404(
            ImagingProcedure, id=d["procedure_id"], hospital_id=h
        )
        rad_dept = get_object_or_404(
            Department,
            id=d["radiology_department_id"],
            hospital_id=h,
        ) if d.get("radiology_department_id") else get_object_or_404(
            Department, code="RAD", hospital_id=h, is_active=True
        )
        obj = create_order(
            hospital_id=h,
            patient=patient,
            encounter=encounter,
            procedure=procedure,
            ordering_department=ordering_dept,
            radiology_department=rad_dept,
            actor=request.user,
            data=d,
            request=request,
        )
        return api_success(
            ImagingOrderSerializer(obj).data, request=request, status=201
        )


class OrderDetail(RadAPIView):
    allowed_workspaces = ("radiology", "doctor")
    allowed_role_codes = ("R-03", "R-09")
    required_permissions = [("FR-RAD", "order", "view")]

    @extend_schema(operation_id="radiology_order_detail", responses={200: ImagingOrderSerializer})
    def get(self, request, order_id):
        return api_success(
            ImagingOrderSerializer(get_object_or_404(self.orders(), id=order_id)).data,
            request=request,
        )


class OrderHistory(RadAPIView):
    allowed_workspaces = ("radiology", "doctor")
    allowed_role_codes = ("R-03", "R-09")
    required_permissions = [("FR-RAD", "order", "view")]

    @extend_schema(responses={200: ImagingOrderEventSerializer(many=True)})
    def get(self, request, order_id):
        return api_success(
            ImagingOrderEventSerializer(
                get_object_or_404(self.orders(), id=order_id).events.select_related(
                    "actor"
                ),
                many=True,
            ).data,
            request=request,
        )


class Schedule(RadAPIView):
    allowed_workspaces = ("radiology",)
    allowed_role_codes = ("R-09",)
    required_permissions = [("FR-RAD", "order", "update")]

    @extend_schema(request=ScheduleSerializer, responses={200: ImagingOrderSerializer})
    def post(self, request, order_id):
        s = ScheduleSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        obj = transition(
            get_object_or_404(self.orders(), id=order_id),
            to_status="scheduled",
            actor=request.user,
            reason=s.validated_data["reason"] or "scheduled",
            scheduled_for=s.validated_data["scheduled_for"],
            request=request,
        )
        return api_success(ImagingOrderSerializer(obj).data, request=request)


class Preparation(RadAPIView):
    allowed_workspaces = ("radiology",)
    allowed_role_codes = ("R-09",)
    required_permissions = [("FR-RAD", "order", "update")]

    @extend_schema(request=PreparationSerializer, responses={200: ImagingOrderSerializer})
    def post(self, request, order_id):
        s = PreparationSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        obj = transition(
            get_object_or_404(self.orders(), id=order_id),
            to_status="prepared",
            actor=request.user,
            reason="preparation_recorded",
            preparation=(s.validated_data["status"], s.validated_data["notes"]),
            request=request,
        )
        return api_success(ImagingOrderSerializer(obj).data, request=request)


class Start(RadAPIView):
    allowed_workspaces = ("radiology",)
    allowed_role_codes = ("R-09",)
    required_permissions = [("FR-RAD", "order", "update")]

    @extend_schema(request=None, responses={200: ImagingOrderSerializer})
    def post(self, request, order_id):
        return api_success(
            ImagingOrderSerializer(
                transition(
                    get_object_or_404(self.orders(), id=order_id),
                    to_status="in_progress",
                    actor=request.user,
                    reason="procedure_started",
                    request=request,
                )
            ).data,
            request=request,
        )


class Complete(RadAPIView):
    allowed_workspaces = ("radiology",)
    allowed_role_codes = ("R-09",)
    required_permissions = [("FR-RAD", "order", "update")]

    @extend_schema(request=None, responses={200: ImagingOrderSerializer})
    def post(self, request, order_id):
        return api_success(
            ImagingOrderSerializer(
                transition(
                    get_object_or_404(self.orders(), id=order_id),
                    to_status="completed",
                    actor=request.user,
                    reason="procedure_completed",
                    request=request,
                )
            ).data,
            request=request,
        )


class Cancel(RadAPIView):
    allowed_workspaces = ("radiology", "doctor")
    allowed_role_codes = ("R-03", "R-09")
    required_permissions = [("FR-RAD", "order", "cancel")]

    @extend_schema(request=ReasonSerializer, responses={200: ImagingOrderSerializer})
    def post(self, request, order_id):
        s = ReasonSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return api_success(
            ImagingOrderSerializer(
                transition(
                    get_object_or_404(self.orders(), id=order_id),
                    to_status="cancelled",
                    actor=request.user,
                    reason=s.validated_data["reason"],
                    request=request,
                )
            ).data,
            request=request,
        )


class ReportListCreate(RadAPIView):
    allowed_workspaces_map = {"GET": ("radiology", "doctor"), "POST": ("radiology",)}
    allowed_role_codes_map = {"GET": ("R-03", "R-09"), "POST": ("R-09",)}
    permission_map = {
        "GET": [("FR-RAD", "report", "view")],
        "POST": [("FR-RAD", "report", "create")],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("encounter_id", str),
            OpenApiParameter("patient_id", str),
            OpenApiParameter("status", str),
            OpenApiParameter("search", str),
        ],
        responses={200: ImagingReportSerializer(many=True)},
    )
    def get(self, request):
        qs = (
            ImagingReport.objects.filter(hospital_id=self.hospital_id())
            .select_related("order__patient", "order__procedure", "approved_by", "released_by")
            .prefetch_related("versions__authored_by", "versions__approved_by")
        )
        released_only = self.role() == "R-03"
        if released_only:
            qs = qs.filter(
                order__ordering_department_id=self.department_id(),
                order__ordered_by=request.user,
                versions__status__in=[ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED],
            ).distinct()
        else:
            qs = qs.filter(order__radiology_department_id=self.department_id())
            if request.query_params.get("status"):
                qs = qs.filter(status=request.query_params["status"])
        encounter_id = _parse_optional_uuid(request, "encounter_id")
        if encounter_id:
            qs = qs.filter(order__encounter_id=encounter_id)
        patient_id = _parse_optional_uuid(request, "patient_id")
        if patient_id:
            qs = qs.filter(order__patient_id=patient_id)
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(report_number__icontains=search)
                | Q(order__order_number__icontains=search)
                | Q(order__patient__uhid__icontains=search)
                | Q(order__procedure__name__icontains=search)
            )
        return page(request, qs, ImagingReportSerializer, context={"released_only": released_only})

    @extend_schema(request=ReportDraftSerializer, responses={201: ImagingReportSerializer})
    def post(self, request):
        s = ReportDraftSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        raw_order_id = str(request.data.get("order_id") or "").strip()
        try:
            order_uuid = uuid.UUID(raw_order_id)
        except ValueError as exc:
            raise NextCareApiError(code="INVALID_ORDER_ID", message="A valid order_id UUID is required.", status_code=400) from exc
        order = get_object_or_404(self.orders(), id=order_uuid)
        obj = create_report(order, request.user, s.validated_data, request=request)
        return api_success(
            ImagingReportSerializer(obj).data, request=request, status=201
        )


class ReportDetail(RadAPIView):
    allowed_workspaces_map = {"GET": ("radiology", "doctor"), "PATCH": ("radiology",)}
    allowed_role_codes_map = {"GET": ("R-03", "R-09"), "PATCH": ("R-09",)}
    permission_map = {
        "GET": [("FR-RAD", "report", "view")],
        "PATCH": [("FR-RAD", "report", "update")],
    }

    @extend_schema(responses={200: ImagingReportSerializer})
    def get(self, request, report_id):
        qs = (
            ImagingReport.objects.filter(hospital_id=self.hospital_id())
            .select_related("order__patient", "order__procedure", "approved_by", "released_by")
            .prefetch_related("versions__authored_by", "versions__approved_by")
        )
        released_only = self.role() == "R-03"
        if released_only:
            qs = qs.filter(
                order__ordering_department_id=self.department_id(),
                order__ordered_by=request.user,
                versions__status__in=[ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED],
            ).distinct()
        else:
            qs = qs.filter(order__radiology_department_id=self.department_id())
        report = get_object_or_404(qs, id=report_id)
        return api_success(
            ImagingReportSerializer(report, context={"released_only": released_only}).data,
            request=request,
        )

    @extend_schema(request=ReportDraftPatchSerializer, responses={200: ImagingReportSerializer})
    def patch(self, request, report_id):
        report = get_object_or_404(
            ImagingReport.objects.filter(
                hospital_id=self.hospital_id(),
                order__radiology_department_id=self.department_id(),
            ),
            id=report_id,
        )
        s = ReportDraftPatchSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        updated = update_draft_report(report, request.user, s.validated_data, request=request)
        return api_success(ImagingReportSerializer(updated).data, request=request)


class ReportAction(RadAPIView):
    allowed_workspaces = ("radiology",)
    allowed_role_codes = ("R-09",)

    def report(self, report_id):
        return get_object_or_404(
            ImagingReport.objects.filter(
                hospital_id=self.hospital_id(),
                order__radiology_department_id=self.department_id(),
            ).prefetch_related("versions"),
            id=report_id,
        )


class Approve(ReportAction):
    required_permissions = [("FR-RAD", "report", "approve")]

    @extend_schema(request=None, responses={200: ImagingReportSerializer})
    def post(self, request, report_id):
        return api_success(
            ImagingReportSerializer(
                approve_report(self.report(report_id), request.user, request=request)
            ).data,
            request=request,
        )


class Release(ReportAction):
    required_permissions = [("FR-RAD", "report", "release")]

    @extend_schema(request=None, responses={200: ImagingReportSerializer})
    def post(self, request, report_id):
        return api_success(
            ImagingReportSerializer(
                release_report(self.report(report_id), request.user, request=request)
            ).data,
            request=request,
        )


class Amend(ReportAction):
    required_permissions = [("FR-RAD", "report", "update")]

    @extend_schema(request=ReportAmendSerializer, responses={200: ImagingReportSerializer})
    def post(self, request, report_id):
        s = ReportAmendSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return api_success(
            ImagingReportSerializer(
                amend_report(self.report(report_id), request.user, s.validated_data, request=request)
            ).data,
            request=request,
        )


class Pdf(RadAPIView):
    allowed_workspaces = ("radiology", "doctor")
    allowed_role_codes = ("R-03", "R-09")
    required_permissions = [("FR-RAD", "report", "view")]

    @extend_schema(
        request=None,
        parameters=[OpenApiParameter("version", int)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    def get(self, request, report_id):
        qs = ImagingReport.objects.filter(hospital_id=self.hospital_id()).select_related(
            "hospital", "order__patient", "order__procedure__modality", "order__encounter", "order__ordered_by"
        )
        if self.role() == "R-03":
            qs = qs.filter(
                order__ordering_department_id=self.department_id(),
                order__ordered_by=request.user,
            )
        else:
            qs = qs.filter(order__radiology_department_id=self.department_id())
        report = get_object_or_404(qs, id=report_id)
        raw_version = request.query_params.get("version")
        if raw_version:
            try:
                version_number = int(raw_version)
            except (TypeError, ValueError) as exc:
                raise NextCareApiError(code="INVALID_VERSION", message="Version must be a positive integer.", status_code=400) from exc
            if version_number < 1:
                raise NextCareApiError(code="INVALID_VERSION", message="Version must be a positive integer.", status_code=400)
            v = get_object_or_404(
                ImagingReportVersion.objects.select_related("authored_by", "approved_by"),
                report=report,
                version=version_number,
            )
        elif self.role() == "R-03":
            v = (
                report.versions.select_related("authored_by", "approved_by")
                .filter(status__in=[ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED])
                .order_by("-version")
                .first()
            )
            if v is None:
                raise NextCareApiError(code="REPORT_NOT_RELEASED", message="Report is not released.", status_code=404)
        else:
            v = get_object_or_404(
                ImagingReportVersion.objects.select_related("authored_by", "approved_by"),
                report=report,
                version=report.current_version,
            )
        if self.role() == "R-03" and v.status not in (ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED):
            raise NextCareApiError(
                code="REPORT_NOT_RELEASED",
                message="Report is not released.",
                status_code=404,
            )
        response = HttpResponse(
            render_imaging_report_pdf(report, v), content_type="application/pdf"
        )
        response["Content-Disposition"] = (
            f'inline; filename="{report.report_number}-v{v.version}.pdf"'
        )
        response["Cache-Control"] = "private, no-store"
        return response


class OrderAttachmentListCreate(RadAPIView):
    allowed_workspaces_map = {"GET": ("radiology", "doctor"), "POST": ("radiology",)}
    allowed_role_codes_map = {"GET": ("R-03", "R-09"), "POST": ("R-09",)}
    permission_map = {
        "GET": [("FR-RAD", "order", "view")],
        "POST": [("FR-RAD", "order", "update")],
    }
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(responses={200: AttachmentSerializer(many=True)})
    def get(self, request, order_id):
        order = get_object_or_404(self.orders(), id=order_id)
        qs = order.attachments.select_related("order__patient", "uploaded_by").order_by("-created_at")
        if self.role() == "R-03":
            qs = qs.filter(status=AttachmentStatus.SAFE)
        return page(request, qs, AttachmentSerializer)

    @extend_schema(
        request={"multipart/form-data": AttachmentUploadSerializer},
        responses={201: AttachmentSerializer},
    )
    def post(self, request, order_id):
        order = get_object_or_404(self.orders(), id=order_id)
        s = AttachmentUploadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        report = None
        if s.validated_data.get("report_id"):
            report = get_object_or_404(ImagingReport, id=s.validated_data["report_id"], hospital_id=self.hospital_id())
        att = store_order_attachment(
            order=order,
            actor=request.user,
            uploaded_file=s.validated_data["file"],
            report=report,
            request=request,
        )
        return api_success(AttachmentSerializer(att).data, request=request, status=201)


class AttachmentDownload(RadAPIView):
    allowed_workspaces = ("radiology", "doctor")
    allowed_role_codes = ("R-03", "R-09")
    required_permissions = [("FR-RAD", "order", "view")]

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    def get(self, request, attachment_id):
        qs = ImagingAttachment.objects.filter(hospital_id=self.hospital_id()).select_related("order")
        if self.role() == "R-03":
            qs = qs.filter(order__ordering_department_id=self.department_id(), order__ordered_by=request.user)
        else:
            qs = qs.filter(order__radiology_department_id=self.department_id())
        att = get_object_or_404(qs, id=attachment_id)
        if att.status != AttachmentStatus.SAFE:
            raise NextCareApiError(
                code="ATTACHMENT_QUARANTINED",
                message="Quarantined or rejected attachments cannot be downloaded until cleared by security scanning.",
                status_code=409,
            )
        file_path = Path(settings.MEDIA_ROOT) / att.storage_key
        if not file_path.is_file():
            raise NextCareApiError(code="ATTACHMENT_MISSING", message="Attachment binary was not found.", status_code=404)
        response = HttpResponse(file_path.read_bytes(), content_type=att.content_type)
        response["Content-Disposition"] = f'inline; filename="{att.original_filename}"'
        response["Cache-Control"] = "private, no-store"
        return response
