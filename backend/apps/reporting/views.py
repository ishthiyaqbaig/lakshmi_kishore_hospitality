from __future__ import annotations

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success

from .exports import XlsxBinaryRenderer
from .models import ReportFormat, ReportKey
from .serializers import (
    PatientDrilldownRowSerializer,
    ReportExportCreateSerializer,
    ReportExportRecordSerializer,
    ReportingPayloadSerializer,
)
from .services import (
    AGGREGATE_ORDERING_ALLOWLIST,
    PATIENT_DRILLDOWN_ORDERING_ALLOWLIST,
    REPORT_REQUIRED_VIEW_PERMISSION,
    create_idempotent_report_export,
    download_existing_export_record,
    execute_report_by_key,
    get_authorized_patient_drilldown_queryset,
    list_export_records_queryset,
    resolve_ist_date_window,
    resolve_ordering_param,
    resolve_reporting_actor_context,
    resolve_scoped_department,
    resolve_scoped_doctor,
    resolve_status_filter,
    stream_direct_report_export,
)

COMMON_FILTER_PARAMS = [
    OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY, required=False),
    OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY, required=False),
    OpenApiParameter("department_id", OpenApiTypes.UUID, OpenApiParameter.QUERY, required=False),
    OpenApiParameter("doctor_id", OpenApiTypes.UUID, OpenApiParameter.QUERY, required=False),
    OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY, required=False),
    OpenApiParameter("ordering", OpenApiTypes.STR, OpenApiParameter.QUERY, required=False),
]


class _BaseAggregateReportView(APIView):
    permission_classes = [IsAuthenticated]
    report_key: str = ReportKey.DASHBOARD
    schema_summary: str = ""

    def get(self, request):
        view_perm = REPORT_REQUIRED_VIEW_PERMISSION[self.report_key]
        actor = resolve_reporting_actor_context(
            request,
            required_permissions=[view_perm],
            audit_resource_type=f"Report:{self.report_key}",
        )
        start_date, end_date, start_dt, end_dt = resolve_ist_date_window(
            request.query_params.get("date_from"),
            request.query_params.get("date_to"),
        )
        department = resolve_scoped_department(
            request,
            actor,
            request.query_params.get("department_id"),
            audit_resource_type=f"Report:{self.report_key}",
        )
        doctor = resolve_scoped_doctor(
            request,
            actor,
            request.query_params.get("doctor_id"),
            department=department,
            audit_resource_type=f"Report:{self.report_key}",
        )
        status_filter = resolve_status_filter(
            self.report_key, request.query_params.get("status")
        )
        ordering = resolve_ordering_param(
            request.query_params.get("ordering"),
            AGGREGATE_ORDERING_ALLOWLIST,
        )
        payload, _ = execute_report_by_key(
            request,
            actor=actor,
            report_key=self.report_key,
            department=department,
            start_date=start_date,
            end_date=end_date,
            start_dt=start_dt,
            end_dt=end_dt,
            doctor=doctor,
            status_filter=status_filter,
            ordering=ordering,
        )
        return api_success(payload, request=request)


