import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import Permission, PermissionAction
from apps.iam.permissions import check_portal_permission
from apps.iam.services import has_scoped_permission
from apps.patients.models import Patient

from .models import (
    AuthorizedContact,
    MortuaryDocumentReference,
    MortuaryRecord,
    MortuaryTransfer,
    PreservationInspection,
    ReleaseRequest,
    StorageAllocation,
    StorageUnit,
)
from .permissions import (
    MORTUARY_APPROVER_ROLE_CODES,
    MORTUARY_AUDIT_ROLE_CODES,
    MORTUARY_HANDOVER_ROLE_CODES,
    MORTUARY_ROLE_CODES,
    MORTUARY_STAFF_ROLE_CODES,
    MortuaryPortalPermission,
)
from .serializers import (
    AuthorizedContactSerializer,
    ContactDecisionSerializer,
    DisposalSerializer,
    DocumentDecisionSerializer,
    ExternalDeathVerificationSerializer,
    MortuaryDocumentReferenceSerializer,
    MortuaryPatientLookupSerializer,
    MortuaryRecordCreateSerializer,
    MortuaryRecordSerializer,
    MortuaryTransferCreateSerializer,
    MortuaryTransferSerializer,
    PersonalBelongingSerializer,
    PreservationInspectionSerializer,
    ReleaseDecisionSerializer,
    ReleaseHandoverSerializer,
    ReleaseRequestCreateSerializer,
    ReleaseRequestSerializer,
    StorageAllocationSerializer,
    StorageUnitSerializer,
    StorageUnitStatusSerializer,
    TransferCompleteSerializer,
)
from .services import (
    add_inspection,
    allocate_storage,
    audit,
    audit_queryset,
    complete_disposal,
    complete_release,
    complete_transfer,
    dashboard_data,
    decide_release_request,
    get_record,
    hospital_for_request,
    records_for_request,
    register_record,
    report_response,
    verify_identification,
)


class MortuaryPatientLookupView(APIView):
    """Minimal canonical patient lookup for intake; never creates a parallel patient record."""

    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "records", PermissionAction.VIEW)]
    allowed_workspaces = ("facilities", "doctor")
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04")
    audit_resource_type = "PatientIdentityLookup"

    def get(self, request):
        check_portal_permission(
            request,
            required_permissions=[("FR-PAT", "patient", PermissionAction.VIEW)],
            allowed_workspaces=("facilities", "doctor"),
            allowed_role_codes=self.allowed_role_codes,
            audit_module_code="FR-MOR",
            audit_resource_type="PatientIdentityLookup",
        )
        search = request.query_params.get("search", "").strip()
        if len(search) < 2:
            raise ValidationError({"search": "Enter at least two characters to search canonical patient records."})
        from django.db.models import Q

        qs = Patient.objects.filter(hospital=hospital_for_request(request), merged_into_patient__isnull=True).filter(
            Q(uhid__icontains=search) | Q(first_name__icontains=search) | Q(middle_name__icontains=search) | Q(last_name__icontains=search)
        ).order_by("uhid")
        audit(request, action="mortuary.patient_identity_search", resource_type="PatientIdentityLookup", after={"match_count": qs.count()})
        return paginate_queryset(qs, request, MortuaryPatientLookupSerializer, context={"request": request})


class MortuaryDashboardView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "records", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_ROLE_CODES

    def get(self, request):
        return api_success(dashboard_data(request, request.query_params), request=request)


class MortuaryAccessView(APIView):
    """Return the active grant's effective FR-MOR permissions for UI navigation."""

    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "records", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_ROLE_CODES
    audit_resource_type = "MortuaryAccess"

    def get(self, request):
        grant = getattr(request, "active_grant", None)
        permissions = []
        for permission in Permission.objects.filter(module_code="FR-MOR").order_by(
            "resource_code", "action"
        ):
            if has_scoped_permission(
                user=request.user,
                grant=grant,
                module_code=permission.module_code,
                resource_code=permission.resource_code,
                action=permission.action,
            ):
                permissions.append(
                    {"resource": permission.resource_code, "action": permission.action}
                )
        return api_success({"permissions": permissions}, request=request)


class MortuaryRecordCollectionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "records", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "records", PermissionAction.CREATE)],
    }
    allowed_role_codes_map = {"GET": MORTUARY_ROLE_CODES, "POST": MORTUARY_STAFF_ROLE_CODES}
    audit_resource_type = "MortuaryRecord"

    def get(self, request):
        params = request.query_params
        filters = {}
        for key in ("status", "identification_status", "case_status"):
            if params.get(key):
                filters[key] = params[key]
        qs = records_for_request(request).filter(**filters).order_by("-received_at")
        if params.get("search"):
            from django.db.models import Q

            term = params["search"].strip()
            qs = qs.filter(Q(mortuary_number__icontains=term) | Q(patient_name_snapshot__icontains=term) | Q(external_identity_name__icontains=term) | Q(identification_tag__icontains=term))
        if params.get("date_from"):
            qs = qs.filter(received_at__date__gte=params["date_from"])
        if params.get("date_to"):
            qs = qs.filter(received_at__date__lte=params["date_to"])
        serializer = MortuaryRecordSerializer
        return paginate_queryset(qs, request, serializer, context={"request": request})

    def post(self, request):
        serializer = MortuaryRecordCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = register_record(request, serializer.validated_data)
        except IntegrityError as exc:
            raise ValidationError({"identity": "Mortuary number or identification tag already exists."}) from exc
        return api_success(MortuaryRecordSerializer(record, context={"request": request}).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryRecordDetailView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "records", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_ROLE_CODES
    audit_resource_type = "MortuaryRecord"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        audit(request, action="mortuary.record_viewed", resource_type="MortuaryRecord", resource_id=record.id)
        return api_success(MortuaryRecordSerializer(record, context={"request": request}).data, request=request)


class MortuaryIdentificationView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "identification", PermissionAction.UPDATE)]
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES
    audit_resource_type = "MortuaryRecord"

    def post(self, request, record_id):
        record = get_record(request, record_id)
        status_value = request.data.get("identification_status")
        remarks = str(request.data.get("remarks", ""))
        updated = verify_identification(request, record, status=status_value, remarks=remarks)
        return api_success(MortuaryRecordSerializer(updated, context={"request": request}).data, request=request)


class MortuaryExternalDeathVerificationView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "death_verification", PermissionAction.APPROVE)]
    allowed_workspaces = ("facilities", "doctor")
    allowed_role_codes = ("R-03",)
    audit_resource_type = "MortuaryRecord"

    def post(self, request, record_id):
        serializer = ExternalDeathVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            record = get_record(request, record_id)
            record = MortuaryRecord.objects.select_for_update().get(pk=record.pk)
            if record.patient_id:
                raise ValidationError({"record": "Patient-linked clinical death verification is owned by MRD; this endpoint cannot amend it."})
            before = {
                "death_at": record.death_at.isoformat() if record.death_at else None,
                "death_location": record.death_location,
                "death_declaration_reference": record.death_declaration_reference,
                "declaring_professional_reference": record.declaring_professional_reference,
                "external_death_verification_status": record.external_death_verification_status,
            }
            record.death_at = serializer.validated_data["death_at"]
            record.death_location = serializer.validated_data.get("death_location", "").strip()
            record.death_declaration_reference = serializer.validated_data["death_declaration_reference"].strip()
            record.declaring_professional_reference = serializer.validated_data["declaring_professional_reference"].strip()
            record.external_death_verification_status = serializer.validated_data["verification_status"]
            record.external_death_verification_remarks = serializer.validated_data.get("remarks", "").strip()
            record.external_death_verified_by = request.user
            record.external_death_verified_at = timezone.now()
            record.save(update_fields=[
                "death_at", "death_location", "death_declaration_reference",
                "declaring_professional_reference", "external_death_verification_status",
                "external_death_verification_remarks", "external_death_verified_by",
                "external_death_verified_at", "updated_at",
            ])
            audit(
                request,
                action="mortuary.external_death_declaration_reviewed",
                resource_type="MortuaryRecord",
                resource_id=record.id,
                before=before,
                after={
                    "death_at": record.death_at.isoformat(),
                    "death_location": record.death_location,
                    "death_declaration_reference": record.death_declaration_reference,
                    "declaring_professional_reference": record.declaring_professional_reference,
                    "external_death_verification_status": record.external_death_verification_status,
                },
            )
        return api_success(MortuaryRecordSerializer(record, context={"request": request}).data, request=request)


