from django.urls import path

from .views import (
    EmployeeCompensationListCreateView,
    EmployeeDeductionAdvanceListCreateView,
    EmployeePayrollProfileDetailPatchView,
    EmployeePayrollProfileListCreateView,
    PayrollAccountingBatchListView,
    PayrollEmployeeRecordListView,
    PayrollOverviewView,
    PayrollPaymentListCreateView,
    PayrollPayslipPdfView,
    PayrollPeriodListCreateView,
    PayrollRunActionView,
    PayrollRunListCreateView,
    PayrollRunRegisterExportView,
    SalaryComponentListCreateView,
    SalaryStructureComponentUpsertView,
    SalaryStructureListCreateView,
    StatutoryConfigurationListCreateView,
)

urlpatterns = [
    path("overview/", PayrollOverviewView.as_view(), name="prl-overview"),
    path("components/", SalaryComponentListCreateView.as_view(), name="prl-components"),
    path("structures/", SalaryStructureListCreateView.as_view(), name="prl-structures"),
    path(
        "structures/<uuid:structure_id>/components/",
        SalaryStructureComponentUpsertView.as_view(),
        name="prl-structure-components",
    ),
    path("statutory-configs/", StatutoryConfigurationListCreateView.as_view(), name="prl-statutory"),
    path("profiles/", EmployeePayrollProfileListCreateView.as_view(), name="prl-profiles"),
    path("profiles/<uuid:profile_id>/", EmployeePayrollProfileDetailPatchView.as_view(), name="prl-profile-detail"),
    path("compensations/", EmployeeCompensationListCreateView.as_view(), name="prl-compensations"),
    path("deductions/", EmployeeDeductionAdvanceListCreateView.as_view(), name="prl-deductions"),
    path("periods/", PayrollPeriodListCreateView.as_view(), name="prl-periods"),
    path("runs/", PayrollRunListCreateView.as_view(), name="prl-runs"),
    path("runs/<uuid:run_id>/<str:action_name>/", PayrollRunActionView.as_view(), name="prl-run-action"),
    path(
        "runs/<uuid:run_id>/register.csv",
        PayrollRunRegisterExportView.as_view(),
        name="prl-run-export-csv",
    ),
    path("records/", PayrollEmployeeRecordListView.as_view(), name="prl-records"),
    path("records/<uuid:record_id>/payslip.pdf", PayrollPayslipPdfView.as_view(), name="prl-payslip-pdf"),
    path("payments/", PayrollPaymentListCreateView.as_view(), name="prl-payments"),
    path("accounting-batches/", PayrollAccountingBatchListView.as_view(), name="prl-accounting-batches"),
]
