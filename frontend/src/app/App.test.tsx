import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "@/components/shared/StateViews";
import { clearDemoPatientPortal, startDemoPatientPortal } from "@/features/patients/demoPatientPortalSession";
import { App } from "./App";

function unauthenticatedApi() {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    Response.json({ error: { message: "Authentication required" } }, { status: 401 }),
  );
}

function authenticatedApi() {
  let authenticated = false;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const path = new URL(String(input), window.location.href).pathname;
    const envelope = (data: unknown) => Response.json({ data, meta: { request_id: null, timestamp: "", pagination: { page: 1, page_size: 20, total_count: 0, total_pages: 1 } }, links: null });
    if (path.endsWith("/auth/portals/")) return envelope([]);
    if (path.endsWith("/auth/me/")) return authenticated
      ? envelope({ id: "user-1", username: "testuser", full_name: "Test User", identity_type: "staff", roles: ["R-03"], last_login_at: "2026-12-14T09:00:00Z", effective_permissions: [{ module_code: "FR-OPD", resource_code: "encounter", action: "view", scope_type: "department" }], active_workspace: { grant_id: "grant-doctor", slug: "doctor", name: "Doctor", portal_index: 3, audience: "staff", role_code: "R-03" } })
      : Response.json({ error: { code: "AUTH_REQUIRED", message: "Authentication required" } }, { status: 401 });
    if (path.endsWith("/auth/unified-login/")) {
      authenticated = true;
      return envelope({
        user: { id: "user-1", username: "testuser", full_name: "Test User", identity_type: "staff" },
        active_workspace: { grant_id: "grant-doctor", slug: "doctor", name: "Doctor", portal_index: 3, audience: "staff", role_code: "R-03" },
      });
    }
    if (path.endsWith("/auth/workspaces/")) return envelope([
      { grant_id: "grant-doctor", workspace_slug: "doctor", workspace_name: "Doctor", portal_index: 3, role_code: "R-03", department_id: null },
    ]);
    return envelope([]);
  });
}

