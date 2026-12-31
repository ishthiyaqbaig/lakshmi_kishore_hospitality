from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.radiology.pdf import render_imaging_report_pdf

from .pdf import render_emr_discharge_summary_pdf, render_emr_patient_record_pdf
from .permissions import EmrPortalPermission
from .serializers import (
    ClinicalDiagnosisCreateSerializer,
    ClinicalDiagnosisSerializer,
    ClinicalNoteAmendSerializer,
    ClinicalNoteCreateSerializer,
    ClinicalNoteFinalizeSerializer,
    ClinicalNoteSerializer,
    EmrPatientTimelineSerializer,
    PatientAllergyCreateSerializer,
    PatientAllergySerializer,
)
from .services import (
    amend_clinical_note,
    build_patient_timeline_response_data,
    create_encounter_clinical_note,
    create_encounter_diagnosis,
    create_patient_allergy,
    finalize_clinical_note,
    get_authorized_encounter_for_discharge_pdf,
    get_authorized_patient_clinical_record_pdf_data,
    list_encounter_clinical_notes,
    list_encounter_diagnoses,
    list_patient_allergies,
    prepare_patient_timeline_queryset,
    released_radiology_versions,
)


class EmrScopedAPIView(APIView):
    """Use the clinical grant for the permission gate; services enforce patient ownership."""

    def get_permission_department_id(self, request):
        grant = getattr(getattr(request, "auth", None), "active_grant", None)
        if grant and grant.user_role.role.code in ("R-03", "R-04"):
            return grant.user_role.department_id
        return None


