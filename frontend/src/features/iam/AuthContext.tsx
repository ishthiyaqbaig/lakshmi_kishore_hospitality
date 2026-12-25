import {
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import { apiRequest } from "@/lib/api/client";

import {
  AuthContext,
  type ActiveWorkspaceInfo,
  type AuthenticatedUser,
  type WorkspaceGrantSummary,
} from "./authContextHelpers";

interface MeResponse {
  id: string;
  username: string;
  full_name: string;
  identity_type: "staff" | "patient";
  roles: string[];
  last_login_at: string | null;
  effective_permissions: NonNullable<AuthenticatedUser["effective_permissions"]>;
  active_workspace: ActiveWorkspaceInfo | null;
}

interface LoginResponse {
  user: AuthenticatedUser;
  active_workspace: ActiveWorkspaceInfo;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [activeWorkspace, setActiveWorkspace] =
    useState<ActiveWorkspaceInfo | null>(null);
  const [grants, setGrants] = useState<WorkspaceGrantSummary[]>([]);

  const refreshSession = useCallback(async () => {
    setLoading(true);
    try {
      // Prime CSRF cookie safely via non-sensitive portal endpoint
      await apiRequest("/auth/portals/");
      const me = await apiRequest<MeResponse>("/auth/me/");
      setUser({
        id: me.data.id,
        username: me.data.username,
        full_name: me.data.full_name,
        identity_type: me.data.identity_type,
        roles: me.data.roles,
        last_login_at: me.data.last_login_at,
        effective_permissions: me.data.effective_permissions,
      });
      setActiveWorkspace(me.data.active_workspace);
      const wsList = await apiRequest<WorkspaceGrantSummary[]>("/auth/workspaces/");
      setGrants(wsList.data);
    } catch {
      setUser(null);
      setActiveWorkspace(null);
      setGrants([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const loginToPortal = useCallback(
    async ({
      username,
      password,
      workspace_slug,
    }: {
      username: string;
      password: string;
      workspace_slug: string;
    }) => {
      // Obtain the CSRF cookie before posting credentials.
      await apiRequest("/auth/csrf/");
      const res = await apiRequest<LoginResponse>("/auth/login/", {
        method: "POST",
        body: JSON.stringify({ username, password, workspace_slug }),
      });
      setUser(res.data.user);
      const me = await apiRequest<MeResponse>("/auth/me/");
      setUser({ ...res.data.user, roles: me.data.roles, last_login_at: me.data.last_login_at, effective_permissions: me.data.effective_permissions });
      setActiveWorkspace(me.data.active_workspace ?? res.data.active_workspace);
      const wsList = await apiRequest<WorkspaceGrantSummary[]>("/auth/workspaces/");
      setGrants(wsList.data);
      return res.data.active_workspace;
    },
    [],
  );

  const unifiedLogin = useCallback(
    async ({ identifier, password, audience }: { identifier: string; password: string; audience?: "staff" | "patient" }) => {
      await apiRequest("/auth/csrf/");
      const res = await apiRequest<LoginResponse>("/auth/unified-login/", {
        method: "POST",
        body: JSON.stringify({ identifier, password, ...(audience ? { audience } : {}) }),
      });
      setUser(res.data.user);
      const me = await apiRequest<MeResponse>("/auth/me/");
      setUser({ ...res.data.user, roles: me.data.roles, last_login_at: me.data.last_login_at, effective_permissions: me.data.effective_permissions });
      setActiveWorkspace(me.data.active_workspace ?? res.data.active_workspace);
      const wsList = await apiRequest<WorkspaceGrantSummary[]>("/auth/workspaces/");
      setGrants(wsList.data);
      return res.data.active_workspace;
    },
    [],
  );

  const startDemoPatientSession = useCallback(() => {
    const workspace: ActiveWorkspaceInfo = {
      grant_id: "demo-patient-grant",
      slug: "patient",
      name: "Demo Patient",
      portal_index: 22,
      audience: "patient",
      role_code: "R-14",
      role_name: "Demo Patient",
    };
    setLoading(false);
    setUser({
      id: "demo-patient-self",
      username: "demo.patient",
      full_name: "Demo Patient",
      identity_type: "patient",
      roles: ["R-14"],
      last_login_at: new Date().toISOString(),
      effective_permissions: [],
    });
    setActiveWorkspace(workspace);
    setGrants([{
      grant_id: workspace.grant_id,
      workspace_slug: workspace.slug,
      workspace_name: workspace.name,
      portal_index: workspace.portal_index,
      role_code: workspace.role_code,
      department_id: null,
    }]);
  }, []);

  const switchWorkspace = useCallback(
    async (grantId: string) => {
      await apiRequest("/auth/workspaces/select/", {
        method: "POST",
        body: JSON.stringify({ grant_id: grantId }),
      });
      await refreshSession();
    },
    [refreshSession],
  );

  const logout = useCallback(async () => {
    try {
      await apiRequest("/auth/logout/", { method: "POST" });
    } finally {
      setUser(null);
      setActiveWorkspace(null);
      setGrants([]);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        loading,
        user,
        activeWorkspace,
        grants,
        refreshSession,
        loginToPortal,
        unifiedLogin,
        startDemoPatientSession,
        switchWorkspace,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
