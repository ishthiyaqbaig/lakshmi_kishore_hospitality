from django.urls import path

from .counters import Counters
from .views import (
    AdvanceDepositApplyView,
    AdvanceDepositListCreateView,
    CollectionsSummaryView,
    PaymentDetailView,
    PaymentListCreateView,
    PaymentReceiptPdfView,
    PaymentReverseView,
    RefundAcknowledgementPdfView,
    RefundApproveView,
    RefundCompleteView,
    RefundDetailView,
    RefundListCreateView,
    RefundRejectView,
    SplitPaymentCreateView,
)

from .refund_dispatch import Callback
from .advances import CashAdvance, CashPayout

urlpatterns = [
    path("provider/<uuid:hospital_id>/refund-callback/", Callback.as_view()),
    path("advances/<uuid:invoice_id>/", CashAdvance.as_view()),
    path("advances/<uuid:invoice_id>/payout/", CashPayout.as_view()),
    path("counters/", Counters.as_view()),
    path("", PaymentListCreateView.as_view(), name="payments-list-create"),
    path("split/", SplitPaymentCreateView.as_view(), name="payments-split-create"),
    path("advances/", AdvanceDepositListCreateView.as_view(), name="payments-advances-list-create"),
    path("advances/<uuid:advance_id>/apply/", AdvanceDepositApplyView.as_view(), name="payments-advances-apply"),
    path(
        "collections/summary/",
        CollectionsSummaryView.as_view(),
        name="payments-collections-summary",
    ),
    path("refunds/", RefundListCreateView.as_view(), name="payments-refunds-list-create"),
    path(
        "refunds/<uuid:refund_id>/",
        RefundDetailView.as_view(),
        name="payments-refunds-detail",
    ),
    path(
        "refunds/<uuid:refund_id>/approve/",
        RefundApproveView.as_view(),
        name="payments-refunds-approve",
    ),
    path(
        "refunds/<uuid:refund_id>/reject/",
        RefundRejectView.as_view(),
        name="payments-refunds-reject",
    ),
    path(
        "refunds/<uuid:refund_id>/complete/",
        RefundCompleteView.as_view(),
        name="payments-refunds-complete",
    ),
    path(
        "refunds/<uuid:refund_id>/acknowledgement/pdf/",
        RefundAcknowledgementPdfView.as_view(),
        name="payments-refunds-acknowledgement-pdf",
    ),
    path("<uuid:payment_id>/", PaymentDetailView.as_view(), name="payments-detail"),
    path("<uuid:payment_id>/reverse/", PaymentReverseView.as_view(), name="payments-reverse"),
    path(
        "<uuid:payment_id>/receipt/pdf/",
        PaymentReceiptPdfView.as_view(),
        name="payments-receipt-pdf",
    ),
]
