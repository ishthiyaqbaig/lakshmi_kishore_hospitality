import { fireEvent, render as renderUi, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReactElement } from "react";
import { AuthContext } from "@/features/iam/authContextHelpers";
import { findPortalBySlug } from "@/features/iam/portals";

import { AdministrationWorkspace } from "./AdministrationWorkspace";

function render(ui: ReactElement) {
  return renderUi(<AuthContext.Provider value={{loading: false, user: null, activeWorkspace: null, grants: [],
    refreshSession: vi.fn(), loginToPortal: vi.fn(), unifiedLogin: vi.fn(), switchWorkspace: vi.fn(), logout: vi.fn()}}>
    {ui}
  </AuthContext.Provider>);
}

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
      if (url.includes("/iam/workspaces/")) {
        return jsonResponse({
          data: [
            {
              id: "ws-1",
              portal_index: 13,
              slug: "pharmacy",
              name: "Pharmacy",
              audience: "staff",
              requires_grant: true,
            },
            {
              id: "ws-2",
              portal_index: 23,
              slug: "patient",
              name: "Patient Portal",
              audience: "patient",
              requires_grant: true,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/iam/users/") && method === "GET") {
        return jsonResponse({
          data: [
            {
              id: "user-1",
              username: "admin.test",
              email: "admin.test@example.com",
              phone: null,
              first_name: "Admin",
              last_name: "Test",
              identity_type: "staff",
              account_state: "active",
              is_active: true,
              last_login_at: null,
            },
          ],
          meta: {},
          links: null,
        });
      }
      if (url.includes("/iam/users/") && method === "POST") {
        const parsed = init?.body ? JSON.parse(String(init.body)) : {};
        if (parsed.username === "existing.user") {
          return jsonResponse(
            {
              error: {
                code: "VALIDATION_ERROR",
                message: "Validation failed for one or more fields.",
                details: null,
                request_id: null,
                retryable: false,
                field_errors: { username: ["A user with this username already exists."] },
              },
            },
            400,
          );
        }
        return jsonResponse(
          {
            data: {
              id: "user-2",
              username: parsed.username,
              email: parsed.email,
              phone: parsed.phone,
              first_name: parsed.first_name,
              last_name: parsed.last_name || "",
              identity_type: "staff",
              account_state: "active",
              is_active: true,
              last_login_at: null,
            },
            meta: {},
            links: null,
          },
          201,
        );
      }
      return jsonResponse({ data: {}, meta: {}, links: null });
    });
  }

  it("renders live Overview metrics and document numbering status", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Overview" />);

    await waitFor(() => {
      expect(screen.getByText("Departments")).toBeInTheDocument();
    });
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Configuration" />);
    fireEvent.click(screen.getByRole("tab", { name: "Document numbering" }));
    const row = await screen.findByRole("row", { name: /UHID.*NC.*2026-27.*1,004/ });
    expect(row).toBeInTheDocument();
  });

  it("creates department and resolves both free (0.00) and missing (422) tariffs", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Configuration" />);

    await waitFor(() => {
      expect(screen.getByText("General Medicine")).toBeInTheDocument();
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

  it("renders IAM roles and permissions inside Accounts tab", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Accounts" />);

    fireEvent.click(await screen.findByRole("button", { name: "Roles & access" }));
    expect(await screen.findByText("Hospital Administrator")).toBeInTheDocument();
    expect(await screen.findByText(/FR-ADM · master_data · configure/)).toBeInTheDocument();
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

  it("renders Create staff account form, provisions a staff user, and surfaces backend validation errors", async () => {
    mockBaselineFetch();
    render(<AdministrationWorkspace portal={adminPortal} activeTab="Accounts" />);

    expect(await screen.findByRole("heading", { name: "Create staff account" })).toBeInTheDocument();
    await waitFor(() => expect(document.getElementById("account-workspace")).toHaveTextContent("Pharmacy"));
    fireEvent.click(document.getElementById("account-workspace")!);
    expect(await screen.findByRole("checkbox", { name: "Pharmacy" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Patient Portal" })).not.toBeInTheDocument();
    fireEvent.click(document.getElementById("account-workspace")!);

    fireEvent.change(screen.getByLabelText(/^Username/i), { target: { value: "staff.phm1" } });
    fireEvent.change(screen.getByLabelText(/^First name/i), { target: { value: "Priya" } });
    fireEvent.change(screen.getByLabelText(/^Last name/i), { target: { value: "Rao" } });
    fireEvent.change(screen.getByLabelText(/^Email/i), { target: { value: "priya.rao@example.com" } });
    fireEvent.change(screen.getByLabelText(/^Phone/i), { target: { value: "9876543210" } });
    fireEvent.change(screen.getByLabelText(/^Initial password/i), { target: { value: "StrongPass1234" } });
    fireEvent.click(document.getElementById("account-department")!);
    fireEvent.click(screen.getByRole("checkbox", { name: /General Medicine/ }));
    fireEvent.click(document.getElementById("account-department")!);

    fireEvent.click(screen.getByRole("button", { name: "Create account and grant access" }));

    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(
        "Created staff.phm1. Share the initial password securely",
      );
    });
    expect(screen.getByText("staff.phm1")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^Username/i), { target: { value: "existing.user" } });
    fireEvent.change(screen.getByLabelText(/^First name/i), { target: { value: "Dup" } });
    fireEvent.change(screen.getByLabelText(/^Initial password/i), { target: { value: "StrongPass1234" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account and grant access" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/A user with this username already exists\./);
    });
  });
});
