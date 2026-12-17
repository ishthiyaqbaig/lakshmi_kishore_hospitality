from django.urls import path

from .views import (
    BalanceSheetView,
    FinanceAccountDetailView,
    FinanceAccountListCreateView,
    FinanceDashboardView,
    FinancePostingMappingView,
    FinanceSubledgerView,
    FinanceVoucherListCreateView,
    FinanceVoucherPostView,
    FinancialPeriodCloseView,
    FinancialPeriodListCreateView,
    GeneralLedgerView,
    JournalEntryDetailView,
    JournalEntryListCreateView,
    JournalEntryPostView,
    JournalEntryReverseView,
    PayrollBatchPostView,
    ProfitAndLossView,
    TrialBalanceView,
)

urlpatterns = [
    path("dashboard/", FinanceDashboardView.as_view(), name="fin-dashboard"),
    path("reports/profit-loss/", ProfitAndLossView.as_view(), name="fin-profit-loss"),
    path(
        "reports/balance-sheet/", BalanceSheetView.as_view(), name="fin-balance-sheet"
    ),
    path(
        "posting-mappings/",
        FinancePostingMappingView.as_view(),
        name="fin-posting-mappings",
    ),
    path("accounts/", FinanceAccountListCreateView.as_view(), name="fin-accounts"),
    path(
        "accounts/<uuid:account_id>/",
        FinanceAccountDetailView.as_view(),
        name="fin-account-detail",
    ),
    path("periods/", FinancialPeriodListCreateView.as_view(), name="fin-periods"),
    path(
        "periods/<uuid:period_id>/close/",
        FinancialPeriodCloseView.as_view(),
        name="fin-period-close",
    ),
    path(
        "journal-entries/",
        JournalEntryListCreateView.as_view(),
        name="fin-journal-entries",
    ),
    path(
        "journal-entries/<uuid:entry_id>/",
        JournalEntryDetailView.as_view(),
        name="fin-journal-detail",
    ),
    path(
        "journal-entries/<uuid:entry_id>/post/",
        JournalEntryPostView.as_view(),
        name="fin-journal-post",
    ),
    path(
        "journal-entries/<uuid:entry_id>/reverse/",
        JournalEntryReverseView.as_view(),
        name="fin-journal-reverse",
    ),
    path("vouchers/", FinanceVoucherListCreateView.as_view(), name="fin-vouchers"),
    path(
        "vouchers/<uuid:voucher_id>/post/",
        FinanceVoucherPostView.as_view(),
        name="fin-voucher-post",
    ),
    path(
        "subledger/<path:resource>/",
        FinanceSubledgerView.as_view(),
        name="fin-subledger",
    ),
    path(
        "ledger/<uuid:account_id>/",
        GeneralLedgerView.as_view(),
        name="fin-general-ledger",
    ),
    path("trial-balance/", TrialBalanceView.as_view(), name="fin-trial-balance"),
    path(
        "payroll-batches/<uuid:batch_id>/post/",
        PayrollBatchPostView.as_view(),
        name="fin-payroll-batch-post",
    ),
]
