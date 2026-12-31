import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import {
  buildDirectExportUrl,
  createReportExport,
  getPatientDrilldown,
  getReportExports,
  getReportingSection,
  type ReportExportManifest,
  type ReportingFilterParams,
  type ReportingSection,
} from "./api";

type ReportEndpoint =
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
  | "reconciliation";

type TabKey =
  | "operational"
  | "clinical"
  | "financial"
  | "departments"
  | "workforce"
  | "drilldown"
  | "exports";

const TABS: Array<{ key: TabKey; label: string; endpoints: Array<{ slug: ReportEndpoint; key: string; title: string }> }> = [
  {
    key: "operational",
    label: "Patient & Operational",
    endpoints: [
      { slug: "patient-volumes", key: "patient_volumes", title: "Patient Registrations & Visits" },
      { slug: "clinical-volumes", key: "clinical_volumes", title: "OPD / IPD / ER Clinical Volumes" },
      { slug: "appointments", key: "appointments", title: "Appointments & Queue" },
      { slug: "bed-occupancy", key: "bed_occupancy", title: "Bed Occupancy & Transfers" },
    ],
  },
  {
    key: "clinical",
    label: "Diagnostics, Nursing, OT & Pharmacy",
    endpoints: [
      { slug: "lab-volumes", key: "lab_volumes", title: "Laboratory & Radiology Volumes" },
      { slug: "pharmacy-stock", key: "pharmacy_stock", title: "Pharmacy & Inventory Stock" },
      { slug: "nursing-mar", key: "nursing_mar", title: "Nursing Observations & MAR (RPT-022)" },
      { slug: "ot-utilization", key: "ot_utilization", title: "OT Schedule & Utilization (RPT-024)" },
    ],
  },
  {
    key: "financial",
    label: "Billing, Financial & Reconciliation",
    endpoints: [
      { slug: "financial-summary", key: "financial_summary", title: "Billing, Collections, Refunds & Receivables" },
      { slug: "finance-expenses", key: "finance_expenses", title: "Finance Expenses & Cost Centres" },
      { slug: "reconciliation", key: "reconciliation", title: "Source-to-Report Reconciliation (RPT-046)" },
    ],
  },
  {
    key: "departments",
    label: "Departments, Assets & Quality",
    endpoints: [
      { slug: "department-summaries", key: "department_summaries", title: "Department Summaries & Quality Indicators" },
      { slug: "asset-maintenance", key: "asset_maintenance", title: "Asset Maintenance & Calibration (RPT-033)" },
    ],
  },
  {
    key: "workforce",
    label: "HR, Attendance & Payroll",
    endpoints: [
      { slug: "hr-summary", key: "hr_summary", title: "HR Headcount, Leave & Credentials" },
      { slug: "attendance-summary", key: "attendance_summary", title: "Attendance, Shifts & Overtime" },
      { slug: "payroll-summary", key: "payroll_summary", title: "Payroll Register & Disbursements" },
    ],
  },
  { key: "drilldown", label: "Patient Drilldown", endpoints: [] },
  { key: "exports", label: "Exports & Audit", endpoints: [] },
];

