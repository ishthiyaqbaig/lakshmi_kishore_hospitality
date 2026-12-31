import {
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import { SessionExpiryNotice } from "./SessionExpiryNotice";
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
  session_deadline?: string | null;
}

interface LoginResponse {
  user: AuthenticatedUser;
  active_workspace: ActiveWorkspaceInfo;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [sessionDeadline, setSessionDeadline] = useState<string | null>(null);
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
      setSessionDeadline(me.data.session_deadline ?? null);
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
      setSessionDeadline(null);
      setUser(null);
      setActiveWorkspace(null);
      setGrants([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const update = (event: Event) => setSessionDeadline((event as CustomEvent<string>).detail);
    window.addEventListener("nextcare:session-deadline", update);
    return () => window.removeEventListener("nextcare:session-deadline", update);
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
      // Ensure CSRF cookie exists before POST
      await apiRequest("/auth/portals/");
      const res = await apiRequest<LoginResponse>("/auth/login/", {
        method: "POST",
        body: JSON.stringify({ username, password, workspace_slug }),
      });
      setUser(res.data.user);
      const me = await apiRequest<MeResponse>("/auth/me/");
      setSessionDeadline(me.data.session_deadline ?? null);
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
      await apiRequest("/auth/portals/");
      const res = await apiRequest<LoginResponse>("/auth/unified-login/", {
        method: "POST",
        body: JSON.stringify({ identifier, password, ...(audience ? { audience } : {}) }),
      });
      setUser(res.data.user);
      const me = await apiRequest<MeResponse>("/auth/me/");
      setSessionDeadline(me.data.session_deadline ?? null);
      setUser({ ...res.data.user, roles: me.data.roles, last_login_at: me.data.last_login_at, effective_permissions: me.data.effective_permissions });
      setActiveWorkspace(me.data.active_workspace ?? res.data.active_workspace);
      const wsList = await apiRequest<WorkspaceGrantSummary[]>("/auth/workspaces/");
      setGrants(wsList.data);
      return res.data.active_workspace;
    },
    [],
  );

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
      setSessionDeadline(null);
      setUser(null);
      setActiveWorkspace(null);
      setGrants([]);
    }
  }, []);

  const continueSession = useCallback(async () => {
    const me = await apiRequest<MeResponse>("/auth/me/");
    setSessionDeadline(me.data.session_deadline ?? null);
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
        switchWorkspace,
        logout,
      }}
    >
      {children}
      {user && sessionDeadline && <SessionExpiryNotice deadline={sessionDeadline} onContinue={continueSession} onSignOut={logout} />}
    </AuthContext.Provider>
  );
}
