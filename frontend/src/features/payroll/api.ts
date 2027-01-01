import { apiRequest, type ApiErrorEnvelope } from "@/lib/api/client";

import type {
  EmployeeCompensation,
  EmployeeDeductionAdvance,
  EmployeePayrollProfile,
  PayrollAccountingBatch,
  PayrollDashboardSummary,
  PayrollEmployeeRecord,
  PayrollPeriod,
  PayrollRun,
  SalaryComponent,
  SalaryStructure,
  StatutoryConfiguration,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export function extractPayrollError(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    if (apiErr.error.field_errors) {
      const firstField = Object.entries(apiErr.error.field_errors)[0];
      if (firstField && firstField[1]?.length) {
        return `${firstField[0]}: ${firstField[1][0]}`;
      }
    }
    return apiErr.error.message || "Payroll request failed.";
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "Payroll request failed.";
}

export async function fetchPayrollOverview(): Promise<PayrollDashboardSummary> {
  const res = await apiRequest<PayrollDashboardSummary>("/payroll/overview/");
  return res.data;
}

export async function fetchPayrollPeriods(): Promise<PayrollPeriod[]> {
  const res = await apiRequest<PayrollPeriod[]>("/payroll/periods/?page_size=50");
  return res.data;
}

export async function createPayrollPeriod(payload: {
  code: string;
  name: string;
  period_year: number;
  period_month: number;
  start_date: string;
  end_date: string;
  standard_working_days: number;
}): Promise<PayrollPeriod> {
  const res = await apiRequest<PayrollPeriod>("/payroll/periods/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchPayrollRuns(): Promise<PayrollRun[]> {
  const res = await apiRequest<PayrollRun[]>("/payroll/runs/?page_size=50");
  return res.data;
}

export async function createPayrollRun(payload: {
  period_id: string;
  is_adjustment_run?: boolean;
  notes?: string;
}): Promise<PayrollRun> {
  const res = await apiRequest<PayrollRun>("/payroll/runs/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function runPayrollAction(
  runId: string,
  action: "calculate" | "submit" | "approve" | "reject",
  body: Record<string, unknown> = {},
): Promise<PayrollRun> {
  const res = await apiRequest<PayrollRun>(`/payroll/runs/${runId}/${action}/`, {
    method: "POST",
    body: JSON.stringify(body),
  });
  return res.data;
}

export async function fetchPayrollEmployeeRecords(
  runId?: string,
): Promise<PayrollEmployeeRecord[]> {
  const query = runId
    ? `?payroll_run_id=${encodeURIComponent(runId)}&page_size=100`
    : "?page_size=100";
  const res = await apiRequest<PayrollEmployeeRecord[]>(`/payroll/records/${query}`);
  return res.data;
}

export async function recordPayrollPayment(payload: {
  payroll_record_id: string;
  payment_mode?: string;
  transaction_reference?: string;
  remarks?: string;
}): Promise<void> {
  await apiRequest("/payroll/payments/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchSalaryComponents(): Promise<SalaryComponent[]> {
  const res = await apiRequest<SalaryComponent[]>("/payroll/components/?page_size=100");
  return res.data;
}

export async function createSalaryComponent(payload: {
  code: string;
  name: string;
  component_type: "earning" | "deduction";
  calculation_method: string;
  default_value: string;
}): Promise<SalaryComponent> {
  const res = await apiRequest<SalaryComponent>("/payroll/components/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchSalaryStructures(): Promise<SalaryStructure[]> {
  const res = await apiRequest<SalaryStructure[]>("/payroll/structures/?page_size=50");
  return res.data;
}

export async function createSalaryStructure(payload: {
  code: string;
  name: string;
  effective_from: string;
  description?: string;
}): Promise<SalaryStructure> {
  const res = await apiRequest<SalaryStructure>("/payroll/structures/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function fetchStatutoryConfigs(): Promise<StatutoryConfiguration[]> {
  const res = await apiRequest<StatutoryConfiguration[]>("/payroll/statutory-configs/?page_size=50");
  return res.data;
}

export async function fetchPayrollProfiles(): Promise<EmployeePayrollProfile[]> {
  const res = await apiRequest<EmployeePayrollProfile[]>("/payroll/profiles/?page_size=100");
  return res.data;
}

export async function createPayrollProfile(payload: {
  employee: string;
  payroll_code: string;
  is_payroll_eligible: boolean;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable: boolean;
  notes: string;
}): Promise<EmployeePayrollProfile> {
  const res = await apiRequest<EmployeePayrollProfile>("/payroll/profiles/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function createEmployeeCompensation(payload: {
  employee_id: string;
  salary_structure_id: string;
  base_monthly_salary: string;
  effective_from: string;
  revision_reason: string;
}): Promise<EmployeeCompensation> {
  const res = await apiRequest<EmployeeCompensation>("/payroll/compensations/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function upsertSalaryStructureComponent(
  structureId: string,
  payload: { component_id: string; calculation_method: string; value: string; display_order?: number },
): Promise<void> {
  await apiRequest(`/payroll/structures/${structureId}/components/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchEmployeeCompensations(): Promise<EmployeeCompensation[]> {
  const res = await apiRequest<EmployeeCompensation[]>("/payroll/compensations/?page_size=100");
  return res.data;
}

export async function fetchDeductionAdvances(): Promise<EmployeeDeductionAdvance[]> {
  const res = await apiRequest<EmployeeDeductionAdvance[]>("/payroll/deductions/?page_size=100");
  return res.data;
}

export async function fetchAccountingBatches(): Promise<PayrollAccountingBatch[]> {
  const res = await apiRequest<PayrollAccountingBatch[]>(
    "/payroll/accounting-batches/?page_size=50",
  );
  return res.data;
}

export function getPayslipPdfUrl(recordId: string): string {
  return `${API_BASE}/payroll/records/${recordId}/payslip.pdf`;
}

export function getPayrollRegisterCsvUrl(runId: string): string {
  return `${API_BASE}/payroll/runs/${runId}/register.csv`;
}

export async function updatePayrollProfile(
  profileId: string,
  payload: Partial<{ is_payroll_eligible: boolean; payment_mode: string; tax_regime: string }>,
): Promise<EmployeePayrollProfile> {
  const res = await apiRequest<EmployeePayrollProfile>(`/payroll/profiles/${profileId}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  return res.data;
}

export async function createDeductionAdvance(payload: {
  employee: string;
  deduction_type: string;
  title: string;
  total_amount: string;
  installment_amount: string;
  start_date: string;
}): Promise<EmployeeDeductionAdvance> {
  const res = await apiRequest<EmployeeDeductionAdvance>("/payroll/deductions/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.data;
}
