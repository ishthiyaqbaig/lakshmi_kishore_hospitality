import { apiRequest, type ApiErrorEnvelope } from "@/lib/api/client";

import type {
  AssetAllocationRecord,
  AssetCategory,
  AssetDashboardSummary,
  AssetDetailResponse,
  AssetDisposalRecord,
  AssetTransfer,
  AssetVerification,
  AstDepartmentOption,
  BreakdownRecord,
  CalibrationRecord,
  HospitalAsset,
  MaintenancePlan,
  MaintenanceWorkOrder,
  WarrantyAmcContract,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export function extractAssetError(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    if (apiErr.error.field_errors) {
      const firstField = Object.entries(apiErr.error.field_errors)[0];
      if (firstField && firstField[1]?.length) {
        return `${firstField[0]}: ${firstField[1][0]}`;
      }
    }
    return apiErr.error.message || "Asset operation failed.";
  }
  if (err instanceof Error) return err.message;
  return "Asset operation failed.";
}

export async function fetchAssetOverview(): Promise<AssetDashboardSummary> {
  const res = await apiRequest<AssetDashboardSummary>("/assets/overview/");
  return res.data;
}

export async function fetchAstDepartments(): Promise<AstDepartmentOption[]> {
  try {
    const res = await apiRequest<AstDepartmentOption[]>("/admin/departments/?active_only=true&page_size=100");
    return res.data;
  } catch (err) {
    if (err && typeof err === "object" && "error" in err) {
      const code = (err as ApiErrorEnvelope).error.code;
      if (
        code === "AUTH_PERMISSION_DENIED" ||
        code === "PERMISSION_DENIED" ||
        code === "FORBIDDEN" ||
        code === "permission_denied"
      ) {
        return [];
      }
    }
    throw err;
  }
}

export async function fetchAssetCategories(): Promise<AssetCategory[]> {
  const res = await apiRequest<AssetCategory[]>("/assets/categories/?page_size=100");
  return res.data;
}

