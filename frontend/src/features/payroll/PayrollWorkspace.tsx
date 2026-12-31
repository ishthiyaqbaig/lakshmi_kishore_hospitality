import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Calculator, CheckCircle2, Download, FileText, Landmark, Plus, Wallet } from "lucide-react";

import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { fetchEmployees } from "@/features/hr/api";
import type { V4PortalMeta } from "@/features/iam/portals";
import { apiRequest } from "@/lib/api/client";

import {
  createDeductionAdvance,
  createPayrollPeriod,
  createPayrollProfile,
  createPayrollRun,
  createEmployeeCompensation,
  createSalaryComponent,
  createSalaryStructure,
  extractPayrollError,
  fetchAccountingBatches,
  fetchDeductionAdvances,
  fetchEmployeeCompensations,
  fetchPayrollEmployeeRecords,
  fetchPayrollOverview,
  fetchPayrollPeriods,
  fetchPayrollProfiles,
  fetchPayrollRuns,
  fetchSalaryComponents,
  fetchSalaryStructures,
  fetchStatutoryConfigs,
  getPayrollRegisterCsvUrl,
  updatePayrollProfile,
  getPayslipPdfUrl,
  recordPayrollPayment,
  runPayrollAction,
  upsertSalaryStructureComponent,
} from "./api";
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

type PayrollSubTab = "overview" | "runs" | "compensation" | "structures" | "finance";

const INPUT_CLASS =
  "w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-teal";

function statusTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (["approved", "paid", "completed", "posted"].includes(status)) return "ok";
  if (["calculated", "under_review", "partially_paid", "in_progress"].includes(status)) return "warn";
  if (["rejected", "failed", "cancelled"].includes(status)) return "error";
  return "neutral";
}

