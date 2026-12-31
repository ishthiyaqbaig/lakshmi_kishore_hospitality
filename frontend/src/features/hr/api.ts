import { apiRequest, type ApiErrorEnvelope, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  HrCredential,
  HrDepartment,
  HrDesignation,
  HrEmergencyContact,
  HrEmployeeDetail,
  HrEmployeeDocument,
  HrEmployeeSummary,
  HrEmploymentType,
  HrLeaveRecord,
  HrLifecycleEvent,
  HrOnboardingRecord,
  HrOverviewMetrics,
  HrPerformanceReview,
  HrQualification,
  HrRecruitmentRecord,
  HrTrainingRecord,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : null;
}

export function extractHrError(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    if (apiErr.error.field_errors) {
      const firstField = Object.entries(apiErr.error.field_errors)[0];
      if (firstField && firstField[1]?.length) {
        return `${firstField[0]}: ${firstField[1][0]}`;
      }
    }
    return apiErr.error.message;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "An unexpected HR operation error occurred.";
}

export async function fetchHrOverview(): Promise<HrOverviewMetrics> {
  const res = await apiRequest<HrOverviewMetrics>("/hr/overview/");
  return res.data;
}

export async function fetchAdminDepartments(): Promise<HrDepartment[]> {
  const res = await apiRequest<HrDepartment[]>("/admin/departments/?page_size=100");
  return res.data;
}

export async function fetchDesignations(): Promise<HrDesignation[]> {
  const res = await apiRequest<HrDesignation[]>("/hr/designations/?page_size=100");
  return res.data;
}

export async function createDesignation(payload: {
  code: string;
  name: string;
  department?: string | null;
  category: string;
  grade_level?: string;
}): Promise<HrDesignation> {
  const res = await apiRequest<HrDesignation>("/hr/designations/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchEmploymentTypes(): Promise<HrEmploymentType[]> {
  const res = await apiRequest<HrEmploymentType[]>("/hr/employment-types/?page_size=100");
  return res.data;
}

export async function createEmploymentType(payload: {
  code: string;
  name: string;
  description?: string;
}): Promise<HrEmploymentType> {
  const res = await apiRequest<HrEmploymentType>("/hr/employment-types/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchEmployees(params: {
  q?: string;
  department_id?: string;
  employment_status?: string;
  page?: number;
  page_size?: number;
}): Promise<ApiSuccessEnvelope<HrEmployeeSummary[]>> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.department_id) qs.set("department_id", params.department_id);
  if (params.employment_status) qs.set("employment_status", params.employment_status);
  if (params.page) qs.set("page", String(params.page));
  qs.set("page_size", String(params.page_size ?? 15));
  return apiRequest<HrEmployeeSummary[]>(`/hr/employees/?${qs.toString()}`);
}

export async function fetchEmployeeDetail(id: string): Promise<HrEmployeeDetail> {
  const res = await apiRequest<HrEmployeeDetail>(`/hr/employees/${id}/`);
  return res.data;
}

