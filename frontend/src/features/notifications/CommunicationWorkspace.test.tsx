import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CommunicationWorkspace } from "./CommunicationWorkspace";

const api = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", () => ({ apiRequestLive: api }));

describe("Communication workspace", () => {
  beforeEach(() => {
    api.mockReset();
    api.mockImplementation(async (path: string) => {
      if (path.includes("options/"))
        return {
          data: {
            events: ["apt.confirmed"],
            languages: [["en", "English"]],
            channels: [["in_app", "In-App"]],
            variables: ["ref"],
            departments: [],
            workspaces: [],
            roles: [],
          },
        };
      if (path.includes("overview/"))
        return { data: { total: 4, notifications: 3, unread: 1, trend: [] } };
      return { data: [], meta: { pagination: { total_pages: 1 } } };
    });
  });
  it("loads real API sections and opens the template editor", async () => {
    render(<CommunicationWorkspace />);
    await screen.findByText("Total deliveries");
    fireEvent.click(screen.getByRole("button", { name: "Templates" }));
    await screen.findByRole("button", { name: "Create template" });
    fireEvent.click(screen.getByRole("button", { name: "Create template" }));
    expect(screen.getByText("Template code")).toBeInTheDocument();
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(
        "/notifications/templates/?page=1",
        expect.any(Object),
      ),
    );
  });
  it("keeps the selected template variant fixed while editing", async () => {
    const baseline = api.getMockImplementation()!;
    api.mockImplementation(async (path: string) => path.includes("templates/?") ? {
      data: [{ id: "template-1", template_code: "APT_REMINDER", event_type: "apt.confirmed", language: "en",
        channel: "in_app", subject_template: "Reminder", body_template: "Hello {ref}", is_active: true }],
      meta: { pagination: { total_pages: 1 } },
    } : baseline(path));
    render(<CommunicationWorkspace />);
    await screen.findByText("Total deliveries");
    fireEvent.click(screen.getByRole("button", { name: "Templates" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Template code")).toBeDisabled();
    expect(screen.getByLabelText("Language")).toBeDisabled();
    expect(screen.getByLabelText("Channel")).toBeDisabled();
    expect(screen.getByLabelText("Body")).toHaveValue("Hello {ref}");
  });
  it("opens the matching delivery status from priority attention", async () => {
    render(<CommunicationWorkspace />);
    const failed = await screen.findByRole("button", {
      name: /Failed deliveries/,
    });
    fireEvent.click(failed);
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(
        "/notifications/dispatches/?page=1&status=failed",
        expect.any(Object),
      ),
    );
  });
  it("shows an API error instead of fabricated data", async () => {
    api.mockRejectedValue({ error: { message: "Permission denied" } });
    render(<CommunicationWorkspace />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Permission denied",
    );
  });
  it("limits HRMS to staff announcements and scoped history", async () => {
    render(<CommunicationWorkspace mode="staff" />);
    await screen.findByRole("button", { name: "Create draft" });
    expect(api).toHaveBeenCalledWith(
      "/notifications/staff/announcements/?page=1",
      expect.any(Object),
    );
    expect(
      screen.queryByRole("button", { name: "Templates" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Staff history" }));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(
        "/notifications/staff/history/?page=1",
        expect.any(Object),
      ),
    );
  });
  it("shows only authorized Administration sections", async () => {
    render(
      <CommunicationWorkspace allowedPages={["Overview", "Deliveries"]} />,
    );
    await screen.findByText("Total deliveries");
    expect(
      screen.queryByRole("button", { name: "Templates" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Deliveries" }));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(
        "/notifications/dispatches/?page=1",
        expect.any(Object),
      ),
    );
  });
});