class MortuaryCaseView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "restricted_case", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "restricted_case", PermissionAction.APPROVE)],
    }
    allowed_role_codes = MORTUARY_APPROVER_ROLE_CODES
    audit_resource_type = "MortuaryRecord"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        return api_success({"case_status": record.case_status, "case_reference": record.case_reference, "responsible_authority": record.responsible_authority, "restriction_details": record.restriction_details}, request=request)

    def post(self, request, record_id):
        record = get_record(request, record_id)
        decision = request.data.get("case_status")
        if decision not in ("cleared", "authority_hold", "awaiting_clearance", "restricted"):
            raise ValidationError({"case_status": "Unsupported restricted case status."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": "A reason is required for case status changes."})
        if decision == "cleared" and not record.documents.filter(document_type="authority_clearance", verification_status="verified").exists():
            raise ValidationError({"case_status": "A verified authority_clearance document is required."})
        before = {"case_status": record.case_status}
        record.case_status = decision
        record.restriction_details = reason
        record.save(update_fields=["case_status", "restriction_details", "updated_at"])
        audit(request, action="mortuary.restricted_case_decided", resource_type="MortuaryRecord", resource_id=record.id, before=before, after={"case_status": decision}, reason=reason)
        return api_success(MortuaryRecordSerializer(record, context={"request": request}).data, request=request)


class MortuaryStorageUnitsView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "storage_unit", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "storage_unit", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {"GET": MORTUARY_ROLE_CODES, "POST": ("R-01", "R-02", "R-13")}
    audit_resource_type = "StorageUnit"

    def get(self, request):
        qs = StorageUnit.objects.filter(hospital=hospital_for_request(request))
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("search"):
            qs = qs.filter(code__icontains=request.query_params["search"])
        return paginate_queryset(qs, request, StorageUnitSerializer, context={"request": request})

    def post(self, request):
        serializer = StorageUnitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = serializer.save(hospital=hospital_for_request(request), created_by=request.user)
        audit(request, action="mortuary.storage_unit_created", resource_type="StorageUnit", resource_id=unit.id, after={"code": unit.code, "capacity": unit.capacity})
        return api_success(StorageUnitSerializer(unit).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryStorageUnitStatusView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "storage_unit", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01", "R-02", "R-13")
    audit_resource_type = "StorageUnit"

    def post(self, request, unit_id):
        serializer = StorageUnitStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = StorageUnit.objects.filter(hospital=hospital_for_request(request), pk=unit_id).first()
        if unit is None:
            raise NotFound("Mortuary storage unit was not found.")
        before = {"status": unit.status}
        unit.status = serializer.validated_data["status"]
        unit.maintenance_notes = serializer.validated_data.get("maintenance_notes", unit.maintenance_notes)
        unit.save(update_fields=["status", "maintenance_notes", "updated_at"])
        audit(request, action="mortuary.storage_unit_status_changed", resource_type="StorageUnit", resource_id=unit.id, before=before, after={"status": unit.status})
        return api_success(StorageUnitSerializer(unit, context={"request": request}).data, request=request)


class MortuaryStorageAllocationView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "storage_allocation", PermissionAction.ALLOCATE)]
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES
    audit_resource_type = "StorageAllocation"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        qs = StorageAllocation.objects.filter(record=record).select_related("storage_unit", "allocated_by", "released_by")
        return paginate_queryset(qs, request, StorageAllocationSerializer, context={"request": request})

    def post(self, request, record_id):
        record = get_record(request, record_id)
        allocation = allocate_storage(request, record, storage_unit_id=request.data.get("storage_unit_id"))
        return api_success(StorageAllocationSerializer(allocation).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryInspectionCollectionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "inspection", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "inspection", PermissionAction.CREATE)],
    }
    allowed_role_codes = MORTUARY_ROLE_CODES
    audit_resource_type = "PreservationInspection"

    def get(self, request):
        qs = PreservationInspection.objects.filter(record__hospital=hospital_for_request(request)).select_related("record", "storage_unit", "inspected_by")
        if request.query_params.get("result"):
            qs = qs.filter(result=request.query_params["result"])
        if request.query_params.get("record_id"):
            qs = qs.filter(record_id=request.query_params["record_id"])
        return paginate_queryset(qs, request, PreservationInspectionSerializer, context={"request": request})

    def post(self, request):
        serializer = PreservationInspectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inspection = add_inspection(request, serializer.validated_data)
        return api_success(PreservationInspectionSerializer(inspection).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryBelongingsView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "belongings", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "belongings", PermissionAction.CREATE)],
        "PATCH": [("FR-MOR", "belongings", PermissionAction.UPDATE)],
    }
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES
    audit_resource_type = "PersonalBelonging"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        return paginate_queryset(record.belongings.all(), request, PersonalBelongingSerializer, context={"request": request})

    def post(self, request, record_id):
        record = get_record(request, record_id)
        serializer = PersonalBelongingSerializer(data={**request.data, "record": str(record.id)})
        serializer.is_valid(raise_exception=True)
        item = serializer.save(received_by=request.user)
        audit(request, action="mortuary.belonging_received", resource_type="PersonalBelonging", resource_id=item.id, after={"record_id": str(record.id), "quantity": item.quantity})
        return api_success(PersonalBelongingSerializer(item).data, request=request, status=status.HTTP_201_CREATED)

    def patch(self, request, record_id):
        record = get_record(request, record_id)
        item = record.belongings.filter(pk=request.data.get("belonging_id")).first()
        if item is None:
            raise NotFound("Belonging record was not found.")
        allowed = {"handed_to_name", "handover_reference", "handed_over_at", "witness_reference", "acknowledgement", "discrepancy", "remarks"}
        if "handed_over_at" in request.data and not request.data.get("handed_to_name", item.handed_to_name):
            raise ValidationError({"handed_to_name": "Recipient is required for handover."})
        before = {"handed_over_at": item.handed_over_at.isoformat() if item.handed_over_at else None}
        for key in allowed & set(request.data):
            setattr(item, key, request.data[key])
        item.save(update_fields=list(allowed & set(request.data)) + ["updated_at"])
        audit(request, action="mortuary.belonging_custody_updated", resource_type="PersonalBelonging", resource_id=item.id, before=before, after={"handed_over_at": item.handed_over_at.isoformat() if item.handed_over_at else None})
        return api_success(PersonalBelongingSerializer(item).data, request=request)


