from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .permissions import (
    INS_CONFIG_ROLES,
    INS_CONFIG_WORKSPACES,
    INS_FINANCE_REVIEW_WORKSPACES,
    INS_FINANCE_ROLES,
    INS_READ_ROLES,
    INS_READ_WORKSPACES,
    INS_STAFF_WRITE_ROLES,
    INS_STAFF_WRITE_WORKSPACES,
    InsurancePortalPermission,
)
from .serializers import (
    InsuranceClaimCreateSerializer,
    InsuranceClaimDocumentCreateSerializer,
    InsuranceClaimDocumentSerializer,
    InsuranceClaimResubmitSerializer,
    InsuranceClaimReviewSerializer,
    InsuranceClaimSerializer,
    InsuranceClaimSettleSerializer,
    InsuranceClaimSubmitSerializer,
    InsuranceCopayCollectSerializer,
    InsuranceCopayTraceSerializer,
    InsuranceEligibilityCreateSerializer,
    InsuranceEligibilitySerializer,
    InsuranceEnumSchemaCoverageSerializer,
    InsurancePreAuthCreateSerializer,
    InsurancePreAuthDecideSerializer,
    InsurancePreAuthSerializer,
    InsuranceSettlementSerializer,
    InsurerMasterSerializer,
    InsurerUpsertSerializer,
    PatientInsurancePolicyCreateSerializer,
    PatientInsurancePolicySerializer,
    PatientInsurancePolicyUpdateSerializer,
    TpaMasterSerializer,
    TpaUpsertSerializer,
)
from .services import (
    attach_claim_document,
    collect_claim_copay,
    create_eligibility_record,
    create_insurance_claim,
    create_patient_policy,
    create_preauth,
    decide_preauth,
    get_claim_detail,
    list_claims_queryset,
    list_eligibilities_queryset,
    list_insurer_receivables_report,
    list_insurers_queryset,
    list_patient_policies_queryset,
    list_preauths_queryset,
    list_tpas_queryset,
    reconcile_claim_against_invoice,
    resubmit_insurance_claim,
    review_insurance_claim,
    settle_insurance_claim,
    submit_insurance_claim,
    submit_preauth,
    update_patient_policy,
    upsert_insurer,
    upsert_tpa,
    verify_eligibility_external_fail_closed,
)


