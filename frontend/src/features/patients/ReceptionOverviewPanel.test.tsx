import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
} from "@/features/iam/authContextHelpers";
import { findPortalBySlug } from "@/features/iam/portals";
import * as apiClient from "@/lib/api/client";
import { ReceptionOverviewPanel } from "./ReceptionOverviewPanel";

const envelope = <T,>(data: T) => ({
  data,
  meta: { request_id: null, timestamp: "2026-12-29T00:00:00Z", pagination: null },
  links: null,
});

describe("ReceptionOverviewPanel TEL separation", () => {
  afterEach(() => vi.restoreAllMocks());

  it("does not embed Telemedicine workspace or booking controls inside Reception Overview", async () => {
    vi.spyOn(apiClient, "apiRequest").mockImplementation(async (path) => {
      if (path.startsWith("/patients/")) return envelope([]) as never;
      if (path.startsWith("/appointments/")) return envelope([]) as never;
      if (path.startsWith("/queue/")) return envelope([]) as never;
      if (path.startsWith("/appointments/reception-callbacks/")) return envelope([]) as never;
      return envelope([]) as never;
    });

    const workspace = {
      grant_id: "reception-grant",
      slug: "reception",
      name: "Reception",
      portal_index: 2,
      audience: "staff",
      role_code: "R-05",
    } as const;
    const authValue: AuthContextValue = {
      loading: false,
      user: {
        id: "reception-user",
        username: "demo.reception",
        full_name: "Reception Staff",
        identity_type: "staff",
        effective_permissions: [
          { module_code: "FR-TEL", resource_code: "booking", action: "create", scope_type: "hospital" },
          { module_code: "FR-TEL", resource_code: "booking", action: "view", scope_type: "hospital" },
        ],
      },
      activeWorkspace: workspace,
      grants: [
        {
          grant_id: "reception-grant",
          workspace_slug: "reception",
          workspace_name: "Reception",
          portal_index: 2,
          role_code: "R-05",
          department_id: null,
        },
      ],
      refreshSession: async () => undefined,
      loginToPortal: async () => workspace,
      unifiedLogin: async () => workspace,
      switchWorkspace: async () => undefined,
      logout: async () => undefined,
    };

    render(
      <AuthContext.Provider value={authValue}>
        <ReceptionOverviewPanel
          portal={findPortalBySlug("reception")!}
          language="en"
          onNavigateTab={() => {}}
        />
      </AuthContext.Provider>,
    );

    expect(await screen.findByText("Quick Workflows")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Telemedicine sections" })).not.toBeInTheDocument();
    expect(screen.queryByText("Availability & booking")).not.toBeInTheDocument();
    expect(screen.queryByText("Doctor availability")).not.toBeInTheDocument();
  });
});
