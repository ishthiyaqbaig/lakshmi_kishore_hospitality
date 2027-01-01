export type AttendanceStatus =
  | "present"
  | "absent"
  | "half_day"
  | "late"
  | "on_leave"
  | "holiday"
  | "week_off"
  | "on_duty";

export interface AttendanceOverview {
  date: string;
  present_today: number;
  late_today: number;
  on_leave_today: number;
  active_shift_definitions: number;
  active_shift_assignments: number;
  pending_corrections: number;
  geofence: { enabled?: boolean };
}

export interface AttendanceShift {
  id: string;
  code: string;
  name: string;
  department: string | null;
  department_name: string;
  start_time: string;
  end_time: string;
  is_overnight: boolean;
  grace_minutes: number;
  break_minutes: number;
  standard_hours: string;
  description: string;
  is_active: boolean;
}

export interface AttendanceShiftAssignment {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  shift: string;
  shift_code: string;
  shift_name: string;
  start_time: string;
  end_time: string;
  department: string;
  department_name: string;
  effective_from: string;
  effective_to: string | null;
  roster_role: string;
  status: "active" | "reassigned" | "cancelled";
  notes: string;
}

export interface AttendanceRecord {
  id: string;
  employee: string;
  employee_code: string;
  employee_name: string;
  department: string;
  department_name: string;
  attendance_date: string;
  shift_assignment: string | null;
  shift_name: string | null;
  status: AttendanceStatus;
  source: string;
  check_in_at: string | null;
  check_out_at: string | null;
  worked_minutes: number;
  overtime_minutes: number;
  remarks: string;
  created_at: string;
}

export interface AttendanceCorrection {
  id: string;
  attendance_record: string;
  employee_code: string;
  employee_name: string;
  attendance_date: string;
  requested_status: AttendanceStatus;
  requested_check_in_at: string | null;
  requested_check_out_at: string | null;
  reason: string;
  status: "pending" | "approved" | "rejected";
  review_notes: string;
}

export interface ApprovedLeaveRecord {
  id: string;
  employee_id: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  leave_type: string;
  start_date: string;
  end_date: string;
  days_count: string;
}

export interface AttendanceReportRow {
  employee_id: string;
  employee_code: string;
  employee_name: string;
  department_name: string;
  total_days: number;
  present_days: number;
  late_days: number;
  early_departure_days?: number;
  half_days: number;
  absent_days: number;
  on_leave_days: number;
  holiday_days: number;
  week_off_days: number;
  on_duty_days: number;
  total_worked_minutes: number;
  total_overtime_minutes: number;
  approved_leave_records: Array<{
    id: string;
    leave_type: string;
    start_date: string;
    end_date: string;
    days_count: string;
  }>;
}

export interface AttendanceReport {
  month: string | null;
  start_date: string;
  end_date: string;
  rows: AttendanceReportRow[];
  approved_leave_records: ApprovedLeaveRecord[];
}