class MortuaryContactsView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "contact", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "contact", PermissionAction.CREATE)],
    }
    allowed_role_codes = ("R-01", "R-02", "R-04")
    audit_resource_type = "AuthorizedContact"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        return paginate_queryset(record.authorized_contacts.all(), request, AuthorizedContactSerializer, context={"request": request})

    def post(self, request, record_id):
        record = get_record(request, record_id)
        serializer = AuthorizedContactSerializer(data={**request.data, "record": str(record.id)})
        serializer.is_valid(raise_exception=True)
        contact = serializer.save()
        audit(request, action="mortuary.contact_registered", resource_type="AuthorizedContact", resource_id=contact.id, after={"record_id": str(record.id), "authorization_status": contact.authorization_status})
        return api_success(AuthorizedContactSerializer(contact).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryContactDecisionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "contact", PermissionAction.APPROVE)]
    allowed_role_codes = MORTUARY_APPROVER_ROLE_CODES
    audit_resource_type = "AuthorizedContact"

    def post(self, request, contact_id):
        serializer = ContactDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contact = AuthorizedContact.objects.filter(record__hospital=hospital_for_request(request), pk=contact_id).first()
        if contact is None:
            raise NotFound("Mortuary contact was not found.")
        before = {"authorization_status": contact.authorization_status}
        contact.authorization_status = serializer.validated_data["authorization_status"]
        contact.remarks = serializer.validated_data.get("remarks", contact.remarks)
        contact.verified_at = timezone.now()
        contact.verified_by = request.user
        contact.save(update_fields=["authorization_status", "remarks", "verified_at", "verified_by", "updated_at"])
        audit(request, action="mortuary.contact_authorization_decided", resource_type="AuthorizedContact", resource_id=contact.id, before=before, after={"authorization_status": contact.authorization_status})
        return api_success(AuthorizedContactSerializer(contact).data, request=request)


