import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AttendanceWorkspace } from "./AttendanceWorkspace";

const mocks = vi.hoisted(() => ({
  createAttendanceRecord: vi.fn(),
  createShiftAssignment: vi.fn(),
  fetchAttendanceCorrections: vi.fn(),
  fetchAttendanceOverview: vi.fn(),
  fetchAttendanceRecords: vi.fn(),
  fetchAttendanceReport: vi.fn(),
  fetchAttendanceShifts: vi.fn(),
  fetchShiftAssignments: vi.fn(),
  fetchAdminDepartments: vi.fn(),
  fetchEmployees: vi.fn(),
}));

vi.mock("./api", () => ({
  cancelShiftAssignment: vi.fn(),
  checkInAttendance: vi.fn(),
  checkOutAttendance: vi.fn(),
  createAttendanceRecord: mocks.createAttendanceRecord,
  createAttendanceShift: vi.fn(),
  createHoliday: vi.fn(),
  createShiftAssignment: mocks.createShiftAssignment,
  fetchAttendanceCorrections: mocks.fetchAttendanceCorrections,
  fetchAttendanceOverview: mocks.fetchAttendanceOverview,
  fetchAttendanceRecords: mocks.fetchAttendanceRecords,
  fetchAttendanceReport: mocks.fetchAttendanceReport,
  fetchAttendanceShifts: mocks.fetchAttendanceShifts,
  fetchHolidays: vi.fn().mockResolvedValue({ data: [] }),
  fetchShiftAssignments: mocks.fetchShiftAssignments,
  requestAttendanceCorrection: vi.fn(),
  reviewAttendanceCorrection: vi.fn(),
  updateAttendanceShift: vi.fn(),
}));

vi.mock("@/features/hr/api", () => ({
  extractHrError: (error: unknown) =>
    error instanceof Error ? error.message : "Request failed",
  fetchAdminDepartments: mocks.fetchAdminDepartments,
  fetchEmployees: mocks.fetchEmployees,
}));

function envelope<T>(
  data: T,
  pagination: Record<string, unknown> | null = null,
) {
  return {
    data,
    meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination },
    links: null,
  };
}

const employee = {
  id: "employee-1",
  employee_code: "EMP-001",
  full_name: "Anita Rao",
  first_name: "Anita",
  last_name: "Rao",
  work_email: "",
  phone: "9000000001",
  department: "department-1",
  department_code: "NUR",
  department_name: "Nursing",
  designation: "designation-1",
  designation_name: "Nurse",
  employment_type: "type-1",
  employment_type_name: "Full time",
  employment_status: "active" as const,
  joining_date: "2025-01-01",
  user: null,
  user_username: null,
  doctor_profile_id: null,
  is_active: true,
};

const shift = {
  id: "shift-1",
  code: "DAY",
  name: "Day shift",
  department: "department-1",
  department_name: "Nursing",
  start_time: "08:00:00",
  end_time: "16:00:00",
  is_overnight: false,
  grace_minutes: 15,
  break_minutes: 30,
  standard_hours: "8.00",
  description: "",
  is_active: true,
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.fetchAttendanceOverview.mockResolvedValue(
    envelope({
      date: "2026-12-10",
      present_today: 1,
      late_today: 0,
      on_leave_today: 0,
      active_shift_definitions: 1,
      active_shift_assignments: 1,
      pending_corrections: 0,
      geofence: { enabled: false },
    }),
  );
  mocks.fetchAttendanceRecords.mockResolvedValue(
    envelope([], { page: 1, total_pages: 1, count: 0 }),
  );
  mocks.fetchAttendanceShifts.mockResolvedValue(envelope([shift]));
  mocks.fetchShiftAssignments.mockResolvedValue(
    envelope([], { page: 1, total_pages: 1, count: 0 }),
  );
  mocks.fetchAttendanceCorrections.mockResolvedValue(envelope([]));
  mocks.fetchAttendanceReport.mockResolvedValue(
    envelope({
      month: "2026-12",
      start_date: "2026-12-01",
      end_date: "2026-12-31",
      rows: [],
      approved_leave_records: [],
    }),
  );
  mocks.fetchEmployees.mockResolvedValue(
    envelope([employee], { page: 1, total_pages: 1, count: 1 }),
  );
  mocks.fetchAdminDepartments.mockResolvedValue([
    {
      id: "department-1",
      code: "NUR",
      name: "Nursing",
      is_clinical: true,
      is_active: true,
    },
  ]);
  mocks.createAttendanceRecord.mockResolvedValue(
    envelope({ id: "attendance-1" }),
  );
  mocks.createShiftAssignment.mockResolvedValue(
    envelope({ id: "assignment-1" }),
  );
});

describe("AttendanceWorkspace", () => {
  it("records attendance through the FR-ATT API using an FR-HR employee", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<AttendanceWorkspace roleCode="R-12" />);

    await screen.findByText("Record attendance");
    const employeeSelect = screen.getAllByLabelText("Employee")[0];
    fireEvent.change(employeeSelect, { target: { value: employee.id } });
    fireEvent.click(screen.getByRole("button", { name: "Save attendance" }));

    await waitFor(() =>
      expect(mocks.createAttendanceRecord).toHaveBeenCalledWith({
        employee: employee.id,
        attendance_date: expect.any(String),
        status: "present",
        check_in_at: null,
        check_out_at: null,
        remarks: "",
      }),
    );
    expect(await screen.findByText("Attendance recorded.")).toBeInTheDocument();
  });

  it("assigns a shift to the employee's existing HR department", async () => {
    render(<AttendanceWorkspace roleCode="R-12" />);
    await screen.findByText("Record attendance");
    fireEvent.click(screen.getByRole("button", { name: "Shifts" }));

    fireEvent.change(screen.getByLabelText("Employee"), {
      target: { value: employee.id },
    });
    fireEvent.change(screen.getByLabelText("Shift"), {
      target: { value: shift.id },
    });
    fireEvent.click(screen.getByRole("button", { name: "Assign shift" }));

    await waitFor(() =>
      expect(mocks.createShiftAssignment).toHaveBeenCalledWith({
        employee: employee.id,
        shift: shift.id,
        department: employee.department,
        effective_from: expect.any(String),
        effective_to: null,
        reassign_existing: false,
      }),
    );
    expect(
      await screen.findByText("Shift assignment saved."),
    ).toBeInTheDocument();
  });
});
