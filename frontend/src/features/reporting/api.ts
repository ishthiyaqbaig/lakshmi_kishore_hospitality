import { apiRequest } from "@/lib/api/client";

export interface ReportingSection {
  report_key?: string;
  source_status?: "complete" | "partial" | "unavailable" | string;
  includes_patient_data?: boolean;
  [key: string]: unknown;
}

export interface ReportingDashboardPayload {
  report_key: string;
  hospital_code: string;
  department_code: string | null;
  date_from: string;
  date_to: string;
  source_status: "complete" | "partial" | "unavailable" | string;
  includes_patient_data: boolean;
  role_scope: {
    role_code: string;
    workspace_slug: string;
    scope_level: string;
    aggregate_only: boolean;
    patient_drilldown_authorized: boolean;
    restricted_sections: string[];
    privacy_note: string;
  };
  sections: Record<string, ReportingSection>;
  unavailable_dependencies: Array<{ module_code: string; app_label: string; status: string }>;
}

export interface ReportingFilterParams {
  date_from?: string;
  date_to?: string;
  department_id?: string;
  doctor_id?: string;
  status?: string;
  ordering?: string;
  search?: string;
  page?: number;
  page_size?: number;
}

export interface ReportExportManifest {
  id: string;
  export_number: string;
  report_key: string;
  export_format: "pdf" | "xlsx";
  date_from: string;
  date_to: string;
  source_status: string;
  row_count: number;
  byte_size: number;
  exported_at: string;
}

function buildQuery(filters: ReportingFilterParams = {}): string {
  const qs = new URLSearchParams();
  if (filters.date_from) qs.set("date_from", filters.date_from);
  if (filters.date_to) qs.set("date_to", filters.date_to);
  if (filters.department_id) qs.set("department_id", filters.department_id);
  if (filters.doctor_id) qs.set("doctor_id", filters.doctor_id);
  if (filters.status) qs.set("status", filters.status);
  if (filters.ordering) qs.set("ordering", filters.ordering);
  if (filters.search) qs.set("search", filters.search);
  if (filters.page) qs.set("page", String(filters.page));
  if (filters.page_size) qs.set("page_size", String(filters.page_size));
  const raw = qs.toString();
  return raw ? `?${raw}` : "";
}

export async function getReportingDashboard(): Promise<ReportingDashboardPayload> {
  const response = await apiRequest<ReportingDashboardPayload>("/reports/dashboard/");
  return response.data;
}

export async function getReportingSection(
  endpoint:
    | "patient-volumes"
    | "clinical-volumes"
    | "appointments"
    | "bed-occupancy"
    | "lab-volumes"
    | "pharmacy-stock"
    | "financial-summary"
    | "department-summaries"
    | "hr-summary"
    | "attendance-summary"
    | "payroll-summary"
    | "finance-expenses"
    | "nursing-mar"
    | "ot-utilization"
    | "asset-maintenance"
    | "reconciliation",
  filters: ReportingFilterParams = {}
): Promise<ReportingSection> {
  const response = await apiRequest<ReportingSection>(`/reports/${endpoint}/${buildQuery(filters)}`);
  return response.data;
}

export async function getPatientDrilldown(filters: ReportingFilterParams = {}) {
  const response = await apiRequest<Array<Record<string, unknown>>>(
    `/reports/patient-drilldown/${buildQuery(filters)}`
  );
  return response;
}

export async function getReportExports(reportKey?: string) {
  const qs = reportKey ? `?report_key=${encodeURIComponent(reportKey)}` : "";
  const response = await apiRequest<ReportExportManifest[]>(`/reports/exports/${qs}`);
  return response.data;
}

export async function createReportExport(payload: {
  report_key: string;
  export_format: "pdf" | "xlsx";
  date_from?: string;
  date_to?: string;
  department_id?: string;
  search?: string;
}): Promise<ReportExportManifest> {
  const response = await apiRequest<ReportExportManifest>("/reports/exports/", {
    method: "POST",
    headers: { "Idempotency-Key": crypto.randomUUID() },
    body: JSON.stringify(payload),
  });
  return response.data;
}

export function buildDirectExportUrl(
  reportKey: string,
  exportFormat: "pdf" | "xlsx",
  filters: ReportingFilterParams = {}
): string {
  const qs = new URLSearchParams({
    report_key: reportKey,
    export_format: exportFormat,
    download: "true",
  });
  if (filters.date_from) qs.set("date_from", filters.date_from);
  if (filters.date_to) qs.set("date_to", filters.date_to);
  if (filters.department_id) qs.set("department_id", filters.department_id);
  if (filters.doctor_id) qs.set("doctor_id", filters.doctor_id);
  if (filters.status) qs.set("status", filters.status);
  if (filters.ordering) qs.set("ordering", filters.ordering);
  if (filters.search) qs.set("search", filters.search);
  return `/api/v1/reports/export/?${qs.toString()}`;
}
