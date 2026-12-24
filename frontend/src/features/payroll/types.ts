export interface PayrollPeriod {
  id: string;
  code: string;
  name: string;
  period_year: number;
  period_month: number;
  start_date: string;
  end_date: string;
  payment_due_date: string | null;
  standard_working_days: number;
  status: string;
}

export interface PayrollRun {
  id: string;
  run_number: string;
  period: string;
  period_code: string;
  period_name: string;
  is_adjustment_run: boolean;
  status: string;
  employee_count: number;
  flagged_count: number;
  total_gross: string;
  total_deductions: string;
  total_net_pay: string;
  total_employer_contributions: string;
  rejection_reason: string;
  notes: string;
  created_at: string;
}

export interface PayrollEmployeeRecord {
  id: string;
  payroll_run: string;
  run_number: string;
  run_status: string;
  period: string;
  period_code: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  designation_name: string;
  payslip_number: string;
  working_days: number;
  payable_days: string;
  present_days: string;
  paid_leave_days: string;
  unpaid_leave_days: string;
  overtime_hours: string;
  night_shifts_count: number;
  validation_flags: Array<{ code: string; severity: string; message: string }>;
  has_blocking_flags: boolean;
  earnings_breakdown: Record<string, string>;
  deductions_breakdown: Record<string, string>;
  base_salary: string;
  gross_earnings: string;
  statutory_deductions: string;
  other_deductions: string;
  total_deductions: string;
  net_pay: string;
  is_paid: boolean;
  paid_at: string | null;
}

export interface SalaryComponent {
  id: string;
  code: string;
  name: string;
  component_type: "earning" | "deduction";
  calculation_method: string;
  default_value: string;
  is_taxable: boolean;
  is_prorated: boolean;
  statutory_type: string;
  is_active: boolean;
}

export interface SalaryStructure {
  id: string;
  code: string;
  name: string;
  description: string;
  designation_name: string;
  employment_type_name: string;
  effective_from: string;
  version: number;
  is_active: boolean;
  components: Array<{
    id: string;
    component_code: string;
    component_name: string;
    component_type: string;
    calculation_method: string;
    value: string;
  }>;
}

export interface StatutoryConfiguration {
  id: string;
  code: string;
  name: string;
  statutory_type: string;
  employee_rate_percent: string;
  employer_rate_percent: string;
  wage_ceiling: string | null;
  flat_monthly_amount: string;
  effective_from: string;
  is_active: boolean;
}

export interface EmployeePayrollProfile {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  payroll_code: string;
  is_payroll_eligible: boolean;
  payment_mode: string;
  tax_regime: string;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable: boolean;
}

export interface EmployeeCompensation {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  salary_structure: string;
  structure_code: string;
  structure_name: string;
  base_monthly_salary: string;
  effective_from: string;
  effective_to: string | null;
  revision_reason: string;
  is_current: boolean;
}

export interface EmployeeDeductionAdvance {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  reference_code: string;
  deduction_type: string;
  description: string;
  total_amount: string;
  monthly_installment: string;
  recovered_amount: string;
  status: string;
}

export interface PayrollAccountingBatch {
  id: string;
  batch_reference: string;
  hospital_id: string | null;
  payroll_run: string;
  run_number: string;
  status: string;
  total_debit: string;
  total_credit: string;
  journal_lines: Array<{
    mapping_key?: string;
    account_code?: string;
    account_name?: string;
    debit: string;
    credit: string;
  }>;
}

export interface PayrollDashboardSummary {
  eligible_employees_count: number;
  active_advances_count: number;
  pending_approvals_count: number;
  latest_period: {
    id: string;
    code: string;
    name: string;
    status: string;
  } | null;
  latest_run: {
    id: string;
    run_number: string;
    status: string;
    employee_count: number;
    flagged_count: number;
    total_gross: string;
    total_deductions: string;
    total_net_pay: string;
  } | null;
}
