from django.urls import path

from .draft_charges import DraftCharges
from .episode import Episode
from .controls import Controls
from .daybook import Daybook
from .clinical import ClinicalSources, DailyCharges
from .tax_summary import ExceptionsReport
from .entries import Entries, NoteDocument
from .reviews import Reviews
from .releases import AdvancePDF, Releases
from .views import (
    BillingAdjustmentNoteApproveView,
    BillingAdjustmentNoteListCreateView,
    BillingChargeListCreateView,
    BillingInvoiceApplyPackageView,
    BillingInvoiceCancelView,
    BillingInvoiceDetailView,
    BillingInvoiceFinalizeView,
    BillingInvoiceFinanceHandoffView,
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
    path("invoices/<uuid:invoice_id>/draft-charges/", DraftCharges.as_view()),
    path("invoices/<uuid:invoice_id>/episode/", Episode.as_view()),
    path("controls/", Controls.as_view()),
    path("invoices/<uuid:invoice_id>/daily-beds/", DailyCharges.as_view()),
    path("daybook/", Daybook.as_view()),
    path("tax-review/", ExceptionsReport.as_view()),
    path("invoices/<uuid:invoice_id>/releases/", Releases.as_view()),
    path("invoices/<uuid:invoice_id>/releases/<uuid:release_id>/decision/", Releases.as_view()),
    path("invoices/<uuid:invoice_id>/releases/<uuid:release_id>/pdf/", AdvancePDF.as_view()),
    path("invoices/<uuid:invoice_id>/entries/<uuid:entry_id>/pdf/", NoteDocument.as_view()),
    path("invoices/<uuid:invoice_id>/reviews/", Reviews.as_view()),
    path("invoices/<uuid:invoice_id>/reviews/<uuid:review_id>/decision/", Reviews.as_view()),
    path("clinical-sources/", ClinicalSources.as_view()),
    path("invoices/<uuid:invoice_id>/entries/", Entries.as_view()),
    path("invoices/<uuid:invoice_id>/entries/<uuid:entry_id>/decision/", Entries.as_view()),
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
        "invoices/<uuid:invoice_id>/finance-handoff/",
        BillingInvoiceFinanceHandoffView.as_view(),
        name="billing-invoice-finance-handoff",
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