export function PayrollWorkspace({ portal }: { portal: V4PortalMeta }) {
  const [subTab, setSubTab] = useState<PayrollSubTab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [overview, setOverview] = useState<PayrollDashboardSummary | null>(null);
  const [periods, setPeriods] = useState<PayrollPeriod[]>([]);
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [records, setRecords] = useState<PayrollEmployeeRecord[]>([]);
  const [components, setComponents] = useState<SalaryComponent[]>([]);
  const [structures, setStructures] = useState<SalaryStructure[]>([]);
  const [statutoryConfigs, setStatutoryConfigs] = useState<StatutoryConfiguration[]>([]);
  const [profiles, setProfiles] = useState<EmployeePayrollProfile[]>([]);
  const [compensations, setCompensations] = useState<EmployeeCompensation[]>([]);
  const [advances, setAdvances] = useState<EmployeeDeductionAdvance[]>([]);
  const [batches, setBatches] = useState<PayrollAccountingBatch[]>([]);
  const [hrEmployees, setHrEmployees] = useState<Array<{ id: string; employee_code: string; full_name: string }>>([]);

  // Quick forms
  const [periodCode, setPeriodCode] = useState("2026-04");
  const [periodName, setPeriodName] = useState("April 2026");
  const [periodStart, setPeriodStart] = useState("2026-04-01");
  const [periodEnd, setPeriodEnd] = useState("2026-04-30");
  const [newRunPeriodId, setNewRunPeriodId] = useState("");
  const [isAdjustmentRun, setIsAdjustmentRun] = useState(false);
  const [advEmployeeId, setAdvEmployeeId] = useState("");
  const [advType, setAdvType] = useState("salary_advance");
  const [advTitle, setAdvTitle] = useState("");
  const [advTotal, setAdvTotal] = useState("");
  const [advInstallment, setAdvInstallment] = useState("");
  const [advStartDate, setAdvStartDate] = useState(new Date().toISOString().slice(0, 10));
  const [compCode, setCompCode] = useState("");
  const [compName, setCompName] = useState("");
  const [compType, setCompType] = useState<"earning" | "deduction">("earning");
  const [compMethod, setCompMethod] = useState("fixed");
  const [compValue, setCompValue] = useState("0.00");
  const [structCode, setStructCode] = useState("");
  const [structName, setStructName] = useState("");
  const [profileEmployeeId, setProfileEmployeeId] = useState("");
  const [profilePayrollCode, setProfilePayrollCode] = useState("");
  const [compEmployeeId, setCompEmployeeId] = useState("");
  const [compStructureId, setCompStructureId] = useState("");
  const [compBaseSalary, setCompBaseSalary] = useState("");
  const [compEffectiveFrom, setCompEffectiveFrom] = useState(new Date().toISOString().slice(0, 10));
  const [compRevisionReason, setCompRevisionReason] = useState("Synthetic demo compensation; not a real pay commitment.");
  const [componentStructureId, setComponentStructureId] = useState("");
  const [componentId, setComponentId] = useState("");
  const [componentLineValue, setComponentLineValue] = useState("");

  // Confirm dialog state
  const [pendingApproveRunId, setPendingApproveRunId] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, perList, runList, compList, strList, statList, profList, empCompList, advList, batchList] =
        await Promise.all([
          fetchPayrollOverview(),
          fetchPayrollPeriods(),
          fetchPayrollRuns(),
          fetchSalaryComponents(),
          fetchSalaryStructures(),
          fetchStatutoryConfigs(),
          fetchPayrollProfiles(),
          fetchEmployeeCompensations(),
          fetchDeductionAdvances(),
          fetchAccountingBatches(),
        ]);
      setOverview(ov);
      setPeriods(perList);
      setRuns(runList);
      setComponents(compList);
      setStructures(strList);
      setStatutoryConfigs(statList);
      setProfiles(profList);
      setCompensations(empCompList);
      setAdvances(advList);
      setBatches(batchList);
      if (perList.length > 0 && !newRunPeriodId) {
        setNewRunPeriodId(perList[0].id);
      }
      const activeRunId = selectedRunId || runList[0]?.id || "";
      setSelectedRunId(activeRunId);
      if (activeRunId) {
        const recs = await fetchPayrollEmployeeRecords(activeRunId);
        setRecords(recs);
      } else {
        setRecords([]);
      }
    } catch (err) {
      setError(extractPayrollError(err));
    } finally {
      setLoading(false);
    }
  }, [newRunPeriodId, selectedRunId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (subTab !== "compensation") return;
    void fetchEmployees({ page: 1, page_size: 100 })
      .then((result) => {
        setHrEmployees(result.data.map(({ id, employee_code, full_name }) => ({ id, employee_code, full_name })));
        setProfileEmployeeId((current) => current || result.data[0]?.id || "");
        setCompEmployeeId((current) => current || result.data[0]?.id || "");
      })
      .catch((err) => setError(extractPayrollError(err)));
  }, [subTab]);

  const handleSelectRun = async (runId: string) => {
    setSelectedRunId(runId);
    try {
      const recs = await fetchPayrollEmployeeRecords(runId);
      setRecords(recs);
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreatePeriod = async (e: FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    try {
      const dt = new Date(periodStart);
      await createPayrollPeriod({
        code: periodCode,
        name: periodName,
        period_year: dt.getUTCFullYear(),
        period_month: dt.getUTCMonth() + 1,
        start_date: periodStart,
        end_date: periodEnd,
        standard_working_days: 30,
      });
      setFeedback(`Created payroll period ${periodCode}.`);
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreateRun = async (e: FormEvent) => {
    e.preventDefault();
    if (!newRunPeriodId) return;
    setFeedback(null);
    try {
      const created = await createPayrollRun({
        period_id: newRunPeriodId,
        is_adjustment_run: isAdjustmentRun,
      });
      setSelectedRunId(created.id);
      setFeedback(`Created payroll run ${created.run_number}.`);
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleRunAction = async (
    runId: string,
    action: "calculate" | "submit" | "approve" | "reject",
  ) => {
    setFeedback(null);
    try {
      const updated = await runPayrollAction(
        runId,
        action,
        action === "reject" ? { reason: "Returned for payroll verification" } : {},
      );
      setFeedback(`Payroll run ${updated.run_number} moved to '${updated.status}'.`);
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleRecordPayment = async (recordId: string) => {
    setFeedback(null);
    try {
      await recordPayrollPayment({
        payroll_record_id: recordId,
        payment_mode: "bank_transfer",
      });
      setFeedback("Salary disbursement recorded.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreateComponent = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await createSalaryComponent({
        code: compCode,
        name: compName,
        component_type: compType,
        calculation_method: compMethod,
        default_value: compValue,
      });
      setCompCode("");
      setCompName("");
      setFeedback("Salary component created.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreateStructure = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await createSalaryStructure({
        code: structCode,
        name: structName,
        effective_from: new Date().toISOString().slice(0, 10),
      });
      setStructCode("");
      setStructName("");
      setFeedback("Salary structure created.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreatePayrollProfile = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createPayrollProfile({
        employee: profileEmployeeId,
        payroll_code: profilePayrollCode,
        is_payroll_eligible: false,
        pf_applicable: false,
        esi_applicable: false,
        pt_applicable: false,
        notes: "Synthetic demo profile. Eligibility remains off until approved statutory settings and Finance mappings are configured.",
      });
      setProfilePayrollCode("");
      setFeedback("Created an ineligible demo payroll profile. No statutory deductions or payment are configured.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleCreateCompensation = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createEmployeeCompensation({
        employee_id: compEmployeeId,
        salary_structure_id: compStructureId,
        base_monthly_salary: compBaseSalary,
        effective_from: compEffectiveFrom,
        revision_reason: compRevisionReason,
      });
      setFeedback("Added the synthetic compensation revision. The employee payroll profile remains ineligible.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const handleAttachStructureComponent = async (e: FormEvent) => {
    e.preventDefault();
    const component = components.find((item) => item.id === componentId);
    if (!component) return;
    setError(null);
    try {
      await upsertSalaryStructureComponent(componentStructureId, {
        component_id: component.id,
        calculation_method: component.calculation_method,
        value: componentLineValue || component.default_value,
      });
      setFeedback("Added the salary component to the selected structure.");
      await loadAll();
    } catch (err) {
      setError(extractPayrollError(err));
    }
  };

  const filteredRecords = records.filter((rec) => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return true;
    return (
      rec.employee_code.toLowerCase().includes(q) ||
      rec.employee_name.toLowerCase().includes(q) ||
      rec.payslip_number.toLowerCase().includes(q)
    );
  });

  if (loading && !overview) {
    return <LoadingState message="Loading Payroll Management (FR-PRL)..." />;
  }

  return (
    <div className="space-y-4">
      <Card className="v4-hero text-white" style={{ background: portal.accent }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-xs uppercase tracking-wider opacity-85">FR-PRL • Payroll Management</div>
            <h2 className="mt-1 text-xl font-semibold">Hospital Payroll, Statutory & Payslips</h2>
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["overview", "Dashboard"],
                ["runs", "Payroll Runs & Payslips"],
                ["compensation", "Profiles & Revisions"],
                ["structures", "Structures & Statutory"],
                ["finance", "Advances & Finance GL"],
              ] as const
            ).map(([key, label]) => (
              <Button
                key={key}
                type="button"
                variant={subTab === key ? "default" : "secondary"}
                className="px-3 py-1.5 text-xs"
                onClick={() => setSubTab(key)}
              >
                {label}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      {error ? <ErrorState message={error} onRetry={() => void loadAll()} /> : null}
      {feedback ? (
        <Card className="border-emerald-200 bg-emerald-50 text-sm text-emerald-900">
          {feedback}
        </Card>
      ) : null}

      {subTab === "overview" && overview ? (
        <div className="grid gap-4 md:grid-cols-4">
          <Card>
            <div className="text-xs text-muted">Eligible Staff</div>
            <div className="mt-1 text-2xl font-bold text-ink">{overview.eligible_employees_count}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Pending Approvals</div>
            <div className="mt-1 text-2xl font-bold text-ink">{overview.pending_approvals_count}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Active Advances</div>
            <div className="mt-1 text-2xl font-bold text-ink">{overview.active_advances_count}</div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Latest Net Payroll</div>
            <div className="mt-1 text-2xl font-bold text-ink">
              ₹{overview.latest_run?.total_net_pay ?? "0.00"}
            </div>
            {overview.latest_run ? (
              <div className="mt-1 flex items-center gap-2 text-xs text-muted">
                <span>{overview.latest_run.run_number}</span>
                <StatusBadge
                  label={overview.latest_run.status}
                  tone={statusTone(overview.latest_run.status)}
                />
              </div>
            ) : null}
          </Card>
        </div>
      ) : null}

      {subTab === "runs" ? (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink">
                <Plus className="h-4 w-4 text-teal" /> Create Payroll Period
              </h3>
              <form onSubmit={handleCreatePeriod} className="grid gap-2 sm:grid-cols-2">
                <input
                  className={INPUT_CLASS}
                  placeholder="Code (e.g. 2026-04)"
                  value={periodCode}
                  onChange={(e) => setPeriodCode(e.target.value)}
                  required
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Name (e.g. April 2026)"
                  value={periodName}
                  onChange={(e) => setPeriodName(e.target.value)}
                  required
                />
                <input
                  type="date"
                  className={INPUT_CLASS}
                  value={periodStart}
                  onChange={(e) => setPeriodStart(e.target.value)}
                  required
                />
                <input
                  type="date"
                  className={INPUT_CLASS}
                  value={periodEnd}
                  onChange={(e) => setPeriodEnd(e.target.value)}
                  required
                />
                <div className="sm:col-span-2">
                  <Button type="submit">Create Period</Button>
                </div>
              </form>
            </Card>

            <Card>
              <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink">
                <Calculator className="h-4 w-4 text-teal" /> Start Payroll Run
              </h3>
              <form onSubmit={handleCreateRun} className="flex flex-wrap items-center gap-2">
                <select
                  className={INPUT_CLASS}
                  value={newRunPeriodId}
                  onChange={(e) => setNewRunPeriodId(e.target.value)}
                  aria-label="Payroll Period"
                >
                  {periods.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code} — {p.name} ({p.status})
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-1.5 text-xs text-muted">
                  <input
                    type="checkbox"
                    checked={isAdjustmentRun}
                    onChange={(e) => setIsAdjustmentRun(e.target.checked)}
                  />
                  Adjustment run
                </label>
                <Button type="submit" disabled={!newRunPeriodId}>
                  New Run
                </Button>
              </form>
            </Card>
          </div>

          <Card>
            <h3 className="mb-3 text-sm font-semibold text-ink">Payroll Runs</h3>
            {runs.length === 0 ? (
              <EmptyState title="No payroll runs" description="Create a payroll period and start a payroll run." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 pr-3">Run #</th>
                      <th className="py-2 pr-3">Period</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Staff</th>
                      <th className="py-2 pr-3">Gross (INR)</th>
                      <th className="py-2 pr-3">Net Pay (INR)</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((run) => (
                      <tr key={run.id} className="border-b border-line/60">
                        <td className="py-2 pr-3 font-medium">
                          <button
                            type="button"
                            className="text-teal underline"
                            onClick={() => void handleSelectRun(run.id)}
                          >
                            {run.run_number}
                          </button>
                        </td>
                        <td className="py-2 pr-3">{run.period_code}</td>
                        <td className="py-2 pr-3">
                          <StatusBadge label={run.status} tone={statusTone(run.status)} />
                        </td>
                        <td className="py-2 pr-3">{run.employee_count}</td>
                        <td className="py-2 pr-3">₹{run.total_gross}</td>
                        <td className="py-2 pr-3 font-semibold">₹{run.total_net_pay}</td>
                        <td className="flex flex-wrap gap-1 py-2">
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2.5 py-1 text-xs"
                            onClick={() => void handleRunAction(run.id, "calculate")}
                          >
                            Calculate
                          </Button>
                          {run.status === "calculated" ? (
                            <Button
                              type="button"
                              className="px-2.5 py-1 text-xs"
                              onClick={() => void handleRunAction(run.id, "submit")}
                            >
                              Submit
                            </Button>
                          ) : null}
                          {run.status === "under_review" ? (
                            <>
                              <Button
                                type="button"
                                className="px-2.5 py-1 text-xs"
                                onClick={() => setPendingApproveRunId(run.id)}
                              >
                                Approve
                              </Button>
                              <Button
                                type="button"
                                variant="secondary"
                                className="px-2.5 py-1 text-xs"
                                onClick={() => void handleRunAction(run.id, "reject")}
                              >
                                Reject
                              </Button>
                            </>
                          ) : null}
                          <a
                            href={getPayrollRegisterCsvUrl(run.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-line px-2 py-1 text-xs text-ink hover:bg-surface"
                          >
                            <Download className="h-3 w-3" /> CSV
                          </a>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-ink">
                <FileText className="h-4 w-4 text-teal" /> Employee Payslips & Attendance Snapshots
              </h3>
              <input
                className="w-64 rounded-xl border border-line bg-surface px-3 py-1.5 text-sm"
                placeholder="Search employee or payslip..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
              />
            </div>
            {filteredRecords.length === 0 ? (
              <EmptyState title="No payslip records" description="Calculate a payroll run to generate employee payslip records." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs text-muted">
                      <th className="py-2 pr-3">Payslip #</th>
                      <th className="py-2 pr-3">Employee</th>
                      <th className="py-2 pr-3">Payable Days</th>
                      <th className="py-2 pr-3">Gross</th>
                      <th className="py-2 pr-3">Deductions</th>
                      <th className="py-2 pr-3">Net Pay</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredRecords.map((rec) => (
                      <tr key={rec.id} className="border-b border-line/60">
                        <td className="py-2 pr-3 font-mono text-xs">{rec.payslip_number}</td>
                        <td className="py-2 pr-3">
                          <div className="font-medium">{rec.employee_name}</div>
                          <div className="text-xs text-muted">{rec.employee_code}</div>
                        </td>
                        <td className="py-2 pr-3">
                          {rec.payable_days} / {rec.working_days}
                        </td>
                        <td className="py-2 pr-3">₹{rec.gross_earnings}</td>
                        <td className="py-2 pr-3">₹{rec.total_deductions}</td>
                        <td className="py-2 pr-3 font-semibold">₹{rec.net_pay}</td>
                        <td className="py-2 pr-3">
                          {rec.has_blocking_flags ? (
                            <StatusBadge label="Blocked" tone="error" />
                          ) : rec.is_paid ? (
                            <StatusBadge label="Paid" tone="ok" />
                          ) : (
                            <StatusBadge label={rec.run_status} tone={statusTone(rec.run_status)} />
                          )}
                        </td>
                        <td className="flex flex-wrap gap-1 py-2">
                          <a
                            href={getPayslipPdfUrl(rec.id)}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-line px-2 py-1 text-xs text-ink"
                          >
                            PDF
                          </a>
                          {!rec.is_paid && ["approved", "partially_paid"].includes(rec.run_status) ? (
                            <Button
                              type="button"
                              className="px-2.5 py-1 text-xs"
                              onClick={() => void handleRecordPayment(rec.id)}
                            >
                              <CheckCircle2 className="mr-1 h-3 w-3" /> Pay
                            </Button>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      ) : null}

      {subTab === "compensation" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-2 text-sm font-semibold text-ink">Create Demo Payroll Profile</h3>
            <p className="mb-3 text-xs text-muted">
              New profiles stay ineligible. Configure approved statutory settings and Finance mappings before enabling payroll.
            </p>
            <form onSubmit={handleCreatePayrollProfile} className="grid gap-2 sm:grid-cols-2">
              <select
                className={INPUT_CLASS}
                aria-label="Payroll employee"
                value={profileEmployeeId}
                onChange={(e) => setProfileEmployeeId(e.target.value)}
                required
              >
                <option value="">Select employee</option>
                {hrEmployees.map((employee) => (
                  <option key={employee.id} value={employee.id}>
                    {employee.employee_code} — {employee.full_name}
                  </option>
                ))}
              </select>
              <input
                className={INPUT_CLASS}
                placeholder="Payroll code (e.g. DEMO-PRL-001)"
                value={profilePayrollCode}
                onChange={(e) => setProfilePayrollCode(e.target.value)}
                required
              />
              <div className="sm:col-span-2">
                <Button type="submit" disabled={!profileEmployeeId}>Create Ineligible Profile</Button>
              </div>
            </form>
          </Card>
          <Card>
            <h3 className="mb-2 text-sm font-semibold text-ink">Add Compensation Revision</h3>
            <p className="mb-3 text-xs text-muted">
              Compensation is audit-recorded. This synthetic employee stays ineligible for payroll until approved configuration is complete.
            </p>
            <form onSubmit={handleCreateCompensation} className="grid gap-2 sm:grid-cols-2">
              <select
                className={INPUT_CLASS}
                aria-label="Compensation employee"
                value={compEmployeeId}
                onChange={(e) => setCompEmployeeId(e.target.value)}
                required
              >
                <option value="">Select employee</option>
                {hrEmployees.map((employee) => (
                  <option key={employee.id} value={employee.id}>
                    {employee.employee_code} — {employee.full_name}
                  </option>
                ))}
              </select>
              <select
                className={INPUT_CLASS}
                aria-label="Compensation salary structure"
                value={compStructureId}
                onChange={(e) => setCompStructureId(e.target.value)}
                required
              >
                <option value="">Select structure</option>
                {structures.map((structure) => (
                  <option key={structure.id} value={structure.id}>
                    {structure.code} — {structure.name}
                  </option>
                ))}
              </select>
              <input
                className={INPUT_CLASS}
                type="number"
                min="0.01"
                step="0.01"
                aria-label="Base monthly salary"
                placeholder="Synthetic base monthly salary"
                value={compBaseSalary}
                onChange={(e) => setCompBaseSalary(e.target.value)}
                required
              />
              <input
                className={INPUT_CLASS}
                type="date"
                aria-label="Compensation effective date"
                value={compEffectiveFrom}
                onChange={(e) => setCompEffectiveFrom(e.target.value)}
                required
              />
              <input
                className={`${INPUT_CLASS} sm:col-span-2`}
                aria-label="Compensation revision reason"
                value={compRevisionReason}
                onChange={(e) => setCompRevisionReason(e.target.value)}
                required
              />
              <div className="sm:col-span-2">
                <Button type="submit" disabled={!compEmployeeId || !compStructureId}>Add Compensation Revision</Button>
              </div>
            </form>
          </Card>
          <Card>
            <h3 className="mb-3 text-sm font-semibold text-ink">Employee Payroll Profiles</h3>
            {profiles.length === 0 ? (
              <EmptyState title="No payroll profiles" description="No employee payroll profiles configured yet." />
            ) : (
              <ul className="space-y-2 text-sm">
                {profiles.map((p) => (
                  <li key={p.id} className="flex items-center justify-between border-b border-line/60 pb-2">
                    <div>
                      <div className="font-medium">{p.employee_name} ({p.employee_code})</div>
                      <div className="text-xs text-muted">{p.payroll_code} • {p.payment_mode} • {p.tax_regime} regime</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge label={p.is_payroll_eligible ? "Eligible" : "Ineligible"} tone={p.is_payroll_eligible ? "ok" : "neutral"} />
                      <Button
                        type="button"
                        variant="secondary"
                        className="px-2 py-0.5 text-xs"
                        onClick={() => {
                          void updatePayrollProfile(p.id, { is_payroll_eligible: !p.is_payroll_eligible }).then(() => loadAll());
                        }}
                      >
                        {p.is_payroll_eligible ? "Disable" : "Enable"}
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card>
            <h3 className="mb-3 text-sm font-semibold text-ink">Compensation Revisions</h3>
            {compensations.length === 0 ? (
              <EmptyState title="No compensation history" description="Assign salary structures to employees." />
            ) : (
              <ul className="space-y-2 text-sm">
                {compensations.map((c) => (
                  <li key={c.id} className="flex items-center justify-between border-b border-line/60 pb-2">
                    <div>
                      <div className="font-medium">{c.employee_name} — {c.structure_code}</div>
                      <div className="text-xs text-muted">Effective {c.effective_from} • {c.revision_reason || "Standard"}</div>
                    </div>
                    <div className="text-right">
                      <div className="font-semibold">₹{c.base_monthly_salary}</div>
                      <StatusBadge label={c.is_current ? "Current" : "Historical"} tone={c.is_current ? "ok" : "neutral"} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      ) : null}

      {subTab === "structures" ? (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h3 className="mb-3 text-sm font-semibold text-ink">Add Salary Component</h3>
              <form onSubmit={handleCreateComponent} className="grid gap-2 sm:grid-cols-2">
                <input className={INPUT_CLASS} placeholder="Code (e.g. HRA)" value={compCode} onChange={(e) => setCompCode(e.target.value)} required />
                <input className={INPUT_CLASS} placeholder="Component Name" value={compName} onChange={(e) => setCompName(e.target.value)} required />
                <select className={INPUT_CLASS} value={compType} onChange={(e) => setCompType(e.target.value as "earning" | "deduction")}>
                  <option value="earning">Earning</option>
                  <option value="deduction">Deduction</option>
                </select>
                <select className={INPUT_CLASS} value={compMethod} onChange={(e) => setCompMethod(e.target.value)}>
                  <option value="fixed">Fixed</option>
                  <option value="percent_of_basic">% of Basic</option>
                  <option value="per_hour_overtime">Per Hour OT</option>
                  <option value="per_shift_night">Per Night Shift</option>
                </select>
                <input className={INPUT_CLASS} placeholder="Default Value" value={compValue} onChange={(e) => setCompValue(e.target.value)} />
                <Button type="submit">Add Component</Button>
              </form>
            </Card>
            <Card>
              <h3 className="mb-3 text-sm font-semibold text-ink">Add Salary Structure</h3>
              <form onSubmit={handleCreateStructure} className="grid gap-2">
                <input className={INPUT_CLASS} placeholder="Structure Code (e.g. STR-NUR)" value={structCode} onChange={(e) => setStructCode(e.target.value)} required />
                <input className={INPUT_CLASS} placeholder="Structure Name" value={structName} onChange={(e) => setStructName(e.target.value)} required />
                <Button type="submit">Create Structure</Button>
              </form>
            </Card>
          </div>
          <Card>
            <h3 className="mb-3 text-sm font-semibold text-ink">Add Component to Salary Structure</h3>
            <form onSubmit={handleAttachStructureComponent} className="grid gap-2 sm:grid-cols-4">
              <select
                className={INPUT_CLASS}
                aria-label="Component structure"
                value={componentStructureId}
                onChange={(e) => setComponentStructureId(e.target.value)}
                required
              >
                <option value="">Select structure</option>
                {structures.map((structure) => (
                  <option key={structure.id} value={structure.id}>
                    {structure.code} — {structure.name}
                  </option>
                ))}
              </select>
              <select
                className={INPUT_CLASS}
                aria-label="Salary component"
                value={componentId}
                onChange={(e) => {
                  const nextId = e.target.value;
                  setComponentId(nextId);
                  const nextComponent = components.find((item) => item.id === nextId);
                  setComponentLineValue(nextComponent?.default_value ?? "");
                }}
                required
              >
                <option value="">Select component</option>
                {components.map((component) => (
                  <option key={component.id} value={component.id}>
                    {component.code} — {component.name}
                  </option>
                ))}
              </select>
              <input
                className={INPUT_CLASS}
                type="number"
                min="0"
                step="0.01"
                aria-label="Salary component value"
                placeholder="Line value"
                value={componentLineValue}
                onChange={(e) => setComponentLineValue(e.target.value)}
                required
              />
              <Button type="submit" disabled={!componentStructureId || !componentId}>Save Structure Line</Button>
            </form>
          </Card>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card>
              <h3 className="mb-2 text-sm font-semibold">Components ({components.length})</h3>
              <ul className="space-y-1 text-xs">
                {components.map((c) => (
                  <li key={c.id} className="flex justify-between border-b border-line/40 py-1">
                    <span>{c.code} — {c.name}</span>
                    <StatusBadge label={c.component_type} tone={c.component_type === "earning" ? "ok" : "warn"} />
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <h3 className="mb-2 text-sm font-semibold">Structures ({structures.length})</h3>
              <ul className="space-y-1 text-xs">
                {structures.map((s) => (
                  <li key={s.id} className="border-b border-line/40 py-1">
                    <div className="font-medium">{s.code} — {s.name}</div>
                    <div className="text-muted">Effective {s.effective_from} • {s.components.length} lines</div>
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <h3 className="mb-2 text-sm font-semibold">Statutory Rules ({statutoryConfigs.length})</h3>
              <ul className="space-y-1 text-xs">
                {statutoryConfigs.map((st) => (
                  <li key={st.id} className="border-b border-line/40 py-1">
                    <div className="font-medium">{st.code} ({st.statutory_type.toUpperCase()})</div>
                    <div className="text-muted">Emp {st.employee_rate_percent}% • Empr {st.employer_rate_percent}% • Flat ₹{st.flat_monthly_amount}</div>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      ) : null}

      {subTab === "finance" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink">
              <Wallet className="h-4 w-4 text-teal" /> Staff Loans & Salary Advances
            </h3>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setFeedback(null);
                try {
                  await createDeductionAdvance({
                    employee: advEmployeeId,
                    deduction_type: advType,
                    title: advTitle.trim(),
                    total_amount: advTotal,
                    installment_amount: advInstallment,
                    start_date: advStartDate,
                  });
                  setAdvTitle("");
                  setAdvTotal("");
                  setAdvInstallment("");
                  setFeedback("Deduction / advance recorded.");
                  await loadAll();
                } catch (err) {
                  setError(extractPayrollError(err));
                }
              }}
              className="mb-4 grid gap-2 sm:grid-cols-2"
            >
              <select
                className={INPUT_CLASS}
                value={advEmployeeId}
                onChange={(e) => setAdvEmployeeId(e.target.value)}
                required
              >
                <option value="">Select employee</option>
                {hrEmployees.map((emp) => (
                  <option key={emp.id} value={emp.id}>
                    {emp.employee_code} — {emp.full_name}
                  </option>
                ))}
              </select>
              <select
                className={INPUT_CLASS}
                value={advType}
                onChange={(e) => setAdvType(e.target.value)}
              >
                <option value="salary_advance">Salary Advance</option>
                <option value="loan">Staff Loan</option>
                <option value="other">Other Deduction</option>
              </select>
              <input
                className={INPUT_CLASS}
                placeholder="Description / Title"
                value={advTitle}
                onChange={(e) => setAdvTitle(e.target.value)}
                required
              />
              <input
                className={INPUT_CLASS}
                placeholder="Total Amount (INR)"
                value={advTotal}
                onChange={(e) => setAdvTotal(e.target.value)}
                required
              />
              <input
                className={INPUT_CLASS}
                placeholder="Monthly Installment (INR)"
                value={advInstallment}
                onChange={(e) => setAdvInstallment(e.target.value)}
                required
              />
              <input
                className={INPUT_CLASS}
                type="date"
                value={advStartDate}
                onChange={(e) => setAdvStartDate(e.target.value)}
                required
              />
              <Button type="submit" className="sm:col-span-2">
                Add Advance / Deduction
              </Button>
            </form>
            {advances.length === 0 ? (
              <EmptyState title="No advances" description="No active staff loans or salary advances." />
            ) : (
              <ul className="space-y-2 text-sm">
                {advances.map((a) => (
                  <li key={a.id} className="flex items-center justify-between border-b border-line/60 pb-2">
                    <div>
                      <div className="font-medium">{a.reference_code} — {a.employee_name}</div>
                      <div className="text-xs text-muted">{a.description} • EMI ₹{a.monthly_installment}</div>
                    </div>
                    <div className="text-right">
                      <div className="text-xs">Recovered ₹{a.recovered_amount} / ₹{a.total_amount}</div>
                      <StatusBadge label={a.status} tone={statusTone(a.status)} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink">
              <Landmark className="h-4 w-4 text-teal" /> Finance GL Integration Batches
            </h3>
            {batches.length === 0 ? (
              <EmptyState title="No accounting batches" description="Approve a payroll run to generate Finance GL journal batches." />
            ) : (
              <ul className="space-y-2 text-sm">
                {batches.map((b) => (
                  <li key={b.id} className="border-b border-line/60 pb-2">
                    <div className="flex items-center justify-between">
                      <span className="font-medium">{b.batch_reference} ({b.run_number})</span>
                      <StatusBadge label={b.status} tone={statusTone(b.status)} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-xs text-muted">
                      <span>Debit ₹{b.total_debit} • Credit ₹{b.total_credit}</span>
                      {b.status === "ready_for_posting" && (
                        <Button
                          type="button"
                          variant="secondary"
                          className="px-2 py-0.5 text-xs"
                          onClick={async () => {
                            setFeedback(null);
                            try {
                              await apiRequest(`/finance/payroll-batches/${b.id}/post/`, {
                                method: "POST",
                                body: JSON.stringify({}),
                              });
                              setFeedback(`Posted batch ${b.batch_reference} to Finance GL.`);
                              await loadAll();
                            } catch (err) {
                              setError(extractPayrollError(err));
                            }
                          }}
                        >
                          Post to Finance
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      ) : null}

      {pendingApproveRunId ? (
        <ConfirmDialog
          open={Boolean(pendingApproveRunId)}
          title="Approve Payroll Run"
          message="Approving this payroll run locks calculations, updates loan recovery balances, and generates a Finance accounting batch. Maker-checker policy forbids self-approval."
          confirmLabel="Approve Payroll Run"
          onCancel={() => setPendingApproveRunId(null)}
          onConfirm={() => {
            const id = pendingApproveRunId;
            setPendingApproveRunId(null);
            if (id) void handleRunAction(id, "approve");
          }}
        />
      ) : null}
    </div>
  );
}
