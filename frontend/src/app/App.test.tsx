import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "@/components/shared/StateViews";
import { App } from "./App";

function unauthenticatedApi() {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    Response.json(
      { error: { message: "Authentication required" } },
      { status: 401 },
    ),
  );
}

function authenticatedApi() {
  let authenticated = false;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const path = new URL(String(input), window.location.href).pathname;
    const envelope = (data: unknown) =>
      Response.json({
        data,
        meta: {
          request_id: null,
          timestamp: "",
          pagination: {
            page: 1,
            page_size: 20,
            total_count: 0,
            total_pages: 1,
          },
        },
        links: null,
      });
    if (path.endsWith("/auth/portals/")) return envelope([]);
    if (path.endsWith("/auth/me/"))
      return authenticated
        ? envelope({
            id: "user-1",
            username: "testuser",
            full_name: "Test User",
            identity_type: "staff",
            roles: ["R-03"],
            last_login_at: "2026-12-14T09:00:00Z",
            effective_permissions: [
              {
                module_code: "FR-OPD",
                resource_code: "encounter",
                action: "view",
                scope_type: "department",
              },
            ],
            active_workspace: {
              grant_id: "grant-doctor",
              slug: "doctor",
              name: "Doctor",
              portal_index: 3,
              audience: "staff",
              role_code: "R-03",
            },
          })
        : Response.json(
            {
              error: {
                code: "AUTH_REQUIRED",
                message: "Authentication required",
              },
            },
            { status: 401 },
          );
    if (path.endsWith("/auth/unified-login/")) {
      authenticated = true;
      return envelope({
        user: {
          id: "user-1",
          username: "testuser",
          full_name: "Test User",
          identity_type: "staff",
        },
        active_workspace: {
          grant_id: "grant-doctor",
          slug: "doctor",
          name: "Doctor",
          portal_index: 3,
          audience: "staff",
          role_code: "R-03",
        },
      });
    }
    if (path.endsWith("/auth/workspaces/"))
      return envelope([
        {
          grant_id: "grant-doctor",
          workspace_slug: "doctor",
          workspace_name: "Doctor",
          portal_index: 3,
          role_code: "R-03",
          department_id: null,
        },
      ]);
    return envelope([]);
  });
}

describe("canonical application routing", () => {
  beforeEach(() => {
    localStorage.clear();
    history.replaceState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("renders the public hospital homepage", async () => {
    unauthenticatedApi();
    render(<App />);
    expect(
      await screen.findByRole("heading", { name: /exceptional care/i }),
    ).toBeInTheDocument();
  });

  it("redirects the legacy gateway route to canonical login", async () => {
    history.replaceState({}, "", "/gateway");
    unauthenticatedApi();
    render(<App />);
    await waitFor(() => expect(location.pathname).toBe("/login"));
    expect(
      await screen.findByRole("heading", { name: "Login" }),
    ).toBeInTheDocument();
  });

  it("opens canonical unified login from the public hospital header", async () => {
    unauthenticatedApi();
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Login" }));
    await waitFor(() => expect(location.pathname).toBe("/login"));
    expect(
      await screen.findByRole("heading", { name: "Login" }),
    ).toBeInTheDocument();
  });

  it("keeps staff access guidance off the patient login page", async () => {
    history.replaceState({}, "", "/login/patient");
    unauthenticatedApi();
    render(<App />);

    expect(await screen.findByText("Patient login")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "staff login" })).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Patient accounts need active patient workspace access/),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["/login", undefined],
    ["/staff-login", "staff"],
  ] as const)(
    "signs in through %s and opens the assigned workspace",
    async (path, audience) => {
      history.replaceState({}, "", path);
      authenticatedApi();
      render(<App />);
      expect(await screen.findByRole("heading", { name: "Login" })).toBeInTheDocument();
      expect(await screen.findByRole("link", { name: /Back to/i })).toBeInTheDocument();
      fireEvent.change(await screen.findByLabelText("Email or username"), { target: { value: "testuser" } });
      fireEvent.change(screen.getByLabelText("Password"), { target: { value: "testpass" } });
      fireEvent.click(screen.getByRole("button", { name: /^Login/i }));
      await waitFor(() => expect(location.pathname).toBe("/portal/doctor"));
      expect(await screen.findByRole("combobox", { name: "Dashboard language" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /Back to/i })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Test User" }));
      expect(
        screen.getByRole("menuitem", { name: /Sign out/ }),
      ).toBeInTheDocument();
      const loginCall = vi
        .mocked(fetch)
        .mock.calls.find(([url]) =>
          String(url).endsWith("/auth/unified-login/"),
        );
      expect(JSON.parse(String(loginCall?.[1]?.body))).toEqual({
        identifier: "testuser",
        password: "testpass",
        ...(audience && { audience }),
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
    expect(
      await screen.findByRole("heading", { name: /exceptional care/i }),
    ).toBeInTheDocument();
  });

  it.each([
    ["1", "te", "ltr"],
    ["2", "hi", "ltr"],
    ["3", "ur", "rtl"],
  ])(
    "persists language selection %s and direction across visits",
    (value, language, direction) => {
      history.replaceState({}, "", "/login");
      const first = render(<App />);
      fireEvent.change(screen.getByRole("combobox", { name: "Language" }), {
        target: { value },
      });
      first.unmount();
      render(<App />);
      expect(document.documentElement.lang).toBe(language);
      expect(document.documentElement.dir).toBe(direction);
      expect(screen.getByRole("combobox", { name: "Language" })).toHaveValue(
        value,
      );
    },
  );

  it("closes ConfirmDialog on Escape key press", () => {
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Confirm"
        message="Proceed?"
        onConfirm={vi.fn()}
        onCancel={onCancel}
      />,
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
