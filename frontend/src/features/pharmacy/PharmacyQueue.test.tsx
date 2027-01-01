import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import {
  dispensePrescriptionItemApi,
  getPharmacyDispenseHistoryApi,
  getPharmacyStockApi,
  getPharmacyStockReportApi,
  listMedicinesApi,
  listPharmacyDispenseHistoryApi,
  listPharmacyQueueApi,
  returnPharmacyDispenseApi,
} from "@/features/prescriptions/api";
import { PharmacyOverviewPanel } from "@/features/prescriptions/PharmacyOverviewPanel";
import type { MedicineRecord, PrescriptionRecord } from "@/features/prescriptions/types";
import { findPortalBySlug } from "@/features/iam/portals";
import { ModuleDashboard } from "@/features/modules/ModuleDashboards";
import { MODULE_BY_CODE } from "@/features/modules/moduleRegistry";
import { PharmacyQueue } from "./PharmacyQueue";

vi.mock("@/features/prescriptions/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/features/prescriptions/api")>();
  return {
    ...actual,
    listPharmacyQueueApi: vi.fn(),
    listPharmacyDispenseHistoryApi: vi.fn(),
    dispensePrescriptionItemApi: vi.fn(),
    getPharmacyDispenseHistoryApi: vi.fn(),
    returnPharmacyDispenseApi: vi.fn(),
    getPharmacyStockApi: vi.fn(),
    listMedicinesApi: vi.fn(),
    getPharmacyStockReportApi: vi.fn(),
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
  items: [
    {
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
    },
  ],
  created_at: "2026-12-14T09:00:00+05:30",
  updated_at: "2026-12-14T09:00:00+05:30",
};

const sampleMed: MedicineRecord = {
  id: "medicine-1",
  medicine_code: "MED-1",
  generic_name: "Paracetamol",
  brand_name: "Demo-500",
  strength: "500 mg",
  dosage_form: "tablet",
  applicable_routes: ["oral"],
  default_route: "oral",
  manufacturer: "Demo Labs",
  schedule_category: "OTC",
  is_active: true,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [],
    totalCount: 0,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyDispenseHistoryApi).mockResolvedValue({
    prescription_id: "rx-1",
    prescription_number: "RX-DEMO-1",
    dispenses: [],
    returns: [],
  });
  vi.mocked(getPharmacyStockApi).mockResolvedValue({
    store_configured: true,
    store: { id: "store-1", store_code: "PHM-01", name: "Main Pharmacy" },
    as_of_date: "2026-12-17",
    items: [
      {
        item_id: "inv-1",
        item_code: "MED-1",
        item_name: "Paracetamol 500mg",
        unit_of_measure: "tablet",
        reorder_level: "5.000",
        is_low_stock: false,
        registered_in_inventory: true,
        total_available_quantity: "25.000",
        batches: [
          {
            batch_id: "batch-1",
            store_id: "store-1",
            store_code: "PHM-01",
            batch_number: "BATCH-1",
            expiry_date: "2027-06-30",
            available_quantity: "25.000",
          },
        ],
      },
    ],
    batches: [
      {
        batch_id: "batch-1",
        store_id: "store-1",
        store_code: "PHM-01",
        store_name: "Main Pharmacy",
        item_code: "MED-1",
        item_name: "Paracetamol 500mg",
        unit_of_measure: "tablet",
        batch_number: "BATCH-1",
        expiry_date: "2027-06-30",
        quantity_on_hand: "25.000",
        reserved_quantity: "0.000",
        available_quantity: "25.000",
        status: "available",
        is_expired: false,
        is_near_expiry: false,
        quarantine_reason: "",
      },
    ],
    summary: {
      total_batches: 1,
      available_batches: 1,
      near_expiry_batches: 0,
      expired_batches: 0,
      quarantined_batches: 0,
      low_stock_items: 0,
    },
  });
  vi.mocked(listMedicinesApi).mockResolvedValue({
    items: [sampleMed],
    totalCount: 1,
    page: 1,
    pageSize: 50,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyStockReportApi).mockResolvedValue({
    report_key: "pharmacy_stock",
    hospital_code: "LKSH",
    department_code: "PHM",
    date_from: "2026-12-01",
    date_to: "2026-12-17",
    source_status: "partial",
    medicine_catalog: { scope_level: "platform_master", total_medicines: 1, active_medicines: 1, by_dosage_form: { tablet: 1 } },
    prescription_metrics: {
      prescriptions_created_in_period: 1,
      by_status_created_in_period: { finalized: 1 },
      finalized_prescriptions_in_period: 1,
      finalized_line_items_in_period: 1,
      non_formulary_items_in_period: 0,
      top_prescribed_medicines: [
        { medicine_code: "MED-1", medicine_name: "Paracetamol", prescription_line_count: 1, total_quantity_prescribed: "6.00" },
      ],
    },
    procurement_summary: null,
    stock_and_dispensing_metrics: {
      status: "unavailable",
      as_of_date: null,
      total_skus_in_stock: null,
      low_stock_alerts_count: null,
      near_expiry_batches_count: null,
      quarantined_batches_count: null,
      dispensed_prescriptions_count: null,
      stock_valuation_inr: null,
      unavailable_sources: [{ module_code: "FR-INV", app_label: "apps.inventory", status: "unavailable", reason: "Hospital stock totals are unavailable for this scope." }],
      note: "Stock and procurement are current snapshots.",
    },
  });
});

