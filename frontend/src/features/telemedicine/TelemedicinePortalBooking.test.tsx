import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  AuthContext,
  type AuthContextValue,
  type EffectivePermission,
} from "@/features/iam/authContextHelpers";
import * as apiClient from "@/lib/api/client";
import { TelemedicinePortalBooking } from "./TelemedicinePortalBooking";

const envelope = <T,>(data: T) => ({
  data,
  meta: { request_id: null, timestamp: "2026-12-20T00:00:00Z", pagination: null },
  links: null,
});

const permissions: EffectivePermission[] = [
  { module_code: "FR-TEL", resource_code: "booking", action: "create", scope_type: "self" },
  { module_code: "FR-TEL", resource_code: "availability", action: "view", scope_type: "hospital" },
  { module_code: "FR-TEL", resource_code: "consent", action: "view", scope_type: "self" },
  { module_code: "FR-TEL", resource_code: "consent", action: "create", scope_type: "self" },
];

function authValue(
  roleCode: string,
  slug: "patient" | "reception",
  identityType: "patient" | "staff",
): AuthContextValue {
  const workspace = {
    grant_id: "grant-synthetic",
    slug,
    name: slug,
    portal_index: 0,
    audience: identityType,
    role_code: roleCode,
  } as const;
  return {
    loading: false,
    user: {
      id: "synthetic-user",
      username: "synthetic",
      full_name: "Synthetic User",
      identity_type: identityType,
      effective_permissions: permissions,
    },
    activeWorkspace: workspace,
    grants: [],
    refreshSession: async () => undefined,
    loginToPortal: async () => workspace,
    unifiedLogin: async () => workspace,
    switchWorkspace: async () => undefined,
    logout: async () => undefined,
  };
}

function renderBooking(
  audience: "patient" | "reception",
  roleCode: string,
  slug: "patient" | "reception",
  identityType: "patient" | "staff",
) {
  return render(
    <AuthContext.Provider value={authValue(roleCode, slug, identityType)}>
      <TelemedicinePortalBooking audience={audience} language="en" />
    </AuthContext.Provider>,
  );
}

describe("TelemedicinePortalBooking", () => {
  afterEach(() => vi.restoreAllMocks());

  it("mounts self-scoped patient booking only for the active linked patient workspace", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([{ id: "doctor-1", department_id: "dept-1", display_name: "Dr Example", department_name: "General", is_available_for_booking: true }]) as never;
      return envelope([]) as never;
    });

    renderBooking("patient", "R-14", "patient", "patient");

    expect(await screen.findByLabelText("Doctor")).toBeInTheDocument();
    expect(screen.queryByLabelText("Patient")).not.toBeInTheDocument();
    expect(apiClient.apiRequestLive).not.toHaveBeenCalledWith("/patients/?page_size=100");
  });

  it("mounts receptionist patient selection only in the active R-05 Reception workspace", async () => {
    vi.spyOn(apiClient, "apiRequestLive").mockImplementation(async (path) => {
      if (path === "/patients/?page_size=100")
        return envelope([{ id: "patient-1", uhid: "UHID-TEST-1", full_name: "Synthetic Patient" }]) as never;
      if (path === "/appointments/doctors/?available_only=true&page_size=100")
        return envelope([]) as never;
      return envelope([]) as never;
    });

    renderBooking("reception", "R-05", "reception", "staff");

    expect(await screen.findByRole("option", { name: /UHID-TEST-1/ })).toBeInTheDocument();
    expect(apiClient.apiRequestLive).toHaveBeenCalledWith("/patients/?page_size=100");
  });

  it("does not mount patient booking for an identity or workspace mismatch", () => {
    const apiSpy = vi.spyOn(apiClient, "apiRequestLive");
    const { container } = renderBooking("patient", "R-05", "reception", "staff");

    expect(container).toBeEmptyDOMElement();
    expect(apiSpy).not.toHaveBeenCalled();
  });
});
