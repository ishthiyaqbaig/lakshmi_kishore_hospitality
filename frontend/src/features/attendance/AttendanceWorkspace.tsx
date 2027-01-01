import { useCallback, useEffect, useState, type FormEvent } from "react";

import { DataTable, type DataColumn } from "@/components/shared/DataTable";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  fetchAdminDepartments,
  fetchEmployees,
  extractHrError,
} from "@/features/hr/api";
import type { HrDepartment, HrEmployeeSummary } from "@/features/hr/types";
import type { PreferredLanguage } from "@/features/patients/types";
import type { ApiSuccessEnvelope } from "@/lib/api/client";

import {
  cancelShiftAssignment,
  checkInAttendance,
  checkOutAttendance,
  createAttendanceRecord,
  createAttendanceShift,
  createHoliday,
  createShiftAssignment,
  fetchAttendanceCorrections,
  fetchAttendanceOverview,
  fetchAttendanceRecords,
  fetchAttendanceReport,
  fetchAttendanceShifts,
  fetchHolidays,
  fetchShiftAssignments,
  requestAttendanceCorrection,
  reviewAttendanceCorrection,
  updateAttendanceShift,
} from "./api";
import type {
  AttendanceCorrection,
  AttendanceOverview,
  AttendanceRecord,
  AttendanceReport,
  AttendanceShift,
  AttendanceShiftAssignment,
  AttendanceStatus,
} from "./types";

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink";

const ATTENDANCE_STATUSES: Array<{ value: AttendanceStatus; label: string }> = [
  { value: "present", label: "Present" },
  { value: "late", label: "Late" },
  { value: "absent", label: "Absent" },
  { value: "half_day", label: "Half day" },
  { value: "on_leave", label: "On leave" },
  { value: "holiday", label: "Holiday" },
  { value: "week_off", label: "Week off" },
  { value: "on_duty", label: "On duty" },
];

type Section = "Attendance" | "Shifts" | "Corrections" | "Reports";
type RecordFilters = {
  q: string;
  employee_id: string;
  department_id: string;
  status: string;
  date_from: string;
  date_to: string;
};
type PageMeta = { page?: number; total_pages?: number; count?: number } | null;

function localDate() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 10);
}

function localMonth() {
  return localDate().slice(0, 7);
}

function toIsoTimestamp(value: string) {
  return value ? new Date(value).toISOString() : null;
}

async function fetchAllEmployees(): Promise<HrEmployeeSummary[]> {
  const first = await fetchEmployees({ page: 1, page_size: 100 });
  const pages = Number((first.meta.pagination as PageMeta)?.total_pages ?? 1);
  if (pages <= 1) return first.data;
  const rest = await Promise.all(
    Array.from({ length: pages - 1 }, (_, index) =>
      fetchEmployees({ page: index + 2, page_size: 100 }),
    ),
  );
  return [...first.data, ...rest.flatMap((response) => response.data)];
}

function pagination(envelope: ApiSuccessEnvelope<unknown>): PageMeta {
  return envelope.meta.pagination as PageMeta;
}

function formatMinutes(minutes: number) {
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return `${hours}h ${remainder}m`;
}

