from drf_spectacular.utils import extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .permissions import (
    GOV_CONFIG_ROLES,
    GOV_CONFIG_WORKSPACES,
    GOV_FINANCE_REVIEW_WORKSPACES,
    GOV_FINANCE_ROLES,
    GOV_READ_ROLES,
    GOV_READ_WORKSPACES,
    GOV_STAFF_WRITE_ROLES,
    GOV_STAFF_WRITE_WORKSPACES,
    GovSchemePortalPermission,
)
from .serializers import (
    GovBeneficiaryCreateSerializer,
    GovBeneficiaryReviewSerializer,
    GovBeneficiarySerializer,
    GovClaimDocumentCreateSerializer,
    GovClaimDocumentSerializer,
    GovContributionCollectSerializer,
    GovPatientContributionTraceSerializer,
    GovSchemeAuthCreateSerializer,
    GovSchemeAuthDecideSerializer,
    GovSchemeAuthSerializer,
    GovSchemeClaimCreateSerializer,
    GovSchemeClaimResubmitSerializer,
    GovSchemeClaimReviewSerializer,
    GovSchemeClaimSerializer,
    GovSchemeClaimSettleSerializer,
    GovSchemeClaimSubmitSerializer,
    GovSchemeRuleSerializer,
    GovSchemeRuleUpsertSerializer,
    GovSchemeSettlementSerializer,
    GovTreatmentPackageSerializer,
    GovTreatmentPackageUpsertSerializer,
)
from .services import (
    attach_gov_claim_document,
    collect_gov_patient_contribution,
    create_beneficiary_enrollment,
    create_gov_claim,
    create_scheme_authorization,
    decide_scheme_authorization,
    get_gov_claim_detail,
    list_authorizations_queryset,
    list_beneficiaries_queryset,
    list_gov_claims_queryset,
    list_packages_queryset,
    list_scheme_rules_queryset,
    list_scheme_utilization_report,
    reconcile_gov_claim_against_invoice,
    resubmit_gov_claim,
    review_beneficiary_eligibility,
    review_gov_claim,
    settle_gov_claim,
    submit_gov_claim,
    submit_scheme_authorization,
    upsert_scheme_rule,
    upsert_treatment_package,
    verify_beneficiary_external_fail_closed,
)


