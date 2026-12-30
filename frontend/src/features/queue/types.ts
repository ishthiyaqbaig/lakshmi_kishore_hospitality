export type QueueTokenStatus =
  | "waiting"
  | "called"
  | "recalled"
  | "in_service"
  | "skipped"
  | "completed"
  | "cancelled";

export interface QueueTokenItem {
  id: string;
  token_number: string;
  display_token: string;
  sequence_number: number;
  queue_date: string;
  department_id: string;
  department_code: string;
  department_name: string;
  doctor_id: string | null;
  doctor_name: string | null;
  patient_id: string;
  uhid: string;
  patient_name: string;
  appointment_id: string | null;
  encounter_id: string | null;
  priority: number;
  counter_label: string;
  status: QueueTokenStatus;
  skip_reason: string;
  called_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface QueueDisplayTokenItem {
  id: string;
  token_number: string;
  display_token: string;
  status: QueueTokenStatus;
  priority: number;
  counter_label: string;
  updated_at: string;
}

export interface QueueDisplayBoard {
  department_id: string;
  department_code: string;
  department_name: string;
  queue_date: string;
  timezone: string;
  tokens: QueueDisplayTokenItem[];
}

/** Public lobby response intentionally contains no patient or clinical identifiers. */
export interface PublicQueueDisplayTokenItem {
  display_token: string;
  status: QueueTokenStatus;
  counter_label: string;
}

export interface PublicQueueDisplayDepartment {
  id: string;
  code: string;
  name: string;
}

export interface PublicQueueDisplayBoard {
  department_id: string;
  department_code: string;
  department_name: string;
  queue_date: string;
  timezone: string;
  departments: PublicQueueDisplayDepartment[];
  now_serving: PublicQueueDisplayTokenItem[];
  waiting_next: PublicQueueDisplayTokenItem[];
  summary: {
    waiting: number;
    called: number;
    recalled: number;
    in_service: number;
    skipped: number;
    completed: number;
    active_total: number;
  };
  tokens: PublicQueueDisplayTokenItem[];
}

export interface AppointmentCheckInResponse {
  appointment_id: string;
  encounter_id: string;
  token_id: string;
  display_token: string;
}

export interface EnsureWalkInEncounterResponse {
  queue_token: QueueTokenItem;
  encounter_id: string;
  encounter_number: string;
  encounter_created: boolean;
  doctor_id: string;
  department_id: string;
  visit_type: string;
}
