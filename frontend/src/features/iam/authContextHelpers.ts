import { createContext, useContext } from "react";

import type { ApiErrorEnvelope } from "@/lib/api/client";

export interface AuthenticatedUser {
  id: string;
  username: string;
  full_name: string;
  identity_type: "staff" | "patient";
  roles?: string[];
  last_login_at?: string | null;
  effective_permissions?: EffectivePermission[];
}

export interface EffectivePermission {
  module_code: string;
  resource_code: string;
  action: string;
  scope_type: "hospital" | "department" | "self" | "assigned_patient";
}

export interface ActiveWorkspaceInfo {
  grant_id: string;
  slug: string;
  name: string;
  portal_index: number;
  audience: "staff" | "patient" | "public";
  role_code: string;
  role_name?: string;
  department_id?: string | null;
  department_name?: string | null;
}

export interface WorkspaceGrantSummary {
  grant_id: string;
  workspace_slug: string;
  workspace_name: string;
  portal_index: number;
  role_code: string;
  department_id: string | null;
}

export interface AuthContextValue {
  loading: boolean;
  user: AuthenticatedUser | null;
  activeWorkspace: ActiveWorkspaceInfo | null;
  grants: WorkspaceGrantSummary[];
  refreshSession: () => Promise<void>;
  loginToPortal: (params: {
    username: string;
    password: string;
    workspace_slug: string;
  }) => Promise<ActiveWorkspaceInfo>;
  unifiedLogin: (params: { identifier: string; password: string; audience?: "staff" | "patient" }) => Promise<ActiveWorkspaceInfo>;
  startDemoPatientSession: () => void;
  switchWorkspace: (grantId: string) => Promise<void>;
  logout: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}

export function extractApiErrorMessage(err: unknown): string {
  const apiErr = err as ApiErrorEnvelope | undefined;
  if (apiErr?.error?.message) {
    return apiErr.error.message;
  }
  return "Authentication request failed. Please try again.";
}
