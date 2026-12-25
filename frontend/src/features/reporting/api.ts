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

export async function getReportingDashboard(): Promise<ReportingDashboardPayload> {
  const response = await apiRequest<ReportingDashboardPayload>("/reports/dashboard/");
  return response.data;
}
