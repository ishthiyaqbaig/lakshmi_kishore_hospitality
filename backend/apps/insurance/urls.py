from django.urls import path

from .views import (
    ClaimCollectionView,
    ClaimCopayCollectView,
    ClaimDetailView,
    ClaimDisputeView,
    ClaimDocumentAttachView,
    ClaimReconcileView,
    ClaimResubmitView,
    ClaimReviewView,
    ClaimSettleView,
    ClaimSubmitView,
    EligibilityCollectionView,
    EligibilityExternalVerifyView,
    InsuranceClaimsReportView,
    InsurerCollectionView,
    InsurerReceivablesView,
    PatientPolicyCollectionView,
    PatientPolicyDetailView,
    PreAuthCollectionView,
    PreAuthDecideView,
    PreAuthSubmitView,
    SettlementClearance,
    TpaCollectionView,
)

urlpatterns = [
    path("claims/<str:claim_id>/disputes/", ClaimDisputeView.as_view(), name="ins-claim-dispute"),
    path("settlements/<uuid:settlement_id>/clearance/", SettlementClearance.as_view()),
    path("insurers/", InsurerCollectionView.as_view(), name="ins-insurers"),
    path("tpas/", TpaCollectionView.as_view(), name="ins-tpas"),
    path("policies/", PatientPolicyCollectionView.as_view(), name="ins-policies"),
    path(
        "policies/<str:policy_id>/",
        PatientPolicyDetailView.as_view(),
        name="ins-policy-detail",
    ),
    path("eligibilities/", EligibilityCollectionView.as_view(), name="ins-eligibilities"),
    path(
        "eligibilities/<str:eligibility_id>/verify-external/",
        EligibilityExternalVerifyView.as_view(),
        name="ins-eligibility-verify-external",
    ),
    path("preauths/", PreAuthCollectionView.as_view(), name="ins-preauths"),
    path(
        "preauths/<str:preauth_id>/submit/",
        PreAuthSubmitView.as_view(),
        name="ins-preauth-submit",
    ),
    path(
        "preauths/<str:preauth_id>/decide/",
        PreAuthDecideView.as_view(),
        name="ins-preauth-decide",
    ),
    path("claims/", ClaimCollectionView.as_view(), name="ins-claims"),
    path("claims/<str:claim_id>/", ClaimDetailView.as_view(), name="ins-claim-detail"),
    path(
        "claims/<str:claim_id>/documents/",
        ClaimDocumentAttachView.as_view(),
        name="ins-claim-documents",
    ),
    path(
        "claims/<str:claim_id>/submit/",
        ClaimSubmitView.as_view(),
        name="ins-claim-submit",
    ),
    path(
        "claims/<str:claim_id>/review/",
        ClaimReviewView.as_view(),
        name="ins-claim-review",
    ),
    path(
        "claims/<str:claim_id>/resubmit/",
        ClaimResubmitView.as_view(),
        name="ins-claim-resubmit",
    ),
    path(
        "claims/<str:claim_id>/collect-copay/",
        ClaimCopayCollectView.as_view(),
        name="ins-claim-collect-copay",
    ),
    path(
        "claims/<str:claim_id>/settle/",
        ClaimSettleView.as_view(),
        name="ins-claim-settle",
    ),
    path(
        "claims/<str:claim_id>/reconcile/",
        ClaimReconcileView.as_view(),
        name="ins-claim-reconcile",
    ),
    path(
        "receivables/",
        InsurerReceivablesView.as_view(),
        name="ins-receivables",
    ),
    path(
        "reports/claims/",
        InsuranceClaimsReportView.as_view(),
        name="ins-reports-claims",
    ),
]