export async function createAssetCategory(payload: {
  code: string;
  name: string;
  requires_calibration?: boolean;
}): Promise<AssetCategory> {
  const res = await apiRequest<AssetCategory>("/assets/categories/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchAssets(search = ""): Promise<HospitalAsset[]> {
  const q = search.trim() ? `&search=${encodeURIComponent(search.trim())}` : "";
  const res = await apiRequest<HospitalAsset[]>(`/assets/assets/?page_size=100${q}`);
  return res.data;
}

export async function registerAsset(payload: {
  name: string;
  category: string;
  asset_tag_number?: string;
  serial_number?: string;
  manufacturer?: string;
  model_number?: string;
  acquisition_source?: string;
  acquisition_cost?: string;
  residual_value?: string;
  useful_life_years?: number;
  depreciation_method?: string;
  current_department?: string | null;
  location_label?: string;
  condition?: string;
}): Promise<HospitalAsset> {
  const res = await apiRequest<HospitalAsset>("/assets/assets/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchAssetDetail(assetId: string): Promise<AssetDetailResponse> {
  const res = await apiRequest<AssetDetailResponse>(`/assets/assets/${assetId}/`);
  return res.data;
}

export async function updateAsset(
  assetId: string,
  payload: {
    name?: string;
    category?: string;
    serial_number?: string | null;
    manufacturer?: string;
    model_number?: string;
    location_label?: string;
    condition?: string;
    acquisition_cost?: string;
  },
): Promise<HospitalAsset> {
  const res = await apiRequest<HospitalAsset>(`/assets/assets/${assetId}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function allocateAsset(
  assetId: string,
  payload: {
    department_id: string;
    location_label: string;
    responsible_employee_id?: string | null;
    remarks?: string;
  },
): Promise<AssetAllocationRecord> {
  const res = await apiRequest<AssetAllocationRecord>(`/assets/assets/${assetId}/allocate/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function transitionAssetStatus(
  assetId: string,
  payload: { new_status: string; new_condition?: string | null; reason?: string },
): Promise<HospitalAsset> {
  const res = await apiRequest<HospitalAsset>(`/assets/assets/${assetId}/status/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchAssetTransfers(): Promise<AssetTransfer[]> {
  const res = await apiRequest<AssetTransfer[]>("/assets/transfers/?page_size=50");
  return res.data;
}

export async function createAssetTransfer(payload: {
  asset: string;
  destination_department: string;
  destination_location: string;
  reason: string;
}): Promise<AssetTransfer> {
  const res = await apiRequest<AssetTransfer>("/assets/transfers/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function transferAction(
  transferId: string,
  action: "approve" | "receive" | "reject",
  reason?: string,
): Promise<AssetTransfer> {
  const res = await apiRequest<AssetTransfer>(`/assets/transfers/${transferId}/${action}/`, {
    method: "POST",
    body: JSON.stringify(reason ? { reason } : {}),
  });
  return res.data;
}

export async function fetchMaintenancePlans(): Promise<MaintenancePlan[]> {
  const res = await apiRequest<MaintenancePlan[]>("/assets/maintenance-plans/?page_size=50");
  return res.data;
}

export async function createMaintenancePlan(payload: {
  plan_code: string;
  asset: string;
  title: string;
  frequency: string;
  priority?: string;
  next_due_date: string;
  service_provider_name?: string;
  instructions?: string;
}): Promise<MaintenancePlan> {
  const res = await apiRequest<MaintenancePlan>("/assets/maintenance-plans/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function generateDueWorkOrders(): Promise<MaintenanceWorkOrder[]> {
  const res = await apiRequest<MaintenanceWorkOrder[]>("/assets/maintenance-plans/generate-due/", {
    method: "POST",
    body: JSON.stringify({}),
  });
  return res.data;
}

export async function fetchWorkOrders(): Promise<MaintenanceWorkOrder[]> {
  const res = await apiRequest<MaintenanceWorkOrder[]>("/assets/work-orders/?page_size=50");
  return res.data;
}

export async function createWorkOrder(payload: {
  asset: string;
  maintenance_type: string;
  breakdown?: string | null;
  priority?: string;
  description: string;
  planned_date?: string | null;
}): Promise<MaintenanceWorkOrder> {
  const res = await apiRequest<MaintenanceWorkOrder>("/assets/work-orders/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function closeWorkOrder(
  workOrderId: string,
  payload: {
    work_performed: string;
    spare_parts_summary?: string;
    labor_cost?: string;
    parts_cost?: string;
    service_cost?: string;
    closure_remarks?: string;
  },
): Promise<MaintenanceWorkOrder> {
  const res = await apiRequest<MaintenanceWorkOrder>(`/assets/work-orders/${workOrderId}/close/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchBreakdowns(): Promise<BreakdownRecord[]> {
  const res = await apiRequest<BreakdownRecord[]>("/assets/breakdowns/?page_size=50");
  return res.data;
}

export async function reportBreakdown(payload: {
  asset_id: string;
  problem_description: string;
  severity: string;
}): Promise<BreakdownRecord> {
  const res = await apiRequest<BreakdownRecord>("/assets/breakdowns/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCalibrations(): Promise<CalibrationRecord[]> {
  const res = await apiRequest<CalibrationRecord[]>("/assets/calibrations/?page_size=50");
  return res.data;
}

export async function recordCalibration(payload: {
  asset: string;
  calibration_type: string;
  calibration_date: string;
  due_date: string;
  provider_name: string;
  result: string;
  certificate_reference?: string;
  remarks?: string;
}): Promise<CalibrationRecord> {
  const res = await apiRequest<CalibrationRecord>("/assets/calibrations/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchContracts(): Promise<WarrantyAmcContract[]> {
  const res = await apiRequest<WarrantyAmcContract[]>("/assets/contracts/?page_size=50");
  return res.data;
}

export async function createContract(payload: {
  contract_number: string;
  asset: string;
  contract_type: string;
  provider_name: string;
  start_date: string;
  end_date: string;
  contract_value?: string;
}): Promise<WarrantyAmcContract> {
  const res = await apiRequest<WarrantyAmcContract>("/assets/contracts/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateContract(
  contractId: string,
  payload: {
    status?: string;
    end_date?: string;
    renewal_date?: string | null;
    contract_value?: string;
    coverage_details?: string;
  },
): Promise<WarrantyAmcContract> {
  const res = await apiRequest<WarrantyAmcContract>(`/assets/contracts/${contractId}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchVerifications(): Promise<AssetVerification[]> {
  const res = await apiRequest<AssetVerification[]>("/assets/verifications/?page_size=50");
  return res.data;
}

export async function createVerification(payload: {
  verification_code: string;
  audit_period: string;
  department?: string | null;
  verification_date: string;
  notes?: string;
}): Promise<AssetVerification> {
  const res = await apiRequest<AssetVerification>("/assets/verifications/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function createVerificationResult(payload: {
  verification: string;
  asset?: string | null;
  observed_location?: string;
  observed_condition?: string;
  outcome: string;
  remarks?: string;
}) {
  const res = await apiRequest<{
    id: string;
    verification: string;
    asset: string | null;
    asset_code: string;
    observed_location: string;
    observed_condition: string;
    outcome: string;
    remarks: string;
  }>("/assets/verification-results/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchDisposals(): Promise<AssetDisposalRecord[]> {
  const res = await apiRequest<AssetDisposalRecord[]>("/assets/disposals/?page_size=50");
  return res.data;
}

export async function requestDisposal(payload: {
  asset: string;
  disposal_method: string;
  reason: string;
  disposal_value?: string;
}): Promise<AssetDisposalRecord> {
  const res = await apiRequest<AssetDisposalRecord>("/assets/disposals/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function approveDisposal(disposalId: string): Promise<AssetDisposalRecord> {
  const res = await apiRequest<AssetDisposalRecord>(`/assets/disposals/${disposalId}/approve/`, {
    method: "POST",
    body: JSON.stringify({}),
  });
  return res.data;
}

export async function rejectDisposal(
  disposalId: string,
  reason: string,
): Promise<AssetDisposalRecord> {
  const res = await apiRequest<AssetDisposalRecord>(`/assets/disposals/${disposalId}/reject/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
  return res.data;
}

export function getAssetRegisterCsvUrl(): string {
  return `${API_BASE}/assets/assets/register.csv`;
}

export async function downloadAssetRegisterCsv(): Promise<void> {
  const response = await fetch(getAssetRegisterCsvUrl(), {
    method: "GET",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error(`Export failed with HTTP ${response.status}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "lksh-asset-register.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
