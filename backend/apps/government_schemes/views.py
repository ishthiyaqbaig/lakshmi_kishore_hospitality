from drf_spectacular.utils import extend_schema
from rest_framework.renderers import JSONRenderer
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
        from apps.common.exceptions import NextCareApiError

        from .services import record_external_request_failure

        try:
            verify_beneficiary_external_fail_closed(request, beneficiary_id)
        except NextCareApiError as exc:
            record_external_request_failure(
                request,
                beneficiary_id=beneficiary_id,
                error_code=exc.code,
                error_message=exc.message,
            )
            raise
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


class GovSchemeLifecycleView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeRuleConfig"
    required_permissions = [("FR-GOV", "scheme_rule", PermissionAction.CONFIGURE)]
    allowed_workspaces = GOV_CONFIG_WORKSPACES
    allowed_role_codes = GOV_CONFIG_ROLES

    @extend_schema(
        summary="Activate, suspend, or retire a hospital-local scheme configuration (FR-GOV)",
        request=None,
        responses={200: GovSchemeRuleSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, scheme_id: str, action_name: str):
        from .serializers import GovSchemeLifecycleActionSerializer
        from .services import transition_scheme_lifecycle

        ser = GovSchemeLifecycleActionSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        obj = transition_scheme_lifecycle(
            request, scheme_id, action_name, reason=ser.validated_data.get("reason", "")
        )
        return api_success(GovSchemeRuleSerializer(obj).data, request=request)


class GovPackageDetailView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovTreatmentPackage"
    required_permissions = [("FR-GOV", "package", PermissionAction.CONFIGURE)]
    allowed_workspaces = GOV_CONFIG_WORKSPACES
    allowed_role_codes = GOV_CONFIG_ROLES

    @extend_schema(
        summary="Update a hospital-configured treatment package (FR-GOV)",
        responses={200: GovTreatmentPackageSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def patch(self, request, package_id: str):
        from .serializers import GovTreatmentPackagePatchSerializer
        from .services import update_treatment_package

        ser = GovTreatmentPackagePatchSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = update_treatment_package(request, package_id, ser.validated_data)
        return api_success(GovTreatmentPackageSerializer(obj).data, request=request)


class GovBeneficiaryDetailView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovBeneficiaryEnrollment"
    required_permissions = [("FR-GOV", "beneficiary", PermissionAction.UPDATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Update documented beneficiary details with audit trail (FR-GOV)",
        responses={200: GovBeneficiarySerializer, 400: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def patch(self, request, beneficiary_id: str):
        from .serializers import GovBeneficiaryPatchSerializer
        from .services import update_beneficiary_enrollment

        ser = GovBeneficiaryPatchSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = update_beneficiary_enrollment(request, beneficiary_id, ser.validated_data)
        return api_success(GovBeneficiarySerializer(obj).data, request=request)


class GovAuthorizationResubmitView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeAuthorization"
    required_permissions = [("FR-GOV", "authorization", PermissionAction.UPDATE)]
    allowed_workspaces = GOV_STAFF_WRITE_WORKSPACES
    allowed_role_codes = GOV_STAFF_WRITE_ROLES

    @extend_schema(
        summary="Correct and resubmit a local authorization request (FR-GOV)",
        responses={200: GovSchemeAuthSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, auth_id: str):
        from .serializers import GovSchemeAuthResubmitSerializer
        from .services import resubmit_scheme_authorization

        ser = GovSchemeAuthResubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = resubmit_scheme_authorization(request, auth_id, ser.validated_data)
        return api_success(GovSchemeAuthSerializer(obj).data, request=request)


class UtilizationCSVRenderer(JSONRenderer):
    """Allow CSV negotiation. The view streams successful exports as HttpResponse."""

    format = "csv"
    media_type = "text/csv"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if renderer_context and renderer_context["response"].status_code >= 400:
            renderer_context["response"]["Content-Type"] = "application/json"
        return super().render(data, accepted_media_type, renderer_context)


class GovSchemeUtilizationExportView(APIView):
    renderer_classes = [JSONRenderer, UtilizationCSVRenderer]
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "report", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-10", "R-11", "R-15")

    @extend_schema(
        summary="Export government scheme utilization report as CSV or JSON (FR-GOV)",
        responses={200: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        import csv

        from django.http import HttpResponse

        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event

        rows = list_scheme_utilization_report(request)
        fmt = (request.query_params.get("format") or "csv").strip().lower()
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="gov.utilization.exported",
            module_code="FR-GOV",
            resource_type="GovSchemeClaim",
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"format": fmt, "row_count": len(rows)},
        )
        if fmt == "json":
            return api_success(rows, request=request)
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="gov-scheme-utilization.csv"'
        from apps.reporting.exports import sanitize_spreadsheet_cell

        resp["Cache-Control"] = "private, no-store"
        writer = csv.writer(resp)
        writer.writerow([
            "scheme_code", "scheme_name_en", "is_active", "beneficiary_count",
            "package_count", "authorization_count", "claim_count",
            "total_claimed_amount", "total_approved_amount", "total_settled_amount",
            "total_receivable_outstanding", "total_patient_contribution_assessed",
            "total_patient_contribution_collected",
        ])
        for row in rows:
            writer.writerow([
                sanitize_spreadsheet_cell(row["scheme_code"]), sanitize_spreadsheet_cell(row["scheme_name_en"]), row["is_active"],
                row["beneficiary_count"], row["package_count"], row["authorization_count"],
                row["claim_count"], row["total_claimed_amount"], row["total_approved_amount"],
                row["total_settled_amount"], row["total_receivable_outstanding"],
                row["total_patient_contribution_assessed"], row["total_patient_contribution_collected"],
            ])
        return resp



class GovExternalRequestLogListView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovExternalRequestLog"
    required_permissions = [("FR-GOV", "beneficiary", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = GOV_READ_ROLES

    @extend_schema(
        summary="List external government scheme request attempts and failure history (GOV-023)",
        responses={200: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        from .serializers import GovExternalRequestLogSerializer
        from .services import list_external_requests_queryset

        return paginate_queryset(
            list_external_requests_queryset(request), request, GovExternalRequestLogSerializer
        )


class GovExternalRequestReconcileView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovExternalRequestLog"
    required_permissions = [("FR-GOV", "beneficiary", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(
        summary="Reconcile an external request log entry locally without claiming external verification",
        responses={200: dict, 400: dict, 403: dict, 404: dict},
        tags=["Government Schemes"],
    )
    def post(self, request, log_id: str):
        from .serializers import (
            GovExternalRequestLogSerializer,
            GovExternalRequestReconcileSerializer,
        )
        from .services import reconcile_external_request_log

        ser = GovExternalRequestReconcileSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = reconcile_external_request_log(request, log_id, ser.validated_data)
        return api_success(GovExternalRequestLogSerializer(obj).data, request=request)


class GovFinancialTransactionListView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeClaim"
    required_permissions = [("FR-GOV", "claim", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = GOV_READ_ROLES

    @extend_schema(
        summary="List scheme financial transactions, settlements, and Finance posting exceptions (GOV-025)",
        responses={200: dict, 403: dict},
        tags=["Government Schemes"],
    )
    def get(self, request):
        from .services import list_gov_financial_transactions

        return api_success(list_gov_financial_transactions(request), request=request)



class GovPackageVersionsView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovTreatmentPackage"
    required_permissions = [("FR-GOV", "package", PermissionAction.VIEW)]
    allowed_workspaces = GOV_READ_WORKSPACES
    allowed_role_codes = GOV_READ_ROLES

    @extend_schema(summary="List immutable version history for a treatment package (GOV-008)", responses={200: dict}, tags=["Government Schemes"])
    def get(self, request, package_id: str):
        from .models import GovTreatmentPackageVersion
        from .serializers import GovTreatmentPackageVersionSerializer
        from .services import parse_uuid_or_404, resolve_gov_actor_context

        actor = resolve_gov_actor_context(request, required_permissions=self.required_permissions)
        pkg_uuid = parse_uuid_or_404(package_id, "GovTreatmentPackage")
        qs = GovTreatmentPackageVersion.objects.select_related("changed_by").filter(
            package_id=pkg_uuid, hospital=actor.hospital
        )
        return paginate_queryset(qs, request, GovTreatmentPackageVersionSerializer)


class GovPackageLifecycleView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovTreatmentPackage"
    required_permissions = [("FR-GOV", "package", PermissionAction.CONFIGURE)]
    allowed_workspaces = GOV_CONFIG_WORKSPACES
    allowed_role_codes = GOV_CONFIG_ROLES

    @extend_schema(summary="Activate or retire a hospital treatment package (GOV-008)", responses={200: GovTreatmentPackageSerializer}, tags=["Government Schemes"])
    def post(self, request, package_id: str, action_name: str):
        from .serializers import GovSchemeLifecycleActionSerializer
        from .services import transition_package_lifecycle

        ser = GovSchemeLifecycleActionSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        obj = transition_package_lifecycle(
            request, package_id, action_name, reason=ser.validated_data.get("reason", "")
        )
        return api_success(GovTreatmentPackageSerializer(obj).data, request=request)


class GovClaimDocumentVerifyView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovClaimDocument"
    required_permissions = [("FR-GOV", "claim_document", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(summary="Verify or reject a claim document reference (GOV-010)", responses={200: GovClaimDocumentSerializer}, tags=["Government Schemes"])
    def post(self, request, claim_id: str, doc_id: str):
        from .serializers import GovClaimDocumentVerifySerializer
        from .services import verify_gov_claim_document

        ser = GovClaimDocumentVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = verify_gov_claim_document(request, claim_id, doc_id, ser.validated_data)
        return api_success(GovClaimDocumentSerializer(obj).data, request=request)


class GovClaimSettlementReverseView(APIView):
    permission_classes = [GovSchemePortalPermission]
    audit_resource_type = "GovSchemeSettlement"
    required_permissions = [("FR-GOV", "settlement", PermissionAction.APPROVE)]
    allowed_workspaces = GOV_FINANCE_REVIEW_WORKSPACES
    allowed_role_codes = GOV_FINANCE_ROLES

    @extend_schema(summary="Reverse a scheme settlement advice with audit history (GOV-012)", responses={200: GovSchemeSettlementSerializer}, tags=["Government Schemes"])
    def post(self, request, claim_id: str):
        from .serializers import GovSettlementReverseSerializer
        from .services import reverse_gov_claim_settlement

        ser = GovSettlementReverseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = reverse_gov_claim_settlement(request, claim_id, ser.validated_data["reversal_reason"])
        return api_success(GovSchemeSettlementSerializer(obj).data, request=request)
