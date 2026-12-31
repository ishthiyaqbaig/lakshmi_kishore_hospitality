from django.urls import path

from .views import (
    BillingAdjustmentNoteApproveView,
    BillingAdjustmentNoteListCreateView,
    BillingChargeListCreateView,
    BillingInvoiceApplyPackageView,
    BillingInvoiceCancelView,
    BillingInvoiceDetailView,
    BillingInvoiceFinalizeView,
    BillingInvoiceHistoryView,
    BillingInvoiceItemListCreateView,
    BillingInvoiceListCreateView,
    BillingInvoicePdfView,
    BillingPackageApproveView,
    BillingPackageListCreateView,
    BillingReconciliationRejectedListView,
    BillingReconciliationReplayView,
    OutpatientPayerSelectionView,
)

urlpatterns = [
    path("encounters/<uuid:encounter_id>/payer-selection/", OutpatientPayerSelectionView.as_view(), name="billing-outpatient-payer-selection"),
    path("charges/", BillingChargeListCreateView.as_view(), name="billing-charges"),
    path(
        "reconciliation/rejected/",
        BillingReconciliationRejectedListView.as_view(),
        name="billing-reconciliation-rejected",
    ),
    path(
        "reconciliation/inbox/<uuid:inbox_id>/replay/",
        BillingReconciliationReplayView.as_view(),
        name="billing-reconciliation-replay",
    ),
    path("invoices/", BillingInvoiceListCreateView.as_view(), name="billing-invoices"),
    path(
        "invoices/<uuid:invoice_id>/",
        BillingInvoiceDetailView.as_view(),
        name="billing-invoice-detail",
    ),
    path(
        "invoices/<uuid:invoice_id>/items/",
        BillingInvoiceItemListCreateView.as_view(),
        name="billing-invoice-items",
    ),
    path(
        "invoices/<uuid:invoice_id>/history/",
        BillingInvoiceHistoryView.as_view(),
        name="billing-invoice-history",
    ),
    path(
        "invoices/<uuid:invoice_id>/finalize/",
        BillingInvoiceFinalizeView.as_view(),
        name="billing-invoice-finalize",
    ),
    path(
        "invoices/<uuid:invoice_id>/cancel/",
        BillingInvoiceCancelView.as_view(),
        name="billing-invoice-cancel",
    ),
    path(
        "invoices/<uuid:invoice_id>/pdf/",
        BillingInvoicePdfView.as_view(),
        name="billing-invoice-pdf",
    ),
    path("packages/", BillingPackageListCreateView.as_view(), name="billing-packages"),
    path("packages/<uuid:package_id>/approve/", BillingPackageApproveView.as_view(), name="billing-package-approve"),
    path("invoices/<uuid:invoice_id>/apply-package/", BillingInvoiceApplyPackageView.as_view(), name="billing-invoice-apply-package"),
    path("invoices/<uuid:invoice_id>/adjustment-notes/", BillingAdjustmentNoteListCreateView.as_view(), name="billing-invoice-adjustment-notes"),
    path("adjustment-notes/<uuid:note_id>/approve/", BillingAdjustmentNoteApproveView.as_view(), name="billing-adjustment-note-approve"),
]
