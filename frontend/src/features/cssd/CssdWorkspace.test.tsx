import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { findPortalBySlug } from "@/features/iam/portals";
import { CssdWorkspace } from "./CssdWorkspace";

const facilitiesPortal = findPortalBySlug("facilities")!;

function envelope(data: unknown) {
  return {
    data,
    meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
    links: null,
  };
}

function mockFetch(url: string, init?: RequestInit) {
  const method = (init?.method || "GET").toUpperCase();

  if (url.includes("/cssd/overview/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope({
            dirty_receipts: 2,
            pending_decontamination: 1,
            packaged_awaiting_cycle: 1,
            active_cycles: 1,
            batches_awaiting_release: 1,
            failed_batches: 0,
            available_sterile_packages: 5,
            issued_packages: 3,
            recalled_or_quarantined: 0,
            open_recalls: 0,
          }),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/admin/departments/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([{ id: "dept-1", code: "OT-1", name: "Operation Theatre", is_clinical: true, is_active: true }]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/categories/")) {
    return Promise.resolve(
      new Response(JSON.stringify(envelope([{ id: "cat-1", code: "SURG", name: "Surgical" }])), {
        status: 200,
      }),
    );
  }

  if (url.includes("/cssd/instruments/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "inst-1",
              instrument_code: "INST-001",
              name: "Mayo Scissors",
              category: "cat-1",
              category_name: "Surgical",
              processing_status: "available_sterile",
              current_location: "CSSD Store",
              is_active: true,
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/instrument-sets/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "set-1",
              set_code: "SET-GEN-01",
              name: "General Surgery Tray",
              category: "cat-1",
              category_name: "Surgical",
              default_sterilization_method: "steam",
              is_active: true,
              items: [
                {
                  instrument: "inst-1",
                  instrument_code: "INST-001",
                  instrument_name: "Mayo Scissors",
                  required_quantity: 1,
                  is_mandatory: true,
                },
              ],
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/equipment/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "eq-1",
              equipment_code: "AC-1",
              name: "Steam Autoclave 1",
              sterilization_method: "steam",
              operational_status: "available",
              is_active: true,
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/decontamination/")) {
    if (url.includes("/advance/") && method === "POST") {
      return Promise.resolve(
        new Response(
          JSON.stringify(
            envelope({
              id: "decon-1",
              order_code: "DECON-2026-00001",
              receipt: "rec-1",
              receipt_code: "CREC-2026-00001",
              instrument_set: "set-1",
              instrument_set_name: "General Surgery Tray",
              workstation: "Decon Bay 1",
              cleaning_method: "Ultrasonic",
              status: "completed",
            }),
          ),
          { status: 200 },
        ),
      );
    }
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "decon-1",
              order_code: "DECON-2026-00001",
              receipt: "rec-1",
              receipt_code: "CREC-2026-00001",
              instrument_set: "set-1",
              instrument_set_name: "General Surgery Tray",
              workstation: "Decon Bay 1",
              cleaning_method: "Ultrasonic",
              status: "inspection_passed",
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/packages/")) {
    if (method === "POST") {
      return Promise.resolve(
        new Response(
          JSON.stringify(
            envelope({
              id: "pkg-2",
              package_code: "PKG-2026-00002",
              decontamination_order: "decon-1",
              instrument_set: "set-1",
              instrument_set_name: "General Surgery Tray",
              packaging_type: "rigid_container",
              assembly_status: "packaged",
              packaged_at: "2026-12-10T10:00:00Z",
              expiry_date: "2027-01-10",
            }),
          ),
          { status: 201 },
        ),
      );
    }
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "pkg-1",
              package_code: "PKG-2026-00001",
              instrument_set: "set-1",
              instrument_set_name: "General Surgery Tray",
              packaging_type: "rigid_container",
              assembly_status: "sterile_stored",
              packaged_at: "2026-12-10T08:00:00Z",
              expiry_date: "2027-01-10",
              latest_batch_id: "batch-1",
              latest_batch_code: "SBAT-2026-00001",
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/batches/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "batch-1",
              batch_code: "SBAT-2026-00001",
              equipment: "eq-1",
              equipment_name: "Steam Autoclave 1",
              sterilization_method: "steam",
              package_codes: ["PKG-2026-00001"],
              cycle_status: "released",
              physical_params_ok: true,
              chemical_indicator_result: "pass",
              biological_indicator_result: "pass",
              released_at: "2026-12-10T09:00:00Z",
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/distributions/")) {
    if (url.includes("/acknowledge/") && method === "POST") {
      return Promise.resolve(
        new Response(
          JSON.stringify(
            envelope({
              id: "dist-1",
              distribution_code: "CDIS-2026-00001",
              package: "pkg-1",
              package_code: "PKG-2026-00001",
              batch: "batch-1",
              batch_code: "SBAT-2026-00001",
              destination_department: "dept-1",
              destination_department_name: "Operation Theatre",
              issued_at: "2026-12-10T09:30:00Z",
              acknowledged_at: "2026-12-10T09:35:00Z",
            }),
          ),
          { status: 200 },
        ),
      );
    }
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              id: "dist-1",
              distribution_code: "CDIS-2026-00001",
              package: "pkg-1",
              package_code: "PKG-2026-00001",
              batch: "batch-1",
              batch_code: "SBAT-2026-00001",
              destination_department: "dept-1",
              destination_department_name: "Operation Theatre",
              issued_at: "2026-12-10T09:30:00Z",
              acknowledged_at: null,
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/returns/")) {
    if (method === "POST") {
      return Promise.resolve(
        new Response(
          JSON.stringify(
            envelope({
              id: "ret-1",
              return_code: "CRET-2026-00001",
              package: "pkg-1",
              package_code: "PKG-2026-00001",
              returning_department: "dept-1",
              returning_department_name: "Operation Theatre",
              return_condition: "soiled",
              reason: "Post-op return",
              returned_at: "2026-12-10T11:00:00Z",
              reprocessing_triggered: true,
            }),
          ),
          { status: 201 },
        ),
      );
    }
    return Promise.resolve(new Response(JSON.stringify(envelope([])), { status: 200 }));
  }

  if (url.includes("/cssd/traceability/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope([
            {
              package_code: "PKG-2026-00001",
              instrument_set: "General Surgery Tray",
              assembly_status: "sterile_stored",
              expiry_date: "2027-01-10",
              receipt_code: "CREC-2026-00001",
              decontamination_order: {
                order_code: "DECON-2026-00001",
                status: "inspection_passed",
                workstation: "Decon Bay 1",
                completed_at: "2026-12-10T07:30:00Z",
              },
              batches: [
                { batch_code: "SBAT-2026-00001", cycle_status: "released", released_at: "2026-12-10T09:00:00Z" },
              ],
              distributions: [
                {
                  distribution_code: "CDIS-2026-00001",
                  destination_department__name: "Operation Theatre",
                  issued_at: "2026-12-10T09:30:00Z",
                  acknowledged_at: "2026-12-10T09:35:00Z",
                },
              ],
              returns: [],
              recalls: [],
            },
          ]),
        ),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/cssd/receipts/") && method === "POST") {
    return Promise.resolve(
      new Response(
        JSON.stringify(
          envelope({
            id: "rec-1",
            receipt_code: "CREC-2026-00001",
            source_department: "dept-1",
            source_department_name: "Operation Theatre",
            source_location: "OT-1",
            instrument_set_name: "General Surgery Tray",
            received_quantity: 1,
            condition_on_receipt: "soiled",
            status: "received",
            received_at: "2026-12-10T10:00:00Z",
          }),
        ),
        { status: 201 },
      ),
    );
  }

  return Promise.resolve(new Response(JSON.stringify(envelope([])), { status: 200 }));
}

