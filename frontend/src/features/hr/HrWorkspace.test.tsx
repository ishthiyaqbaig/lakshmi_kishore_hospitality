import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { findPortalBySlug } from "@/features/iam/portals";
import { HrWorkspace } from "./HrWorkspace";

const hrmsPortal = findPortalBySlug("hrms")!;

function mockFetchImplementation(url: string, init?: RequestInit) {
  const method = (init?.method || "GET").toUpperCase();

  if (url.includes("/hr/overview/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: {
            total_employees: 2,
            active_employees: 2,
            on_probation: 1,
            on_leave: 0,
            expiring_credentials_30d: 1,
            pending_onboarding: 1,
            open_recruitments: 1,
            department_headcount: [
              { department_code: "OPD-GEN", department_name: "General Medicine", count: 2 },
            ],
          },
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/hr/credentials/expiring/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: [
            {
              id: "cred-1",
              employee: "emp-1",
              employee_code: "EMP-2026-00001",
              employee_name: "Dr. Ananya Sharma",
              department_name: "General Medicine",
              credential_name: "APMC Registration",
              registration_number: "APMC-1234",
              issuing_authority: "APMC",
              issued_date: "2021-01-01",
              expiry_date: "2026-12-25",
              verification_status: "verified",
              notes: "",
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/admin/departments/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: [
            {
              id: "dept-1",
              code: "OPD-GEN",
              name: "General Medicine",
              is_clinical: true,
              is_active: true,
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/hr/designations/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: [
            {
              id: "desig-1",
              code: "SR-CON",
              name: "Senior Consultant",
              department: "dept-1",
              department_name: "General Medicine",
              category: "medical",
              grade_level: "L3",
              description: "",
              is_active: true,
            },
          ],
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/hr/employment-types/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: [
            { id: "et-1", code: "FT", name: "Full-Time", description: "", is_active: true },
          ],
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  if (url.includes("/hr/employees/") && method === "POST") {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: {
            id: "emp-2",
            employee_code: "EMP-2026-00002",
            full_name: "Ravi Kumar",
            first_name: "Ravi",
            last_name: "Kumar",
            work_email: "ravi@lksh.example",
            phone: "9876543211",
            department: "dept-1",
            department_code: "OPD-GEN",
            department_name: "General Medicine",
            designation: "desig-1",
            designation_name: "Senior Consultant",
            employment_type: "et-1",
            employment_type_name: "Full-Time",
            employment_status: "active",
            joining_date: "2026-12-10",
            user: null,
            user_username: null,
            doctor_profile_id: null,
            is_active: true,
          },
          meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
          links: null,
        }),
        { status: 201 },
      ),
    );
  }

  if (url.includes("/hr/employees/")) {
    return Promise.resolve(
      new Response(
        JSON.stringify({
          data: [
            {
              id: "emp-1",
              employee_code: "EMP-2026-00001",
              full_name: "Dr. Ananya Sharma",
              first_name: "Ananya",
              last_name: "Sharma",
              work_email: "ananya@lksh.example",
              phone: "9876543210",
              department: "dept-1",
              department_code: "OPD-GEN",
              department_name: "General Medicine",
              designation: "desig-1",
              designation_name: "Senior Consultant",
              employment_type: "et-1",
              employment_type_name: "Full-Time",
              employment_status: "active",
              joining_date: "2026-01-15",
              user: null,
              user_username: null,
              doctor_profile_id: null,
              is_active: true,
            },
          ],
          meta: {
            request_id: null,
            timestamp: "2026-12-10T00:00:00Z",
            pagination: { page: 1, page_size: 15, count: 1, total_pages: 1 },
          },
          links: null,
        }),
        { status: 200 },
      ),
    );
  }

  return Promise.resolve(
    new Response(
      JSON.stringify({
        data: [],
        meta: { request_id: null, timestamp: "2026-12-10T00:00:00Z", pagination: null },
        links: null,
      }),
      { status: 200 },
    ),
  );
}

describe("HrWorkspace (FR-HR)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) =>
      mockFetchImplementation(String(input), init),
    );
  });

  it("renders HR overview KPIs and expiring credentials alerts", async () => {
    render(
      <HrWorkspace
        portal={hrmsPortal}
        activeTab="Overview"
        onNavigateTab={vi.fn()}
      />,
    );

    expect(await screen.findByText("People & staff")).toBeInTheDocument();
    expect(screen.getByText("Total Employees")).toBeInTheDocument();
    expect(await screen.findByText(/Dr\. Ananya Sharma \(EMP-2026-00001\)/)).toBeInTheDocument();
    expect(screen.getByText(/APMC Registration/)).toBeInTheDocument();
  });

  it("lists employees and registers a new employee via API", async () => {
    render(
      <HrWorkspace
        portal={hrmsPortal}
        activeTab="Employees"
        onNavigateTab={vi.fn()}
      />,
    );

    expect(await screen.findByText("Dr. Ananya Sharma")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Register Employee/i }));
    fireEvent.change(screen.getByLabelText("First Name"), { target: { value: "Ravi" } });
    fireEvent.change(screen.getByLabelText("Last Name"), { target: { value: "Kumar" } });
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "9876543211" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Employee" }));

    await waitFor(() => {
      expect(
        screen.getByText(/Registered employee Ravi Kumar \(EMP-2026-00002\)/),
      ).toBeInTheDocument();
    });
  });

  it("renders the live FR-ATT AttendanceWorkspace on the Attendance tab", async () => {
    render(
      <HrWorkspace
        portal={hrmsPortal}
        activeTab="Attendance"
        onNavigateTab={vi.fn()}
      />,
    );

    expect(await screen.findByText(/Attendance and shifts/i)).toBeInTheDocument();
  });
});