class MortuaryDocumentsView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "document", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "document", PermissionAction.CREATE)],
    }
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES
    audit_resource_type = "MortuaryDocumentReference"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        return paginate_queryset(record.documents.all(), request, MortuaryDocumentReferenceSerializer, context={"request": request})

    def post(self, request, record_id):
        record = get_record(request, record_id)
        serializer = MortuaryDocumentReferenceSerializer(data={**request.data, "record": str(record.id)})
        serializer.is_valid(raise_exception=True)
        document = serializer.save(created_by=request.user)
        audit(request, action="mortuary.document_referenced", resource_type="MortuaryDocumentReference", resource_id=document.id, after={"record_id": str(record.id), "document_type": document.document_type})
        return api_success(MortuaryDocumentReferenceSerializer(document).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryDocumentUploadUnavailableView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "document", PermissionAction.CREATE)]
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES

    def post(self, request, record_id):
        record = get_record(request, record_id)
        audit(
            request,
            action="mortuary.document_upload_blocked",
            resource_type="MortuaryRecord",
            resource_id=record.id,
            after={"reason": "document_service_unavailable"},
        )
        return Response({"error": {"code": "DOCUMENT_SERVICE_UNAVAILABLE", "message": "Secure document upload is unavailable until the hospital DocumentFile service is integrated.", "details": None, "request_id": getattr(request, "request_id", None), "retryable": True, "field_errors": None}}, status=424)


class MortuaryDocumentDecisionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "document", PermissionAction.UPDATE)]
    allowed_role_codes = MORTUARY_APPROVER_ROLE_CODES
    audit_resource_type = "MortuaryDocumentReference"

    def post(self, request, document_id):
        serializer = DocumentDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        document = MortuaryDocumentReference.objects.filter(record__hospital=hospital_for_request(request), pk=document_id).first()
        if document is None:
            raise NotFound("Mortuary document reference was not found.")
        before = {"verification_status": document.verification_status}
        document.verification_status = serializer.validated_data["verification_status"]
        document.remarks = serializer.validated_data.get("remarks", document.remarks)
        document.verified_by = request.user
        document.verified_at = timezone.now()
        document.save(update_fields=["verification_status", "remarks", "verified_by", "verified_at", "updated_at"])
        audit(request, action="mortuary.document_verification_decided", resource_type="MortuaryDocumentReference", resource_id=document.id, before=before, after={"verification_status": document.verification_status})
        return api_success(MortuaryDocumentReferenceSerializer(document).data, request=request)


class MortuaryReleaseRequestCollectionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "release", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "release", PermissionAction.CREATE)],
    }
    allowed_role_codes_map = {"GET": MORTUARY_ROLE_CODES, "POST": MORTUARY_STAFF_ROLE_CODES}
    audit_resource_type = "ReleaseRequest"

    def get(self, request, record_id=None):
        qs = ReleaseRequest.objects.filter(record__hospital=hospital_for_request(request)).select_related("record", "recipient_contact", "requested_by", "decided_by", "released_by")
        if record_id is not None:
            record = get_record(request, record_id)
            qs = qs.filter(record=record)
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        return paginate_queryset(qs, request, ReleaseRequestSerializer, context={"request": request})

    def post(self, request, record_id):
        record = get_record(request, record_id)
        serializer = ReleaseRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contact = record.authorized_contacts.filter(pk=serializer.validated_data["recipient_contact_id"]).first()
        if contact is None:
            raise ValidationError({"recipient_contact_id": "Recipient contact must be registered for this mortuary record."})
        release_request = ReleaseRequest.objects.create(record=record, recipient_contact=contact, recipient_identity_reference=serializer.validated_data.get("recipient_identity_reference", ""), requested_at=timezone.now(), requested_by=request.user)
        audit(request, action="mortuary.release_requested", resource_type="ReleaseRequest", resource_id=release_request.id, after={"record_id": str(record.id), "status": release_request.status})
        return api_success(ReleaseRequestSerializer(release_request, context={"request": request}).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryReleaseRequestListView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "release", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_ROLE_CODES
    audit_resource_type = "ReleaseRequest"

    def get(self, request):
        qs = ReleaseRequest.objects.filter(
            record__hospital=hospital_for_request(request)
        ).select_related("record", "recipient_contact", "requested_by", "decided_by", "released_by")
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        return paginate_queryset(qs, request, ReleaseRequestSerializer, context={"request": request})


class MortuaryReleaseDecisionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "release", PermissionAction.APPROVE)]
    allowed_role_codes = MORTUARY_APPROVER_ROLE_CODES
    audit_resource_type = "ReleaseRequest"

    def post(self, request, release_request_id):
        serializer = ReleaseDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        release_request = ReleaseRequest.objects.filter(record__hospital=hospital_for_request(request), pk=release_request_id).first()
        if release_request is None:
            raise NotFound("Release request was not found.")
        decided = decide_release_request(request, release_request, decision=serializer.validated_data["decision"], reason=serializer.validated_data.get("reason", ""))
        return api_success(ReleaseRequestSerializer(decided, context={"request": request}).data, request=request)


class MortuaryReleaseHandoverView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "release", PermissionAction.RELEASE)]
    allowed_role_codes = MORTUARY_HANDOVER_ROLE_CODES
    audit_resource_type = "ReleaseRequest"

    def post(self, request, release_request_id):
        serializer = ReleaseHandoverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        release_request = ReleaseRequest.objects.filter(record__hospital=hospital_for_request(request), pk=release_request_id).first()
        if release_request is None:
            raise NotFound("Release request was not found.")
        completed = complete_release(request, release_request, witness_reference=serializer.validated_data.get("witness_reference", ""), acknowledgement=serializer.validated_data["acknowledgement"])
        return api_success(ReleaseRequestSerializer(completed, context={"request": request}).data, request=request)


class MortuaryTransferCollectionView(APIView):
    permission_classes = [MortuaryPortalPermission]
    permission_map = {
        "GET": [("FR-MOR", "transfer", PermissionAction.VIEW)],
        "POST": [("FR-MOR", "transfer", PermissionAction.CREATE)],
    }
    allowed_role_codes_map = {"GET": MORTUARY_ROLE_CODES, "POST": MORTUARY_STAFF_ROLE_CODES}
    audit_resource_type = "MortuaryTransfer"

    def get(self, request, record_id):
        record = get_record(request, record_id)
        return paginate_queryset(record.transfers.all(), request, MortuaryTransferSerializer)

    def post(self, request, record_id):
        record = get_record(request, record_id)
        serializer = MortuaryTransferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        transfer = serializer.save(record=record, transfer_reference=f"MTR-{uuid.uuid4().hex[:10].upper()}", responsible_staff=request.user)
        audit(request, action="mortuary.transfer_requested", resource_type="MortuaryTransfer", resource_id=transfer.id, after={"record_id": str(record.id), "destination": transfer.destination})
        return api_success(MortuaryTransferSerializer(transfer).data, request=request, status=status.HTTP_201_CREATED)


