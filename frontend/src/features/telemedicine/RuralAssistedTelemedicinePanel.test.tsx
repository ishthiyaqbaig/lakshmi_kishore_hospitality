import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as apiClient from "@/lib/api/client";
import { RuralAssistedTelemedicinePanel } from "./RuralAssistedTelemedicinePanel";

const envelope = <T,>(data: T) => ({
  data,
  meta: { request_id: null, timestamp: "2026-12-29T00:00:00Z", pagination: null },
  links: null,
});

const rurPermissions = [
  { module_code: "FR-RUR", resource_code: "telemedicine_assist", action: "create", scope_type: "department" },
];

describe("RuralAssistedTelemedicinePanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("hides intake panel when FR-RUR telemedicine_assist create permission is absent", () => {
    const { container } = render(<RuralAssistedTelemedicinePanel effectivePermissions={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("creates an assisted request with Idempotency-Key and surfaces fail-closed 424 dispatch clearly", async () => {
    const liveSpy = vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path, options) => {
      if (path === "/patients/?page_size=100") {
        return envelope([{ id: "pat-1", uhid: "LKSH-PAT-01", full_name: "Rural Patient" }]) as never;
      }
      if (path === "/admin/departments/?page_size=100") {
        return envelope([{ id: "dept-1", code: "GEN", name: "General Medicine" }]) as never;
      }
      if (path === "/appointments/doctors/?available_only=true&page_size=100") {
        return envelope([{ id: "doc-1", department_id: "dept-1", display_name: "Dr Rao", department_name: "General Medicine" }]) as never;
      }
      if (path === "/rural/camps/?page_size=50") {
        return envelope([]) as never;
      }
      if (path.startsWith("/telemedicine/consents/")) {
        return envelope([{ id: "con-1", consent_type: "telemedicine_assisted", consent_status: "granted" }]) as never;
      }
      if (path === "/rural/telemedicine-requests/" && options?.method === "POST") {
        return envelope({
          id: "rur-req-1",
          request_number: "RUR-TEL-001",
          patient: "pat-1",
          patient_uhid: "LKSH-PAT-01",
          department: "dept-1",
          preferred_doctor: "doc-1",
          status: "requested",
          clinical_summary: "Fever for 3 days",
        }) as never;
      }
      if (path === "/rural/telemedicine-requests/rur-req-1/dispatch/" && options?.method === "POST") {
        throw {
          error: {
            code: "TELEMEDICINE_PROVIDER_UNAVAILABLE",
            message: "No active telemedicine video provider configuration exists for this hospital.",
            details: null,
            request_id: null,
            retryable: false,
            field_errors: null,
          },
        };
      }
      return envelope([]) as never;
    });

    render(<RuralAssistedTelemedicinePanel effectivePermissions={rurPermissions} />);

    expect(await screen.findByRole("option", { name: /LKSH-PAT-01/ })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Rural assisted patient"), { target: { value: "pat-1" } });
    expect(await screen.findByRole("option", { name: /telemedicine_assisted/ })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Target department"), { target: { value: "dept-1" } });
    fireEvent.change(screen.getByLabelText("Granted telemedicine consent"), { target: { value: "con-1" } });
    fireEvent.change(screen.getByLabelText("Preferred doctor"), { target: { value: "doc-1" } });
    fireEvent.change(screen.getByLabelText("Clinical summary *"), { target: { value: "Fever for 3 days" } });
    fireEvent.click(screen.getByRole("button", { name: "Create assisted TEL request" }));

    expect(await screen.findByText("Assisted telemedicine request RUR-TEL-001 created.")).toBeInTheDocument();
    const createCall = liveSpy.mock.calls.find(([p, opts]) => p === "/rural/telemedicine-requests/" && opts?.method === "POST");
    expect(new Headers(createCall?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Dispatch to FR-TEL" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("TELEMEDICINE_PROVIDER_UNAVAILABLE");
    });
  });
});