export function AttendanceWorkspace({
  roleCode,
  language = "en",
}: {
  roleCode: string;
  language?: PreferredLanguage;
}) {
  const [section, setSection] = useState<Section>("Attendance");
  const [overview, setOverview] = useState<AttendanceOverview | null>(null);
  const [records, setRecords] = useState<AttendanceRecord[]>([]);
  const [recordsPage, setRecordsPage] = useState<PageMeta>(null);
  const [shifts, setShifts] = useState<AttendanceShift[]>([]);
  const [assignments, setAssignments] = useState<AttendanceShiftAssignment[]>(
    [],
  );
  const [assignmentsPage, setAssignmentsPage] = useState<PageMeta>(null);
  const [corrections, setCorrections] = useState<AttendanceCorrection[]>([]);
  const [report, setReport] = useState<AttendanceReport | null>(null);
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [employees, setEmployees] = useState<HrEmployeeSummary[]>([]);
  const [departments, setDepartments] = useState<HrDepartment[]>([]);

  const [filters, setFilters] = useState<RecordFilters>({
    q: "",
    employee_id: "",
    department_id: "",
    status: "",
    date_from: "",
    date_to: "",
  });
  const [appliedFilters, setAppliedFilters] = useState(filters);
  const [reportFilters, setReportFilters] = useState({
    department_id: "",
    employee_id: "",
    status: "",
  });
  const [month, setMonth] = useState(localMonth());
  const [scheduleDate, setScheduleDate] = useState(localDate());
  const [scheduleDepartment, setScheduleDepartment] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [recordEmployee, setRecordEmployee] = useState("");
  const [recordDate, setRecordDate] = useState(localDate());
  const [recordStatus, setRecordStatus] = useState<AttendanceStatus>("present");
  const [recordCheckIn, setRecordCheckIn] = useState("");
  const [recordCheckOut, setRecordCheckOut] = useState("");
  const [recordRemarks, setRecordRemarks] = useState("");

  const [shiftCode, setShiftCode] = useState("");
  const [shiftName, setShiftName] = useState("");
  const [shiftDepartment, setShiftDepartment] = useState("");
  const [shiftStart, setShiftStart] = useState("08:00");
  const [shiftEnd, setShiftEnd] = useState("16:00");
  const [shiftGrace, setShiftGrace] = useState("15");
  const [shiftBreak, setShiftBreak] = useState("30");
  const [shiftHours, setShiftHours] = useState("8.00");
  const [shiftDescription, setShiftDescription] = useState("");
  const [shiftActive, setShiftActive] = useState(true);
  const [editingShiftId, setEditingShiftId] = useState<string | null>(null);

  const [assignmentEmployee, setAssignmentEmployee] = useState("");
  const [assignmentShift, setAssignmentShift] = useState("");
  const [assignmentFrom, setAssignmentFrom] = useState(localDate());
  const [assignmentTo, setAssignmentTo] = useState("");
  const [reassignExisting, setReassignExisting] = useState(false);

  const [correctionRecord, setCorrectionRecord] =
    useState<AttendanceRecord | null>(null);
  const [correctionStatus, setCorrectionStatus] =
    useState<AttendanceStatus>("present");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionCheckIn, setCorrectionCheckIn] = useState("");
  const [correctionCheckOut, setCorrectionCheckOut] = useState("");
  const [holidays, setHolidays] = useState<Array<Record<string, unknown>>>([]);
  const [holidayDate, setHolidayDate] = useState(localDate());
  const [holidayName, setHolidayName] = useState("");
  const [holidayType, setHolidayType] = useState("public");

  const canManage = roleCode === "R-12";

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [
        overviewResponse,
        recordsResponse,
        shiftsResponse,
        assignmentsResponse,
        correctionsResponse,
        reportResponse,
        employeeRows,
        departmentResponse,
        holidaysResponse,
      ] = await Promise.all([
        fetchAttendanceOverview(),
        fetchAttendanceRecords(appliedFilters),
        fetchAttendanceShifts(),
        fetchShiftAssignments({
          on_date: scheduleDate,
          department_id: scheduleDepartment,
        }),
        fetchAttendanceCorrections(),
        fetchAttendanceReport({
          month,
          ...reportFilters,
        }),
        fetchAllEmployees().catch(() => null),
        fetchAdminDepartments().catch(() => null),
        typeof fetchHolidays === "function"
          ? Promise.resolve(fetchHolidays()).catch(() => ({
              data: [] as Array<Record<string, unknown>>,
            }))
          : Promise.resolve({ data: [] as Array<Record<string, unknown>> }),
      ]);
      setHolidays(Array.isArray(holidaysResponse.data) ? holidaysResponse.data : []);
      setOverview(overviewResponse.data);
      setRecords(recordsResponse.data);
      setRecordsPage(pagination(recordsResponse));
      setShifts(shiftsResponse.data);
      setAssignments(assignmentsResponse.data);
      setAssignmentsPage(pagination(assignmentsResponse));
      setCorrections(correctionsResponse.data);
      setReport(reportResponse.data);
      setUnavailable([
        ...(employeeRows === null ? ["employee directory"] : []),
        ...(departmentResponse === null ? ["department directory"] : []),
      ]);
      setEmployees((employeeRows ?? []).filter((employee) => employee.is_active));
      setDepartments(
        (departmentResponse ?? []).filter((department) => department.is_active),
      );
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setLoading(false);
    }
  }, [appliedFilters, month, reportFilters, scheduleDate, scheduleDepartment]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const runMutation = async (
    action: () => Promise<unknown>,
    message: string,
  ) => {
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      await action();
      setFeedback(message);
      await refresh();
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setSaving(false);
    }
  };

  const submitRecord = (event: FormEvent) => {
    event.preventDefault();
    if (!recordEmployee) {
      setError("Select an employee before recording attendance.");
      return;
    }
    if (
      !window.confirm(
        `Record ${recordStatus.replaceAll("_", " ")} for this employee on ${recordDate}?`,
      )
    ) {
      return;
    }
    void runMutation(
      () =>
        createAttendanceRecord({
          employee: recordEmployee,
          attendance_date: recordDate,
          status: recordStatus,
          check_in_at: toIsoTimestamp(recordCheckIn),
          check_out_at: toIsoTimestamp(recordCheckOut),
          remarks: recordRemarks,
        }),
      "Attendance recorded.",
    ).then(() => {
      setRecordRemarks("");
      setRecordCheckIn("");
      setRecordCheckOut("");
    });
  };

  const applyRecordFilters = (event: FormEvent) => {
    event.preventDefault();
    if (
      filters.date_from &&
      filters.date_to &&
      filters.date_to < filters.date_from
    ) {
      setError("The end date must be on or after the start date.");
      return;
    }
    setError(null);
    setAppliedFilters({ ...filters });
  };

  const submitShift = (event: FormEvent) => {
    event.preventDefault();
    const payload = {
      code: shiftCode.trim().toUpperCase(),
      name: shiftName.trim(),
      department: shiftDepartment || null,
      start_time: shiftStart,
      end_time: shiftEnd,
      is_overnight: shiftEnd < shiftStart,
      grace_minutes: Number(shiftGrace),
      break_minutes: Number(shiftBreak),
      standard_hours: shiftHours,
      description: shiftDescription,
      is_active: shiftActive,
    };
    const action = editingShiftId
      ? () => updateAttendanceShift(editingShiftId, payload)
      : () => createAttendanceShift(payload);
    void runMutation(
      action,
      editingShiftId ? "Shift updated." : "Shift created.",
    ).then(() => {
      clearShiftForm();
    });
  };

  const clearShiftForm = () => {
    setEditingShiftId(null);
    setShiftCode("");
    setShiftName("");
    setShiftDepartment("");
    setShiftStart("08:00");
    setShiftEnd("16:00");
    setShiftGrace("15");
    setShiftBreak("30");
    setShiftHours("8.00");
    setShiftDescription("");
    setShiftActive(true);
  };

  const editShift = (shift: AttendanceShift) => {
    setEditingShiftId(shift.id);
    setShiftCode(shift.code);
    setShiftName(shift.name);
    setShiftDepartment(shift.department ?? "");
    setShiftStart(shift.start_time.slice(0, 5));
    setShiftEnd(shift.end_time.slice(0, 5));
    setShiftGrace(String(shift.grace_minutes));
    setShiftBreak(String(shift.break_minutes));
    setShiftHours(shift.standard_hours);
    setShiftDescription(shift.description);
    setShiftActive(shift.is_active);
  };

  const submitAssignment = (event: FormEvent) => {
    event.preventDefault();
    if (
      reassignExisting &&
      !window.confirm(
        "Reassign overlapping shifts and retain the previous assignment history?",
      )
    ) {
      return;
    }
    const employee = employees.find((row) => row.id === assignmentEmployee);
    if (!employee || !assignmentShift) {
      setError("Select an employee and shift before assigning a roster.");
      return;
    }
    void runMutation(
      () =>
        createShiftAssignment({
          employee: employee.id,
          shift: assignmentShift,
          department: employee.department,
          effective_from: assignmentFrom,
          effective_to: assignmentTo || null,
          reassign_existing: reassignExisting,
        }),
      "Shift assignment saved.",
    );
  };

  const submitCorrection = (event: FormEvent) => {
    event.preventDefault();
    if (!correctionRecord) return;
    void runMutation(
      () =>
        requestAttendanceCorrection(correctionRecord.id, {
          requested_status: correctionStatus,
          reason: correctionReason.trim(),
          requested_check_in_at: toIsoTimestamp(correctionCheckIn),
          requested_check_out_at: toIsoTimestamp(correctionCheckOut),
        }),
      "Correction request submitted.",
    ).then(() => {
      setCorrectionRecord(null);
      setCorrectionReason("");
      setCorrectionCheckIn("");
      setCorrectionCheckOut("");
    });
  };

  const pageRecords = async (page: number) => {
    setLoading(true);
    try {
      const response = await fetchAttendanceRecords({
        ...appliedFilters,
        page,
      });
      setRecords(response.data);
      setRecordsPage(pagination(response));
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setLoading(false);
    }
  };

  const pageAssignments = async (page: number) => {
    setLoading(true);
    try {
      const response = await fetchShiftAssignments({
        on_date: scheduleDate,
        department_id: scheduleDepartment,
        page,
      });
      setAssignments(response.data);
      setAssignmentsPage(pagination(response));
    } catch (err) {
      setError(extractHrError(err));
    } finally {
      setLoading(false);
    }
  };

  const recordColumns: DataColumn<AttendanceRecord>[] = [
    {
      key: "employee",
      header: "Employee",
      render: (row) => (
        <div>
          <div className="font-medium">{row.employee_name}</div>
          <div className="text-xs text-muted">{row.employee_code}</div>
        </div>
      ),
    },
    {
      key: "department",
      header: "Department",
      render: (row) => row.department_name,
    },
    { key: "date", header: "Date", render: (row) => row.attendance_date },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <StatusBadge label={row.status.replaceAll("_", " ")} tone="neutral" />
      ),
    },
    {
      key: "time",
      header: "Check in / out",
      render: (row) =>
        `${row.check_in_at ? new Date(row.check_in_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—"} / ${row.check_out_at ? new Date(row.check_out_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—"}`,
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) => (
        <div className="flex flex-wrap gap-1.5">
          {row.check_in_at && !row.check_out_at && (
            <Button
              type="button"
              variant="secondary"
              onClick={() =>
                void runMutation(
                  () => checkOutAttendance(row.id),
                  "Checked out and calculated worked/overtime minutes.",
                )
              }
            >
              Check out
            </Button>
          )}
          <Button
            type="button"
            variant="secondary"
            onClick={() => setCorrectionRecord(row)}
          >
            Request correction
          </Button>
        </div>
      ),
    },
  ];

  const shiftColumns: DataColumn<AttendanceShift>[] = [
    { key: "code", header: "Code", render: (row) => row.code },
    { key: "name", header: "Shift", render: (row) => row.name },
    {
      key: "timing",
      header: "Timing",
      render: (row) =>
        `${row.start_time.slice(0, 5)}–${row.end_time.slice(0, 5)}${row.is_overnight ? " (+1 day)" : ""}`,
    },
    {
      key: "department",
      header: "Department",
      render: (row) => row.department_name || "All departments",
    },
    {
      key: "active",
      header: "Status",
      render: (row) => (
        <StatusBadge
          label={row.is_active ? "Active" : "Inactive"}
          tone={row.is_active ? "ok" : "neutral"}
        />
      ),
    },
    {
      key: "edit",
      header: "Actions",
      render: (row) => (
        <Button
          type="button"
          variant="secondary"
          onClick={() => editShift(row)}
        >
          Edit
        </Button>
      ),
    },
  ];

  const assignmentColumns: DataColumn<AttendanceShiftAssignment>[] = [
    {
      key: "employee",
      header: "Employee",
      render: (row) => `${row.employee_name} (${row.employee_code})`,
    },
    {
      key: "shift",
      header: "Shift",
      render: (row) =>
        `${row.shift_name} · ${row.start_time.slice(0, 5)}–${row.end_time.slice(0, 5)}`,
    },
    {
      key: "department",
      header: "Department",
      render: (row) => row.department_name,
    },
    {
      key: "period",
      header: "Effective dates",
      render: (row) =>
        `${row.effective_from} – ${row.effective_to ?? "ongoing"}`,
    },
    {
      key: "cancel",
      header: "Actions",
      render: (row) =>
        row.status === "active" ? (
          <Button
            type="button"
            variant="danger"
            onClick={() => {
              if (
                window.confirm(
                  `Cancel ${row.employee_name}'s shift assignment?`,
                )
              ) {
                void runMutation(
                  () => cancelShiftAssignment(row.id),
                  "Shift assignment cancelled.",
                );
              }
            }}
          >
            Cancel
          </Button>
        ) : (
          <StatusBadge label={row.status} tone="neutral" />
        ),
    },
  ];

  const correctionColumns: DataColumn<AttendanceCorrection>[] = [
    {
      key: "employee",
      header: "Employee",
      render: (row) => `${row.employee_name} (${row.employee_code})`,
    },
    { key: "date", header: "Date", render: (row) => row.attendance_date },
    {
      key: "status",
      header: "Requested status",
      render: (row) => row.requested_status.replaceAll("_", " "),
    },
    { key: "reason", header: "Reason", render: (row) => row.reason },
    {
      key: "review",
      header: "Review",
      render: (row) =>
        row.status === "pending" && canManage ? (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              onClick={() => {
                if (window.confirm("Approve this attendance correction?")) {
                  void runMutation(
                    () => reviewAttendanceCorrection(row.id, "approved"),
                    "Correction approved.",
                  );
                }
              }}
            >
              Approve
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                if (window.confirm("Reject this attendance correction?")) {
                  void runMutation(
                    () => reviewAttendanceCorrection(row.id, "rejected"),
                    "Correction rejected.",
                  );
                }
              }}
            >
              Reject
            </Button>
          </div>
        ) : (
          <StatusBadge
            label={row.status}
            tone={row.status === "pending" ? "warn" : "neutral"}
          />
        ),
    },
  ];

  if (loading && !overview)
    return <LoadingState message="Loading attendance and shift data…" />;

  return (
    <div className="space-y-5" lang={language}>
      <Card className="v4-hero flex flex-wrap items-center justify-between gap-4 text-white">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-white/80">
            FR-ATT
          </p>
          <h1 className="mt-1 text-2xl font-bold">Attendance and shifts</h1>
          <p className="mt-1 text-sm text-white/85">
            Attendance history, department rosters, and approved leave from
            FR-HR.
          </p>
        </div>
        <StatusBadge label="HRMS · scoped access" tone="neutral" />
      </Card>

      {unavailable.length > 0 && <p role="status">Unavailable lists: {unavailable.join(", ")}. Check access or refresh.</p>}
      {error && <ErrorState message={error} onRetry={() => void refresh()} />}
      {feedback && (
        <Card
          role="status"
          className="border-emerald-300 bg-emerald-50 text-sm text-emerald-900"
        >
          {feedback}
        </Card>
      )}
      {loading && overview && (
        <LoadingState message="Refreshing attendance data…" />
      )}

      <nav aria-label="Attendance sections" className="flex flex-wrap gap-2">
        {(["Attendance", "Shifts", "Corrections", "Reports"] as Section[]).map(
          (item) => (
            <Button
              key={item}
              type="button"
              variant={section === item ? "default" : "secondary"}
              onClick={() => setSection(item)}
            >
              {item}
            </Button>
          ),
        )}
      </nav>

      {section === "Attendance" && (
        <div className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ["Present today", overview?.present_today ?? 0],
              ["Late today", overview?.late_today ?? 0],
              ["Approved leave today", overview?.on_leave_today ?? 0],
              ["Pending corrections", overview?.pending_corrections ?? 0],
            ].map(([label, value]) => (
              <Card key={label} className="space-y-1">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                  {label}
                </p>
                <p className="text-2xl font-semibold text-ink">{value}</p>
              </Card>
            ))}
          </div>

          {canManage && (
            <Card className="space-y-4">
              <div>
                <h2 className="text-lg font-semibold">Record attendance</h2>
                <p className="text-sm text-muted">
                  Employee and department details come from FR-HR. Duplicate
                  employee/date records are rejected.
                </p>
              </div>
              <form
                onSubmit={submitRecord}
                className="grid gap-3 md:grid-cols-2 xl:grid-cols-3"
              >
                <label className="space-y-1 text-sm">
                  Employee
                  <select
                    className={INPUT_CLASS}
                    value={recordEmployee}
                    onChange={(event) => setRecordEmployee(event.target.value)}
                    required
                  >
                    <option value="">Select employee</option>
                    {employees.map((employee) => (
                      <option key={employee.id} value={employee.id}>
                        {employee.employee_code} · {employee.full_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Date
                  <input
                    className={INPUT_CLASS}
                    type="date"
                    value={recordDate}
                    onChange={(event) => setRecordDate(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Status
                  <select
                    className={INPUT_CLASS}
                    value={recordStatus}
                    onChange={(event) =>
                      setRecordStatus(event.target.value as AttendanceStatus)
                    }
                  >
                    {ATTENDANCE_STATUSES.map((status) => (
                      <option key={status.value} value={status.value}>
                        {status.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Check in
                  <input
                    className={INPUT_CLASS}
                    type="datetime-local"
                    value={recordCheckIn}
                    onChange={(event) => setRecordCheckIn(event.target.value)}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Check out
                  <input
                    className={INPUT_CLASS}
                    type="datetime-local"
                    value={recordCheckOut}
                    onChange={(event) => setRecordCheckOut(event.target.value)}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Remarks
                  <input
                    className={INPUT_CLASS}
                    value={recordRemarks}
                    onChange={(event) => setRecordRemarks(event.target.value)}
                    maxLength={1000}
                  />
                </label>
                <div className="md:col-span-2 xl:col-span-3 flex flex-wrap gap-2">
                  <Button type="submit" disabled={saving}>
                    Save attendance
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={saving || !recordEmployee}
                    onClick={() =>
                      void runMutation(
                        () =>
                          checkInAttendance({
                            employee: recordEmployee,
                            notes: recordRemarks.trim() || undefined,
                          }),
                        "Checked in employee.",
                      )
                    }
                  >
                    Quick check-in now
                  </Button>
                </div>
              </form>
            </Card>
          )}

          <Card className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold">Attendance history</h2>
              <p className="text-sm text-muted">
                Search by employee, department, status, and date range. Select
                an employee to view their history.
              </p>
            </div>
            <form
              onSubmit={applyRecordFilters}
              className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6"
            >
              <label className="space-y-1 text-sm">
                Search
                <input
                  className={INPUT_CLASS}
                  value={filters.q}
                  onChange={(event) =>
                    setFilters({ ...filters, q: event.target.value })
                  }
                  placeholder="Name or employee code"
                />
              </label>
              <label className="space-y-1 text-sm">
                Employee
                <select
                  className={INPUT_CLASS}
                  value={filters.employee_id}
                  onChange={(event) =>
                    setFilters({ ...filters, employee_id: event.target.value })
                  }
                >
                  <option value="">All employees</option>
                  {employees.map((employee) => (
                    <option key={employee.id} value={employee.id}>
                      {employee.employee_code} · {employee.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                Department
                <select
                  className={INPUT_CLASS}
                  value={filters.department_id}
                  onChange={(event) =>
                    setFilters({
                      ...filters,
                      department_id: event.target.value,
                    })
                  }
                >
                  <option value="">All departments</option>
                  {departments.map((department) => (
                    <option key={department.id} value={department.id}>
                      {department.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                Status
                <select
                  className={INPUT_CLASS}
                  value={filters.status}
                  onChange={(event) =>
                    setFilters({ ...filters, status: event.target.value })
                  }
                >
                  <option value="">All statuses</option>
                  {ATTENDANCE_STATUSES.map((status) => (
                    <option key={status.value} value={status.value}>
                      {status.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                From
                <input
                  className={INPUT_CLASS}
                  type="date"
                  value={filters.date_from}
                  onChange={(event) =>
                    setFilters({ ...filters, date_from: event.target.value })
                  }
                />
              </label>
              <label className="space-y-1 text-sm">
                To
                <input
                  className={INPUT_CLASS}
                  type="date"
                  value={filters.date_to}
                  onChange={(event) =>
                    setFilters({ ...filters, date_to: event.target.value })
                  }
                />
              </label>
              <div className="sm:col-span-2 xl:col-span-6">
                <Button type="submit">Apply filters</Button>
              </div>
            </form>
            {records.length ? (
              <DataTable
                columns={recordColumns}
                rows={records}
                rowKey={(row) => row.id}
              />
            ) : (
              <EmptyState
                title="No attendance records"
                description="Records matching these filters will appear here."
              />
            )}
            {recordsPage && (recordsPage.total_pages ?? 1) > 1 && (
              <div className="flex items-center justify-between text-sm text-muted">
                <span>
                  Page {recordsPage.page} of {recordsPage.total_pages} ·{" "}
                  {recordsPage.count} records
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="secondary"
                    type="button"
                    disabled={(recordsPage.page ?? 1) <= 1}
                    onClick={() =>
                      void pageRecords((recordsPage.page ?? 1) - 1)
                    }
                  >
                    Previous
                  </Button>
                  <Button
                    variant="secondary"
                    type="button"
                    disabled={
                      (recordsPage.page ?? 1) >= (recordsPage.total_pages ?? 1)
                    }
                    onClick={() =>
                      void pageRecords((recordsPage.page ?? 1) + 1)
                    }
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </Card>

          {correctionRecord && (
            <Card className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold">
                    Request an attendance correction
                  </h2>
                  <p className="text-sm text-muted">
                    {correctionRecord.employee_name} ·{" "}
                    {correctionRecord.attendance_date}
                  </p>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setCorrectionRecord(null)}
                >
                  Close
                </Button>
              </div>
              <form
                className="grid gap-3 sm:grid-cols-3"
                onSubmit={submitCorrection}
              >
                <label className="space-y-1 text-sm">
                  Requested status
                  <select
                    className={INPUT_CLASS}
                    value={correctionStatus}
                    onChange={(event) =>
                      setCorrectionStatus(
                        event.target.value as AttendanceStatus,
                      )
                    }
                  >
                    {ATTENDANCE_STATUSES.map((status) => (
                      <option key={status.value} value={status.value}>
                        {status.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm sm:col-span-2">
                  Reason
                  <input
                    className={INPUT_CLASS}
                    value={correctionReason}
                    onChange={(event) =>
                      setCorrectionReason(event.target.value)
                    }
                    required
                    minLength={3}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Requested check in
                  <input
                    className={INPUT_CLASS}
                    type="datetime-local"
                    value={correctionCheckIn}
                    onChange={(event) =>
                      setCorrectionCheckIn(event.target.value)
                    }
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Requested check out
                  <input
                    className={INPUT_CLASS}
                    type="datetime-local"
                    value={correctionCheckOut}
                    onChange={(event) =>
                      setCorrectionCheckOut(event.target.value)
                    }
                  />
                </label>
                <div className="sm:col-span-3">
                  <Button type="submit" disabled={saving}>
                    Submit correction
                  </Button>
                </div>
              </form>
            </Card>
          )}
        </div>
      )}

      {section === "Shifts" && (
        <div className="space-y-5">
          {canManage && (
            <Card className="space-y-4">
              <div>
                <h2 className="text-lg font-semibold">
                  {editingShiftId ? "Edit shift" : "Configure a shift"}
                </h2>
                <p className="text-sm text-muted">
                  Shift dates and department rules are validated by the backend.
                </p>
              </div>
              <form
                onSubmit={submitShift}
                className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"
              >
                <label className="space-y-1 text-sm">
                  Code
                  <input
                    className={INPUT_CLASS}
                    value={shiftCode}
                    onChange={(event) => setShiftCode(event.target.value)}
                    required
                    maxLength={30}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Name
                  <input
                    className={INPUT_CLASS}
                    value={shiftName}
                    onChange={(event) => setShiftName(event.target.value)}
                    required
                    maxLength={120}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Department
                  <select
                    className={INPUT_CLASS}
                    value={shiftDepartment}
                    onChange={(event) => setShiftDepartment(event.target.value)}
                  >
                    <option value="">All departments</option>
                    {departments.map((department) => (
                      <option key={department.id} value={department.id}>
                        {department.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Start
                  <input
                    className={INPUT_CLASS}
                    type="time"
                    value={shiftStart}
                    onChange={(event) => setShiftStart(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  End
                  <input
                    className={INPUT_CLASS}
                    type="time"
                    value={shiftEnd}
                    onChange={(event) => setShiftEnd(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Grace minutes
                  <input
                    className={INPUT_CLASS}
                    type="number"
                    min={0}
                    max={255}
                    value={shiftGrace}
                    onChange={(event) => setShiftGrace(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Break minutes
                  <input
                    className={INPUT_CLASS}
                    type="number"
                    min={0}
                    max={255}
                    value={shiftBreak}
                    onChange={(event) => setShiftBreak(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Standard hours
                  <input
                    className={INPUT_CLASS}
                    type="number"
                    min="0.01"
                    max="99.99"
                    step="0.01"
                    value={shiftHours}
                    onChange={(event) => setShiftHours(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm sm:col-span-2">
                  Description
                  <input
                    className={INPUT_CLASS}
                    value={shiftDescription}
                    onChange={(event) =>
                      setShiftDescription(event.target.value)
                    }
                  />
                </label>
                {editingShiftId && (
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={shiftActive}
                      onChange={(event) => setShiftActive(event.target.checked)}
                    />
                    Active
                  </label>
                )}
                <div className="flex gap-2 sm:col-span-2 xl:col-span-4">
                  <Button type="submit" disabled={saving}>
                    {editingShiftId ? "Save shift" : "Create shift"}
                  </Button>
                  {editingShiftId && (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={clearShiftForm}
                    >
                      Cancel edit
                    </Button>
                  )}
                </div>
              </form>
            </Card>
          )}
          <Card className="space-y-3">
            <h2 className="text-lg font-semibold">Shift definitions</h2>
            {shifts.length ? (
              <DataTable
                columns={shiftColumns}
                rows={shifts}
                rowKey={(row) => row.id}
              />
            ) : (
              <EmptyState
                title="No shifts configured"
                description="Create a shift definition to start assigning staff."
              />
            )}
          </Card>
          {canManage && (
            <Card className="space-y-3">
              <div>
                <h2 className="text-lg font-semibold">Assign a shift</h2>
                <p className="text-sm text-muted">
                  Assignments use effective date ranges; recurring weekly roster
                  rules are not defined in the retained requirements.
                </p>
              </div>
              <form
                onSubmit={submitAssignment}
                className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"
              >
                <label className="space-y-1 text-sm">
                  Employee
                  <select
                    className={INPUT_CLASS}
                    value={assignmentEmployee}
                    onChange={(event) =>
                      setAssignmentEmployee(event.target.value)
                    }
                    required
                  >
                    <option value="">Select employee</option>
                    {employees.map((employee) => (
                      <option key={employee.id} value={employee.id}>
                        {employee.employee_code} · {employee.full_name} ·{" "}
                        {employee.department_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Shift
                  <select
                    className={INPUT_CLASS}
                    value={assignmentShift}
                    onChange={(event) => setAssignmentShift(event.target.value)}
                    required
                  >
                    <option value="">Select shift</option>
                    {shifts
                      .filter((shift) => shift.is_active)
                      .map((shift) => (
                        <option key={shift.id} value={shift.id}>
                          {shift.code} · {shift.name}
                        </option>
                      ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Effective from
                  <input
                    className={INPUT_CLASS}
                    type="date"
                    value={assignmentFrom}
                    onChange={(event) => setAssignmentFrom(event.target.value)}
                    required
                  />
                </label>
                <label className="space-y-1 text-sm">
                  Effective to (optional)
                  <input
                    className={INPUT_CLASS}
                    type="date"
                    value={assignmentTo}
                    onChange={(event) => setAssignmentTo(event.target.value)}
                  />
                </label>
                <label className="flex items-center gap-2 text-sm sm:col-span-2 xl:col-span-4">
                  <input
                    type="checkbox"
                    checked={reassignExisting}
                    onChange={(event) =>
                      setReassignExisting(event.target.checked)
                    }
                  />
                  Reassign any overlapping active shift and retain its history
                </label>
                <div className="sm:col-span-2 xl:col-span-4">
                  <Button type="submit" disabled={saving}>
                    Assign shift
                  </Button>
                </div>
              </form>
            </Card>
          )}
          <Card className="space-y-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold">
                  Department shift schedule
                </h2>
                <p className="text-sm text-muted">
                  Active assignments for the selected date.
                </p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1 text-sm">
                  Department
                  <select
                    className={INPUT_CLASS}
                    value={scheduleDepartment}
                    onChange={(event) =>
                      setScheduleDepartment(event.target.value)
                    }
                  >
                    <option value="">All departments</option>
                    {departments.map((department) => (
                      <option key={department.id} value={department.id}>
                        {department.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  Date
                  <input
                    className={INPUT_CLASS}
                    type="date"
                    value={scheduleDate}
                    onChange={(event) => setScheduleDate(event.target.value)}
                  />
                </label>
              </div>
            </div>
            {assignments.length ? (
              <DataTable
                columns={assignmentColumns}
                rows={assignments}
                rowKey={(row) => row.id}
              />
            ) : (
              <EmptyState
                title="No assigned shifts"
                description="There are no active assignments for the selected date."
              />
            )}
            {assignmentsPage && (assignmentsPage.total_pages ?? 1) > 1 && (
              <div className="flex items-center justify-between text-sm text-muted">
                <span>
                  Page {assignmentsPage.page} of {assignmentsPage.total_pages} ·{" "}
                  {assignmentsPage.count} assignments
                </span>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={(assignmentsPage.page ?? 1) <= 1}
                    onClick={() =>
                      void pageAssignments((assignmentsPage.page ?? 1) - 1)
                    }
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={
                      (assignmentsPage.page ?? 1) >=
                      (assignmentsPage.total_pages ?? 1)
                    }
                    onClick={() =>
                      void pageAssignments((assignmentsPage.page ?? 1) + 1)
                    }
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </Card>

          <Card className="space-y-3">
            <h2 className="text-lg font-semibold">Hospital holiday calendar</h2>
            {canManage && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runMutation(
                    () =>
                      createHoliday({
                        holiday_date: holidayDate,
                        name: holidayName.trim(),
                        holiday_type: holidayType,
                      }),
                    "Holiday added.",
                  );
                  setHolidayName("");
                }}
                className="grid gap-2 md:grid-cols-4"
              >
                <input
                  className={INPUT_CLASS}
                  type="date"
                  value={holidayDate}
                  onChange={(e) => setHolidayDate(e.target.value)}
                  required
                />
                <input
                  className={INPUT_CLASS}
                  placeholder="Holiday name"
                  value={holidayName}
                  onChange={(e) => setHolidayName(e.target.value)}
                  required
                />
                <select
                  className={INPUT_CLASS}
                  value={holidayType}
                  onChange={(e) => setHolidayType(e.target.value)}
                >
                  <option value="public">Public</option>
                  <option value="restricted">Restricted</option>
                  <option value="hospital">Hospital</option>
                </select>
                <Button type="submit" disabled={saving}>
                  Add holiday
                </Button>
              </form>
            )}
            {holidays.length === 0 ? (
              <EmptyState title="No holidays configured" description="Add hospital holidays above." />
            ) : (
              <ul className="divide-y divide-border text-sm">
                {holidays.map((h) => (
                  <li key={String(h.id ?? h.holiday_date)} className="flex items-center justify-between py-2">
                    <span>
                      <strong>{String(h.holiday_date)}</strong> · {String(h.name)}
                    </span>
                    <StatusBadge label={String(h.holiday_type || "public")} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {section === "Corrections" && (
        <Card className="space-y-3">
          <div>
            <h2 className="text-lg font-semibold">Attendance corrections</h2>
            <p className="text-sm text-muted">
              Requests retain the original snapshot and require review by a
              different user.
            </p>
          </div>
          {corrections.length ? (
            <DataTable
              columns={correctionColumns}
              rows={corrections}
              rowKey={(row) => row.id}
            />
          ) : (
            <EmptyState
              title="No pending corrections"
              description="Correction requests will appear here for review."
            />
          )}
        </Card>
      )}

      {section === "Reports" && (
        <div className="space-y-4">
          <Card className="flex flex-wrap items-end justify-between gap-3">
            <div className="grid flex-1 gap-3 sm:grid-cols-3">
              <label className="space-y-1 text-sm">
                Month
                <input
                  className={INPUT_CLASS}
                  type="month"
                  value={month}
                  onChange={(event) => setMonth(event.target.value)}
                />
              </label>
              <label className="space-y-1 text-sm">
                Employee
                <select
                  className={INPUT_CLASS}
                  value={reportFilters.employee_id}
                  onChange={(event) =>
                    setReportFilters({
                      ...reportFilters,
                      employee_id: event.target.value,
                    })
                  }
                >
                  <option value="">All employees</option>
                  {employees.map((employee) => (
                    <option key={employee.id} value={employee.id}>
                      {employee.employee_code} · {employee.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                Department
                <select
                  className={INPUT_CLASS}
                  value={reportFilters.department_id}
                  onChange={(event) =>
                    setReportFilters({
                      ...reportFilters,
                      department_id: event.target.value,
                    })
                  }
                >
                  <option value="">All departments</option>
                  {departments.map((department) => (
                    <option key={department.id} value={department.id}>
                      {department.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm">
                Status
                <select
                  className={INPUT_CLASS}
                  value={reportFilters.status}
                  onChange={(event) =>
                    setReportFilters({
                      ...reportFilters,
                      status: event.target.value,
                    })
                  }
                >
                  <option value="">All statuses</option>
                  {ATTENDANCE_STATUSES.map((status) => (
                    <option key={status.value} value={status.value}>
                      {status.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {report && (
              <a
                className="inline-flex rounded-md border border-line px-4 py-2.5 text-sm font-medium text-ink hover:bg-canvas"
                href={`/api/v1/attendance/reports/monthly/?${new URLSearchParams({ month, ...(reportFilters.department_id ? { department_id: reportFilters.department_id } : {}), ...(reportFilters.employee_id ? { employee_id: reportFilters.employee_id } : {}), ...(reportFilters.status ? { status: reportFilters.status } : {}), format: "csv" })}`}
              >
                Export CSV
              </a>
            )}
          </Card>
          {report && (
            <>
              <Card>
                <p className="text-sm text-muted">
                  Period: {report.start_date} to {report.end_date}. Attendance
                  counts use recorded rows; approved FR-HR leave is listed
                  separately from attendance totals.
                </p>
              </Card>
              {report.rows.length ? (
                <DataTable
                  columns={
                    [
                      {
                        key: "employee",
                        header: "Employee",
                        render: (row) =>
                          `${row.employee_name} (${row.employee_code})`,
                      },
                      {
                        key: "department",
                        header: "Department",
                        render: (row) => row.department_name,
                      },
                      {
                        key: "total",
                        header: "Recorded days",
                        render: (row) => row.total_days,
                      },
                      {
                        key: "present",
                        header: "Present / late",
                        render: (row) =>
                          `${row.present_days} / ${row.late_days}`,
                      },
                      {
                        key: "early",
                        header: "Departed before shift end",
                        render: (row) => row.early_departure_days ?? "Unavailable",
                      },
                      {
                        key: "other",
                        header: "Absent / half day",
                        render: (row) =>
                          `${row.absent_days} / ${row.half_days}`,
                      },
                      {
                        key: "duty",
                        header: "On duty / week off",
                        render: (row) =>
                          `${row.on_duty_days} / ${row.week_off_days}`,
                      },
                      {
                        key: "leave",
                        header: "Approved HR leave",
                        render: (row) =>
                          row.approved_leave_records
                            .map(
                              (leave) =>
                                `${leave.leave_type}: ${leave.start_date}–${leave.end_date} (${leave.days_count} days)`,
                            )
                            .join("; ") || "—",
                      },
                      {
                        key: "hours",
                        header: "Worked / OT",
                        render: (row) =>
                          `${formatMinutes(row.total_worked_minutes)} / ${formatMinutes(row.total_overtime_minutes)}`,
                      },
                    ] as DataColumn<(typeof report.rows)[number]>[]
                  }
                  rows={report.rows}
                  rowKey={(row) => row.employee_id}
                />
              ) : (
                <EmptyState
                  title="No report rows"
                  description="No attendance or approved leave records match this period and filter."
                />
              )}
              {report.approved_leave_records.length > 0 && (
                <Card className="space-y-2">
                  <h2 className="text-lg font-semibold">
                    Approved leave records from FR-HR
                  </h2>
                  <ul className="space-y-2 text-sm">
                    {report.approved_leave_records.map((leave) => (
                      <li
                        key={leave.id}
                        className="border-b border-line pb-2 last:border-0"
                      >
                        {leave.employee_name} ({leave.employee_code}) ·{" "}
                        {leave.leave_type} · {leave.start_date}–{leave.end_date}{" "}
                        · {leave.days_count} days
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
