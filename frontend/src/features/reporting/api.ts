import { apiRequest, apiUrl } from "@/lib/api/client";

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
  unavailable_dependencies: Array<{
    module_code: string;
    app_label: string;
    status: string;
  }>;
}

export interface ReportingFilters {
  date_from?: string;
  date_to?: string;
  department_id?: string;
}

function filterQuery(filters: ReportingFilters): string {
  const query = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value) query.set(key, value);
  });
  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

export async function getReportingDashboard(
  filters: ReportingFilters = {},
): Promise<ReportingDashboardPayload> {
  const response = await apiRequest<ReportingDashboardPayload>(
    `/reports/dashboard/${filterQuery(filters)}`,
  );
  return response.data;
}

export async function downloadReportingExport(
  filters: ReportingFilters,
  exportFormat: "pdf" | "xlsx",
): Promise<Blob> {
  const query = new URLSearchParams({
    report_key: "dashboard",
    export_format: exportFormat,
    download: "true",
  });
  Object.entries(filters).forEach(([key, value]) => {
    if (value) query.set(key, value);
  });
  const response = await fetch(apiUrl(`/reports/export/?${query.toString()}`), {
    credentials: "include",
    headers: {
      Accept:
        exportFormat === "pdf"
          ? "application/pdf"
          : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    },
  });
  if (!response.ok)
    throw new Error(
      "The report export was not authorized or could not be generated.",
    );
  return response.blob();
}
