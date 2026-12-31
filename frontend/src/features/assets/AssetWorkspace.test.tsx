import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { V4PortalMeta } from "@/features/iam/portals";

import * as api from "./api";
import { AssetWorkspace } from "./AssetWorkspace";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    fetchAssetOverview: vi.fn(),
    fetchAstDepartments: vi.fn(),
    fetchAssetCategories: vi.fn(),
    fetchAssets: vi.fn(),
    fetchAssetDetail: vi.fn(),
    fetchAssetTransfers: vi.fn(),
    fetchMaintenancePlans: vi.fn(),
    fetchWorkOrders: vi.fn(),
    fetchBreakdowns: vi.fn(),
    fetchCalibrations: vi.fn(),
    fetchContracts: vi.fn(),
    fetchVerifications: vi.fn(),
    fetchDisposals: vi.fn(),
    generateDueWorkOrders: vi.fn(),
    registerAsset: vi.fn(),
    allocateAsset: vi.fn(),
    closeWorkOrder: vi.fn(),
    updateContract: vi.fn(),
    createVerificationResult: vi.fn(),
    transitionAssetStatus: vi.fn(),
    approveDisposal: vi.fn(),
    rejectDisposal: vi.fn(),
  };
});

const facilitiesPortal: V4PortalMeta = {
  index: 19,
  slug: "facilities",
  name: "Facilities",
  symbol: "⌂",
  accent: "#526879",
  tagline: "Assets and hospital services",
  tabs: ["Overview", "Assets", "Cleaning", "Dietary", "CSSD"],
  audience: "staff",
  requiresGrant: true,
  demoPriority: "P2",
};