describe("canonical application routing", () => {
  beforeEach(() => {
    vi.unstubAllEnvs();
    localStorage.clear();
    clearDemoPatientPortal();
    history.replaceState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("renders the public hospital homepage", async () => {
    unauthenticatedApi();
    render(<App />);
    expect(await screen.findByRole("heading", { name: /exceptional care/i })).toBeInTheDocument();
  });

  it("redirects the legacy gateway route to canonical login", async () => {
    history.replaceState({}, "", "/gateway");
    unauthenticatedApi();
    render(<App />);
    await waitFor(() => expect(location.pathname).toBe("/login"));
    expect(await screen.findByRole("heading", { name: "Login" })).toBeInTheDocument();
  });

  it("opens canonical unified login from the public hospital header", async () => {
    unauthenticatedApi();
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Login" }));
    await waitFor(() => expect(location.pathname).toBe("/login"));
    expect(await screen.findByRole("heading", { name: "Login" })).toBeInTheDocument();
  });

  it.each(["/login", "/login/patient"])(
    "runs the isolated demo registration flow from %s without patient API access",
    async (path) => {
      vi.stubEnv("DEV", true);
      vi.stubEnv("VITE_ENABLE_DEMO_AUTH_FLOWS", "true");
      history.replaceState({}, "", path);
      unauthenticatedApi();
      render(<App />);

      fireEvent.click(await screen.findByRole("button", { name: "Create account" }));
      expect(await screen.findByRole("dialog", { name: "Create your patient account" })).toBeVisible();
      expect(screen.getByRole("status")).toHaveTextContent(/demo mode/i);
      expect(screen.getByLabelText("Full name")).toBeVisible();
      expect(screen.getByLabelText("Mobile number")).toBeVisible();

      fireEvent.click(screen.getByRole("button", { name: /Continue to OTP/ }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/enter your name and a valid 10-digit mobile number/i);
      fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Synthetic Demo Patient" } });
      fireEvent.change(screen.getByLabelText("Mobile number"), { target: { value: "9876543210" } });
      fireEvent.click(screen.getByRole("button", { name: /Continue to OTP/ }));

      expect(await screen.findByLabelText("One-time password")).toBeVisible();
      expect(screen.getByRole("status")).toHaveTextContent(/demo otp: 123456/i);
      fireEvent.change(screen.getByLabelText("One-time password"), { target: { value: "000000" } });
      fireEvent.click(screen.getByRole("button", { name: /Verify OTP/ }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/demo code is incorrect/i);
      expect(location.pathname).toBe(path);

      fireEvent.change(screen.getByLabelText("One-time password"), { target: { value: "123456" } });
      fireEvent.click(screen.getByRole("button", { name: /Verify OTP/ }));
      expect(await screen.findByRole("heading", { name: "Demo Patient Portal" })).toBeVisible();
      expect(location.pathname).toBe("/demo/patient-portal");
      expect(screen.getAllByText("Synthetic Demo Patient").length).toBeGreaterThan(0);
      expect(screen.getByRole("navigation", { name: "Patient navigation" })).toBeVisible();
      expect(screen.getByRole("button", { name: "Overview" })).toHaveAttribute("aria-current", "page");
      for (const emptyState of ["No appointments", "No records", "No prescriptions", "No reports", "No documents"]) {
        expect(screen.getByText(emptyState)).toBeInTheDocument();
      }
      fireEvent.click(screen.getByRole("button", { name: "Queue Status" }));
      expect(screen.getByText("No queue tokens")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Bills & Receipts" }));
      expect(screen.getByText("No invoices")).toBeInTheDocument();
      expect(screen.getByText("No receipts")).toBeInTheDocument();
      const patientApiCalls = vi.mocked(fetch).mock.calls.filter(([url]) =>
        /demo-patient-registration|\/patients\/|\/appointments\/|\/prescriptions\/|\/documents\/|\/lab\/|\/medical-records\//i.test(String(url)),
      );
      expect(patientApiCalls).toHaveLength(0);

      fireEvent.click(screen.getByRole("button", { name: "Exit Demo" }));
      await waitFor(() => expect(location.pathname).toBe("/login"));
    },
  );

  it.each([
    ["1", "\u0c16\u0c3e\u0c24\u0c3e \u0c38\u0c43\u0c37\u0c4d\u0c1f\u0c3f\u0c02\u0c1a\u0c02\u0c21\u0c3f", "\u0c21\u0c46\u0c2e\u0c4b \u0c2a\u0c47\u0c37\u0c46\u0c02\u0c1f\u0c4d \u0c2a\u0c4b\u0c30\u0c4d\u0c1f\u0c32\u0c4d", "ltr"],
    ["2", "\u0916\u093e\u0924\u093e \u092c\u0928\u093e\u090f\u0901", "\u0921\u0947\u092e\u094b \u092e\u0930\u0940\u091c \u092a\u094b\u0930\u094d\u091f\u0932", "ltr"],
    ["3", "\u0627\u06a9\u0627\u0624\u0646\u0679 \u0628\u0646\u0627\u0626\u06cc\u06ba", "\u0688\u06cc\u0645\u0648 \u0645\u0631\u06cc\u0636 \u067e\u0648\u0631\u0679\u0644", "rtl"],
  ])("renders the static demo portal in locale %s", async (language, createLabel, demoTitle, direction) => {
    vi.stubEnv("DEV", true);
    vi.stubEnv("VITE_ENABLE_DEMO_AUTH_FLOWS", "true");
    history.replaceState({}, "", "/login");
    unauthenticatedApi();
    render(<App />);
    fireEvent.change(screen.getByRole("combobox", { name: "Language" }), { target: { value: language } });
    fireEvent.click(await screen.findByRole("button", { name: createLabel }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(dialog.querySelector<HTMLInputElement>('input[autocomplete="name"]')!, { target: { value: "Synthetic Demo Patient" } });
    fireEvent.change(dialog.querySelector<HTMLInputElement>('input[autocomplete="tel-national"]')!, { target: { value: "9876543210" } });
    fireEvent.click(dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!);
    const otpInput = await waitFor(() => {
      const input = dialog.querySelector<HTMLInputElement>('input[autocomplete="one-time-code"]');
      if (!input) throw new Error("OTP input not rendered");
      return input;
    });
    fireEvent.change(otpInput, { target: { value: "123456" } });
    fireEvent.click(dialog.querySelector<HTMLButtonElement>('button[type="submit"]')!);
    expect(await screen.findByRole("heading", { name: demoTitle })).toBeVisible();
    expect(document.documentElement.dir).toBe(direction);
  });

  it("redirects direct and refreshed demo routes to login without an in-memory demo session", async () => {
    history.replaceState({}, "", "/demo/patient-portal");
    unauthenticatedApi();
    const first = render(<App />);
    await waitFor(() => expect(location.pathname).toBe("/login"));
    first.unmount();

    startDemoPatientPortal("Synthetic Demo Patient");
    history.replaceState({}, "", "/demo/patient-portal");
    const demo = render(<App />);
    expect(await screen.findByRole("heading", { name: "Demo Patient Portal" })).toBeVisible();
    demo.unmount();

    clearDemoPatientPortal();
    history.replaceState({}, "", "/demo/patient-portal");
    const refreshed = render(<App />);
    await waitFor(() => expect(location.pathname).toBe("/login"));
    refreshed.unmount();
    expect(vi.mocked(fetch).mock.calls.some(([url]) => /\/patients\/|\/appointments\/|\/prescriptions\/|\/documents\/|\/lab\/|\/medical-records\//i.test(String(url)))).toBe(false);
  });

  it.each(["/staff-login", "/login/doctor"])(
    "keeps the patient account entry hidden on staff-specific login %s",
    async (path) => {
      history.replaceState({}, "", path);
      vi.stubEnv("DEV", false);
      unauthenticatedApi();
      render(<App />);

      expect(await screen.findByRole("heading", { name: "Login" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Create account" })).not.toBeInTheDocument();
      expect(screen.queryByRole("region", { name: "New patient registration" })).not.toBeInTheDocument();
    },
  );

  it("shows enrollment guidance without exposing the demo OTP outside explicit demo configuration", async () => {
    history.replaceState({}, "", "/login");
    vi.stubEnv("DEV", false);
    vi.stubEnv("VITE_ENABLE_DEMO_AUTH_FLOWS", "true");
    unauthenticatedApi();
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("heading", { name: "Patient account enrollment" })).toBeVisible();
    expect(screen.getByText(/identity verification through the hospital/i)).toBeVisible();
    expect(screen.queryByLabelText("Full name")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Mobile number")).not.toBeInTheDocument();
    expect(screen.queryByText(/demo otp/i)).not.toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("demo-patient-registration"))).toBe(false);
  });

  it("keeps password recovery available alongside the patient enrollment entry", async () => {
    history.replaceState({}, "", "/login");
    vi.stubEnv("DEV", false);
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const path = new URL(String(input), window.location.href).pathname;
      if (path.endsWith("/auth/password/reset/request/")) {
        return Response.json({ data: { accepted: true, challenge_id: "recovery-test" } });
      }
      return Response.json({ error: { message: "Authentication required" } }, { status: 401 });
    });
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Forgot password?" }));
    expect(screen.getByRole("dialog", { name: "Recover access" })).toBeVisible();
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "patient@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue to OTP →" }));

    expect(await screen.findByRole("status")).toHaveTextContent("recovery instructions have been sent");
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("password/reset/request/"))).toBe(true);
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("demo-patient-registration"))).toBe(false);
  });

  it.each([["/login", undefined], ["/staff-login", "staff"]] as const)(
    "signs in through %s and opens the assigned workspace",
    async (path, audience) => {
      history.replaceState({}, "", path);
      authenticatedApi();
      render(<App />);
      expect(await screen.findByText("NextCare")).toBeInTheDocument();
      fireEvent.change(await screen.findByLabelText("Email or username"), { target: { value: "testuser" } });
      fireEvent.change(screen.getByLabelText("Password"), { target: { value: "testpass" } });
      fireEvent.click(screen.getByRole("button", { name: /^Login/i }));
      await waitFor(() => expect(location.pathname).toBe("/portal/doctor"));
      expect(await screen.findByRole("button", { name: "Test User" })).toBeInTheDocument();
      expect(screen.getByRole("combobox", { name: "Language" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /Next Care/i })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Test User" }));
      expect(screen.getByRole("menuitem", { name: /Sign out/ })).toBeInTheDocument();
      const loginCall = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/auth/unified-login/"));
      expect(JSON.parse(String(loginCall?.[1]?.body))).toEqual({
        identifier: "testuser", password: "testpass", ...(audience && { audience }),
      });
    },
  );

  it("redirects an unauthenticated protected route to its portal login", async () => {
    history.replaceState({}, "", "/portal/laboratory");
    unauthenticatedApi();
    render(<App />);
    await waitFor(() => expect(location.pathname).toBe("/login/laboratory"));
    expect(screen.getByText("Laboratory login")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Login" })).toBeInTheDocument();
  });

  it("keeps the legacy public route available", async () => {
    history.replaceState({}, "", "/public");
    unauthenticatedApi();
    render(<App />);
    expect(await screen.findByRole("heading", { name: /exceptional care/i })).toBeInTheDocument();
  });

  it.each([["1", "te", "ltr"], ["2", "hi", "ltr"], ["3", "ur", "rtl"]])(
    "persists language selection %s and direction across visits",
    (value, language, direction) => {
      history.replaceState({}, "", "/login");
      const first = render(<App />);
      fireEvent.change(screen.getByRole("combobox", { name: "Language" }), { target: { value } });
      first.unmount();
      render(<App />);
      expect(document.documentElement.lang).toBe(language);
      expect(document.documentElement.dir).toBe(direction);
      expect(screen.getByRole("combobox", { name: "Language" })).toHaveValue(value);
    },
  );

  it("closes ConfirmDialog on Escape key press", () => {
    const onCancel = vi.fn();
    render(<ConfirmDialog open title="Confirm" message="Proceed?" onConfirm={vi.fn()} onCancel={onCancel} />);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
