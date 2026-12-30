from django.urls import path

from .views import (
    SettlementClearance,
    GovAuthorizationCollectionView,
    GovAuthorizationDecideView,
    GovAuthorizationSubmitView,
    GovBeneficiaryCollectionView,
    GovBeneficiaryExternalVerifyView,
    GovBeneficiaryReviewView,
    GovClaimCollectionView,
    GovClaimContributionCollectView,
    GovClaimDetailView,
    GovClaimDocumentAttachView,
    GovClaimReconcileView,
    GovClaimResubmitView,
    GovClaimReviewView,
    GovClaimSettleView,
    GovClaimSubmitView,
    GovPackageCollectionView,
    GovSchemeCollectionView,
    GovSchemeUtilizationView,
)

urlpatterns = [
    path("settlements/<uuid:settlement_id>/clearance/", SettlementClearance.as_view()),
    path("schemes/", GovSchemeCollectionView.as_view(), name="gov-schemes"),
    path("packages/", GovPackageCollectionView.as_view(), name="gov-packages"),
    path("beneficiaries/", GovBeneficiaryCollectionView.as_view(), name="gov-beneficiaries"),
    path(
        "beneficiaries/<str:beneficiary_id>/verify-external/",
        GovBeneficiaryExternalVerifyView.as_view(),
        name="gov-beneficiary-verify-external",
    ),
    path(
        "beneficiaries/<str:beneficiary_id>/review/",
        GovBeneficiaryReviewView.as_view(),
        name="gov-beneficiary-review",
    ),
    path("authorizations/", GovAuthorizationCollectionView.as_view(), name="gov-authorizations"),
    path(
        "authorizations/<str:auth_id>/submit/",
        GovAuthorizationSubmitView.as_view(),
        name="gov-authorization-submit",
    ),
    path(
        "authorizations/<str:auth_id>/decide/",
        GovAuthorizationDecideView.as_view(),
        name="gov-authorization-decide",
    ),
    path("claims/", GovClaimCollectionView.as_view(), name="gov-claims"),
    path("claims/<str:claim_id>/", GovClaimDetailView.as_view(), name="gov-claim-detail"),
    path(
        "claims/<str:claim_id>/documents/",
        GovClaimDocumentAttachView.as_view(),
        name="gov-claim-documents",
    ),
    path("claims/<str:claim_id>/submit/", GovClaimSubmitView.as_view(), name="gov-claim-submit"),
    path("claims/<str:claim_id>/review/", GovClaimReviewView.as_view(), name="gov-claim-review"),
    path(
        "claims/<str:claim_id>/resubmit/",
        GovClaimResubmitView.as_view(),
        name="gov-claim-resubmit",
    ),
    path(
        "claims/<str:claim_id>/collect-contribution/",
        GovClaimContributionCollectView.as_view(),
        name="gov-claim-collect-contribution",
    ),
    path("claims/<str:claim_id>/settle/", GovClaimSettleView.as_view(), name="gov-claim-settle"),
    path(
        "claims/<str:claim_id>/reconcile/",
        GovClaimReconcileView.as_view(),
        name="gov-claim-reconcile",
    ),
    path("utilization/", GovSchemeUtilizationView.as_view(), name="gov-utilization"),
]