class GovSchemeCollectionView(APIView):
    """List or configure Government Healthcare Scheme rules reusing FR-RUR scheme masters."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeRuleConfig"
    permission_map = {
        "GET": [("FR-GOV", "scheme_rule", PermissionAction.VIEW)],
        "POST": [("FR-GOV", "scheme_rule", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": GOV_READ_WORKSPACES,
        "POST": GOV_CONFIG_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": GOV_READ_ROLES,
        "POST": GOV_CONFIG_ROLES,
    }

    @extend_schema(
        summary="List Government Healthcare Scheme rules (FR-GOV)",
        responses={200: GovSchemeRuleSerializer(many=True), 401: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return paginate_queryset(
            list_scheme_rules_queryset(request), request, GovSchemeRuleSerializer
        )

    @extend_schema(
        summary="Configure Government Healthcare Scheme rules sharing FR-RUR master (FR-GOV)",
        request=GovSchemeRuleUpsertSerializer,
        responses={200: GovSchemeRuleSerializer, 201: GovSchemeRuleSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def post(self, request):
        ser = GovSchemeRuleUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = upsert_scheme_rule(request, ser.validated_data)
        return api_success(
            GovSchemeRuleSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovPackageCollectionView(APIView):
    """List or configure hospital-approved government treatment packages."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovTreatmentPackage"
    permission_map = {
        "GET": [("FR-GOV", "package", PermissionAction.VIEW)],
        "POST": [("FR-GOV", "package", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": GOV_READ_WORKSPACES,
        "POST": GOV_CONFIG_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": GOV_READ_ROLES,
        "POST": GOV_CONFIG_ROLES,
    }

    @extend_schema(
        summary="List scheme treatment packages (FR-GOV)",
        responses={200: GovTreatmentPackageSerializer(many=True), 401: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return paginate_queryset(
            list_packages_queryset(request), request, GovTreatmentPackageSerializer
        )

    @extend_schema(
        summary="Configure treatment package & rate under a government scheme (FR-GOV)",
        request=GovTreatmentPackageUpsertSerializer,
        responses={200: GovTreatmentPackageSerializer, 201: GovTreatmentPackageSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def post(self, request):
        ser = GovTreatmentPackageUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = upsert_treatment_package(request, ser.validated_data)
        return api_success(
            GovTreatmentPackageSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovBeneficiaryCollectionView(APIView):
    """List or document patient government scheme beneficiary identification."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovBeneficiaryEnrollment"
    permission_map = {
        "GET": [("FR-GOV", "beneficiary", PermissionAction.VIEW)],
        "POST": [("FR-GOV", "beneficiary", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": GOV_READ_WORKSPACES,
        "POST": GOV_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": GOV_READ_ROLES,
        "POST": GOV_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List scheme beneficiary enrollments (FR-GOV)",
        responses={200: GovBeneficiarySerializer(many=True), 401: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return paginate_queryset(
            list_beneficiaries_queryset(request), request, GovBeneficiarySerializer
        )

    @extend_schema(
        summary="Document scheme beneficiary ID & unverified eligibility (FR-GOV)",
        request=GovBeneficiaryCreateSerializer,
        responses={200: GovBeneficiarySerializer, 201: GovBeneficiarySerializer, 400: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Government Schemes"],
    )
    def post(self, request):
        ser = GovBeneficiaryCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_beneficiary_enrollment(request, ser.validated_data)
        return api_success(
            GovBeneficiarySerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovBeneficiaryExternalVerifyView(APIView):
    """Fail-closed external government portal beneficiary eligibility check."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovBeneficiaryEnrollment"
    required_permissions = [("FR-GOV", "beneficiary", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Verify beneficiary eligibility via official government portal (fails closed 424)",
        request=None,
        responses={200: dict, 403: dict, 404: dict, 424: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, beneficiary_id: str):
        verify_beneficiary_external_fail_closed(request, beneficiary_id)
        return api_success({"verified": True}, request=request)


class GovBeneficiaryReviewView(APIView):
    """Record an auditable local document review without asserting external eligibility."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovBeneficiaryEnrollment"
    required_permissions = [("FR-GOV", "beneficiary", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Record local government scheme beneficiary evidence review (FR-GOV)",
        request=GovBeneficiaryReviewSerializer,
        responses={200: GovBeneficiarySerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, beneficiary_id: str):
        serializer = GovBeneficiaryReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = review_beneficiary_eligibility(request, beneficiary_id, serializer.validated_data)
        return api_success(GovBeneficiarySerializer(obj).data, request=request)


class GovAuthorizationCollectionView(APIView):
    """List or create scheme pre-authorization requests."""

    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeAuthorization"
    permission_map = {
        "GET": [("FR-GOV", "authorization", PermissionAction.VIEW)],
        "POST": [("FR-GOV", "authorization", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": GOV_READ_WORKSPACES,
        "POST": GOV_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": GOV_READ_ROLES,
        "POST": GOV_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List scheme authorizations (FR-GOV)",
        responses={200: GovSchemeAuthSerializer(many=True), 401: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return paginate_queryset(
            list_authorizations_queryset(request), request, GovSchemeAuthSerializer
        )

    @extend_schema(
        summary="Draft scheme pre-authorization & package blocking (FR-GOV)",
        request=GovSchemeAuthCreateSerializer,
        responses={200: GovSchemeAuthSerializer, 201: GovSchemeAuthSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request):
        ser = GovSchemeAuthCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_scheme_authorization(request, ser.validated_data)
        return api_success(
            GovSchemeAuthSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovAuthorizationSubmitView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeAuthorization"
    required_permissions = [("FR-GOV", "authorization", PermissionAction.UPDATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Submit scheme authorization request (FR-GOV)",
        request=None,
        responses={200: GovSchemeAuthSerializer, 403: dict, 404: dict, 409: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, auth_id: str):
        obj = submit_scheme_authorization(request, auth_id)
        return api_success(GovSchemeAuthSerializer(obj).data, request=request)


class GovAuthorizationDecideView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeAuthorization"
    required_permissions = [("FR-GOV", "authorization", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Record scheme authorization decision & approved limit (FR-GOV)",
        request=GovSchemeAuthDecideSerializer,
        responses={200: GovSchemeAuthSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, auth_id: str):
        ser = GovSchemeAuthDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = decide_scheme_authorization(request, auth_id, ser.validated_data)
        return api_success(GovSchemeAuthSerializer(obj).data, request=request)


class GovClaimCollectionView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    permission_map = {
        "GET": [("FR-GOV", "claim", PermissionAction.VIEW)],
        "POST": [("FR-GOV", "claim", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": GOV_READ_WORKSPACES,
        "POST": GOV_STAFF_WRITE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": GOV_READ_ROLES,
        "POST": GOV_STAFF_WRITE_ROLES,
    }

    @extend_schema(
        summary="List government scheme claims (FR-GOV)",
        responses={200: GovSchemeClaimSerializer(many=True), 401: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return paginate_queryset(
            list_gov_claims_queryset(request), request, GovSchemeClaimSerializer
        )

    @extend_schema(
        summary="Create government scheme claim anchored to canonical Patient & Invoice (FR-GOV)",
        request=GovSchemeClaimCreateSerializer,
        responses={200: GovSchemeClaimSerializer, 201: GovSchemeClaimSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request):
        ser = GovSchemeClaimCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = create_gov_claim(request, ser.validated_data)
        return api_success(
            GovSchemeClaimSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovClaimDetailView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = GOV_READ_ROLES

    @extend_schema(
        summary="Get government scheme claim detail & immutable history (FR-GOV)",
        responses={200: GovSchemeClaimSerializer, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def get(self, request, claim_id: str):
        obj = get_gov_claim_detail(request, claim_id)
        return api_success(GovSchemeClaimSerializer(obj).data, request=request)


class GovClaimDocumentAttachView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim_document", PermissionAction.CREATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Attach scheme claim document metadata or EMR/MRD reference (FR-GOV)",
        request=GovClaimDocumentCreateSerializer,
        responses={200: GovClaimDocumentSerializer, 201: GovClaimDocumentSerializer, 400: dict, 403: dict, 404: dict, 424: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovClaimDocumentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        doc, replayed = attach_gov_claim_document(request, claim_id, ser.validated_data)
        return api_success(
            GovClaimDocumentSerializer(doc).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovClaimSubmitView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.UPDATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Submit scheme claim after verifying scheme validity & documents (FR-GOV)",
        request=GovSchemeClaimSubmitSerializer,
        responses={200: GovSchemeClaimSerializer, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovSchemeClaimSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = submit_gov_claim(request, claim_id, ser.validated_data)
        return api_success(GovSchemeClaimSerializer(obj).data, request=request)


class GovClaimReviewView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Record scheme audit/review decision, approved amount & contribution (FR-GOV)",
        request=GovSchemeClaimReviewSerializer,
        responses={200: GovSchemeClaimSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovSchemeClaimReviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = review_gov_claim(request, claim_id, ser.validated_data)
        return api_success(GovSchemeClaimSerializer(obj).data, request=request)


class GovClaimResubmitView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.UPDATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Resubmit rejected or queried scheme claim (FR-GOV)",
        request=GovSchemeClaimResubmitSerializer,
        responses={200: GovSchemeClaimSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovSchemeClaimResubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = resubmit_gov_claim(request, claim_id, ser.validated_data)
        return api_success(GovSchemeClaimSerializer(obj).data, request=request)


class GovClaimContributionCollectView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "contribution", PermissionAction.CREATE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Collect patient scheme contribution through FR-PAY against canonical Invoice (FR-GOV)",
        request=GovContributionCollectSerializer,
        responses={200: GovPatientContributionTraceSerializer, 201: GovPatientContributionTraceSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovContributionCollectSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        trace, replayed = collect_gov_patient_contribution(
            request, claim_id, ser.validated_data
        )
        return api_success(
            GovPatientContributionTraceSerializer(trace).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovClaimSettleView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeSettlement"
    required_permissions = [("FR-GOV", "settlement", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Settle approved scheme claim once & emit FIN/BIL outbox events (FR-GOV)",
        request=GovSchemeClaimSettleSerializer,
        responses={200: GovSchemeSettlementSerializer, 201: GovSchemeSettlementSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict, 424: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, claim_id: str):
        ser = GovSchemeClaimSettleSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, replayed = settle_gov_claim(request, claim_id, ser.validated_data)
        return api_success(
            GovSchemeSettlementSerializer(obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovClaimReconcileView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = GOV_READ_ROLES

    @extend_schema(
        summary="Reconcile scheme settlement & contributions against canonical Invoice (FR-GOV)",
        responses={200: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def get(self, request, claim_id: str):
        return api_success(reconcile_gov_claim_against_invoice(request, claim_id), request=request)


class GovSchemeUtilizationView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "report", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-10", "R-11", "R-15")

    @extend_schema(
        summary="Get government scheme utilization & receivables summary report (FR-GOV)",
        responses={200: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        return api_success(list_scheme_utilization_report(request), request=request)


class SettlementClearance(GovClaimSettleView):
    def post(self, request, settlement_id):
        from apps.insurance.reversals import authorize

        return authorize(request, "FR-GOV", settlement_id)