class MortuaryTransferCompleteView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "transfer", PermissionAction.TRANSFER)]
    allowed_role_codes = MORTUARY_STAFF_ROLE_CODES
    audit_resource_type = "MortuaryTransfer"

    def post(self, request, transfer_id):
        serializer = TransferCompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        transfer = MortuaryTransfer.objects.filter(record__hospital=hospital_for_request(request), pk=transfer_id).first()
        if transfer is None:
            raise NotFound("Mortuary transfer was not found.")
        completed = complete_transfer(request, transfer, acknowledgement=serializer.validated_data["handover_acknowledgement"], receiving_authority=serializer.validated_data.get("receiving_authority", ""))
        return api_success(MortuaryTransferSerializer(completed).data, request=request)


class MortuaryDisposalView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "disposal", PermissionAction.RELEASE)]
    allowed_role_codes = MORTUARY_APPROVER_ROLE_CODES
    audit_resource_type = "MortuaryRecord"

    def post(self, request, record_id):
        serializer = DisposalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = get_record(request, record_id)
        disposed = complete_disposal(request, record, **serializer.validated_data)
        return api_success(MortuaryRecordSerializer(disposed, context={"request": request}).data, request=request)


class MortuaryReportsView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "reports", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_ROLE_CODES

    def get(self, request):
        qs = records_for_request(request)
        if request.query_params.get("date_from"):
            qs = qs.filter(received_at__date__gte=request.query_params["date_from"])
        if request.query_params.get("date_to"):
            qs = qs.filter(received_at__date__lte=request.query_params["date_to"])
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("report") == "occupancy":
            qs = qs.filter(status="in_storage")
        if request.query_params.get("format") == "csv":
            values = qs.order_by("-received_at").values_list("mortuary_number", "patient_name_snapshot", "external_identity_name", "identification_tag", "status", "identification_status", "received_at")
            return report_response(request, values, columns=["Mortuary number", "Patient name", "External identity", "Identification tag", "Status", "Identification status", "Received at"], filename="mortuary-register.csv")
        return paginate_queryset(qs.order_by("-received_at"), request, MortuaryRecordSerializer, context={"request": request})


class MortuaryAuditView(APIView):
    permission_classes = [MortuaryPortalPermission]
    required_permissions = [("FR-MOR", "audit", PermissionAction.VIEW)]
    allowed_role_codes = MORTUARY_AUDIT_ROLE_CODES
    audit_resource_type = "AuditEvent"

    def get(self, request):
        from apps.audit.serializers import AuditEventReadSerializer

        return paginate_queryset(audit_queryset(request), request, AuditEventReadSerializer, context={"request": request})


def _apply_schema(view, **methods):
    extend_schema_view(
        **{method: extend_schema(**schema) for method, schema in methods.items()}
    )(view)


