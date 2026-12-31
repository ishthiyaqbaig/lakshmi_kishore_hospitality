import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, Plus, Search, Users } from "lucide-react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { V4PortalMeta } from "@/features/iam/portals";
import type { PreferredLanguage } from "@/features/patients/types";

import {
  createDesignation,
  createEmploymentType,
  downloadHrEmployeesCsv,
  extractHrError,
  fetchAdminDepartments,
  fetchDesignations,
  fetchEmployees,
  fetchEmploymentTypes,
  fetchExpiringCredentials,
  fetchHrOverview,
  registerEmployee,
} from "./api";
import { EmployeeProfilePanel } from "./EmployeeProfilePanel";
import { RecruitmentOnboardingPanel } from "./RecruitmentOnboardingPanel";
import { AttendanceWorkspace } from "@/features/attendance/AttendanceWorkspace";
import { PayrollWorkspace } from "@/features/payroll/PayrollWorkspace";
import {
  HR_INPUT_CLASS,
  type HrCredential,
  HrDepartment,
  HrDesignation,
  HrEmployeeSummary,
  HrEmploymentType,
  HrOverviewMetrics,
} from "./types";

type EmployeesSubView = "directory" | "recruitment" | "masters";

export function HrWorkspace({
  portal,
  activeTab,
  language = "en",
  onNavigateTab,
}: {
  portal: V4PortalMeta;
  activeTab: string;
  language?: PreferredLanguage;
  onNavigateTab: (tab: string) => void;
}) {
  const [subView, setSubView] = useState<EmployeesSubView>("directory");
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string | null>(null);

  const [overview, setOverview] = useState<HrOverviewMetrics | null>(null);
  const [expiringCreds, setExpiringCreds] = useState<HrCredential[]>([]);
  const [departments, setDepartments] = useState<HrDepartment[]>([]);
  const [designations, setDesignations] = useState<HrDesignation[]>([]);
  const [employmentTypes, setEmploymentTypes] = useState<HrEmploymentType[]>([]);

  const [employees, setEmployees] = useState<HrEmployeeSummary[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [page, setPage] = useState(1);

  const [searchQuery, setSearchQuery] = useState("");
  const [deptFilter, setDeptFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Registration modal/panel state
  const [showRegisterForm, setShowRegisterForm] = useState(false);
  const [regFirstName, setRegFirstName] = useState("");
  const [regLastName, setRegLastName] = useState("");
  const [regPhone, setRegPhone] = useState("");
  const [regEmail, setRegEmail] = useState("");
  const [regDept, setRegDept] = useState("");
  const [regDesig, setRegDesig] = useState("");
  const [regEmpType, setRegEmpType] = useState("");
  const [regJoiningDate, setRegJoiningDate] = useState(new Date().toISOString().slice(0, 10));
  const [regSubmitting, setRegSubmitting] = useState(false);

  // Masters form state
  const [desigCode, setDesigCode] = useState("");
  const [desigName, setDesigName] = useState("");
  const [desigCategory, setDesigCategory] = useState("administrative");
  const [typeCode, setTypeCode] = useState("");
  const [typeName, setTypeName] = useState("");

  const [departmentUnavailable, setDepartmentUnavailable] = useState(false);
  const loadMastersAndOverview = useCallback(async () => {
    try {
      const [ov, exp, depts, desigs, types] = await Promise.all([
        fetchHrOverview(),
        fetchExpiringCredentials(30),
        fetchAdminDepartments().catch(() => null),
        fetchDesignations(),
        fetchEmploymentTypes(),
      ]);
      setOverview(ov);
      setExpiringCreds(exp);
      setDepartmentUnavailable(depts === null);
      setDepartments(depts ?? []);
      setDesignations(desigs);
      setEmploymentTypes(types);
      setRegDept((prev) => depts?.some((d) => d.id === prev) ? prev : depts?.[0]?.id ?? "");
      setRegDesig((prev) => prev || desigs[0]?.id || "");
      setRegEmpType((prev) => prev || types[0]?.id || "");
    } catch (err) {
      setError(extractHrError(err));
    }
  }, []);

  const loadEmployees = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchEmployees({
        q: searchQuery.trim() || undefined,
        department_id: deptFilter || undefined,
        employment_status: statusFilter || undefined,
        page,
        page_size: 15,
      });
      setEmployees(res.data);
      const pag = res.meta.pagination as
        | { count?: number; total_pages?: number }
        | null;
      setTotalCount(pag?.count ?? res.data.length);
      setTotalPages(Math.max(1, pag?.total_pages ?? 1));
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setLoading(false);
    }
  }, [searchQuery, deptFilter, statusFilter, page]);

  const showHr = activeTab !== "Attendance" && activeTab !== "Payroll";
  useEffect(() => {
    if (showHr) void loadMastersAndOverview();
  }, [loadMastersAndOverview, showHr]);

  useEffect(() => {
    if (showHr) void loadEmployees();
  }, [loadEmployees, showHr]);

  const handleRegisterEmployee = async (e: FormEvent) => {
    e.preventDefault();
    setRegSubmitting(true);
    setError(null);
    setFeedback(null);
    try {
      const created = await registerEmployee({
        first_name: regFirstName.trim(),
        last_name: regLastName.trim(),
        phone: regPhone.trim(),
        work_email: regEmail.trim(),
        department: regDept,
        designation: regDesig,
        employment_type: regEmpType,
        joining_date: regJoiningDate,
      });
      setRegFirstName("");
      setRegLastName("");
      setRegPhone("");
      setRegEmail("");
      setShowRegisterForm(false);
      setFeedback(`Registered employee ${created.full_name} (${created.employee_code}).`);
      await Promise.all([loadEmployees(), loadMastersAndOverview()]);
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setRegSubmitting(false);
    }
  };

  const handleCreateDesignation = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createDesignation({
        code: desigCode.trim().toUpperCase(),
        name: desigName.trim(),
        category: desigCategory,
      });
      setDesigCode("");
      setDesigName("");
      setFeedback("Designation created.");
      await loadMastersAndOverview();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  const handleCreateEmpType = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createEmploymentType({
        code: typeCode.trim().toUpperCase(),
        name: typeName.trim(),
      });
      setTypeCode("");
      setTypeName("");
      setFeedback("Employment type created.");
      await loadMastersAndOverview();
    } catch (err) {
      setError(extractHrError(err));
    }
  };

  if (activeTab === "Attendance") {
    return <AttendanceWorkspace roleCode="R-12" language={language} />;
  }

  if (activeTab === "Payroll") {
    return <PayrollWorkspace portal={portal} />;
  }

  if (activeTab === "Overview") {
    return (
      <div className="space-y-4">
        <Card
          className="v4-hero text-white"
          style={{ background: portal.accent }}
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold">People &amp; staff</h1>
              <p className="text-sm opacity-90">
                Manage employees, credentials, recruitment, and onboarding in one place.
              </p>
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => onNavigateTab("Employees")}
            >
              <Users className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Open Employee Directory
            </Button>
          </div>
        </Card>

        {error && <ErrorState message={error} onRetry={loadMastersAndOverview} />}

        {overview ? (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <Card>
              <div className="text-xs text-muted">Total Employees</div>
              <div className="text-2xl font-bold text-ink">{overview.total_employees}</div>
            </Card>
            <Card>
              <div className="text-xs text-muted">Active Staff</div>
              <div className="text-2xl font-bold text-emerald-700">{overview.active_employees}</div>
            </Card>
            <Card>
              <div className="text-xs text-muted">On Probation</div>
              <div className="text-2xl font-bold text-ink">{overview.on_probation}</div>
            </Card>
            <Card>
              <div className="text-xs text-muted">Expiring Credentials (30d)</div>
              <div className="text-2xl font-bold text-amber-700">
                {overview.expiring_credentials_30d}
              </div>
            </Card>
            <Card>
              <div className="text-xs text-muted">Pending Onboarding</div>
              <div className="text-2xl font-bold text-ink">{overview.pending_onboarding}</div>
            </Card>
            <Card>
              <div className="text-xs text-muted">Open Recruitments</div>
              <div className="text-2xl font-bold text-ink">{overview.open_recruitments}</div>
            </Card>
          </div>
        ) : (
          <LoadingState message="Loading HR overview..." />
        )}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card className="space-y-3">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600" aria-hidden="true" />
              <h2 className="text-sm font-semibold text-ink">
                Expiring / Expired Professional Credentials (30 Days)
              </h2>
            </div>
            {expiringCreds.length === 0 ? (
              <EmptyState
                title="No expiring credentials"
                description="All active professional registrations are valid beyond 30 days."
              />
            ) : (
              <ul className="divide-y divide-border text-sm">
                {expiringCreds.map((c) => (
                  <li key={c.id} className="flex items-center justify-between py-2">
                    <div>
                      <div className="font-medium">
                        {c.employee_name} ({c.employee_code})
                      </div>
                      <div className="text-xs text-muted">
                        {c.credential_name} • {c.registration_number}
                      </div>
                    </div>
                    <StatusBadge
                      label={c.expiry_date ?? "N/A"}
                      tone="warn"
                    />
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">Department Headcount</h2>
            {!overview || overview.department_headcount.length === 0 ? (
              <EmptyState title="No headcount data" description="Register employees to view headcount." />
            ) : (
              <ul className="divide-y divide-border text-sm">
                {overview.department_headcount.map((row) => (
                  <li key={row.department_code} className="flex items-center justify-between py-2">
                    <span>
                      {row.department_name} ({row.department_code})
                    </span>
                    <strong>{row.count}</strong>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    );
  }

  // Employees tab
  if (selectedEmployeeId) {
    return (
      <EmployeeProfilePanel
        employeeId={selectedEmployeeId}
        departments={departments}
        designations={designations}
        employmentTypes={employmentTypes}
        onBack={() => setSelectedEmployeeId(null)}
        onUpdated={() => {
          void loadEmployees();
          void loadMastersAndOverview();
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant={subView === "directory" ? "default" : "secondary"}
            onClick={() => setSubView("directory")}
          >
            Employee Directory ({totalCount})
          </Button>
          <Button
            type="button"
            variant={subView === "recruitment" ? "default" : "secondary"}
            onClick={() => setSubView("recruitment")}
          >
            Recruitment &amp; Onboarding
          </Button>
          <Button
            type="button"
            variant={subView === "masters" ? "default" : "secondary"}
            onClick={() => setSubView("masters")}
          >
            Designations &amp; Types
          </Button>
        </div>
        {subView === "directory" && (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={async () => {
                try {
                  const blob = await downloadHrEmployeesCsv();
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = "hr-employees.csv";
                  a.click();
                  URL.revokeObjectURL(url);
                } catch (err) {
                  setError(extractHrError(err));
                }
              }}
            >
              Export CSV
            </Button>
            <Button type="button" onClick={() => setShowRegisterForm((v) => !v)}>
              <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {showRegisterForm ? "Close Registration" : "Register Employee"}
            </Button>
          </div>
        )}
      </div>

      {departmentUnavailable && <p role="status">Department directory unavailable. Registration requires department access.</p>}
      {error && <ErrorState message={error} onRetry={loadEmployees} />}
      {feedback && (
        <Card className="border-emerald-300 bg-emerald-50 text-sm text-emerald-900">
          {feedback}
        </Card>
      )}

      {subView === "recruitment" ? (
        <RecruitmentOnboardingPanel
          departments={departments}
          designations={designations}
          employmentTypes={employmentTypes}
          onEmployeeCreated={() => {
            void loadEmployees();
            void loadMastersAndOverview();
          }}
        />
      ) : subView === "masters" ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Designations</h3>
            <form onSubmit={handleCreateDesignation} className="grid grid-cols-1 gap-2">
              <div className="flex gap-2">
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Code (e.g. SR-NUR)"
                  value={desigCode}
                  onChange={(e) => setDesigCode(e.target.value)}
                  required
                />
                <input
                  className={HR_INPUT_CLASS}
                  placeholder="Designation Name"
                  value={desigName}
                  onChange={(e) => setDesigName(e.target.value)}
                  required
                />
              </div>
              <div className="flex gap-2">
                <select
                  className={HR_INPUT_CLASS}
                  value={desigCategory}
                  onChange={(e) => setDesigCategory(e.target.value)}
                >
                  <option value="medical">Medical</option>
                  <option value="nursing">Nursing</option>
                  <option value="allied_health">Allied Health</option>
                  <option value="administrative">Administrative</option>
                  <option value="support">Support Services</option>
                  <option value="management">Management</option>
                </select>
                <Button type="submit">Add Designation</Button>
              </div>
            </form>
            <ul className="divide-y divide-border text-sm">
              {designations.map((d) => (
                <li key={d.id} className="flex items-center justify-between py-1.5">
                  <span>
                    <strong>{d.code}</strong> — {d.name}
                  </span>
                  <span className="text-xs text-muted capitalize">{d.category}</span>
                </li>
              ))}
            </ul>
          </Card>

          <Card className="space-y-3">
            <h3 className="text-sm font-semibold text-ink">Employment Types</h3>
            <form onSubmit={handleCreateEmpType} className="flex gap-2">
              <input
                className={HR_INPUT_CLASS}
                placeholder="Code (e.g. FT)"
                value={typeCode}
                onChange={(e) => setTypeCode(e.target.value)}
                required
              />
              <input
                className={HR_INPUT_CLASS}
                placeholder="Name (e.g. Full-Time)"
                value={typeName}
                onChange={(e) => setTypeName(e.target.value)}
                required
              />
              <Button type="submit">Add</Button>
            </form>
            <ul className="divide-y divide-border text-sm">
              {employmentTypes.map((t) => (
                <li key={t.id} className="py-1.5">
                  <strong>{t.code}</strong> — {t.name}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      ) : (
        <>
          {showRegisterForm && (
            <Card className="space-y-3">
              <h3 className="text-sm font-semibold text-ink">New Employee Registration</h3>
              <form
                onSubmit={handleRegisterEmployee}
                className="grid grid-cols-1 gap-3 md:grid-cols-4"
              >
                <input
                  className={HR_INPUT_CLASS}
                  aria-label="First Name"
                  placeholder="First Name"
                  value={regFirstName}
                  onChange={(e) => setRegFirstName(e.target.value)}
                  required
                />
                <input
                  className={HR_INPUT_CLASS}
                  aria-label="Last Name"
                  placeholder="Last Name"
                  value={regLastName}
                  onChange={(e) => setRegLastName(e.target.value)}
                />
                <input
                  className={HR_INPUT_CLASS}
                  aria-label="Phone"
                  placeholder="Phone Number"
                  value={regPhone}
                  onChange={(e) => setRegPhone(e.target.value)}
                  required
                />
                <input
                  className={HR_INPUT_CLASS}
                  aria-label="Work Email"
                  type="email"
                  placeholder="Work Email"
                  value={regEmail}
                  onChange={(e) => setRegEmail(e.target.value)}
                />
                <select
                  className={HR_INPUT_CLASS}
                  aria-label="Department"
                  value={regDept}
                  onChange={(e) => setRegDept(e.target.value)}
                  required
                >
                  {departments.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.code} - {d.name}
                    </option>
                  ))}
                </select>
                <select
                  className={HR_INPUT_CLASS}
                  aria-label="Designation"
                  value={regDesig}
                  onChange={(e) => setRegDesig(e.target.value)}
                  required
                >
                  {designations.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
                <select
                  className={HR_INPUT_CLASS}
                  aria-label="Employment Type"
                  value={regEmpType}
                  onChange={(e) => setRegEmpType(e.target.value)}
                  required
                >
                  {employmentTypes.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
                <input
                  className={HR_INPUT_CLASS}
                  aria-label="Joining Date"
                  type="date"
                  value={regJoiningDate}
                  onChange={(e) => setRegJoiningDate(e.target.value)}
                  required
                />
                <div className="md:col-span-4">
                  <Button type="submit" disabled={regSubmitting}>
                    {regSubmitting ? "Registering..." : "Create Employee"}
                  </Button>
                </div>
              </form>
            </Card>
          )}

          <Card className="space-y-3">
            <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
              <div className="relative">
                <Search
                  className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted"
                  aria-hidden="true"
                />
                <input
                  aria-label="Search employees"
                  placeholder="Search by code, name, phone, email..."
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setPage(1);
                  }}
                  className={`${HR_INPUT_CLASS} pl-8`}
                />
              </div>
              <select
                className={HR_INPUT_CLASS}
                aria-label="Filter by Department"
                value={deptFilter}
                onChange={(e) => {
                  setDeptFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Departments</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
              <select
                className={HR_INPUT_CLASS}
                aria-label="Filter by Employment Status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All Statuses</option>
                <option value="active">Active</option>
                <option value="probation">Probation</option>
                <option value="on_leave">On Leave</option>
                <option value="resigned">Resigned</option>
                <option value="terminated">Terminated</option>
                <option value="inactive">Inactive</option>
              </select>
            </div>

            {loading ? (
              <LoadingState message="Loading employees..." />
            ) : employees.length === 0 ? (
              <EmptyState
                title="No employees found"
                description="Register a new employee or adjust your search filters."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-muted">
                      <th className="py-2 pr-3">Code</th>
                      <th className="py-2 pr-3">Name</th>
                      <th className="py-2 pr-3">Department</th>
                      <th className="py-2 pr-3">Designation</th>
                      <th className="py-2 pr-3">Phone</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {employees.map((emp) => (
                      <tr key={emp.id}>
                        <td className="py-2 pr-3 font-mono text-xs">{emp.employee_code}</td>
                        <td className="py-2 pr-3 font-medium">{emp.full_name}</td>
                        <td className="py-2 pr-3">{emp.department_name}</td>
                        <td className="py-2 pr-3">{emp.designation_name}</td>
                        <td className="py-2 pr-3">{emp.phone}</td>
                        <td className="py-2 pr-3">
                          <StatusBadge
                            label={emp.employment_status}
                            tone={emp.is_active ? "ok" : "warn"}
                          />
                        </td>
                        <td className="py-2">
                          <Button
                            type="button"
                            variant="secondary"
                            onClick={() => setSelectedEmployeeId(emp.id)}
                          >
                            View Profile
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="flex items-center justify-between pt-2 text-xs text-muted">
              <span>
                Page {page} of {totalPages} ({totalCount} total)
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Next
                </Button>
              </div>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