describe("CssdWorkspace (FR-CSSD)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) =>
      mockFetch(String(input), init),
    );
  });

  it("renders CSSD dashboard KPIs", async () => {
    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();
    expect(await screen.findByText("Available Sterile")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
  });

  it("logs dirty instrument receipt via API", async () => {
    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Receipt & Decon/i }));
    fireEvent.change(screen.getByLabelText("Source Location"), { target: { value: "OT-1" } });
    fireEvent.click(screen.getByRole("button", { name: /Log Dirty Receipt/i }));

    await waitFor(() => {
      expect(screen.getByText(/Dirty receipt CREC-2026-00001 logged/)).toBeInTheDocument();
    });
  });

  it("requires decontamination order and submits expiry date during packaging", async () => {
    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Assembly & Packaging/i }));
    fireEvent.change(screen.getByLabelText("Decontamination Order"), {
      target: { value: "decon-1" },
    });
    fireEvent.change(screen.getByLabelText("Package Expiry Date"), {
      target: { value: "2027-01-10" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create Package/i }));

    await waitFor(() => {
      expect(screen.getByText(/Packaged set PKG-2026-00002/)).toBeInTheDocument();
    });
  });

  it("acknowledges sterile distribution and records instrument return with reprocessing", async () => {
    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Storage & Distribution/i }));
    fireEvent.click(screen.getByRole("button", { name: /Acknowledge Delivery/i }));

    await waitFor(() => {
      expect(screen.getByText(/Delivery CDIS-2026-00001 acknowledged/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Return Package"), { target: { value: "pkg-1" } });
    fireEvent.change(screen.getByLabelText("Return Reason"), {
      target: { value: "Used in OT-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Record Return/i }));

    await waitFor(() => {
      expect(screen.getByText(/Return CRET-2026-00001 recorded/)).toBeInTheDocument();
    });
  });

  it("displays full end-to-end traceability details", async () => {
    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Traceability/i }));
    expect(await screen.findByText(/PKG-2026-00001 — General Surgery Tray/)).toBeInTheDocument();
    expect(screen.getByText(/Decon: DECON-2026-00001/)).toBeInTheDocument();
    expect(screen.getByText(/CDIS-2026-00001 → Operation Theatre \(Ack\)/)).toBeInTheDocument();
  });

  it("loads CSSD overview gracefully when optional endpoints return AUTH_PERMISSION_DENIED", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.includes("/admin/departments/") || url.includes("/cssd/recalls/")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                error: {
                  code: "AUTH_PERMISSION_DENIED",
                  message: "Required permission scope is not granted.",
                  details: null,
                  request_id: null,
                  retryable: false,
                  field_errors: null,
                },
              }),
              { status: 403 },
            ),
          );
        }
        return mockFetch(url, init);
      }),
    );

    render(<CssdWorkspace portal={facilitiesPortal} />);
    expect(
      await screen.findByText("Central Sterile Services Department (FR-CSSD)"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