export async function registerEmployee(
  payload: Record<string, unknown>,
): Promise<HrEmployeeDetail> {
  const res = await apiRequest<HrEmployeeDetail>("/hr/employees/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateEmployee(
  id: string,
  payload: Record<string, unknown>,
): Promise<HrEmployeeDetail> {
  const res = await apiRequest<HrEmployeeDetail>(`/hr/employees/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchLifecycleEvents(employeeId: string): Promise<HrLifecycleEvent[]> {
  const res = await apiRequest<HrLifecycleEvent[]>(
    `/hr/employees/${employeeId}/lifecycle/?page_size=50`,
  );
  return res.data;
}

export async function transitionLifecycle(
  employeeId: string,
  payload: {
    event_type: string;
    effective_date: string;
    to_department?: string | null;
    to_designation?: string | null;
    to_status?: string;
    reason?: string;
  },
): Promise<HrEmployeeDetail> {
  const res = await apiRequest<HrEmployeeDetail>(`/hr/employees/${employeeId}/lifecycle/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchEmployeeDocuments(employeeId: string): Promise<HrEmployeeDocument[]> {
  const res = await apiRequest<HrEmployeeDocument[]>(
    `/hr/employees/${employeeId}/documents/?page_size=50`,
  );
  return res.data;
}

export async function uploadEmployeeDocument(
  employeeId: string,
  formData: FormData,
): Promise<HrEmployeeDocument> {
  const headers = new Headers();
  headers.set("Accept", "application/json");
  const csrfToken = getCookie("csrftoken");
  if (csrfToken) headers.set("X-CSRFToken", csrfToken);

  const response = await fetch(`${API_BASE}/hr/employees/${employeeId}/documents/`, {
    method: "POST",
    body: formData,
    headers,
    credentials: "include",
  });
  const payload = await response.json();
  if (!response.ok) {
    throw payload as ApiErrorEnvelope;
  }
  return (payload as ApiSuccessEnvelope<HrEmployeeDocument>).data;
}

export async function downloadEmployeeDocument(
  documentId: string,
  filename: string,
): Promise<void> {
  const response = await fetch(`${API_BASE}/hr/documents/${documentId}/download/`, {
    method: "GET",
    credentials: "include",
  });
  if (!response.ok) {
    throw new Error("Unable to download document (unauthorized or missing).");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export async function fetchQualifications(employeeId: string): Promise<HrQualification[]> {
  const res = await apiRequest<HrQualification[]>(
    `/hr/employees/${employeeId}/qualifications/?page_size=50`,
  );
  return res.data;
}

export async function createQualification(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrQualification> {
  const res = await apiRequest<HrQualification>(`/hr/employees/${employeeId}/qualifications/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchCredentials(employeeId: string): Promise<HrCredential[]> {
  const res = await apiRequest<HrCredential[]>(
    `/hr/employees/${employeeId}/credentials/?page_size=50`,
  );
  return res.data;
}

export async function createCredential(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrCredential> {
  const res = await apiRequest<HrCredential>(`/hr/employees/${employeeId}/credentials/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function verifyCredential(
  credentialId: string,
  verification_status: string,
): Promise<HrCredential> {
  const res = await apiRequest<HrCredential>(`/hr/credentials/${credentialId}/verify/`, {
    method: "POST",
    body: JSON.stringify({ verification_status }),
  });
  return res.data;
}

export async function fetchExpiringCredentials(withinDays = 30): Promise<HrCredential[]> {
  const res = await apiRequest<HrCredential[]>(
    `/hr/credentials/expiring/?within_days=${withinDays}&page_size=50`,
  );
  return res.data;
}

export async function fetchLeaveRecords(employeeId: string): Promise<HrLeaveRecord[]> {
  const res = await apiRequest<HrLeaveRecord[]>(
    `/hr/employees/${employeeId}/leave-records/?page_size=50`,
  );
  return res.data;
}

export async function createLeaveRecord(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrLeaveRecord> {
  const res = await apiRequest<HrLeaveRecord>(`/hr/employees/${employeeId}/leave-records/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchTrainingRecords(employeeId: string): Promise<HrTrainingRecord[]> {
  const res = await apiRequest<HrTrainingRecord[]>(
    `/hr/employees/${employeeId}/training/?page_size=50`,
  );
  return res.data;
}

export async function createTrainingRecord(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrTrainingRecord> {
  const res = await apiRequest<HrTrainingRecord>(`/hr/employees/${employeeId}/training/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchPerformanceReviews(employeeId: string): Promise<HrPerformanceReview[]> {
  const res = await apiRequest<HrPerformanceReview[]>(
    `/hr/employees/${employeeId}/performance/?page_size=50`,
  );
  return res.data;
}

export async function createPerformanceReview(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrPerformanceReview> {
  const res = await apiRequest<HrPerformanceReview>(`/hr/employees/${employeeId}/performance/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchEmergencyContacts(employeeId: string): Promise<HrEmergencyContact[]> {
  const res = await apiRequest<HrEmergencyContact[]>(
    `/hr/employees/${employeeId}/emergency-contacts/?page_size=50`,
  );
  return res.data;
}

export async function createEmergencyContact(
  employeeId: string,
  payload: Record<string, unknown>,
): Promise<HrEmergencyContact> {
  const res = await apiRequest<HrEmergencyContact>(
    `/hr/employees/${employeeId}/emergency-contacts/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
  return res.data;
}

export async function fetchRecruitmentRecords(statusFilter = ""): Promise<HrRecruitmentRecord[]> {
  const qs = statusFilter ? `&status=${encodeURIComponent(statusFilter)}` : "";
  const res = await apiRequest<HrRecruitmentRecord[]>(`/hr/recruitment/?page_size=50${qs}`);
  return res.data;
}

export async function createRecruitmentRecord(
  payload: Record<string, unknown>,
): Promise<HrRecruitmentRecord> {
  const res = await apiRequest<HrRecruitmentRecord>("/hr/recruitment/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function updateRecruitmentRecord(
  id: string,
  payload: Record<string, unknown>,
): Promise<HrRecruitmentRecord> {
  const res = await apiRequest<HrRecruitmentRecord>(`/hr/recruitment/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function hireCandidate(
  id: string,
  payload: { joining_date: string; iam_access_requested: boolean },
): Promise<HrOnboardingRecord> {
  const res = await apiRequest<HrOnboardingRecord>(`/hr/recruitment/${id}/hire/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchOnboardingRecords(): Promise<HrOnboardingRecord[]> {
  const res = await apiRequest<HrOnboardingRecord[]>("/hr/onboarding/?page_size=50");
  return res.data;
}

export async function updateOnboardingRecord(
  id: string,
  payload: Record<string, unknown>,
): Promise<HrOnboardingRecord> {
  const res = await apiRequest<HrOnboardingRecord>(`/hr/onboarding/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function approveLeaveRecord(id: string): Promise<HrLeaveRecord> {
  const res = await apiRequest<HrLeaveRecord>(`/hr/leave-records/${id}/approve/`, {
    method: "POST",
    body: JSON.stringify({}),
  });
  return res.data;
}

export async function rejectLeaveRecord(id: string, reason: string): Promise<HrLeaveRecord> {
  const res = await apiRequest<HrLeaveRecord>(`/hr/leave-records/${id}/reject/`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
  return res.data;
}

export async function downloadHrEmployeesCsv(): Promise<Blob> {
  const base = import.meta.env.VITE_API_BASE_URL || "/api/v1";
  const res = await fetch(`${base}/hr/employees/export.csv`, {
    method: "GET",
    credentials: "include",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.blob();
}