it("uses /pharmacy/queue/ and shows an empty queue without offering disconnected dispensing", async () => {
  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  expect(await screen.findByText("No eligible prescriptions")).toBeInTheDocument();
  expect(listPharmacyQueueApi).toHaveBeenCalledWith({ search: undefined, page: 1, page_size: "20" });
  expect(screen.queryByRole("button", { name: /confirm dispense/i })).toBeNull();
});

it("supports server-side search and pagination on the pharmacy queue", async () => {
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 25,
    page: 1,
    pageSize: 20,
    totalPages: 2,
    hasNext: true,
    hasPrevious: false,
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  expect(await screen.findByText("Page 1 of 2 (25 prescriptions)")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() =>
    expect(listPharmacyQueueApi).toHaveBeenCalledWith({ search: undefined, page: 2, page_size: "20" }),
  );

  fireEvent.change(screen.getByLabelText(/Search patient, hospital ID or prescription/i), {
    target: { value: "DEMO-001" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() =>
    expect(listPharmacyQueueApi).toHaveBeenCalledWith({ search: "DEMO-001", page: 1, page_size: "20" }),
  );
});

it("defaults follow-up partial dispense to remaining quantity and stabilizes idempotency across retries", async () => {
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(dispensePrescriptionItemApi)
    .mockResolvedValueOnce({
      prescription_id: "rx-1",
      item_id: "item-1",
      requested_quantity: "4.000",
      dispensed_quantity: "4.000",
      backorder_quantity: "0.000",
      issue_movements: [{ movement_id: "movement-1", movement_number: "MOV-1", quantity_issued: "4.000", batch_id: "batch-1" }],
      billing_handoff: "queued_authoritative_tariff_resolution",
      billing_event_ids: ["event-1"],
    })
    .mockRejectedValueOnce({ error: { message: "Temporary server conflict" } })
    .mockResolvedValueOnce({
      prescription_id: "rx-1",
      item_id: "item-1",
      requested_quantity: "2",
      dispensed_quantity: "2.000",
      backorder_quantity: "0.000",
      issue_movements: [{ movement_id: "movement-2", movement_number: "MOV-2", quantity_issued: "2.000", batch_id: "batch-1" }],
      billing_handoff: "queued_authoritative_tariff_resolution",
      billing_event_ids: ["event-2"],
    });
  vi.mocked(getPharmacyDispenseHistoryApi)
    .mockResolvedValueOnce({ prescription_id: "rx-1", prescription_number: "RX-DEMO-1", dispenses: [], returns: [] })
    .mockResolvedValueOnce({
      prescription_id: "rx-1",
      prescription_number: "RX-DEMO-1",
      dispenses: [
        {
          movement_id: "movement-1",
          movement_number: "MOV-1",
          prescription_item_id: "item-1",
          item_code: "MED-1",
          item_name: "Paracetamol",
          batch_number: "BATCH-1",
          quantity: "4.000",
          returned_quantity: "0.000",
          remaining_returnable_quantity: "4.000",
          returns: [],
          billing_status: { outbox_status: "published", charge_status: "pending", service_code: "MED-SVC-1", payer_category: "SELF_PAY", net_amount: "40.00", last_error_code: null },
          occurred_at: "2026-12-14T09:30:00+05:30",
        },
      ],
      returns: [],
    })
    .mockResolvedValueOnce({
      prescription_id: "rx-1",
      prescription_number: "RX-DEMO-1",
      dispenses: [
        {
          movement_id: "movement-1",
          movement_number: "MOV-1",
          prescription_item_id: "item-1",
          item_code: "MED-1",
          item_name: "Paracetamol",
          batch_number: "BATCH-1",
          quantity: "4.000",
          returned_quantity: "0.000",
          remaining_returnable_quantity: "4.000",
          returns: [],
          occurred_at: "2026-12-14T09:30:00+05:30",
        },
        {
          movement_id: "movement-2",
          movement_number: "MOV-2",
          prescription_item_id: "item-1",
          item_code: "MED-1",
          item_name: "Paracetamol",
          batch_number: "BATCH-1",
          quantity: "2.000",
          returned_quantity: "0.000",
          remaining_returnable_quantity: "2.000",
          returns: [],
          occurred_at: "2026-12-14T09:35:00+05:30",
        },
      ],
      returns: [],
    });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /RX-DEMO-1/i }));
  const qtyInput = await screen.findByLabelText("Quantity for Paracetamol");
  expect(await screen.findByText(/25\.000 tablet/)).toBeInTheDocument();

  // First partial dispense of 4.000
  fireEvent.change(qtyInput, { target: { value: "4.000" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  await waitFor(() => expect(dispensePrescriptionItemApi).toHaveBeenCalledTimes(1));
  expect(within(screen.getByLabelText("Paracetamol dispense item")).getByText(/Remaining 2\.000/)).toBeInTheDocument();
  expect(screen.getByText(/Billing: pending \(MED-SVC-1 ₹40\.00\)/)).toBeInTheDocument();

  // Attempting over-remaining quantity is rejected client-side
  fireEvent.change(qtyInput, { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/exceeds remaining prescribed quantity/i);
  expect(dispensePrescriptionItemApi).toHaveBeenCalledTimes(1);

  // Clearing back to remaining ("2") and clicking Confirm dispense uses remaining ("2"), not "6.000",
  // and keeps the same Idempotency-Key across a retry after failure.
  fireEvent.change(qtyInput, { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Temporary server conflict");
  const retryKey1 = vi.mocked(dispensePrescriptionItemApi).mock.calls[1][3];
  expect(vi.mocked(dispensePrescriptionItemApi).mock.calls[1][2]).toBe("2");

  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  await waitFor(() => expect(dispensePrescriptionItemApi).toHaveBeenCalledTimes(3));
  expect(vi.mocked(dispensePrescriptionItemApi).mock.calls[2][3]).toBe(retryKey1);
  expect(within(screen.getByLabelText("Paracetamol dispense item")).getByText(/Remaining 0\.000/)).toBeInTheDocument();
});

it("displays return history, caps return input to remaining returnable quantity, and submits valid returns", async () => {
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyDispenseHistoryApi).mockResolvedValue({
    prescription_id: "rx-1",
    prescription_number: "RX-DEMO-1",
    dispenses: [
      {
        movement_id: "movement-1",
        movement_number: "MOV-1",
        prescription_item_id: "item-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        batch_number: "BATCH-1",
        quantity: "4.000",
        returned_quantity: "1.500",
        remaining_returnable_quantity: "2.500",
        returns: [
          {
            return_id: "ret-prev",
            return_number: "INVRET-0",
            quantity: "1.500",
            disposition: "quarantine",
            reason: "Earlier partial return",
            returned_at: "2026-12-14T09:40:00+05:30",
          },
        ],
        occurred_at: "2026-12-14T09:30:00+05:30",
      },
    ],
    returns: [
      {
        return_id: "ret-prev",
        return_number: "INVRET-0",
        original_movement_id: "movement-1",
        original_movement_number: "MOV-1",
        prescription_item_id: "item-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        batch_number: "BATCH-1",
        quantity: "1.500",
        disposition: "quarantine",
        reason: "Earlier partial return",
        returned_at: "2026-12-14T09:40:00+05:30",
      },
    ],
  });
  vi.mocked(returnPharmacyDispenseApi).mockResolvedValue({
    return_id: "return-1",
    return_number: "INVRET-1",
    movement_number: "MOV-2",
    disposition: "quarantine",
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /RX-DEMO-1/i }));

  const retQtyInput = (await screen.findByLabelText("Return quantity for MOV-1")) as HTMLInputElement;
  expect(retQtyInput.value).toBe("2.5");
  expect(retQtyInput.max).toBe("2.5");
  expect(screen.getByText(/Return INVRET-0: 1\.500 \(quarantine\) — Earlier partial return/)).toBeInTheDocument();

  // Over-returnable quantity blocked before API call
  fireEvent.change(retQtyInput, { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("Return reason for MOV-1"), { target: { value: "Too much" } });
  fireEvent.click(screen.getByRole("button", { name: "Record return" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/exceeds remaining returnable quantity/i);
  expect(returnPharmacyDispenseApi).not.toHaveBeenCalled();

  fireEvent.change(retQtyInput, { target: { value: "2.5" } });
  fireEvent.change(screen.getByLabelText("Return reason for MOV-1"), { target: { value: "Package seal damaged" } });
  fireEvent.click(screen.getByRole("button", { name: "Record return" }));

  await waitFor(() =>
    expect(returnPharmacyDispenseApi).toHaveBeenCalledWith(
      "movement-1",
      { quantity: "2.5", disposition: "quarantine", reason: "Package seal damaged" },
      expect.stringMatching(/^pharmacy-return-/),
    ),
  );
  expect(await screen.findByRole("status")).toHaveTextContent(/INVRET-1.*quarantine/);
});

it("loads Stock & Batches, Medicine Master, and Pharmacy Reports tabs from live APIs", async () => {
  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  await screen.findByText("No eligible prescriptions");

  fireEvent.click(screen.getByRole("button", { name: "Stock & Batches" }));
  expect(await screen.findByText(/Store: PHM-01 — Main Pharmacy/)).toBeInTheDocument();
  expect(await screen.findByText("BATCH-1")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Medicine Master" }));
  expect(await screen.findByText("Active Medicine Formulary")).toBeInTheDocument();
  expect(await screen.findByText("Demo-500")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Pharmacy Reports" }));
  expect(await screen.findByText("Pharmacy Prescribing & Stock Report")).toBeInTheDocument();
  expect(await screen.findByText("Top Prescribed Medicines in Period")).toBeInTheDocument();
});

it("updates PharmacyOverviewPanel and keeps PHM ModuleDashboard stock navigation inside PHM", async () => {
  const pharmacyPortal = findPortalBySlug("pharmacy")!;
  const phmModule = MODULE_BY_CODE.get("PHM")!;
  const onNavigatePath = vi.fn();

  const { unmount } = render(
    <MemoryRouter>
      <PharmacyOverviewPanel portal={pharmacyPortal} language="en" onNavigateTab={onNavigatePath} />
    </MemoryRouter>,
  );
  expect(await screen.findByText("Live FEFO workflow")).toBeInTheDocument();
  expect(screen.queryByText(/Stock updates coming soon/i)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open dispensing & stock" }));
  expect(onNavigatePath).toHaveBeenCalledWith("Stock");
  unmount();

  onNavigatePath.mockClear();
  render(
    <MemoryRouter>
      <ModuleDashboard
        module={phmModule}
        portal={pharmacyPortal}
        roleCode="R-06"
        departmentId="dept-phm"
        language="en"
        grants={[]}
        effectivePermissions={[{ module_code: "FR-PHM", resource_code: "dispensation", action: "view", scope_type: "department" }]}
        onNavigatePath={onNavigatePath}
      />
    </MemoryRouter>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Pharmacy Reports" }));
  expect(await screen.findByText("Pharmacy Prescribing & Stock Report")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Open dispensing & stock" }));
  expect(await screen.findByText("No eligible prescriptions")).toBeInTheDocument();
  expect(onNavigatePath).not.toHaveBeenCalled();
});

it("keeps saved dispense confirmation and queue visible when post-dispense refresh fails", async () => {
  vi.mocked(listPharmacyQueueApi)
    .mockResolvedValueOnce({
      items: [prescription],
      totalCount: 1,
      page: 1,
      pageSize: 20,
      totalPages: 1,
      hasNext: false,
      hasPrevious: false,
    })
    .mockRejectedValueOnce(new Error("Temporary network drop"));
  vi.mocked(getPharmacyDispenseHistoryApi)
    .mockResolvedValueOnce({ prescription_id: "rx-1", prescription_number: "RX-DEMO-1", dispenses: [], returns: [] })
    .mockRejectedValueOnce(new Error("History timeout"));
  vi.mocked(listPharmacyDispenseHistoryApi).mockResolvedValue({
    items: [],
    totalCount: 0,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(dispensePrescriptionItemApi).mockResolvedValue({
    prescription_id: "rx-1",
    item_id: "item-1",
    requested_quantity: "2.000",
    dispensed_quantity: "2.000",
    backorder_quantity: "0.000",
    issue_movements: [{ movement_id: "mov-1", movement_number: "INVMOV-1", quantity_issued: "2.000", batch_id: "batch-1" }],
    billing_handoff: "queued_authoritative_tariff_resolution",
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByText("RX-DEMO-1"));
  await screen.findByLabelText("Selected prescription for dispensing");

  fireEvent.change(screen.getByLabelText("Quantity for Paracetamol"), { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));

  expect(await screen.findByRole("status")).toHaveTextContent(/Dispensed 2\.000/);
  expect(await screen.findByRole("alert")).toHaveTextContent(/Dispense was saved, but/);
  expect(screen.queryByRole("alert")).not.toHaveTextContent(/Dispensing could not be completed/);
  expect(screen.getByText("RX-DEMO-1")).toBeInTheDocument();
});

it("paginates Medicine Master, enforces zero/over-max dispense guards, and surfaces failed billing handoff", async () => {
  vi.mocked(listMedicinesApi).mockResolvedValue({
    items: [sampleMed],
    totalCount: 65,
    page: 1,
    pageSize: 50,
    totalPages: 2,
    hasNext: true,
    hasPrevious: false,
  });
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyDispenseHistoryApi).mockResolvedValue({
    prescription_id: "rx-1",
    prescription_number: "RX-DEMO-1",
    dispenses: [
      {
        movement_id: "mov-err",
        movement_number: "INVMOV-ERR",
        prescription_item_id: "item-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        batch_number: "BATCH-1",
        quantity: "2.000",
        returned_quantity: "0.000",
        remaining_returnable_quantity: "2.000",
        billing_status: {
          outbox_status: "failed",
          charge_status: null,
          service_code: "SVC-MED-1",
          payer_category: "SELF_PAY",
          net_amount: null,
          last_error_code: "TARIFF_MISSING",
        },
        occurred_at: "2026-12-14T10:00:00Z",
      },
    ],
    returns: [],
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByText("RX-DEMO-1"));
  expect(await screen.findByText(/outbox failed \[TARIFF_MISSING\]/)).toBeInTheDocument();

  // Zero quantity guard
  fireEvent.change(screen.getByLabelText("Quantity for Paracetamol"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Enter a quantity greater than zero.");
  expect(dispensePrescriptionItemApi).not.toHaveBeenCalled();

  // Excessive quantity guard (> remaining 4.000)
  fireEvent.change(screen.getByLabelText("Quantity for Paracetamol"), { target: { value: "5" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm dispense" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/exceeds remaining prescribed quantity \(4\.000\)/);
  expect(dispensePrescriptionItemApi).not.toHaveBeenCalled();

  // Excessive return quantity guard (> returnable 2.000)
  fireEvent.change(screen.getByLabelText("Return quantity for INVMOV-ERR"), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("Return reason for INVMOV-ERR"), { target: { value: "Over limit" } });
  fireEvent.click(screen.getByRole("button", { name: "Record return" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/exceeds remaining returnable quantity \(2\.000\)/);
  expect(returnPharmacyDispenseApi).not.toHaveBeenCalled();

  // Medicine Master pagination
  fireEvent.click(screen.getByRole("button", { name: "Medicine Master" }));
  expect(await screen.findByText("Page 1 of 2 (65 medicines)")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() =>
    expect(listMedicinesApi).toHaveBeenCalledWith(expect.objectContaining({ page: 2, page_size: "50" })),
  );
});

it("surfaces PharmacyOverviewPanel stock errors instead of falsely claiming Live FEFO workflow", async () => {
  const pharmacyPortal = findPortalBySlug("pharmacy")!;
  vi.mocked(getPharmacyStockApi).mockRejectedValueOnce({
    error: { message: "Inventory store read timeout" },
  });

  render(
    <MemoryRouter>
      <PharmacyOverviewPanel portal={pharmacyPortal} language="en" onNavigateTab={vi.fn()} />
    </MemoryRouter>,
  );

  expect(await screen.findByText("Stock status unavailable")).toBeInTheDocument();
  expect(screen.getByText("Inventory store read timeout")).toBeInTheDocument();
  expect(screen.queryByText("Live FEFO workflow")).toBeNull();
});

it("renders the Dispensing History tab with filters, billing/return links, and opens the prescription", async () => {
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(listPharmacyDispenseHistoryApi).mockResolvedValue({
    items: [
      {
        movement_id: "mov-h1",
        movement_number: "INVMOV-HIST-1",
        prescription_id: "rx-1",
        prescription_number: "RX-DEMO-1",
        patient_uhid: "DEMO-001",
        patient_name: "Demo Patient",
        prescription_item_id: "item-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        batch_number: "BATCH-FEFO-1",
        expiry_date: "2027-06-30",
        store_code: "PHM-STORE-1",
        store_name: "Pharmacy Store",
        performed_by_name: "Demo Pharmacist",
        quantity: "3.000",
        returned_quantity: "1.000",
        remaining_returnable_quantity: "2.000",
        returns: [
          {
            return_id: "ret-h1",
            return_number: "INVRET-1",
            quantity: "1.000",
            disposition: "quarantine",
            reason: "Damaged foil",
            returned_by_name: "Demo Pharmacist",
            returned_at: "2026-12-27T10:30:00Z",
          },
        ],
        billing_status: {
          outbox_status: "published",
          charge_status: "pending",
          service_code: "SVC-MED-1",
          payer_category: "SELF_PAY",
          net_amount: "45.00",
          last_error_code: null,
        },
        occurred_at: "2026-12-27T10:00:00Z",
      },
    ],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyStockApi).mockResolvedValue({
    store_configured: true,
    store: { id: "s1", store_code: "PHM-STORE-1", name: "Pharmacy Store" },
    as_of_date: "2026-12-27",
    items: [
      {
        item_id: "inv-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        unit_of_measure: "tablet",
        reorder_level: "10.000",
        is_low_stock: false,
        registered_in_inventory: true,
        has_billing_mapping: false,
        billing_service_code: null,
        total_available_quantity: "12.000",
        batches: [],
      },
    ],
    batches: [],
    summary: {
      total_batches: 2,
      available_batches: 1,
      near_expiry_batches: 0,
      expired_batches: 0,
      quarantined_batches: 0,
      blocked_batches: 1,
      low_stock_items: 0,
      unmapped_billing_items: 1,
    },
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);

  // Check missing billing mapping notice in Dispensing & Returns
  fireEvent.click(await screen.findByText("RX-DEMO-1"));
  expect(
    await screen.findByText(/Billing mapping missing \(Administration setup required before dispensing\)/),
  ).toBeInTheDocument();

  // Switch to Dispensing History tab
  fireEvent.click(screen.getByRole("button", { name: "Dispensing History" }));
  expect(await screen.findByText(/INVMOV-HIST-1 · Paracetamol \(MED-1\)/)).toBeInTheDocument();
  expect(screen.getByText(/Billing: pending \(SVC-MED-1 ₹45\.00\)/)).toBeInTheDocument();
  expect(screen.getByText(/INVRET-1/)).toBeInTheDocument();

  // Search and invalid date range validation
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-28" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-12-20" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  expect(await screen.findByText("From date must be on or before To date.")).toBeInTheDocument();

  // Valid search + jump back into Dispensing & Returns
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-01" } });
  fireEvent.change(screen.getByLabelText("Search dispensing ledger"), { target: { value: "RX-DEMO-1" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
  await waitFor(() =>
    expect(listPharmacyDispenseHistoryApi).toHaveBeenCalledWith(
      expect.objectContaining({
        search: "RX-DEMO-1",
        date_from: "2026-12-01",
        date_to: "2026-12-20",
      }),
    ),
  );

  fireEvent.click(await screen.findByRole("button", { name: "Open in Dispensing & Returns" }));
  expect(await screen.findByText("Authorized pharmacy worklist")).toBeInTheDocument();
});

it("displays expired/quarantined/blocked and discontinued formulary warnings and validates PharmacyReportsPanel date range", async () => {
  vi.mocked(listPharmacyQueueApi).mockResolvedValue({
    items: [prescription],
    totalCount: 1,
    page: 1,
    pageSize: 20,
    totalPages: 1,
    hasNext: false,
    hasPrevious: false,
  });
  vi.mocked(getPharmacyStockApi).mockResolvedValue({
    store_configured: true,
    store: { id: "s1", store_code: "PHM-STORE-1", name: "Pharmacy Store" },
    as_of_date: "2026-12-30",
    items: [
      {
        item_id: "inv-1",
        item_code: "MED-1",
        item_name: "Paracetamol",
        unit_of_measure: "tablet",
        reorder_level: "5.000",
        is_low_stock: true,
        registered_in_inventory: true,
        medicine_active: false,
        expired_batch_count: 1,
        quarantined_batch_count: 2,
        blocked_batch_count: 1,
        has_billing_mapping: true,
        billing_service_code: "SVC-MED-1",
        total_available_quantity: "0.000",
        batches: [],
      },
    ],
    batches: [],
    summary: {
      total_batches: 4,
      available_batches: 0,
      near_expiry_batches: 0,
      expired_batches: 1,
      quarantined_batches: 2,
      blocked_batches: 1,
      low_stock_items: 1,
    },
  });

  render(<PharmacyQueue language="en" onOpenPrescriptions={vi.fn()} />);
  fireEvent.click(await screen.findByText("RX-DEMO-1"));

  expect(
    await screen.findByText(/Medicine inactive or recalled in formulary — dispensing blocked\./),
  ).toBeInTheDocument();
  expect(
    screen.getByText(/No eligible FEFO batches \(1 expired, 2 quarantined, 1 blocked\/recalled excluded\)\./),
  ).toBeInTheDocument();

  // Switch to Stock & Batches then back to Dispensing & Returns -> refreshes queue
  const queueCallsBeforeSwitch = vi.mocked(listPharmacyQueueApi).mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Stock & Batches" }));
  fireEvent.click(screen.getByRole("button", { name: "Dispensing & Returns" }));
  await waitFor(() =>
    expect(vi.mocked(listPharmacyQueueApi).mock.calls.length).toBeGreaterThan(queueCallsBeforeSwitch),
  );

  // Switch to Pharmacy Reports and verify client-side date range guard
  fireEvent.click(screen.getByRole("button", { name: "Pharmacy Reports" }));
  expect(await screen.findByText("Pharmacy Prescribing & Stock Report")).toBeInTheDocument();

  const reportCallsBeforeInvalid = vi.mocked(getPharmacyStockReportApi).mock.calls.length;
  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-29" } });
  fireEvent.change(screen.getByLabelText("To date"), { target: { value: "2026-12-20" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply period" }));
  expect(await screen.findByText("From date must be on or before To date.")).toBeInTheDocument();
  expect(vi.mocked(getPharmacyStockReportApi).mock.calls.length).toBe(reportCallsBeforeInvalid);

  fireEvent.change(screen.getByLabelText("From date"), { target: { value: "2026-12-01" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply period" }));
  await waitFor(() =>
    expect(vi.mocked(getPharmacyStockReportApi)).toHaveBeenLastCalledWith({
      date_from: "2026-12-01",
      date_to: "2026-12-20",
    }),
  );

  // Refreshing or re-applying the same period preserves dates and still triggers a fresh fetch
  const callsAfterApply = vi.mocked(getPharmacyStockReportApi).mock.calls.length;
  fireEvent.click(screen.getByRole("button", { name: "Apply period" }));
  await waitFor(() =>
    expect(vi.mocked(getPharmacyStockReportApi).mock.calls.length).toBe(callsAfterApply + 1),
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh report" }));
  await waitFor(() => {
    expect(vi.mocked(getPharmacyStockReportApi).mock.calls.length).toBe(callsAfterApply + 2);
    expect(vi.mocked(getPharmacyStockReportApi)).toHaveBeenLastCalledWith({
      date_from: "2026-12-01",
      date_to: "2026-12-20",
    });
  });
});