class InsurerCollectionView(APIView):
    """List or configure approved Insurer masters (FR-INS)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsurerMaster"
    permission_map = {
        "GET": [("FR-INS", "insurer_master", PermissionAction.VIEW)],
        "POST": [("FR-INS", "insurer_master", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_CONFIG_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_CONFIG_ROLES,
    }

    @extend_schema(
        summary="List Insurer masters (FR-INS)",
        parameters=[
            OpenApiParameter(name="is_active", required=False, type=bool),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: InsurerMasterSerializer(many=True), 403: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(list_insurers_queryset(request), request, InsurerMasterSerializer)

    @extend_schema(
        summary="Create or update Insurer master (FR-INS)",
        request=InsurerUpsertSerializer,
        responses={
            200: InsurerMasterSerializer,
            201: InsurerMasterSerializer,
            400: dict,
            403: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = InsurerUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, existing_or_replay = upsert_insurer(request, ser.validated_data)
        return api_success(
            InsurerMasterSerializer(obj).data,
            request=request,
            status=200 if existing_or_replay else 201,
        )


class TpaCollectionView(APIView):
    """List or configure Third-Party Administrator (TPA) masters (FR-INS)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "TpaMaster"
    permission_map = {
        "GET": [("FR-INS", "tpa_master", PermissionAction.VIEW)],
        "POST": [("FR-INS", "tpa_master", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_CONFIG_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_CONFIG_ROLES,
    }

    @extend_schema(
        summary="List TPA masters (FR-INS)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: TpaMasterSerializer(many=True), 403: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(list_tpas_queryset(request), request, TpaMasterSerializer)

    @extend_schema(
        summary="Create or update TPA master (FR-INS)",
        request=TpaUpsertSerializer,
        responses={200: TpaMasterSerializer, 201: TpaMasterSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = TpaUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, existing_or_replay = upsert_tpa(request, ser.validated_data)
        return api_success(
            TpaMasterSerializer(obj).data,
            request=request,
            status=200 if existing_or_replay else 201,
        )


class PatientPolicyCollectionView(APIView):
    """List or register patient insurance policies & validity periods."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "PatientInsurancePolicy"
    permission_map = {
        "GET": [("FR-INS", "policy", PermissionAction.VIEW)],
        "POST": [("FR-INS", "policy", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List patient insurance policies (FR-INS)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: PatientInsurancePolicySerializer(many=True), 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(
            list_patient_policies_queryset(request), request, PatientInsurancePolicySerializer
        )

    @extend_schema(
        summary="Register patient insurance policy & validity dates (FR-INS)",
        request=PatientInsurancePolicyCreateSerializer,
        responses={
            200: PatientInsurancePolicySerializer,
            201: PatientInsurancePolicySerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = PatientInsurancePolicyCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_patient_policy(request, ser.validated_data)
        return api_success(
            PatientInsurancePolicySerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class PatientPolicyDetailView(APIView):
    """Update validity or cashless status of an existing patient policy."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "PatientInsurancePolicy"
    required_permissions = [("FR-INS", "policy", PermissionAction.UPDATE)]
    allowed_workspaces = INS_STAFF_WRITE_WORKSPACES
    allowed_role_codes = INS_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Update patient insurance policy details (FR-INS)",
        request=PatientInsurancePolicyUpdateSerializer,
        responses={200: PatientInsurancePolicySerializer, 400: dict, 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def patch(self, request, policy_id: str):
        ser = PatientInsurancePolicyUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = update_patient_policy(request, policy_id, ser.validated_data)
        return api_success(PatientInsurancePolicySerializer(obj).data, request=request)


class EligibilityCollectionView(APIView):
    """List or record documented insurance eligibility checks (never falsifying approval)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceEligibilityRecord"
    permission_map = {
        "GET": [("FR-INS", "eligibility", PermissionAction.VIEW)],
        "POST": [("FR-INS", "eligibility", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List documented policy eligibility checks (FR-INS)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: InsuranceEligibilitySerializer(many=True), 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(
            list_eligibilities_queryset(request), request, InsuranceEligibilitySerializer
        )

    @extend_schema(
        summary="Document manual/staff eligibility sighting (external API fails closed 424)",
        request=InsuranceEligibilityCreateSerializer,
        responses={
            200: InsuranceEligibilitySerializer,
            201: InsuranceEligibilitySerializer,
            400: dict,
            403: dict,
            404: dict,
            424: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = InsuranceEligibilityCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_eligibility_record(request, ser.validated_data)
        return api_success(
            InsuranceEligibilitySerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class EligibilityExternalVerifyView(APIView):
    """Fail-closed external payer eligibility verification endpoint."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceEligibilityRecord"
    required_permissions = [("FR-INS", "eligibility", PermissionAction.APPROVE)]
    allowed_workspaces = INS_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = INS_FINANCE_ROLES

    @extend_schema(
        summary="Verify policy eligibility with external insurer API (fails closed 424)",
        request=None,
        responses={200: dict, 403: dict, 404: dict, 424: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request, eligibility_id: str):
        result = verify_eligibility_external_fail_closed(request, eligibility_id)
        return api_success(result, request=request)


class PreAuthCollectionView(APIView):
    """List or draft cashless / reimbursement pre-authorization requests."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsurancePreAuthorization"
    permission_map = {
        "GET": [("FR-INS", "preauth", PermissionAction.VIEW)],
        "POST": [("FR-INS", "preauth", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List pre-authorizations (FR-INS)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: InsurancePreAuthSerializer(many=True), 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(
            list_preauths_queryset(request), request, InsurancePreAuthSerializer
        )

    @extend_schema(
        summary="Create cashless/reimbursement pre-authorization draft (FR-INS)",
        request=InsurancePreAuthCreateSerializer,
        responses={
            200: InsurancePreAuthSerializer,
            201: InsurancePreAuthSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = InsurancePreAuthCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_preauth(request, ser.validated_data)
        return api_success(
            InsurancePreAuthSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class PreAuthSubmitView(APIView):
    """Submit a pre-authorization request and sync IPD admission preauth status."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsurancePreAuthorization"
    required_permissions = [("FR-INS", "preauth", PermissionAction.UPDATE)]
    allowed_workspaces = INS_STAFF_WRITE_WORKSPACES
    allowed_role_codes = INS_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Submit pre-authorization request to insurer/TPA tracking (FR-INS)",
        request=None,
        responses={200: InsurancePreAuthSerializer, 403: dict, 404: dict, 409: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request, preauth_id: str):
        if request.data.get("dispatch") is True:
            from .services import dispatch_preauth

            return api_success(dispatch_preauth(request, preauth_id), request=request)
        obj = submit_preauth(request, preauth_id)
        return api_success(InsurancePreAuthSerializer(obj).data, request=request)


class PreAuthDecideView(APIView):
    """Record insurer/TPA pre-authorization approval, partial approval, query, or rejection."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsurancePreAuthorization"
    required_permissions = [("FR-INS", "preauth", PermissionAction.APPROVE)]
    allowed_workspaces = INS_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = INS_FINANCE_ROLES

    @extend_schema(
        summary="Record pre-authorization decision & approved cashless limit (FR-INS)",
        request=InsurancePreAuthDecideSerializer,
        responses={200: InsurancePreAuthSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request, preauth_id: str):
        ser = InsurancePreAuthDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = decide_preauth(request, preauth_id, ser.validated_data)
        return api_success(InsurancePreAuthSerializer(obj).data, request=request)


class ClaimCollectionView(APIView):
    """List or create insurance claims tied 1:1 to finalized invoices."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    permission_map = {
        "GET": [("FR-INS", "claim", PermissionAction.VIEW)],
        "POST": [("FR-INS", "claim", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": INS_READ_WORKSPACES,
        "POST": INS_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": INS_READ_ROLES,
        "POST": INS_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List insurance claims (FR-INS)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="insurer_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: InsuranceClaimSerializer(many=True), 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return paginate_queryset(list_claims_queryset(request), request, InsuranceClaimSerializer)

    @extend_schema(
        summary="Create insurance claim anchored to canonical Patient, Policy & Invoice (FR-INS)",
        request=InsuranceClaimCreateSerializer,
        responses={
            200: InsuranceClaimSerializer,
            201: InsuranceClaimSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request):
        ser = InsuranceClaimCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_insurance_claim(request, ser.validated_data)
        return api_success(
            InsuranceClaimSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class ClaimDetailView(APIView):
    """Retrieve a single insurance claim with documents, immutable history, copays & settlement."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "claim", PermissionAction.VIEW)]
    allowed_workspaces = INS_READ_WORKSPACES
    allowed_role_codes = INS_READ_ROLES

    @extend_schema(
        summary="Get insurance claim detail & full immutable history (FR-INS)",
        responses={200: InsuranceClaimSerializer, 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request, claim_id: str):
        obj = get_claim_detail(request, claim_id)
        return api_success(InsuranceClaimSerializer(obj).data, request=request)


class ClaimDocumentAttachView(APIView):
    """Attach supporting claim documentation (EMR/MRD references; DocumentFile fail-closed)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaimDocument"
    required_permissions = [("FR-INS", "claim_document", PermissionAction.CREATE)]
    allowed_workspaces = INS_STAFF_WRITE_WORKSPACES
    allowed_role_codes = INS_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Attach claim document metadata or EMR/MRD reference (FR-INS)",
        request=InsuranceClaimDocumentCreateSerializer,
        responses={
            200: InsuranceClaimDocumentSerializer,
            201: InsuranceClaimDocumentSerializer,
            400: dict,
            403: dict,
            404: dict,
            424: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceClaimDocumentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        doc, replayed = attach_claim_document(request, claim_id, ser.validated_data)
        return api_success(
            InsuranceClaimDocumentSerializer(doc).data,
            request=request,
            status=200 if replayed else 201,
        )


class ClaimSubmitView(APIView):
    """Submit a documented insurance claim."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "claim", PermissionAction.UPDATE)]
    allowed_workspaces = INS_STAFF_WRITE_WORKSPACES
    allowed_role_codes = INS_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Submit claim after verifying policy validity & supporting documents (FR-INS)",
        request=InsuranceClaimSubmitSerializer,
        responses={200: InsuranceClaimSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceClaimSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = submit_insurance_claim(request, claim_id, ser.validated_data)
        return api_success(InsuranceClaimSerializer(obj).data, request=request)


class ClaimReviewView(APIView):
    """Record insurer review, query, approval (enforcing cashless limits), or rejection."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "claim", PermissionAction.APPROVE)]
    allowed_workspaces = INS_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = INS_FINANCE_ROLES

    @extend_schema(
        summary="Record insurer/TPA claim review, approved amount, co-pay & rejection (FR-INS)",
        request=InsuranceClaimReviewSerializer,
        responses={
            200: InsuranceClaimSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceClaimReviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = review_insurance_claim(request, claim_id, ser.validated_data)
        return api_success(InsuranceClaimSerializer(obj).data, request=request)


class ClaimResubmitView(APIView):
    """Resubmit a rejected or query-raised claim preserving audit history."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "claim", PermissionAction.UPDATE)]
    allowed_workspaces = INS_STAFF_WRITE_WORKSPACES
    allowed_role_codes = INS_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Resubmit rejected/queried claim (FR-INS)",
        request=InsuranceClaimResubmitSerializer,
        responses={200: InsuranceClaimSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceClaimResubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = resubmit_insurance_claim(request, claim_id, ser.validated_data)
        return api_success(InsuranceClaimSerializer(obj).data, request=request)


class ClaimCopayCollectView(APIView):
    """Collect patient co-payment directly via canonical FR-PAY record_payment service."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "copay", PermissionAction.CREATE)]
    allowed_workspaces = INS_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = ("R-01", "R-05", "R-10", "R-11")

    @extend_schema(
        summary="Collect patient co-payment through FR-PAY against canonical Invoice (FR-INS / FR-PAY)",
        request=InsuranceCopayCollectSerializer,
        responses={
            200: InsuranceCopayTraceSerializer,
            201: InsuranceCopayTraceSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceCopayCollectSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        trace, replayed = collect_claim_copay(request, claim_id, ser.validated_data)
        return api_success(
            InsuranceCopayTraceSerializer(trace).data,
            request=request,
            status=200 if replayed else 201,
        )


class ClaimSettleView(APIView):
    """Atomically settle an approved claim once & emit FIN/BIL outbox contracts."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceSettlement"
    required_permissions = [("FR-INS", "settlement", PermissionAction.APPROVE)]
    allowed_workspaces = INS_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = INS_FINANCE_ROLES

    @extend_schema(
        summary="Settle approved insurance claim once & emit BIL/FIN outbox events (FR-INS)",
        request=InsuranceClaimSettleSerializer,
        responses={
            200: InsuranceSettlementSerializer,
            201: InsuranceSettlementSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
            424: dict,
        },
        tags=["Insurance & TPA"],
    )
    def post(self, request, claim_id: str):
        ser = InsuranceClaimSettleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = settle_insurance_claim(request, claim_id, ser.validated_data)
        return api_success(
            InsuranceSettlementSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class ClaimDisputeView(ClaimSettleView):
    audit_resource_type = "InsuranceClaim"

    def post(self, request, claim_id):
        from rest_framework import serializers

        from .services import record_settlement_dispute

        class Evidence(serializers.Serializer):
            action = serializers.ChoiceField(choices=["opened", "updated", "closed"])
            reference = serializers.CharField(max_length=120)
            notes = serializers.CharField(max_length=500)

        form = Evidence(data=request.data)
        form.is_valid(raise_exception=True)
        return api_success(record_settlement_dispute(request, claim_id, form.validated_data), request=request)


class ClaimReconcileView(APIView):
    """Live INR invoice reconciliation view (claim vs invoice vs FR-PAY vs receivables)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "claim", PermissionAction.VIEW)]
    allowed_workspaces = INS_READ_WORKSPACES
    allowed_role_codes = INS_READ_ROLES

    @extend_schema(
        summary="Reconcile claim settlement, co-pay & receivables against canonical Invoice (FR-INS / FR-BIL)",
        responses={200: dict, 403: dict, 404: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request, claim_id: str):
        return api_success(reconcile_claim_against_invoice(request, claim_id), request=request)


class InsurerReceivablesView(APIView):
    """Insurer-wise open receivables and settled claims summary."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "report", PermissionAction.VIEW)]
    allowed_workspaces = INS_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-05", "R-10", "R-11", "R-15")

    @extend_schema(
        summary="Get insurer receivables & settlement summary report (FR-INS)",
        responses={200: dict, 403: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        return api_success(list_insurer_receivables_report(request), request=request)


class InsuranceSchemaMetaView(APIView):
    """Internal unused reference view keeping all OpenAPI enums deterministic."""

    permission_classes = [InsurancePortalPermission]
    required_permissions = [("FR-INS", "claim", PermissionAction.VIEW)]
    allowed_workspaces = INS_CONFIG_WORKSPACES
    allowed_role_codes = INS_CONFIG_ROLES

    @extend_schema(exclude=True, responses={200: InsuranceEnumSchemaCoverageSerializer})
    def get(self, request):
        return api_success({}, request=request)


class SettlementClearance(ClaimSettleView):
    def post(self, request, settlement_id):
        from apps.insurance.reversals import authorize

        return authorize(request, "FR-INS", settlement_id)


class InsuranceClaimsReportView(APIView):
    """Hospital-scoped insurance claims summary & status breakdown report (INS-014)."""

    permission_classes = [InsurancePortalPermission]
    audit_resource_type = "InsuranceClaim"
    required_permissions = [("FR-INS", "report", PermissionAction.VIEW)]
    allowed_workspaces = INS_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-05", "R-10", "R-11", "R-15")

    @extend_schema(
        summary="Get hospital-scoped insurance claims report (INS-014)",
        responses={200: dict, 403: dict},
        tags=["Insurance & TPA"],
    )
    def get(self, request):
        from decimal import Decimal

        from django.db.models import Count, DecimalField, Q, Sum
        from django.db.models.functions import Coalesce
        from rest_framework import serializers

        from apps.billing.access import request_hospital_id

        from .models import InsuranceClaim, PatientInsurancePolicy

        class ExpiryRange(serializers.Serializer):
            expiry_from = serializers.DateField(required=False)
            expiry_to = serializers.DateField(required=False)

        dates = ExpiryRange(data=request.query_params)
        dates.is_valid(raise_exception=True)
        start = dates.validated_data.get("expiry_from")
        end = dates.validated_data.get("expiry_to")
        if bool(start) != bool(end) or (start and start > end):
            raise serializers.ValidationError({"expiry_to": "Provide a complete, ordered expiry range."})
        hospital_id = request_hospital_id(request)
        qs = InsuranceClaim.objects.filter(
            hospital_id=hospital_id, insurer__hospital_id=hospital_id, patient__hospital_id=hospital_id,
        ).filter(Q(tpa__isnull=True) | Q(tpa__hospital_id=hospital_id))
        out_field = DecimalField(max_digits=14, decimal_places=2)
        zero = Decimal("0.00")
        totals = qs.aggregate(
            total_claims=Count("id"),
            claimed_amount=Coalesce(Sum("claimed_amount"), zero, output_field=out_field),
            approved_amount=Coalesce(Sum("approved_amount"), zero, output_field=out_field),
            settled_amount=Coalesce(Sum("settled_amount"), zero, output_field=out_field),
            receivable_amount=Coalesce(Sum("receivable_amount"), zero, output_field=out_field),
        )
        from collections import Counter

        from .contracts import report_balances

        approved = list(qs.filter(status="approved").only(
            "pk", "receivable_amount", "invoice_id", "hospital_id", "version", "insurer_id", "tpa_id", "status"
        ))
        balances = report_balances(approved)
        adjustments = {"insurer": Counter(), "tpa": Counter(), "status": Counter()}
        for claim in approved:
            delta = balances[claim.pk] - claim.receivable_amount
            totals["receivable_amount"] += delta
            adjustments["insurer"][claim.insurer_id] += delta
            adjustments["tpa"][claim.tpa_id] += delta
            adjustments["status"][claim.status] += delta

        def payer_totals(field):
            groups = qs.values(field + "_id", field + "__name").annotate(
                claims=Count("pk"), claimed=Sum("claimed_amount"), received=Sum("settled_amount"),
                outstanding=Sum("receivable_amount"), deductions=Sum("disallowed_amount"),
            ).order_by(field + "__name", field + "_id")
            return [
                {
                    "id": row[field + "_id"], "name": row[field + "__name"] or "No TPA",
                    "count": row["claims"], "claimed": str(row["claimed"]),
                    "settled": str(row["received"]), "outstanding": str(row["outstanding"] + adjustments[field][row[field + "_id"]]),
                    "disallowed": str(row["deductions"]),
                }
                for row in groups
            ]

        expiries = None
        if start:
            expiries = list(PatientInsurancePolicy.objects.filter(
                hospital_id=hospital_id, insurer__hospital_id=hospital_id,
                patient__hospital_id=hospital_id, valid_to__range=(start, end),
            ).values("valid_to", "status").annotate(count=Count("pk")).order_by("valid_to", "status"))

        by_status = [
            {
                "status": r["status"],
                "count": int(r["c"]),
                "claimed_amount": str(Decimal(r["claimed"]).quantize(Decimal("0.01"))),
                "receivable_amount": str((Decimal(r["receivable"]) + adjustments["status"][r["status"]]).quantize(Decimal("0.01"))),
            }
            for r in qs.values("status")
            .annotate(
                c=Count("id"),
                claimed=Coalesce(Sum("claimed_amount"), zero, output_field=out_field),
                receivable=Coalesce(Sum("receivable_amount"), zero, output_field=out_field),
            )
            .order_by("status")
        ]
        return api_success(
            {
                "hospital_id": str(hospital_id),
                "total_claims": int(totals["total_claims"]),
                "claimed_amount": str(Decimal(totals["claimed_amount"]).quantize(Decimal("0.01"))),
                "approved_amount": str(Decimal(totals["approved_amount"]).quantize(Decimal("0.01"))),
                "settled_amount": str(Decimal(totals["settled_amount"]).quantize(Decimal("0.01"))),
                "receivable_amount": str(Decimal(totals["receivable_amount"]).quantize(Decimal("0.01"))),
                "by_status": by_status,
                "by_insurer": payer_totals("insurer"),
                "by_tpa": payer_totals("tpa"),
                "policy_expiries": expiries,
                "insurer_receivables": list_insurer_receivables_report(request),
            },
            request=request,
        )
