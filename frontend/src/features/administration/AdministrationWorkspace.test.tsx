import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { findPortalBySlug } from "@/features/iam/portals";

import { AdministrationWorkspace } from "./AdministrationWorkspace";

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

describe("AdministrationWorkspace (Portal 0)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  const adminPortal = findPortalBySlug("administration")!;

  function mockBaselineFetch() {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method || "GET").toUpperCase();

      if (url.includes("/admin/departments/") && method === "GET") {
        return jsonResponse({
          data: [
            {
              id: "dept-1",
              code: "OPD-GEN",
              name: "General Medicine",
              is_clinical: true,
              allows_appointments: true,
              specializations: [],
              is_active: true,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/admin/departments/") && method === "POST") {
        return jsonResponse(
          {
            data: {
              id: "dept-2",
              code: "CARD",
              name: "Cardiology",
              is_clinical: true,
              allows_appointments: true,
              specializations: [],
              is_active: true,
            },
            meta: {},
            links: null,
          },
          201,
        );
      }
      if (url.includes("/admin/specializations/")) {
        return jsonResponse({
          data: [{ id: "spec-1", code: "GEN-MED", name: "General Medicine", is_active: true }],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/admin/service-catalog/")) {
        return jsonResponse({
          data: [
            {
              id: "svc-1",
              service_code: "CONS-OPD-GEN",
              name: "General Medicine OPD Consultation",
              service_category: "CONSULTATION",
              department_id: "dept-1",
              department_name: "General Medicine",
              tax_code: "",
              is_active: true,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/admin/tariffs/resolve/")) {
        if (url.includes("service_code=MISSING")) {
          return jsonResponse(
            {
              error: {
                code: "TARIFF_NOT_CONFIGURED",
                message: "No active tariff exists for service_code 'MISSING'.",
                details: null,
                request_id: null,
                retryable: false,
                field_errors: null,
              },
            },
            422,
          );
        }
        return jsonResponse({
          data: {
            tariff_id: "t-1",
            service_id: "svc-1",
            service_code: "CONS-OPD-GEN",
            payer_category: "SELF_PAY",
            unit_price: "0.00",
            currency: "INR",
            effective_from: "2026-04-01T00:00:00Z",
            effective_to: null,
          },
          meta: {},
          links: null,
        });
      }
      if (url.includes("/admin/tariffs/")) {
        return jsonResponse({
          data: [
            {
              id: "t-1",
              service_id: "svc-1",
              service_code: "CONS-OPD-GEN",
              payer_category: "SELF_PAY",
              unit_price: "500.00",
              currency: "INR",
              effective_from: "2026-04-01T00:00:00Z",
              effective_to: null,
              is_active: true,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/admin/document-sequences/")) {
        return jsonResponse({
          data: [
            {
              id: "seq-1",
              document_type: "UHID",
              prefix: "NC",
              financial_year: "2026-27",
              current_value: 1004,
              padding_length: 6,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/iam/roles/")) {
        return jsonResponse({
          data: [
            {
              id: "role-1",
              code: "R-01",
              name: "Hospital Administrator",
              description: "Full admin",
              is_active: true,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/iam/permissions/")) {
        return jsonResponse({
          data: [
            {
              id: "perm-1",
              module_code: "FR-ADM",
              resource_code: "master_data",
              action: "configure",
              description: "",
            },
          ],
          meta: {},
          links: null,
        });
      }
      return jsonResponse({ data: {}, meta: {}, links: null });
    });
  }

  it("renders live Overview metrics without backend implementation details", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Overview" />);

    await waitFor(() => {
      expect(screen.getByText("Departments")).toBeInTheDocument();
    });
    expect(screen.queryByText(/Shared UHID/)).not.toBeInTheDocument();
  });

  it("creates department and resolves both free (0.00) and missing (422) tariffs", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Configuration" />);

    await waitFor(() => {
      expect(screen.getByLabelText(/Department Name/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/^Code/i), { target: { value: "CARD" } });
    fireEvent.change(screen.getByLabelText(/Department Name/i), {
      target: { value: "Cardiology" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Department" }));

    await waitFor(() => {
      expect(screen.getByText("Cardiology")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("tab", { name: "Tariffs & Resolve" }));
    fireEvent.click(screen.getByRole("button", { name: "Resolve Tariff" }));

    await waitFor(() => {
      expect(screen.getByText(/₹0\.00/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Service Code/i), {
      target: { value: "MISSING" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Resolve Tariff" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/TARIFF_NOT_CONFIGURED/);
    });
  });

  it("renders IAM roles and workspace access controls inside Accounts tab", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Accounts" />);

    fireEvent.click(await screen.findByRole("button", { name: /Roles & access/ }));
    await waitFor(() => {
      expect(screen.getByText("Hospital Administrator")).toBeInTheDocument();
      expect(screen.getByText("R-01")).toBeInTheDocument();
      expect(screen.getByText("Authorised dashboards", { exact: true })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Create account and grant access" })).toBeInTheDocument();
    });
  });

  it("shows empty state when department search yields no matches", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Configuration" />);

    await waitFor(() => {
      expect(screen.getByText("General Medicine")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Search departments"), {
      target: { value: "UNMATCHED-ZZZ" },
    });

    expect(screen.getByText("No matching departments")).toBeInTheDocument();
  });

  it("renders redacted Audit Trail Explorer table inside Audit tab", async () => {
    mockBaselineFetch();
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const origImpl = fetchSpy.getMockImplementation()!;
    fetchSpy.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/audit/events/")) {
        return jsonResponse({
          data: [
            {
              id: "aud-1",
              event_time: "2026-12-08T05:00:00Z",
              event_time_ist: "08 Dec 2026, 10:30:00 AM IST",
              actor_username: "demo.admin",
              actor_role_code: "R-01",
              module_code: "FR-ADM",
              action: "department.create",
              resource_type: "Department",
              resource_id: "dept-1",
              outcome: "success",
            },
          ],
          meta: { pagination: { count: 1 } },
          links: null,
        });
      }
      return origImpl(input, init);
    });

    render(<AdministrationWorkspace portal={adminPortal} activeTab="Audit" />);

    expect(await screen.findByText("08 Dec 2026, 10:30:00 AM IST")).toBeInTheDocument();
    expect(screen.getByText(/demo\.admin/)).toBeInTheDocument();
    expect(screen.getByText("department.create")).toBeInTheDocument();
  });
});