describe("AssetWorkspace (FR-AST)", () => {
  it("renders dashboard metrics, asset register, and generates due PM work orders", async () => {
    vi.mocked(api.fetchAssetOverview).mockResolvedValue({
      total_assets: 18,
      operational_assets: 15,
      under_maintenance_assets: 2,
      quarantined_assets: 1,
      disposed_assets: 0,
      total_net_book_value: "2450000.00",
      open_work_orders: 3,
      open_breakdowns: 1,
      overdue_pm_plans: 1,
      overdue_calibrations: 0,
      expiring_contracts_30d: 2,
    });
    vi.mocked(api.fetchAstDepartments).mockResolvedValue([
      { id: "d1", code: "ICU", name: "ICU", is_active: true },
    ]);
    vi.mocked(api.fetchAssetCategories).mockResolvedValue([
      {
        id: "c1",
        code: "CAT-VENT",
        name: "ICU Ventilators",
        requires_calibration: true,
        default_useful_life_years: 10,
        default_depreciation_method: "straight_line",
      },
    ]);
    vi.mocked(api.fetchAssets).mockResolvedValue([
      {
        id: "a1",
        asset_code: "AST-000001",
        asset_tag_number: "TAG-VENT-001",
        serial_number: "SN-DRG-9981",
        barcode_value: "TAG-VENT-001",
        qr_code_payload: "LKSH:ASSET:AST-000001:TAG-VENT-001",
        name: "Drager Evita V600 Ventilator",
        category: "c1",
        category_name: "ICU Ventilators",
        manufacturer: "Drager",
        model_number: "Evita V600",
        acquisition_source: "purchase",
        acquisition_cost: "1200000.00",
        net_book_value: "1200000.00",
        current_department: "d1",
        department_name: "ICU",
        location_label: "ICU Bay 3",
        responsible_employee_name: "Kiran Verma",
        operational_status: "operational",
        condition: "good",
      },
    ]);
    vi.mocked(api.fetchAssetTransfers).mockResolvedValue([]);
    vi.mocked(api.fetchMaintenancePlans).mockResolvedValue([]);
    vi.mocked(api.fetchWorkOrders).mockResolvedValue([]);
    vi.mocked(api.fetchBreakdowns).mockResolvedValue([]);
    vi.mocked(api.fetchCalibrations).mockResolvedValue([]);
    vi.mocked(api.fetchContracts).mockResolvedValue([]);
    vi.mocked(api.fetchVerifications).mockResolvedValue([]);
    vi.mocked(api.fetchDisposals).mockResolvedValue([]);
    vi.mocked(api.generateDueWorkOrders).mockResolvedValue([]);

    render(<AssetWorkspace portal={facilitiesPortal} />);

    await waitFor(() => {
      expect(screen.getByText("18")).toBeInTheDocument();
      expect(screen.getByText("₹2450000.00")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Asset Register & Transfers" }));
    await waitFor(() => {
      expect(screen.getByText("Drager Evita V600 Ventilator")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "PM, Breakdowns & WOs" }));
    fireEvent.click(screen.getByRole("button", { name: "Generate Due WOs" }));
    await waitFor(() => {
      expect(api.generateDueWorkOrders).toHaveBeenCalled();
    });
  });

  it("displays breakdowns, overdue calibration alerts, asset audit history, and surfaces permission errors", async () => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAssetOverview).mockResolvedValue({
      total_assets: 1,
      operational_assets: 0,
      under_maintenance_assets: 1,
      quarantined_assets: 0,
      disposed_assets: 0,
      total_net_book_value: "50000.00",
      open_work_orders: 0,
      open_breakdowns: 1,
      overdue_pm_plans: 0,
      overdue_calibrations: 1,
      expiring_contracts_30d: 0,
    });
    vi.mocked(api.fetchAstDepartments).mockResolvedValue([
      { id: "d1", code: "ICU", name: "ICU", is_active: true },
      { id: "d2", code: "OT", name: "Operation Theatre", is_active: true },
    ]);
    vi.mocked(api.fetchAssetCategories).mockResolvedValue([
      {
        id: "c1",
        code: "CAT-MON",
        name: "Patient Monitors",
        requires_calibration: true,
        default_useful_life_years: 5,
        default_depreciation_method: "straight_line",
      },
    ]);
    vi.mocked(api.fetchAssets).mockResolvedValue([
      {
        id: "a1",
        asset_code: "AST-MON-001",
        asset_tag_number: "TAG-MON-001",
        serial_number: "SN-MON-1",
        barcode_value: "TAG-MON-001",
        qr_code_payload: "LKSH:ASSET:AST-MON-001",
        name: "Multipara Monitor",
        category: "c1",
        category_name: "Patient Monitors",
        manufacturer: "Philips",
        model_number: "IntelliVue",
        acquisition_source: "purchase",
        acquisition_cost: "50000.00",
        net_book_value: "50000.00",
        current_department: "d1",
        department_name: "ICU",
        location_label: "ICU Bay 1",
        responsible_employee_name: "Kiran Verma",
        operational_status: "under_repair",
        condition: "fair",
        calibration_status: "overdue",
        is_clinically_available: false,
      },
    ]);
    vi.mocked(api.fetchAssetDetail).mockResolvedValue({
      id: "a1",
      asset_code: "AST-MON-001",
      asset_tag_number: "TAG-MON-001",
      serial_number: "SN-MON-1",
      barcode_value: "TAG-MON-001",
      qr_code_payload: "LKSH:ASSET:AST-MON-001",
      name: "Multipara Monitor",
      category: "c1",
      category_name: "Patient Monitors",
      manufacturer: "Philips",
      model_number: "IntelliVue",
      acquisition_source: "purchase",
      acquisition_cost: "50000.00",
      net_book_value: "50000.00",
      current_department: "d1",
      department_name: "ICU",
      location_label: "ICU Bay 1",
      responsible_employee_name: "Kiran Verma",
      operational_status: "under_repair",
      condition: "fair",
      calibration_status: "overdue",
      is_clinically_available: false,
      depreciation_preview: {
        method: "straight_line",
        annual_depreciation: "10000.00",
        monthly_depreciation: "833.33",
        net_book_value: "50000.00",
      },
      status_history: [
        {
          id: "sh1",
          asset: "a1",
          previous_status: "operational",
          new_status: "under_repair",
          previous_condition: "good",
          new_condition: "fair",
          changed_by_id: null,
          reason: "Breakdown reported (BD-000001)",
          created_at: "2026-12-18T10:00:00Z",
        },
      ],
      allocations: [],
      transfers: [],
      work_orders: [],
      breakdowns: [],
      calibrations: [],
    });
    vi.mocked(api.fetchAssetTransfers).mockResolvedValue([]);
    vi.mocked(api.fetchMaintenancePlans).mockResolvedValue([]);
    vi.mocked(api.fetchWorkOrders).mockResolvedValue([]);
    vi.mocked(api.fetchBreakdowns).mockResolvedValue([
      {
        id: "bd1",
        breakdown_number: "BD-000001",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        problem_description: "ECG module intermittent",
        severity: "high",
        status: "reported",
      },
    ]);
    vi.mocked(api.fetchCalibrations).mockResolvedValue([
      {
        id: "cal1",
        calibration_number: "CAL-000001",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        calibration_type: "ECG Safety Check",
        calibration_date: "2025-12-01",
        due_date: "2026-12-01",
        provider_name: "MedTest",
        result: "passed",
        calibration_status: "overdue",
        is_overdue: true,
      },
    ]);
    vi.mocked(api.fetchContracts).mockResolvedValue([]);
    vi.mocked(api.fetchVerifications).mockResolvedValue([]);
    vi.mocked(api.fetchDisposals).mockResolvedValue([
      {
        id: "disp1",
        disposal_number: "ASTD-000001",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        disposal_method: "scrap",
        reason: "Beyond repair",
        book_value_at_disposal: "50000.00",
        status: "requested",
        finance_posting_reference: "",
      },
    ]);
    vi.mocked(api.approveDisposal).mockRejectedValue({
      error: {
        code: "maker_checker_violation",
        message: "Requester cannot approve their own asset disposal request.",
        details: null,
        request_id: null,
        retryable: false,
        field_errors: null,
      },
    });

    render(<AssetWorkspace portal={facilitiesPortal} />);

    await waitFor(() => {
      expect(screen.getByText("₹50000.00")).toBeInTheDocument();
    });
    // Single initial mount fetch (no double-fetch loop)
    expect(api.fetchAssets).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Asset Register & Transfers" }));
    expect(screen.getByText("Cal: overdue")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Manage" }));
    await waitFor(() => {
      expect(screen.getByText(/Breakdown reported \(BD-000001\)/)).toBeInTheDocument();
      expect(screen.getByText(/Clinical Ready: Restricted/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "PM, Breakdowns & WOs" }));
    expect(screen.getByText("ECG module intermittent")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Calibration & AMC" }));
    expect(screen.getByText("overdue")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Verification & Disposal" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(screen.getByRole("button", { name: "Approve Disposal" }));
    await waitFor(() => {
      expect(
        screen.getByText("Requester cannot approve their own asset disposal request."),
      ).toBeInTheDocument();
    });
  });

  it("supports department dropdown allocation, WO cost closure, contract update, verification results, and disposal rejection", async () => {
    vi.clearAllMocks();
    vi.mocked(api.fetchAssetOverview).mockResolvedValue({
      total_assets: 1,
      operational_assets: 1,
      under_maintenance_assets: 0,
      quarantined_assets: 0,
      disposed_assets: 0,
      total_net_book_value: "50000.00",
      open_work_orders: 1,
      open_breakdowns: 0,
      overdue_pm_plans: 0,
      overdue_calibrations: 0,
      expiring_contracts_30d: 1,
    });
    vi.mocked(api.fetchAstDepartments).mockResolvedValue([
      { id: "d1", code: "ICU", name: "ICU", is_active: true },
      { id: "d2", code: "OT", name: "Operation Theatre", is_active: true },
    ]);
    vi.mocked(api.fetchAssetCategories).mockResolvedValue([
      {
        id: "c1",
        code: "CAT-MON",
        name: "Patient Monitors",
        requires_calibration: true,
        default_useful_life_years: 5,
        default_depreciation_method: "straight_line",
      },
    ]);
    const asset = {
      id: "a1",
      asset_code: "AST-MON-001",
      asset_tag_number: "TAG-MON-001",
      serial_number: "SN-MON-1",
      barcode_value: "TAG-MON-001",
      qr_code_payload: "LKSH:ASSET:AST-MON-001:TAG-MON-001",
      name: "Multipara Monitor",
      category: "c1",
      category_name: "Patient Monitors",
      manufacturer: "Philips",
      model_number: "IntelliVue",
      acquisition_source: "purchase",
      acquisition_cost: "50000.00",
      net_book_value: "50000.00",
      current_department: "d1",
      department_name: "ICU",
      location_label: "ICU Bay 1",
      responsible_employee_name: "Kiran Verma",
      operational_status: "operational",
      condition: "good",
    };
    vi.mocked(api.fetchAssets).mockResolvedValue([asset]);
    vi.mocked(api.fetchAssetDetail).mockResolvedValue({
      ...asset,
      depreciation_preview: {
        method: "straight_line",
        annual_depreciation: "10000.00",
        monthly_depreciation: "833.33",
        net_book_value: "50000.00",
      },
      status_history: [],
      allocations: [],
      transfers: [],
      work_orders: [],
      breakdowns: [],
      calibrations: [],
    });
    vi.mocked(api.fetchAssetTransfers).mockResolvedValue([]);
    vi.mocked(api.fetchMaintenancePlans).mockResolvedValue([]);
    vi.mocked(api.fetchWorkOrders).mockResolvedValue([
      {
        id: "wo1",
        work_order_number: "WO-000001",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        maintenance_type: "corrective",
        priority: "high",
        description: "Replace NIBP cuff hose",
        status: "open",
        planned_date: null,
        total_cost: "0.00",
      },
    ]);
    vi.mocked(api.fetchBreakdowns).mockResolvedValue([]);
    vi.mocked(api.fetchCalibrations).mockResolvedValue([]);
    vi.mocked(api.fetchContracts).mockResolvedValue([
      {
        id: "con1",
        contract_number: "AMC-2026-01",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        contract_type: "amc",
        provider_name: "Philips Care",
        start_date: "2026-01-01",
        end_date: "2026-12-31",
        contract_value: "12000.00",
        status: "active",
      },
    ]);
    vi.mocked(api.fetchVerifications).mockResolvedValue([
      {
        id: "ver1",
        verification_code: "AUDIT-2026-Q4",
        audit_period: "2026 Q4",
        verification_date: "2026-12-20",
        results: [],
      },
    ]);
    vi.mocked(api.fetchDisposals).mockResolvedValue([
      {
        id: "disp1",
        disposal_number: "ASTD-000001",
        asset: "a1",
        asset_code: "AST-MON-001",
        asset_name: "Multipara Monitor",
        disposal_method: "scrap",
        reason: "Old unit",
        book_value_at_disposal: "50000.00",
        status: "requested",
        finance_posting_reference: "",
      },
    ]);
    vi.mocked(api.allocateAsset).mockResolvedValue({
      id: "al1",
      asset: "a1",
      asset_code: "AST-MON-001",
      department: "d2",
      department_name: "Operation Theatre",
      location_label: "OT-1",
      responsible_employee: null,
      allocation_date: "2026-12-21",
      is_current: true,
      remarks: "",
      created_at: "2026-12-21T10:00:00Z",
    });
    vi.mocked(api.closeWorkOrder).mockResolvedValue({
      id: "wo1",
      work_order_number: "WO-000001",
      asset: "a1",
      asset_code: "AST-MON-001",
      asset_name: "Multipara Monitor",
      maintenance_type: "corrective",
      priority: "high",
      description: "Replace NIBP cuff hose",
      status: "closed",
      planned_date: null,
      total_cost: "2250.00",
    });
    vi.mocked(api.updateContract).mockResolvedValue({
      id: "con1",
      contract_number: "AMC-2026-01",
      asset: "a1",
      asset_code: "AST-MON-001",
      asset_name: "Multipara Monitor",
      contract_type: "amc",
      provider_name: "Philips Care",
      start_date: "2026-01-01",
      end_date: "2026-12-31",
      contract_value: "12000.00",
      status: "renewed",
    });
    vi.mocked(api.createVerificationResult).mockResolvedValue({
      id: "vr1",
      verification: "ver1",
      asset: "a1",
      asset_code: "AST-MON-001",
      observed_location: "ICU Bay 1",
      observed_condition: "good",
      outcome: "verified",
      remarks: "Tag matched",
    });
    vi.mocked(api.rejectDisposal).mockResolvedValue({
      id: "disp1",
      disposal_number: "ASTD-000001",
      asset: "a1",
      asset_code: "AST-MON-001",
      asset_name: "Multipara Monitor",
      disposal_method: "scrap",
      reason: "Old unit",
      book_value_at_disposal: "50000.00",
      status: "rejected",
      finance_posting_reference: "",
      remarks: "Retain as backup unit",
    });

    render(<AssetWorkspace portal={facilitiesPortal} />);
    await waitFor(() => expect(screen.getByText("₹50000.00")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Asset Register & Transfers" }));
    fireEvent.click(await screen.findByRole("button", { name: "Manage" }));
    const allocSelect = await screen.findByLabelText("Allocation Department");
    fireEvent.change(allocSelect, { target: { value: "d2" } });
    fireEvent.click(screen.getByRole("button", { name: "Allocate Asset" }));
    await waitFor(() =>
      expect(api.allocateAsset).toHaveBeenCalledWith(
        "a1",
        expect.objectContaining({ department_id: "d2" }),
      ),
    );
    expect(screen.getByLabelText("Destination Department")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "PM, Breakdowns & WOs" }));
    fireEvent.change(screen.getByLabelText("Work performed WO-000001"), {
      target: { value: "Replaced NIBP hose" },
    });
    fireEvent.change(screen.getByLabelText("Labor cost WO-000001"), { target: { value: "500.00" } });
    fireEvent.change(screen.getByLabelText("Parts cost WO-000001"), { target: { value: "1000.00" } });
    fireEvent.change(screen.getByLabelText("Service cost WO-000001"), { target: { value: "750.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Close WO" }));
    await waitFor(() =>
      expect(api.closeWorkOrder).toHaveBeenCalledWith("wo1", {
        work_performed: "Replaced NIBP hose",
        spare_parts_summary: "",
        labor_cost: "500.00",
        parts_cost: "1000.00",
        service_cost: "750.00",
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Calibration & AMC" }));
    fireEvent.click(screen.getByRole("button", { name: "Mark Renewed" }));
    await waitFor(() => expect(api.updateContract).toHaveBeenCalledWith("con1", { status: "renewed" }));

    fireEvent.click(screen.getByRole("button", { name: "Verification & Disposal" }));
    fireEvent.change(screen.getByLabelText("Observed Location"), { target: { value: "ICU Bay 1" } });
    fireEvent.change(screen.getByLabelText("Verification Remarks"), { target: { value: "Tag matched" } });
    fireEvent.click(screen.getByRole("button", { name: "Record Check" }));
    await waitFor(() =>
      expect(api.createVerificationResult).toHaveBeenCalledWith({
        verification: "ver1",
        asset: "a1",
        observed_location: "ICU Bay 1",
        observed_condition: "good",
        outcome: "verified",
        remarks: "Tag matched",
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.change(screen.getByLabelText("Disposal Rejection Reason"), {
      target: { value: "Retain as backup unit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm Reject" }));
    await waitFor(() => expect(api.rejectDisposal).toHaveBeenCalledWith("disp1", "Retain as backup unit"));
  });

  it("renders read-only asset overview cleanly when secondary endpoints return AUTH_PERMISSION_DENIED", async () => {
    const authDenied = {
      error: {
        code: "AUTH_PERMISSION_DENIED",
        message: "Required permission scope is not granted.",
        details: null,
        request_id: null,
        retryable: false,
        field_errors: null,
      },
    };
    vi.mocked(api.fetchAssetOverview).mockResolvedValue({
      total_assets: 4,
      operational_assets: 4,
      under_maintenance_assets: 0,
      quarantined_assets: 0,
      disposed_assets: 0,
      total_net_book_value: "120000.00",
      open_work_orders: 0,
      open_breakdowns: 0,
      overdue_pm_plans: 0,
      overdue_calibrations: 0,
      expiring_contracts_30d: 0,
    });
    vi.mocked(api.fetchAstDepartments).mockResolvedValue([]);
    vi.mocked(api.fetchAssetCategories).mockRejectedValue(authDenied);
    vi.mocked(api.fetchAssets).mockResolvedValue([]);
    vi.mocked(api.fetchAssetTransfers).mockRejectedValue(authDenied);
    vi.mocked(api.fetchMaintenancePlans).mockRejectedValue(authDenied);
    vi.mocked(api.fetchWorkOrders).mockRejectedValue(authDenied);
    vi.mocked(api.fetchBreakdowns).mockRejectedValue(authDenied);
    vi.mocked(api.fetchCalibrations).mockRejectedValue(authDenied);
    vi.mocked(api.fetchContracts).mockRejectedValue(authDenied);
    vi.mocked(api.fetchVerifications).mockRejectedValue(authDenied);
    vi.mocked(api.fetchDisposals).mockRejectedValue(authDenied);

    render(<AssetWorkspace portal={facilitiesPortal} />);
    expect(await screen.findByText("Biomedical, IT & Facility Asset Lifecycle")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