export function ReportingWorkspace() {
  const [tab, setTab] = useState<TabKey>("operational");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [ordering, setOrdering] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const [sections, setSections] = useState<Record<string, ReportingSection>>({});
  const [drilldown, setDrilldown] = useState<Array<Record<string, unknown>>>([]);
  const [exportsList, setExportsList] = useState<ReportExportManifest[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const filters: ReportingFilterParams = {
    ...(dateFrom ? { date_from: dateFrom } : {}),
    ...(dateTo ? { date_to: dateTo } : {}),
    ...(departmentId.trim() ? { department_id: departmentId.trim() } : {}),
    ...(doctorId.trim() ? { doctor_id: doctorId.trim() } : {}),
    ...(statusFilter.trim() ? { status: statusFilter.trim() } : {}),
    ...(ordering ? { ordering } : {}),
    ...(search.trim() ? { search: search.trim() } : {}),
  };

  const loadTab = useCallback(async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const currentTab = TABS.find((t) => t.key === tab);
      if (tab === "drilldown") {
        const res = await getPatientDrilldown({ ...filters, page, page_size: 20 });
        setDrilldown(res.data);
      } else if (tab === "exports") {
        setExportsList(await getReportExports());
      } else if (currentTab) {
        const results = await Promise.allSettled(
          currentTab.endpoints.map(async (ep) => [ep.slug, await getReportingSection(ep.slug, filters)] as const)
        );
        const next: Record<string, ReportingSection> = {};
        for (const r of results) {
          if (r.status === "fulfilled") {
            next[r.value[0]] = r.value[1];
          }
        }
        setSections(next);
        if (Object.keys(next).length === 0) {
          setError("No report sections are authorized or available for this category.");
        }
      }
    } catch (e) {
      setError(extractApiErrorMessage(e));
    } finally {
      setLoading(false);
    }
  }, [tab, dateFrom, dateTo, departmentId, search, page]);

  useEffect(() => {
    void loadTab();
  }, [loadTab]);

  function onFilterSubmit(e: FormEvent) {
    e.preventDefault();
    setPage(1);
    void loadTab();
  }

  async function handleAuditedExport(reportKey: string, format: "pdf" | "xlsx") {
    setError("");
    setNotice("");
    try {
      const manifest = await createReportExport({
        report_key: reportKey,
        export_format: format,
        ...filters,
      });
      setNotice(`Export ${manifest.export_number} created (${manifest.row_count} rows).`);
      window.open(`/api/v1/reports/exports/${manifest.id}/download/?download=true`, "_blank", "noopener");
    } catch (e) {
      setError(extractApiErrorMessage(e));
    }
  }

  const activeConfig = TABS.find((t) => t.key === tab);

  return (
    <Card className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-lg font-semibold">Detailed Reports &amp; Analytics Explorer</h3>
          <p className="text-sm text-muted">
            Hospital-scoped operational, clinical, financial, HR/ATT/PRL reports, drilldown, and audited PDF/XLSX exports.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => window.print()}>
            Print-ready view
          </Button>
          <Button variant="secondary" onClick={() => void loadTab()}>
            Refresh
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Report categories">
        {TABS.map((t) => (
          <Button
            key={t.key}
            variant={tab === t.key ? "default" : "secondary"}
            onClick={() => {
              setTab(t.key);
              setPage(1);
            }}
          >
            {t.label}
          </Button>
        ))}
      </div>

      <form onSubmit={onFilterSubmit} className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          Date from
          <input type="date" className="block border p-2" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
        </label>
        <label className="text-sm">
          Date to
          <input type="date" className="block border p-2" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
        </label>
        <label className="text-sm">
          Department ID (UUID)
          <input
            className="block border p-2"
            placeholder="Optional department UUID"
            value={departmentId}
            onChange={(e) => setDepartmentId(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Doctor ID (UUID)
          <input
            className="block border p-2"
            placeholder="Optional doctor UUID"
            value={doctorId}
            onChange={(e) => setDoctorId(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Status
          <input
            className="block border p-2"
            placeholder="Optional status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          />
        </label>
        <label className="text-sm">
          Sort order
          <select
            className="block border p-2"
            value={ordering}
            onChange={(e) => setOrdering(e.target.value)}
          >
            <option value="">Default</option>
            <option value="-amount_inr">Amount (high to low)</option>
            <option value="amount_inr">Amount (low to high)</option>
            <option value="-count">Count (high to low)</option>
            <option value="department_name">Department (A-Z)</option>
            <option value="-registered_at">Registered (newest)</option>
            <option value="uhid">UHID (A-Z)</option>
            <option value="-exported_at">Exported (newest)</option>
          </select>
        </label>
        {tab === "drilldown" && (
          <label className="text-sm">
            Search patient / UHID
            <input
              className="block border p-2"
              placeholder="UHID or name"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
        )}
        <Button type="submit" disabled={loading}>
          Apply filters
        </Button>
      </form>

      {notice && <p role="status" className="text-sm font-medium">{notice}</p>}
      {error && <p role="alert">{error}</p>}

      {loading ? (
        <p className="text-muted">Loading authorized report data…</p>
      ) : tab === "drilldown" ? (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => void handleAuditedExport("patient_drilldown", "pdf")}>
              Export Drilldown PDF
            </Button>
            <Button variant="secondary" onClick={() => void handleAuditedExport("patient_drilldown", "xlsx")}>
              Export Drilldown XLSX
            </Button>
          </div>
          {drilldown.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th className="p-2">UHID</th>
                    <th className="p-2">Patient</th>
                    <th className="p-2">Type</th>
                    <th className="p-2">Identity</th>
                    <th className="p-2">OPD</th>
                    <th className="p-2">IPD</th>
                    <th className="p-2">ER</th>
                  </tr>
                </thead>
                <tbody>
                  {drilldown.map((r, i) => (
                    <tr key={i} className="border-t">
                      <td className="p-2">{String(r.uhid ?? "")}</td>
                      <td className="p-2">{String(r.full_name ?? "")}</td>
                      <td className="p-2">{String(r.patient_type ?? "")}</td>
                      <td className="p-2">{String(r.identity_status ?? "")}</td>
                      <td className="p-2">{String(r.encounter_count_in_scope ?? 0)}</td>
                      <td className="p-2">{String(r.admission_count_in_scope ?? 0)}</td>
                      <td className="p-2">{String(r.emergency_visit_count_in_scope ?? 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-muted">No matching patient drilldown records in scope.</p>
          )}
          <div className="flex gap-2">
            <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </Button>
            <Button variant="secondary" onClick={() => setPage((p) => p + 1)}>
              Next
            </Button>
          </div>
        </div>
      ) : tab === "exports" ? (
        exportsList.length ? (
          <div className="space-y-2">
            {exportsList.map((ex) => (
              <div key={ex.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-line p-3 text-sm">
                <div>
                  <strong>{ex.export_number} · {ex.report_key} ({ex.export_format.toUpperCase()})</strong>
                  <p className="text-muted">
                    {ex.date_from} to {ex.date_to} · {ex.row_count} rows · {new Date(ex.exported_at).toLocaleString()}
                  </p>
                </div>
                <Button
                  variant="secondary"
                  onClick={() => window.open(`/api/v1/reports/exports/${ex.id}/download/?download=true`, "_blank", "noopener")}
                >
                  Download
                </Button>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-muted">No export manifests recorded yet.</p>
        )
      ) : (
        <div className="grid gap-4 xl:grid-cols-2">
          {(activeConfig?.endpoints ?? []).map((ep) => {
            const data = sections[ep.slug];
            return (
              <Card key={ep.slug} className="space-y-3 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="font-semibold">{ep.title}</h4>
                  <StatusBadge
                    label={String(data?.source_status ?? "unavailable")}
                    tone={data?.source_status === "complete" ? "ok" : data?.source_status === "partial" ? "warn" : "error"}
                  />
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button variant="secondary" onClick={() => void handleAuditedExport(ep.key, "pdf")}>
                    PDF
                  </Button>
                  <Button variant="secondary" onClick={() => void handleAuditedExport(ep.key, "xlsx")}>
                    XLSX
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => window.open(buildDirectExportUrl(ep.key, "pdf", filters), "_blank", "noopener")}
                  >
                    Direct PDF
                  </Button>
                </div>
                {data ? (
                  <pre className="max-h-64 overflow-auto rounded bg-canvas p-3 text-xs">
                    {JSON.stringify(data, null, 2)}
                  </pre>
                ) : (
                  <p className="text-sm text-muted">Report section unavailable or not authorized for current role.</p>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </Card>
  );
}
