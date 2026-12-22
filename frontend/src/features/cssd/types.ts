export const CSSD_INPUT_CLASS =
  "w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink";

export interface CssdOverviewMetrics {
  dirty_receipts: number;
  pending_decontamination: number;
  packaged_awaiting_cycle: number;
  active_cycles: number;
  batches_awaiting_release: number;
  failed_batches: number;
  available_sterile_packages: number;
  issued_packages: number;
  recalled_or_quarantined: number;
  open_recalls: number;
}

export interface CssdCategory {
  id: string;
  code: string;
  name: string;
  description?: string;
  is_active?: boolean;
}

export interface CssdInstrument {
  id: string;
  instrument_code: string;
  name: string;
  category: string;
  category_name: string;
  processing_status: string;
  current_location: string;
  serial_number?: string;
  is_active: boolean;
}

export interface CssdInstrumentSetItem {
  id?: string;
  instrument: string;
  instrument_code?: string;
  instrument_name?: string;
  required_quantity: number;
  is_mandatory: boolean;
}

export interface CssdInstrumentSet {
  id: string;
  set_code: string;
  name: string;
  category: string;
  category_name: string;
  default_sterilization_method: string;
  items?: CssdInstrumentSetItem[];
  is_active: boolean;
}

export interface CssdEquipment {
  id: string;
  equipment_code: string;
  name: string;
  sterilization_method: string;
  operational_status: string;
  is_active: boolean;
}

export interface CssdReceipt {
  id: string;
  receipt_code: string;
  source_department: string;
  source_department_name: string;
  source_location: string;
  instrument_set?: string | null;
  instrument_set_name: string | null;
  instrument_name?: string | null;
  expected_quantity?: number;
  received_quantity: number;
  condition_on_receipt: string;
  status: string;
  received_at: string;
}

export interface CssdDecontaminationOrder {
  id: string;
  order_code: string;
  receipt: string;
  receipt_code: string;
  instrument_set?: string | null;
  instrument_set_name?: string | null;
  workstation: string;
  cleaning_method: string;
  status: string;
  inspection_notes?: string;
  rejection_reason?: string;
}

export interface CssdPackage {
  id: string;
  package_code: string;
  decontamination_order?: string | null;
  instrument_set: string;
  instrument_set_name: string;
  packaging_type: string;
  indicator_strip_code?: string;
  assembly_status: string;
  missing_items_notes?: string;
  packaged_at: string;
  expiry_date: string | null;
  latest_batch_id?: string | null;
  latest_batch_code?: string | null;
}

export interface CssdBatch {
  id: string;
  batch_code: string;
  equipment: string;
  equipment_name: string;
  sterilization_method: string;
  package_codes: string[];
  cycle_status: string;
  physical_params_ok: boolean;
  chemical_indicator_result: string;
  biological_indicator_result: string;
  monitoring_notes?: string;
  rejection_reason?: string;
  released_at: string | null;
}

export interface CssdDistribution {
  id: string;
  distribution_code: string;
  package: string;
  package_code: string;
  batch: string;
  batch_code: string;
  destination_department: string;
  destination_department_name: string;
  destination_location?: string;
  issued_at: string;
  acknowledged_at?: string | null;
}

export interface CssdReturn {
  id: string;
  return_code: string;
  package: string;
  package_code: string;
  returning_department: string;
  returning_department_name: string;
  return_condition: string;
  reason: string;
  returned_at: string;
  reprocessing_triggered: boolean;
}

export interface CssdRecall {
  id: string;
  recall_code: string;
  batch: string;
  batch_code: string;
  reason: string;
  status: string;
  affected_departments: string[];
  disposition_notes?: string;
  initiated_at: string;
}

export interface CssdTraceabilityRow {
  package_code: string;
  instrument_set: string;
  assembly_status: string;
  expiry_date?: string | null;
  receipt_code: string | null;
  decontamination_order?: {
    order_code: string;
    status: string;
    workstation: string;
    completed_at: string | null;
  } | null;
  batches: Array<{
    batch_code: string;
    sterilization_method?: string;
    cycle_status: string;
    physical_params_ok?: boolean;
    chemical_indicator_result?: string;
    biological_indicator_result?: string;
    released_at: string | null;
  }>;
  distributions: Array<{
    distribution_code: string;
    destination_department__name: string;
    issued_at: string;
    acknowledged_at?: string | null;
  }>;
  returns?: Array<{
    return_code: string;
    returning_department__name: string;
    return_condition: string;
    returned_at: string;
    reprocessing_triggered: boolean;
  }>;
  recalls?: Array<{
    recall_code: string;
    status: string;
    reason: string;
    initiated_at: string;
  }>;
}
