import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  dispensePrescriptionItemApi,
  getPharmacyDispenseHistoryApi,
  listPrescriptionsApi,
  returnPharmacyDispenseApi,
} from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import { PharmacyQueue } from "./PharmacyQueue";

vi.mock("@/features/prescriptions/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/features/prescriptions/api")>();
  return {
    ...actual,
    listPrescriptionsApi: vi.fn(),
    dispensePrescriptionItemApi: vi.fn(),
    getPharmacyDispenseHistoryApi: vi.fn(),
    returnPharmacyDispenseApi: vi.fn(),
  };
});

const prescription: PrescriptionRecord = {
  id: "rx-1",
  prescription_number: "RX-DEMO-1",
  encounter_id: "encounter-1",
  encounter_number: "ENC-1",
  encounter_status: "completed",
  patient_id: "patient-1",
  patient_uhid: "DEMO-001",
  patient_name: "Demo Patient",
  patient_date_of_birth: null,
  patient_approximate_age: 32,
  patient_sex: null,
  doctor_id: "doctor-1",
  department_id: "department-1",
  department_code: "PHARMACY",
  department_name_snapshot: "Pharmacy",
  prescribed_by_id: "doctor-1",
  prescribed_by_name: "Demo Doctor",
  prescriber_name_snapshot: "Demo Doctor",
  prescriber_registration_number_snapshot: "REG-1",
  status: "finalized",
  clinical_instructions: "Take with food",
  valid_until: null,
  has_non_formulary: false,
  non_formulary_review_confirmed: false,
  finalized_by_id: "doctor-1",
  finalized_by_name: "Demo Doctor",
  finalized_at: "2026-12-14T09:00:00+05:30",
  cancelled_by_id: null,
  cancelled_by_name: null,
  cancelled_at: null,
  cancellation_reason: "",
  version: 1,
  items: [{
    id: "item-1",
    line_number: 1,
    medicine_id: "medicine-1",
    medicine_code_snapshot: "MED-1",
    medicine_name_snapshot: "Paracetamol",
    generic_name_snapshot: "Paracetamol",
    brand_name_snapshot: "Demo",
    strength_snapshot: "500 mg",
    dosage_form_snapshot: "tablet",
    dose: "1",
    dose_unit: "tablet",
    route: "oral",
    frequency: "twice daily",
    duration: 3,
    duration_unit: "days",
    quantity: "6.000",
    instructions: "Take with food",
    substitution_allowed: true,
    created_at: "2026-12-14T09:00:00+05:30",
    updated_at: "2026-12-14T09:00:00+05:30",
  }],
  created_at: "2026-12-14T09:00:00+05:30",
  updated_at: "2026-12-14T09:00:00+05:30",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listPrescriptionsApi).mockResolvedValue({ items: [], totalCount: 0 });
  vi.mocked(getPharmacyDispenseHistoryApi).mockResolvedValue({
    prescription_id: "rx-1",
    prescription_number: "RX-DEMO-1",
    dispenses: [],
  });
});

it("shows a real empty queue without offering disconnected dispensing", async () => {
  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  expect(await screen.findByText("No eligible prescriptions")).toBeInTheDocument();
  expect(listPrescriptionsApi).toHaveBeenCalledWith({ status: "finalized", page_size: "50" });
  expect(screen.queryByRole("button", { name: /confirm dispense/i })).toBeNull();
});

it("uses the authorized dispense API and refreshes backend inventory issue history", async () => {
  vi.mocked(listPrescriptionsApi).mockResolvedValue({ items: [prescription], totalCount: 1 });
  vi.mocked(dispensePrescriptionItemApi).mockResolvedValue({
    prescription_id: "rx-1",
    item_id: "item-1",
    requested_quantity: "6.000",
    dispensed_quantity: "4.000",
    backorder_quantity: "2.000",
    issue_movements: [{ movement_id: "movement-1", movement_number: "MOV-1", quantity_issued: "4.000", batch_id: "batch-1" }],
    billing_handoff: "queued_authoritative_tariff_resolution",
    billing_event_ids: ["event-1"],
  });
  vi.mocked(getPharmacyDispenseHistoryApi)
    .mockResolvedValueOnce({ prescription_id: "rx-1", prescription_number: "RX-DEMO-1", dispenses: [] })
    .mockResolvedValueOnce({ prescription_id: "rx-1", prescription_number: "RX-DEMO-1", dispenses: [{
      movement_id: "movement-1",
      movement_number: "MOV-1",
      prescription_item_id: "item-1",
      item_code: "MED-1",
      item_name: "Paracetamol",
      batch_number: "BATCH-1",
      quantity: "4.000",
      occurred_at: "2026-12-14T09:30:00+05:30",
    }] });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /RX-DEMO-1/i }));
  const dispenseButton = await screen.findByRole("button", { name: "Confirm dispense" });
  fireEvent.click(dispenseButton);

  await waitFor(() => expect(dispensePrescriptionItemApi).toHaveBeenCalledWith(
    "rx-1",
    "item-1",
    "6.000",
    expect.stringMatching(/^pharmacy-dispense-/),
  ));
  expect(await screen.findByRole("status")).toHaveTextContent(/Dispensed 4.000.*2.000 remains on backorder/);
  expect(await screen.findByText(/Batch BATCH-1 · 4.000 issued · MOV-1/)).toBeInTheDocument();
  expect(getPharmacyDispenseHistoryApi).toHaveBeenCalledTimes(2);
  expect(within(screen.getByLabelText("Paracetamol dispense item")).getByText(/Remaining 2\.000/)).toBeInTheDocument();
});

it("surfaces missing backend prerequisites and does not claim stock was issued", async () => {
  vi.mocked(listPrescriptionsApi).mockResolvedValue({ items: [prescription], totalCount: 1 });
  vi.mocked(dispensePrescriptionItemApi).mockRejectedValue({ error: { message: "An active pharmacy store is assigned to this department." } });
  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /RX-DEMO-1/i }));
  fireEvent.click(await screen.findByRole("button", { name: "Confirm dispense" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("An active pharmacy store is assigned to this department.");
  expect(screen.queryByRole("status")).toBeNull();
});

it("records an idempotent return against an issued movement with an explicit disposition", async () => {
  vi.mocked(listPrescriptionsApi).mockResolvedValue({ items: [prescription], totalCount: 1 });
  vi.mocked(getPharmacyDispenseHistoryApi).mockResolvedValue({
    prescription_id: "rx-1",
    prescription_number: "RX-DEMO-1",
    dispenses: [{ movement_id: "movement-1", movement_number: "MOV-1", prescription_item_id: "item-1", item_code: "MED-1", item_name: "Paracetamol", batch_number: "BATCH-1", quantity: "4.000", occurred_at: "2026-12-14T09:30:00+05:30" }],
  });
  vi.mocked(returnPharmacyDispenseApi).mockResolvedValue({ return_id: "return-1", return_number: "INVRET-1", movement_number: "MOV-2", disposition: "quarantine" });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /RX-DEMO-1/i }));
  fireEvent.change(await screen.findByLabelText("Return reason for MOV-1"), { target: { value: "Package seal damaged" } });
  fireEvent.click(screen.getByRole("button", { name: "Record return" }));

  await waitFor(() => expect(returnPharmacyDispenseApi).toHaveBeenCalledWith(
    "movement-1",
    { quantity: "4.000", disposition: "quarantine", reason: "Package seal damaged" },
    expect.stringMatching(/^pharmacy-return-/),
  ));
  expect(await screen.findByRole("status")).toHaveTextContent(/INVRET-1.*quarantine/);
});