_apply_schema(
    MortuaryPatientLookupView,
    get={"responses": MortuaryPatientLookupSerializer(many=True)},
)
_apply_schema(MortuaryDashboardView, get={"responses": OpenApiTypes.OBJECT})
_apply_schema(MortuaryAccessView, get={"responses": OpenApiTypes.OBJECT})
_apply_schema(
    MortuaryRecordCollectionView,
    get={"operation_id": "mortuary_records_list", "responses": MortuaryRecordSerializer(many=True)},
    post={"operation_id": "mortuary_records_create", "request": MortuaryRecordCreateSerializer, "responses": {201: MortuaryRecordSerializer}},
)
_apply_schema(MortuaryRecordDetailView, get={"operation_id": "mortuary_record_retrieve", "responses": MortuaryRecordSerializer})
_apply_schema(MortuaryIdentificationView, post={"request": OpenApiTypes.OBJECT, "responses": MortuaryRecordSerializer})
_apply_schema(MortuaryExternalDeathVerificationView, post={"request": ExternalDeathVerificationSerializer, "responses": MortuaryRecordSerializer})
_apply_schema(
    MortuaryCaseView,
    get={"responses": OpenApiTypes.OBJECT},
    post={"request": OpenApiTypes.OBJECT, "responses": MortuaryRecordSerializer},
)
_apply_schema(
    MortuaryStorageUnitsView,
    get={"responses": StorageUnitSerializer(many=True)},
    post={"request": StorageUnitSerializer, "responses": StorageUnitSerializer},
)
_apply_schema(MortuaryStorageUnitStatusView, post={"request": StorageUnitStatusSerializer, "responses": StorageUnitSerializer})
_apply_schema(
    MortuaryStorageAllocationView,
    get={"responses": StorageAllocationSerializer(many=True)},
    post={"request": StorageAllocationSerializer, "responses": StorageAllocationSerializer},
)
_apply_schema(
    MortuaryInspectionCollectionView,
    get={"responses": PreservationInspectionSerializer(many=True)},
    post={"request": PreservationInspectionSerializer, "responses": PreservationInspectionSerializer},
)
_apply_schema(
    MortuaryBelongingsView,
    get={"responses": PersonalBelongingSerializer(many=True)},
    post={"request": PersonalBelongingSerializer, "responses": PersonalBelongingSerializer},
    patch={"request": PersonalBelongingSerializer, "responses": PersonalBelongingSerializer},
)
_apply_schema(
    MortuaryContactsView,
    get={"responses": AuthorizedContactSerializer(many=True)},
    post={"request": AuthorizedContactSerializer, "responses": AuthorizedContactSerializer},
)
_apply_schema(MortuaryContactDecisionView, post={"request": ContactDecisionSerializer, "responses": AuthorizedContactSerializer})
_apply_schema(
    MortuaryDocumentsView,
    get={"responses": MortuaryDocumentReferenceSerializer(many=True)},
    post={"request": MortuaryDocumentReferenceSerializer, "responses": MortuaryDocumentReferenceSerializer},
)
_apply_schema(MortuaryDocumentUploadUnavailableView, post={"request": OpenApiTypes.OBJECT, "responses": OpenApiTypes.OBJECT})
_apply_schema(MortuaryDocumentDecisionView, post={"request": DocumentDecisionSerializer, "responses": MortuaryDocumentReferenceSerializer})
_apply_schema(
    MortuaryReleaseRequestCollectionView,
    get={"operation_id": "mortuary_record_release_requests_list", "responses": ReleaseRequestSerializer(many=True)},
    post={"operation_id": "mortuary_record_release_request_create", "request": ReleaseRequestCreateSerializer, "responses": {201: ReleaseRequestSerializer}},
)
_apply_schema(MortuaryReleaseRequestListView, get={"operation_id": "mortuary_release_requests_list", "responses": ReleaseRequestSerializer(many=True)})
_apply_schema(MortuaryReleaseDecisionView, post={"request": ReleaseDecisionSerializer, "responses": ReleaseRequestSerializer})
_apply_schema(MortuaryReleaseHandoverView, post={"request": ReleaseHandoverSerializer, "responses": ReleaseRequestSerializer})
_apply_schema(
    MortuaryTransferCollectionView,
    get={"responses": MortuaryTransferSerializer(many=True)},
    post={"request": MortuaryTransferCreateSerializer, "responses": {201: MortuaryTransferSerializer}},
)
_apply_schema(MortuaryTransferCompleteView, post={"request": TransferCompleteSerializer, "responses": MortuaryTransferSerializer})
_apply_schema(MortuaryDisposalView, post={"request": DisposalSerializer, "responses": MortuaryRecordSerializer})
_apply_schema(MortuaryReportsView, get={"responses": OpenApiTypes.OBJECT})
_apply_schema(MortuaryAuditView, get={"responses": OpenApiTypes.OBJECT})