class EmrPatientTimelineView(EmrScopedAPIView):
    """Longitudinal scoped patient clinical timeline (`GET /api/v1/emr/patients/{id}/timeline/`)."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "Patient"
    required_permissions = [("FR-EMR", "patient_timeline", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor", "nursing")
    allowed_role_codes = ("R-03", "R-04")

    @extend_schema(
        summary="Get longitudinal clinical timeline for an authorized patient",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: EmrPatientTimelineSerializer, 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, patient_id: str):
        patient, actor_ctx, enc_qs = prepare_patient_timeline_queryset(
            request, patient_id
        )
        paginator = NextCarePageNumberPagination()
        page_encounters = list(paginator.paginate_queryset(enc_qs, request))
        payload = build_patient_timeline_response_data(
            request,
            patient=patient,
            doctor_ctx=actor_ctx,
            page_encounters=page_encounters,
        )
        serialized = EmrPatientTimelineSerializer(payload).data
        return paginator.get_paginated_response(serialized)


class EmrRadiologyPdfView(EmrPatientTimelineView):
    @extend_schema(
        summary="Download a released radiology report version for an authorized encounter",
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, patient_id, report_id, version):
        patient, actor, encounters = prepare_patient_timeline_queryset(
            request, str(patient_id), break_glass_categories=("encounters", "results", "documents")
        )
        row = get_object_or_404(
            released_radiology_versions(
                patient=patient, encounter_ids=encounters.values("id")
            ).select_related("report__hospital", "report__order__patient", "report__order__procedure"),
            report_id=report_id,
            version=version,
        )
        response = HttpResponse(
            render_imaging_report_pdf(row.report, row), content_type="application/pdf"
        )
        response["Cache-Control"] = "private, no-store"
        response["Content-Disposition"] = f'attachment; filename="radiology-{report_id}-v{version}.pdf"'
        record_audit_event(
            request=request, actor_user=actor.user, actor_role_code=actor.role_code,
            action="emr.radiology_pdf.downloaded", module_code="FR-EMR",
            resource_type="ImagingReport", resource_id=report_id,
            after_snapshot={"version": version},
        )
        return response


class EmrPatientAllergyCollectionView(EmrScopedAPIView):
    """List (`R-03`/`R-04`) or record (`R-03` only) patient allergies."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "PatientAllergy"
    permission_map = {
        "GET": [("FR-EMR", "allergy", PermissionAction.VIEW)],
        "POST": [("FR-EMR", "allergy", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "nursing"),
        "POST": ("doctor",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-04"),
        "POST": ("R-03",),
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="List allergies for an assigned patient",
        parameters=[OpenApiParameter(name="status", required=False, type=str)],
        responses={200: PatientAllergySerializer(many=True), 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, patient_id: str):
        qs = list_patient_allergies(request, patient_id)
        return paginate_queryset(qs, request, PatientAllergySerializer)

    @extend_schema(
        summary="Record patient allergy (R-03 assigned clinician)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PatientAllergyCreateSerializer,
        responses={200: PatientAllergySerializer, 201: PatientAllergySerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["EMR"],
    )
    def post(self, request, patient_id: str):
        serializer = PatientAllergyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        status_code, payload = create_patient_allergy(
            request,
            patient_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(payload, request=request, status=status_code)


class EmrEncounterDiagnosisCollectionView(EmrScopedAPIView):
    """List (`R-03`/`R-04`) or record (`R-03` only) encounter diagnoses."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "ClinicalDiagnosis"
    permission_map = {
        "GET": [("FR-EMR", "diagnosis", PermissionAction.VIEW)],
        "POST": [("FR-EMR", "diagnosis", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "nursing"),
        "POST": ("doctor",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-04"),
        "POST": ("R-03",),
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="List clinical diagnoses for an assigned Encounter",
        responses={200: ClinicalDiagnosisSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, encounter_id: str):
        qs = list_encounter_diagnoses(request, encounter_id)
        return paginate_queryset(qs, request, ClinicalDiagnosisSerializer)

    @extend_schema(
        summary="Add clinical diagnosis to an assigned active Encounter",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=ClinicalDiagnosisCreateSerializer,
        responses={200: ClinicalDiagnosisSerializer, 201: ClinicalDiagnosisSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["EMR"],
    )
    def post(self, request, encounter_id: str):
        serializer = ClinicalDiagnosisCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        status_code, payload = create_encounter_diagnosis(
            request,
            encounter_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(payload, request=request, status=status_code)


class EmrEncounterNoteCollectionView(EmrScopedAPIView):
    """List (`R-03`/`R-04`) or create (`R-03` only) encounter clinical notes."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "ClinicalNote"
    permission_map = {
        "GET": [("FR-EMR", "clinical_note", PermissionAction.VIEW)],
        "POST": [("FR-EMR", "clinical_note", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "nursing"),
        "POST": ("doctor",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-04"),
        "POST": ("R-03",),
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="List clinical notes and immutable version history for an assigned Encounter",
        responses={200: ClinicalNoteSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, encounter_id: str):
        qs = list_encounter_clinical_notes(request, encounter_id)
        return paginate_queryset(qs, request, ClinicalNoteSerializer)

    @extend_schema(
        summary="Create structured clinical note for an assigned active Encounter",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=ClinicalNoteCreateSerializer,
        responses={200: ClinicalNoteSerializer, 201: ClinicalNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["EMR"],
    )
    def post(self, request, encounter_id: str):
        serializer = ClinicalNoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        status_code, payload = create_encounter_clinical_note(
            request,
            encounter_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(payload, request=request, status=status_code)


class EmrClinicalNoteAmendView(EmrScopedAPIView):
    """Controlled clinical note amendment (`POST /api/v1/emr/notes/{id}/amend/`)."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "ClinicalNote"
    required_permissions = [("FR-EMR", "clinical_note", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="Append controlled clinical amendment preserving finalized note history",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=ClinicalNoteAmendSerializer,
        responses={200: ClinicalNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["EMR"],
    )
    def post(self, request, note_id: str):
        serializer = ClinicalNoteAmendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        status_code, payload = amend_clinical_note(
            request,
            note_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(payload, request=request, status=status_code)


class EmrClinicalNoteFinalizeView(EmrScopedAPIView):
    """Explicitly finalize a draft ClinicalNote (`POST /api/v1/emr/notes/{id}/finalize/`)."""

    permission_classes = [EmrPortalPermission]
    audit_module_code = "FR-EMR"
    audit_resource_type = "ClinicalNote"
    required_permissions = [("FR-EMR", "clinical_note", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="Finalize a draft clinical note cleanly preserving version history",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=ClinicalNoteFinalizeSerializer,
        responses={200: ClinicalNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["EMR"],
    )
    def post(self, request, note_id: str):
        serializer = ClinicalNoteFinalizeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        status_code, payload = finalize_clinical_note(
            request,
            note_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(payload, request=request, status=status_code)


class EmrDischargeSummaryPdfView(EmrScopedAPIView):
    """Download/preview official ReportLab Discharge & Clinical Summary PDF (R-03 / scoped R-04)."""

    permission_classes = [EmrPortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    audit_module_code = "FR-EMR"
    audit_resource_type = "Encounter"
    required_permissions = [("FR-EMR", "clinical_note", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor", "nursing")
    allowed_role_codes = ("R-03", "R-04")

    @extend_schema(
        summary="Download encounter Discharge & Clinical Summary PDF (FR-EMR)",
        parameters=[OpenApiParameter(name="download", required=False, type=bool)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, encounter_id: str):
        encounter = get_authorized_encounter_for_discharge_pdf(request, encounter_id)
        pdf_bytes = render_emr_discharge_summary_pdf(encounter)
        as_download = (request.query_params.get("download") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        disp = "attachment" if as_download else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'{disp}; filename="{encounter.encounter_number}-discharge-summary.pdf"'
        )
        response["Cache-Control"] = "private, no-store"
        return response


class EmrPatientClinicalRecordPdfView(EmrScopedAPIView):
    """Download/preview longitudinal Patient Clinical Record PDF (R-03 / scoped R-04)."""

    permission_classes = [EmrPortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    audit_module_code = "FR-EMR"
    audit_resource_type = "Patient"
    required_permissions = [("FR-EMR", "patient_timeline", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor", "nursing")
    allowed_role_codes = ("R-03", "R-04")

    @extend_schema(
        summary="Download longitudinal Patient Clinical Record PDF (FR-EMR)",
        parameters=[OpenApiParameter(name="download", required=False, type=bool)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["EMR"],
    )
    def get(self, request, patient_id: str):
        patient, timeline_data = get_authorized_patient_clinical_record_pdf_data(
            request, patient_id
        )
        pdf_bytes = render_emr_patient_record_pdf(patient, timeline_data=timeline_data)
        as_download = (request.query_params.get("download") or "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        disp = "attachment" if as_download else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'{disp}; filename="{patient.uhid}-clinical-record.pdf"'
        )
        response["Cache-Control"] = "private, no-store"
        return response
