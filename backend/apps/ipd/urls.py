from django.urls import path

from .views import (
    AdmissionChargeCollectionView,
    AdmissionCompleteDischargeView,
    AdmissionDailyBedChargeView,
    AdmissionDetailView,
    AdmissionDischargeSummaryPdfView,
    AdmissionInitiateDischargeView,
    AdmissionListCreateView,
    AdmissionRecommendationInboxView,
    AdmissionOrderCollectionView,
    AdmissionProgressNoteCollectionView,
    AdmissionTeamCollectionView,
    AdmissionTransferBedView,
    InpatientOrderDetailView,
    OpdRecommendationAcknowledgeView,
)

urlpatterns = [
    path("recommendations/", AdmissionRecommendationInboxView.as_view(), name="ipd-recommendation-inbox"),
    path("admissions/", AdmissionListCreateView.as_view(), name="ipd-admission-collection"),
    path("admissions/<str:admission_id>/", AdmissionDetailView.as_view(), name="ipd-admission-detail"),
    path(
        "admissions/<str:admission_id>/team/",
        AdmissionTeamCollectionView.as_view(),
        name="ipd-admission-team",
    ),
    path(
        "admissions/<str:admission_id>/transfer-bed/",
        AdmissionTransferBedView.as_view(),
        name="ipd-admission-transfer-bed",
    ),
    path(
        "admissions/<str:admission_id>/progress-notes/",
        AdmissionProgressNoteCollectionView.as_view(),
        name="ipd-admission-progress-notes",
    ),
    path(
        "admissions/<str:admission_id>/orders/",
        AdmissionOrderCollectionView.as_view(),
        name="ipd-admission-orders",
    ),
    path(
        "orders/<str:order_id>/",
        InpatientOrderDetailView.as_view(),
        name="ipd-order-detail",
    ),
    path(
        "admissions/<str:admission_id>/charges/",
        AdmissionChargeCollectionView.as_view(),
        name="ipd-admission-charges",
    ),
    path(
        "admissions/<str:admission_id>/daily-bed-charge/",
        AdmissionDailyBedChargeView.as_view(),
        name="ipd-admission-daily-bed-charge",
    ),
    path(
        "admissions/<str:admission_id>/initiate-discharge/",
        AdmissionInitiateDischargeView.as_view(),
        name="ipd-admission-initiate-discharge",
    ),
    path(
        "admissions/<str:admission_id>/discharge/",
        AdmissionCompleteDischargeView.as_view(),
        name="ipd-admission-discharge",
    ),
    path(
        "admissions/<str:admission_id>/discharge-summary/pdf/",
        AdmissionDischargeSummaryPdfView.as_view(),
        name="ipd-admission-discharge-pdf",
    ),
    path(
        "recommendations/<str:recommendation_id>/acknowledge/",
        OpdRecommendationAcknowledgeView.as_view(),
        name="ipd-recommendation-acknowledge",
    ),
]
