import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as reportingApi from "./api";
import { ReportingDashboard } from "./ReportingDashboard";

describe("ReportingDashboard", () => {
  it("renders live aggregate sections and does not render patient-level fields", async () => {
    const request = vi
      .spyOn(reportingApi, "getReportingDashboard")
      .mockResolvedValue({
        report_key: "dashboard",
        hospital_code: "LKSH",
        department_code: null,
        date_from: "2026-12-14",
        date_to: "2026-12-14",
        source_status: "partial",
        includes_patient_data: false,
        role_scope: {
          role_code: "R-01",
          workspace_slug: "management",
          scope_level: "hospital",
          aggregate_only: true,
          patient_drilldown_authorized: true,
          restricted_sections: [],
          privacy_note: "Aggregate data only.",
        },
        sections: {
          appointments: {
            source_status: "complete",
            appointments: { total: 6, by_status: { confirmed: 4 } },
          },
          patient_volumes: {
            source_status: "complete",
            registrations: { cumulative_active_patients: 18 },
          },
          private_fields: {
            patient_uhid: "DEMO-PRIVATE-001",
            full_name: "Demo Patient",
          },
        },
        unavailable_dependencies: [],
      });

    render(<ReportingDashboard language="en" />);
    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(
      await screen.findByRole("heading", { name: "Live management reporting" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Appointments · Total")).toBeInTheDocument();
    expect(screen.getByText("4", { exact: true })).toBeInTheDocument();
    expect(
      screen.getByText("Registrations · Cumulative Active Patients"),
    ).toBeInTheDocument();
    expect(screen.getByText("18", { exact: true })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Aggregate-only view. Patient records are not shown here.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("DEMO-PRIVATE-001")).not.toBeInTheDocument();
    expect(screen.queryByText("Demo Patient")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Export PDF" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Export Excel" }),
    ).toBeInTheDocument();
  });

  it("applies reporting date filters through the scoped dashboard API", async () => {
    const request = vi
      .spyOn(reportingApi, "getReportingDashboard")
      .mockResolvedValue({
        report_key: "dashboard",
        hospital_code: "LKSH",
        department_code: null,
        date_from: "2026-12-01",
        date_to: "2026-12-31",
        source_status: "partial",
        includes_patient_data: false,
        role_scope: {
          role_code: "R-01",
          workspace_slug: "management",
          scope_level: "hospital",
          aggregate_only: true,
          patient_drilldown_authorized: false,
          restricted_sections: [],
          privacy_note: "Aggregate data only.",
        },
        sections: {},
        unavailable_dependencies: [],
      });
    render(<ReportingDashboard language="en" />);
    await waitFor(() => expect(request).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Report date from"), {
      target: { value: "2026-12-01" },
    });
    fireEvent.change(screen.getByLabelText("Report date to"), {
      target: { value: "2026-12-31" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() =>
      expect(request).toHaveBeenLastCalledWith({
        date_from: "2026-12-01",
        date_to: "2026-12-31",
      }),
    );
  });
});
