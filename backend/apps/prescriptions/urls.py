from django.urls import path

from .views import (
    MedicineCollectionView,
    MedicineDetailView,
    PharmacyBillingMappingView,
    PrescriptionAmendView,
    PrescriptionCancelView,
    PrescriptionCollectionView,
    PrescriptionDetailView,
    PrescriptionEncounterListView,
    PrescriptionFinalizeView,
    PrescriptionPdfView,
)

urlpatterns = [
    path("pharmacy-billing-mappings/", PharmacyBillingMappingView.as_view(), name="pharmacy-billing-mappings"),
    path("medicines/", MedicineCollectionView.as_view(), name="rx-medicines-collection"),
    path(
        "medicines/<str:medicine_id>/",
        MedicineDetailView.as_view(),
        name="rx-medicines-detail",
    ),
    path(
        "encounters/",
        PrescriptionEncounterListView.as_view(),
        name="rx-encounters-list",
    ),
    path("", PrescriptionCollectionView.as_view(), name="rx-prescriptions-collection"),
    path(
        "<str:prescription_id>/finalize/",
        PrescriptionFinalizeView.as_view(),
        name="rx-prescriptions-finalize",
    ),
    path(
        "<str:prescription_id>/cancel/",
        PrescriptionCancelView.as_view(),
        name="rx-prescriptions-cancel",
    ),
    path(
        "<str:prescription_id>/amend/",
        PrescriptionAmendView.as_view(),
        name="rx-prescriptions-amend",
    ),
    path(
        "<str:prescription_id>/pdf/",
        PrescriptionPdfView.as_view(),
        name="rx-prescriptions-pdf",
    ),
    path(
        "<str:prescription_id>/",
        PrescriptionDetailView.as_view(),
        name="rx-prescriptions-detail",
    ),
]