class ReportingDashboardView(_BaseAggregateReportView):
    report_key = ReportKey.DASHBOARD

    @extend_schema(
        summary="Role-scoped management & operational dashboard (aggregate only)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingPatientVolumeView(_BaseAggregateReportView):
    report_key = ReportKey.PATIENT_VOLUMES

    @extend_schema(
        summary="Patient registration and visit volume report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingClinicalVolumeView(_BaseAggregateReportView):
    report_key = ReportKey.CLINICAL_VOLUMES

    @extend_schema(
        summary="OPD, IPD, and Emergency volume report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingAppointmentStatusView(_BaseAggregateReportView):
    report_key = ReportKey.APPOINTMENTS

    @extend_schema(
        summary="Appointment status and queue operations report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingBedOccupancyView(_BaseAggregateReportView):
    report_key = ReportKey.BED_OCCUPANCY

    @extend_schema(
        summary="Live bed occupancy, ward breakdown, and transfer report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingLabVolumeView(_BaseAggregateReportView):
    report_key = ReportKey.LAB_VOLUMES

    @extend_schema(
        summary="Laboratory investigation volumes and turnaround report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingPharmacyStockView(_BaseAggregateReportView):
    report_key = ReportKey.PHARMACY_STOCK

    @extend_schema(
        summary="Pharmacy prescription volumes & unavailable stock ledger contract",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingFinancialSummaryView(_BaseAggregateReportView):
    report_key = ReportKey.FINANCIAL_SUMMARY

    @extend_schema(
        summary="Revenue, collections, refunds, receivables & unavailable expenses report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingDepartmentSummaryView(_BaseAggregateReportView):
    report_key = ReportKey.DEPARTMENT_SUMMARIES

    @extend_schema(
        summary="Department operational summaries and FR-QLT quality indicator report",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingPatientDrilldownView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Authorized patient-level drilldown (requires separate patient_drilldown permission)",
        parameters=[
            *COMMON_FILTER_PARAMS,
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY, required=False),
        ],
        responses={200: PatientDrilldownRowSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        actor = resolve_reporting_actor_context(
            request,
            required_permissions=[REPORT_REQUIRED_VIEW_PERMISSION[ReportKey.PATIENT_DRILLDOWN]],
            audit_resource_type="PatientDrilldown",
        )
        start_date, end_date, start_dt, end_dt = resolve_ist_date_window(
            request.query_params.get("date_from"),
            request.query_params.get("date_to"),
        )
        department = resolve_scoped_department(
            request,
            actor,
            request.query_params.get("department_id"),
            audit_resource_type="PatientDrilldown",
        )
        doctor = resolve_scoped_doctor(
            request,
            actor,
            request.query_params.get("doctor_id"),
            department=department,
            audit_resource_type="PatientDrilldown",
        )
        status_filter = resolve_status_filter(
            ReportKey.PATIENT_DRILLDOWN, request.query_params.get("status")
        )
        ordering = resolve_ordering_param(
            request.query_params.get("ordering"),
            PATIENT_DRILLDOWN_ORDERING_ALLOWLIST,
            default="-registered_at",
        )
        qs = get_authorized_patient_drilldown_queryset(
            request,
            actor=actor,
            department=department,
            start_date=start_date,
            end_date=end_date,
            start_dt=start_dt,
            end_dt=end_dt,
            search=(request.query_params.get("search") or ""),
            doctor=doctor,
            status_filter=status_filter,
            ordering=ordering,
        )
        return paginate_queryset(qs, request, PatientDrilldownRowSerializer)


class ReportingDirectExportView(APIView):
    permission_classes = [IsAuthenticated]
    renderer_classes = [PdfBinaryRenderer, XlsxBinaryRenderer, JSONRenderer]

    @extend_schema(
        summary="Generate and download an authorized PDF or Excel report export",
        parameters=[
            OpenApiParameter(
                "report_key",
                str,
                OpenApiParameter.QUERY,
                required=False,
                enum=[c[0] for c in ReportKey.choices],
            ),
            OpenApiParameter(
                "export_format",
                str,
                OpenApiParameter.QUERY,
                required=False,
                enum=[c[0] for c in ReportFormat.choices],
            ),
            *COMMON_FILTER_PARAMS,
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("download", OpenApiTypes.BOOL, OpenApiParameter.QUERY, required=False),
        ],
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            (
                200,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ): OpenApiTypes.BINARY,
            400: dict,
            401: dict,
            403: dict,
        },
        tags=["Reporting"],
    )
    def get(self, request):
        report_key = (request.query_params.get("report_key") or ReportKey.DASHBOARD).strip()
        export_format = (request.query_params.get("export_format") or ReportFormat.PDF).strip().lower()
        content_bytes, content_type, filename, rec = stream_direct_report_export(
            request,
            report_key=report_key,
            export_format=export_format,
            language=request.query_params.get("language", "en"),
            raw_date_from=request.query_params.get("date_from"),
            raw_date_to=request.query_params.get("date_to"),
            raw_department_id=request.query_params.get("department_id"),
            search=(request.query_params.get("search") or ""),
            raw_doctor_id=request.query_params.get("doctor_id"),
            raw_status=request.query_params.get("status"),
            raw_ordering=request.query_params.get("ordering"),
        )
        as_download = (request.query_params.get("download") or "true").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        disposition = "attachment" if as_download else "inline"
        resp = HttpResponse(content_bytes, content_type=content_type)
        resp["Content-Disposition"] = f'{disposition}; filename="{filename}"'
        resp["Cache-Control"] = "no-store"
        resp["X-Content-Type-Options"] = "nosniff"
        resp["X-NextCare-Export-Number"] = rec.export_number
        return resp


class ReportingExportCollectionView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List authorized report export audit manifests",
        parameters=[
            OpenApiParameter(
                "report_key",
                str,
                OpenApiParameter.QUERY,
                required=False,
                enum=[c[0] for c in ReportKey.choices],
            )
        ],
        responses={200: ReportExportRecordSerializer(many=True), 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        qs = list_export_records_queryset(request)
        return paginate_queryset(qs, request, ReportExportRecordSerializer)

    @extend_schema(
        summary="Idempotently create an audited PDF/Excel report export",
        request=ReportExportCreateSerializer,
        responses={201: ReportExportRecordSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Reporting"],
    )
    def post(self, request):
        serializer = ReportExportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rec, replayed = create_idempotent_report_export(request, serializer.validated_data)
        return api_success(
            ReportExportRecordSerializer(rec).data,
            request=request,
            status=201,
            links={"replayed": replayed},
        )


class ReportingExportDownloadView(APIView):
    permission_classes = [IsAuthenticated]
    renderer_classes = [PdfBinaryRenderer, XlsxBinaryRenderer, JSONRenderer]

    @extend_schema(
        summary="Download PDF/Excel file for an audited export manifest (re-verifies current RBAC)",
        parameters=[
            OpenApiParameter("download", OpenApiTypes.BOOL, OpenApiParameter.QUERY, required=False)
        ],
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            (
                200,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ): OpenApiTypes.BINARY,
            401: dict,
            403: dict,
            404: dict,
        },
        tags=["Reporting"],
    )
    def get(self, request, export_id: str):
        content_bytes, content_type, filename, rec = download_existing_export_record(
            request, export_id
        )
        as_download = (request.query_params.get("download") or "true").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        disposition = "attachment" if as_download else "inline"
        resp = HttpResponse(content_bytes, content_type=content_type)
        resp["Content-Disposition"] = f'{disposition}; filename="{filename}"'
        resp["Cache-Control"] = "no-store"
        resp["X-Content-Type-Options"] = "nosniff"
        resp["X-NextCare-Export-Number"] = rec.export_number
        return resp



class ReportingHrSummaryView(_BaseAggregateReportView):
    report_key = ReportKey.HR_SUMMARY

    @extend_schema(
        summary="HR headcount, leave, credentials & performance report (RPT-031)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingAttendanceSummaryView(_BaseAggregateReportView):
    report_key = ReportKey.ATTENDANCE_SUMMARY

    @extend_schema(
        summary="Attendance, shifts, overtime & corrections report (RPT-031)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingPayrollSummaryView(_BaseAggregateReportView):
    report_key = ReportKey.PAYROLL_SUMMARY

    @extend_schema(
        summary="Payroll register, disbursements & accounting batch report (RPT-031)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingFinanceExpensesView(_BaseAggregateReportView):
    report_key = ReportKey.FINANCE_EXPENSES

    @extend_schema(
        summary="Finance expenses & cost-centre lifecycle report (RPT-012)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingNursingMarView(_BaseAggregateReportView):
    report_key = ReportKey.NURSING_MAR

    @extend_schema(
        summary="Nursing observations & medication administration report (RPT-022)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingOtUtilizationView(_BaseAggregateReportView):
    report_key = ReportKey.OT_UTILIZATION

    @extend_schema(
        summary="OT schedule & utilization report (RPT-024)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingAssetMaintenanceView(_BaseAggregateReportView):
    report_key = ReportKey.ASSET_MAINTENANCE

    @extend_schema(
        summary="Asset maintenance, breakdown & calibration report (RPT-017, RPT-033)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)


class ReportingReconciliationView(_BaseAggregateReportView):
    report_key = ReportKey.RECONCILIATION

    @extend_schema(
        summary="End-to-end source-to-report reconciliation (RPT-046)",
        parameters=COMMON_FILTER_PARAMS,
        responses={200: ReportingPayloadSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Reporting"],
    )
    def get(self, request):
        return super().get(request)
