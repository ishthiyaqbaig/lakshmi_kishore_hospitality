import { apiRequest, type ApiSuccessEnvelope } from "@/lib/api/client";

import type {
  AttendanceCorrection,
  AttendanceOverview,
  AttendanceRecord,
  AttendanceReport,
  AttendanceShift,
  AttendanceShiftAssignment,
} from "./types";

function queryString(params: Record<string, string | number | undefined>) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "") query.set(key, String(value));
  });
  return query.toString();
}

export function fetchAttendanceOverview() {
  return apiRequest<AttendanceOverview>("/attendance/overview/");
}

export function fetchAttendanceRecords(
  params: {
    page?: number;
    page_size?: number;
    q?: string;
    employee_id?: string;
    department_id?: string;
    status?: string;
    date_from?: string;
    date_to?: string;
  } = {},
): Promise<ApiSuccessEnvelope<AttendanceRecord[]>> {
  const query = queryString({ page_size: 25, ...params });
  return apiRequest<AttendanceRecord[]>(`/attendance/records/?${query}`);
}

export function createAttendanceRecord(payload: {
  employee: string;
  attendance_date: string;
  status: string;
  check_in_at?: string | null;
  check_out_at?: string | null;
  remarks?: string;
}) {
  return apiRequest<AttendanceRecord>("/attendance/records/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchAttendanceShifts() {
  return apiRequest<AttendanceShift[]>("/attendance/shifts/?page_size=100");
}

export function createAttendanceShift(payload: {
  code: string;
  name: string;
  department?: string | null;
  start_time: string;
  end_time: string;
  is_overnight: boolean;
  grace_minutes: number;
  break_minutes: number;
  standard_hours: string;
  description?: string;
}) {
  return apiRequest<AttendanceShift>("/attendance/shifts/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAttendanceShift(
  id: string,
  payload: Partial<{
    code: string;
    name: string;
    department: string | null;
    start_time: string;
    end_time: string;
    is_overnight: boolean;
    grace_minutes: number;
    break_minutes: number;
    standard_hours: string;
    description: string;
    is_active: boolean;
  }>,
) {
  return apiRequest<AttendanceShift>(`/attendance/shifts/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function fetchShiftAssignments(
  params: {
    page?: number;
    page_size?: number;
    employee_id?: string;
    department_id?: string;
    on_date?: string;
  } = {},
): Promise<ApiSuccessEnvelope<AttendanceShiftAssignment[]>> {
  const query = queryString({ page_size: 25, ...params });
  return apiRequest<AttendanceShiftAssignment[]>(
    `/attendance/shift-assignments/?${query}`,
  );
}

export function createShiftAssignment(payload: {
  employee: string;
  shift: string;
  department?: string | null;
  effective_from: string;
  effective_to?: string | null;
  reassign_existing?: boolean;
}) {
  return apiRequest<AttendanceShiftAssignment>(
    "/attendance/shift-assignments/",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function cancelShiftAssignment(id: string) {
  return apiRequest<AttendanceShiftAssignment>(
    `/attendance/shift-assignments/${id}/cancel/`,
    {
      method: "POST",
    },
  );
}

export function fetchAttendanceCorrections(status = "pending") {
  const query = queryString({ status, page_size: 100 });
  return apiRequest<AttendanceCorrection[]>(
    `/attendance/corrections/?${query}`,
  );
}

export function requestAttendanceCorrection(
  id: string,
  payload: {
    requested_status: string;
    reason: string;
    requested_check_in_at?: string | null;
    requested_check_out_at?: string | null;
  },
) {
  return apiRequest<AttendanceCorrection>(
    `/attendance/records/${id}/request-correction/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function reviewAttendanceCorrection(
  id: string,
  status: "approved" | "rejected",
) {
  return apiRequest<AttendanceCorrection>(
    `/attendance/corrections/${id}/review/`,
    {
      method: "POST",
      body: JSON.stringify({ status }),
    },
  );
}

export function fetchAttendanceReport(params: {
  month?: string;
  department_id?: string;
  employee_id?: string;
  status?: string;
}) {
  const query = queryString(params);
  return apiRequest<AttendanceReport>(`/attendance/reports/monthly/?${query}`);
}

export function checkInAttendance(payload: {
  employee: string;
  attendance_date?: string;
  latitude?: number;
  longitude?: number;
  notes?: string;
}) {
  return apiRequest<AttendanceRecord>("/attendance/records/check-in/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function checkOutAttendance(
  id: string,
  payload: { notes?: string } = {},
) {
  return apiRequest<AttendanceRecord>(`/attendance/records/${id}/check-out/`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchHolidays(year?: number) {
  const query = year ? `?year=${year}` : "";
  return apiRequest<Array<Record<string, unknown>>>(`/attendance/holidays/${query}`);
}

export function createHoliday(payload: {
  holiday_date: string;
  name: string;
  holiday_type?: string;
  is_optional?: boolean;
  notes?: string;
}) {
  return apiRequest<Record<string, unknown>>("/attendance/holidays/", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
