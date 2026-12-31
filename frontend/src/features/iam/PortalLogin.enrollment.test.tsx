import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiRequestLive } from "@/lib/api/client";
import { PortalLogin } from "./PortalLogin";

vi.mock("@/lib/api/client", () => ({
  apiRequest: vi.fn(),
  apiRequestLive: vi.fn(),
}));

vi.mock("@/app/usePreferences", () => ({
  usePreferences: () => ({ lang: 0, dark: false, controls: null }),
}));

vi.mock("./authContextHelpers", () => ({
  useAuth: () => ({
    user: null,
    activeWorkspace: null,
    loginToPortal: vi.fn(),
    unifiedLogin: vi.fn(),
  }),
  extractApiErrorMessage: (error: { error?: { message?: string } }) =>
    error?.error?.message ?? "Request failed.",
}));

describe("PortalLogin patient enrollment", () => {
  const meta = {
    request_id: null,
    timestamp: "2026-12-27T00:00:00Z",
    pagination: null,
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("requests and verifies a real OTP, completes enrollment, and returns to unified login", async () => {
    const liveRequest = vi.mocked(apiRequestLive);
    liveRequest
      .mockResolvedValueOnce({ data: { csrf_token: "csrf" }, meta, links: null })
      .mockResolvedValueOnce({
        data: { accepted: true, challenge_id: "challenge-1", message: "If eligible, a code will be sent." },
        meta, links: null,
      })
      .mockResolvedValueOnce({ data: { challenge_id: "challenge-1", verified: true }, meta, links: null })
      .mockResolvedValueOnce({
        data: { user_id: "user-1", username: "9876543210", enrollment_status: "restricted", workspace_slug: "patient" },
        meta, links: null,
      });

    render(<MemoryRouter initialEntries={["/login"]}><PortalLogin /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Full name"), { target: { value: "Asha Rao" } });
    fireEvent.change(within(dialog).getByLabelText("Mobile number"), { target: { value: "9876543210" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Continue to OTP/ }));

    await waitFor(() => expect(within(dialog).getByLabelText("One-time password")).toBeInTheDocument());
    expect(liveRequest).toHaveBeenNthCalledWith(1, "/auth/csrf/");
    expect(liveRequest).toHaveBeenNthCalledWith(2, "/auth/patient/enrollment/otp/request/", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ phone: "9876543210" }),
    }));
    expect(within(dialog).queryByText(/123456|demo otp/i)).not.toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText("One-time password"), { target: { value: "654321" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Verify OTP/ }));
    await waitFor(() => expect(within(dialog).getByLabelText("Password")).toBeInTheDocument());
    fireEvent.change(within(dialog).getByLabelText("Password"), { target: { value: "A-long-patient-passphrase-2026" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create patient account" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("status")).toHaveTextContent(/Account created/);
    expect(screen.getByLabelText("Email or username")).toHaveValue("9876543210");
    expect(liveRequest).toHaveBeenNthCalledWith(3, "/auth/patient/enrollment/otp/verify/", expect.objectContaining({
      body: JSON.stringify({ challenge_id: "challenge-1", phone: "9876543210", otp: "654321" }),
    }));
    expect(liveRequest).toHaveBeenNthCalledWith(4, "/auth/patient/enrollment/complete/", expect.objectContaining({
      body: JSON.stringify({
        challenge_id: "challenge-1",
        phone: "9876543210",
        otp: "654321",
        first_name: "Asha",
        last_name: "Rao",
        password: "A-long-patient-passphrase-2026",
      }),
    }));
  });

  it("does not move to OTP entry when the backend says enrollment delivery is unavailable", async () => {
    vi.mocked(apiRequestLive)
      .mockResolvedValueOnce({ data: { csrf_token: "csrf" }, meta, links: null })
      .mockResolvedValueOnce({ data: { accepted: false, challenge_id: "", message: "If eligible, a code will be sent." }, meta, links: null });
    render(<MemoryRouter initialEntries={["/login"]}><PortalLogin /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Full name"), { target: { value: "Asha Rao" } });
    fireEvent.change(within(dialog).getByLabelText("Mobile number"), { target: { value: "9876543210" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Continue to OTP/ }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/verification is unavailable/i);
    expect(within(dialog).queryByLabelText("One-time password")).not.toBeInTheDocument();
  });

  it("activates a Reception-provisioned account using the existing activation contract", async () => {
    vi.mocked(apiRequestLive)
      .mockResolvedValueOnce({ data: { csrf_token: "csrf" }, meta, links: null })
      .mockResolvedValueOnce({
      data: { activated: true, username: "asha.rao2" },
      meta,
      links: null,
      });
    render(<MemoryRouter initialEntries={["/login"]}><PortalLogin /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Activate an existing Patient Portal account" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("One-time activation credential"), {
      target: { value: "a-single-use-long-activation-credential" },
    });
    fireEvent.change(within(dialog).getByLabelText("Choose password"), {
      target: { value: "A-long-patient-passphrase-2026" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Activate account" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("status")).toHaveTextContent("Patient Portal activated.");
    expect(screen.getByLabelText("Email or username")).toHaveValue("asha.rao2");
    expect(apiRequestLive).toHaveBeenNthCalledWith(1, "/auth/csrf/");
    expect(apiRequestLive).toHaveBeenNthCalledWith(2, "/auth/patient/enrollment/activate/", {
      method: "POST",
      body: JSON.stringify({
        activation_credential: "a-single-use-long-activation-credential",
        password: "A-long-patient-passphrase-2026",
      }),
    });
  });
});
