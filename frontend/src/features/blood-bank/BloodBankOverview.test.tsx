import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/lib/api/client";
import { BloodBankOverview } from "./BloodBankOverview";
import { isBloodBankDemoWorkflowAvailable } from "./demoWorkflowApi";

vi.mock("@/lib/api/client", () => ({ apiRequest: vi.fn() }));
vi.mock("./demoWorkflowApi", () => ({
  isBloodBankDemoWorkflowAvailable: vi.fn(() => false),
}));

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(isBloodBankDemoWorkflowAvailable).mockReturnValue(false);
});

it("loads live totals from pagination metadata and never calls /blood-bank/units/", async () => {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.includes("priority=urgent")) {
      return {
        data: [],
        meta: { request_id: null, timestamp: "", pagination: { count: 9 } },
        links: null,
      };
    }
    if (path.includes("priority=routine")) {
      return {
        data: [],
        meta: { request_id: null, timestamp: "", pagination: { count: 31 } },
        links: null,
      };
    }
    return {
      data: [
        {
          id: "req-1",
          patient_uhid: "LKSH-10021",
          encounter_number: "ENC-1001",
          clinician: "Dr. K. Sharma",
          component: "Packed red cells",
          quantity: 1,
          indication: "Pre-op stabilization",
          priority: "urgent",
          status: "pending_review",
          created_at: "2026-12-13T09:34:00+05:30",
        },
      ],
      meta: { request_id: null, timestamp: "", pagination: { count: 40 } },
      links: null,
    };
  });

  render(<BloodBankOverview language="en" onNavigateTab={vi.fn()} />);
  expect(await screen.findByText("Blood bank at a glance")).toBeInTheDocument();
  expect(screen.getAllByText("40").length).toBeGreaterThanOrEqual(1);
  expect(screen.getAllByText("9").length).toBeGreaterThanOrEqual(1);
  expect(screen.getByText("Policy-blocked (no live API)")).toBeInTheDocument();
  expect(vi.mocked(apiRequest).mock.calls.some(([p]) => p.includes("/units/"))).toBe(false);
});

it("does not fail the overview in mock mode when optional /blood-bank/units/ fails", async () => {
  vi.mocked(isBloodBankDemoWorkflowAvailable).mockReturnValue(true);
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.includes("/units/")) {
      throw new Error("Units endpoint failed");
    }
    return {
      data: [
        {
          id: "req-2",
          patient_uhid: "LKSH-10022",
          encounter_number: "ENC-1002",
          clinician: "Dr. A. Rao",
          component: "Platelets",
          quantity: 1,
          indication: "Demo note",
          priority: "routine",
          status: "pending_review",
          created_at: "2026-12-13T10:00:00+05:30",
        },
      ],
      meta: { request_id: null, timestamp: "", pagination: null },
      links: null,
    };
  });

  render(<BloodBankOverview language="en" onNavigateTab={vi.fn()} />);
  expect(await screen.findByText(/Platelets × 1/)).toBeInTheDocument();
  expect(screen.getByText("Policy-blocked (no live API)")).toBeInTheDocument();
});

it("displays permission error message returned by the backend and recovers on retry", async () => {
  let attempt = 0;
  vi.mocked(apiRequest).mockImplementation(async () => {
    attempt += 1;
    if (attempt <= 3) {
      throw {
        error: { code: "PERMISSION_DENIED", message: "Hospital scope could not be resolved." },
      };
    }
    return {
      data: [],
      meta: { request_id: null, timestamp: "", pagination: { count: 0 } },
      links: null,
    };
  });

  render(<BloodBankOverview language="en" onNavigateTab={vi.fn()} />);
  expect(await screen.findByText("Hospital scope could not be resolved.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /try again/i }));
  expect(await screen.findByText("Blood bank at a glance")).toBeInTheDocument();
  expect(screen.getByText("Policy-blocked (no live API)")).toBeInTheDocument();
});

it("renders dynamic recent request status for pending_review, missing status, and custom status", async () => {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.includes("priority=urgent") || path.includes("priority=routine")) {
      return {
        data: [],
        meta: { request_id: null, timestamp: "", pagination: { count: 1 } },
        links: null,
      };
    }
    return {
      data: [
        {
          id: "r-pending",
          patient_uhid: "LKSH-10001",
          encounter_number: "ENC-01",
          clinician: "Dr. One",
          component: "Whole blood",
          quantity: 1,
          indication: "Note 1",
          priority: "routine",
          status: "pending_review",
          created_at: "2026-12-13T09:00:00+05:30",
        },
        {
          id: "r-missing",
          patient_uhid: "LKSH-10002",
          encounter_number: "ENC-02",
          clinician: "Dr. Two",
          component: "Plasma",
          quantity: 1,
          indication: "Note 2",
          priority: "routine",
          created_at: "2026-12-13T09:05:00+05:30",
        },
        {
          id: "r-custom",
          patient_uhid: "LKSH-10003",
          encounter_number: "ENC-03",
          clinician: "Dr. Three",
          component: "Platelets",
          quantity: 1,
          indication: "Note 3",
          priority: "urgent",
          status: "queued_for_review",
          created_at: "2026-12-13T09:10:00+05:30",
        },
      ],
      meta: { request_id: null, timestamp: "", pagination: { count: 3 } },
      links: null,
    };
  });

  render(<BloodBankOverview language="en" onNavigateTab={vi.fn()} />);
  expect(await screen.findByText(/Whole blood × 1/)).toBeInTheDocument();
  expect(screen.getAllByText(/· Pending review/)).toHaveLength(2);
  expect(screen.getByText(/· queued_for_review/)).toBeInTheDocument();
});
