import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, ShieldCheck, Trash2, UserCheck, UserX } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { FormField } from "@/components/shared/FormControls";
import { StatusBadge } from "@/components/shared/StatusBadge";
import {
  assignIamUserRole,
  extractApiErrorMessage,
  getIamUser,
  grantIamWorkspace,
  listIamRoles,
  listIamUserRoles,
  listIamWorkspaceGrants,
  listIamWorkspaces,
  patchIamUser,
  revokeIamUserRole,
  revokeIamWorkspace,
  type IamUserRoleAssignment,
  type IamUserSummary,
  type IamWorkspaceGrant,
  type IamWorkspaceCatalogItem,
  type IamRoleCatalogItem,
} from "./api";

type RoleAccess = {
  assignment: IamUserRoleAssignment;
  grants: IamWorkspaceGrant[];
};

export function AccountAccessPage() {
  const { userId } = useParams();
  const navigate = useNavigate();
  const [account, setAccount] = useState<IamUserSummary | null>(null);
  const [roles, setRoles] = useState<IamRoleCatalogItem[]>([]);
  const [workspaces, setWorkspaces] = useState<IamWorkspaceCatalogItem[]>([]);
  const [access, setAccess] = useState<RoleAccess[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [roleId, setRoleId] = useState("");
  const [workspaceId, setWorkspaceId] = useState("");
  const [workspaceForRole, setWorkspaceForRole] = useState<
    Record<string, string>
  >({});

  const load = useCallback(async () => {
    if (!userId) return;
    setLoading(true);
    setError(null);
    try {
      const [user, roleCatalog, workspaceCatalog, assignments] =
        await Promise.all([
          getIamUser(userId),
          listIamRoles(),
          listIamWorkspaces(),
          listIamUserRoles(userId),
        ]);
      const activeAssignments = assignments.filter((item) => item.is_active);
      const grants = await Promise.all(
        activeAssignments.map(async (assignment) => ({
          assignment,
          grants: await listIamWorkspaceGrants(userId, assignment.id),
        })),
      );
      setAccount(user);
      setRoles(roleCatalog.filter((role) => role.is_active));
      setWorkspaces(workspaceCatalog);
      setAccess(grants);
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [userId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!account) return;
    setSaving(true);
    setError(null);
    try {
      const form = new FormData(event.currentTarget);
      const updated = await patchIamUser(account.id, {
        first_name: String(form.get("first_name") || "").trim(),
        last_name: String(form.get("last_name") || "").trim(),
        email: String(form.get("email") || "").trim() || null,
        phone: String(form.get("phone") || "").trim() || null,
      });
      setAccount(updated);
      setNotice("Profile details saved.");
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function setAccountState() {
    if (!account) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await patchIamUser(account.id, {
        account_state: account.is_active ? "disabled" : "active",
      });
      setAccount(updated);
      setNotice(
        `${updated.username} is now ${updated.is_active ? "active" : "deactivated"}.`,
      );
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function addAccess(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!userId || !roleId || !workspaceId) return;
    setSaving(true);
    setError(null);
    try {
      const assignment = await assignIamUserRole(userId, {
        role_id: roleId,
        valid_from: new Date().toISOString(),
      });
      await grantIamWorkspace(userId, assignment.id, workspaceId);
      setRoleId("");
      setWorkspaceId("");
      setNotice("Role and workspace access granted.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function removeRole(assignment: IamUserRoleAssignment) {
    if (
      !userId ||
      !window.confirm(
        `Remove the ${assignment.role_name} role and its workspace access?`,
      )
    )
      return;
    setSaving(true);
    setError(null);
    try {
      await revokeIamUserRole(userId, assignment.id);
      setNotice("Role access removed.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function removeWorkspace(
    assignment: IamUserRoleAssignment,
    grant: IamWorkspaceGrant,
  ) {
    if (!userId || !window.confirm(`Remove access to ${grant.workspace_name}?`))
      return;
    setSaving(true);
    setError(null);
    try {
      await revokeIamWorkspace(userId, assignment.id, grant.id);
      setNotice("Workspace access removed.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function addWorkspaceToRole(assignment: IamUserRoleAssignment) {
    if (!userId) return;
    const selectedWorkspace = workspaceForRole[assignment.id];
    if (!selectedWorkspace) return;
    setSaving(true);
    setError(null);
    try {
      await grantIamWorkspace(userId, assignment.id, selectedWorkspace);
      setWorkspaceForRole((current) => ({ ...current, [assignment.id]: "" }));
      setNotice("Dashboard access granted to the existing role.");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  if (loading)
    return (
      <main className="mx-auto w-full max-w-6xl p-6">
        <LoadingState message="Loading account access…" />
      </main>
    );
  if (!account)
    return (
      <main className="mx-auto w-full max-w-6xl p-6">
        <ErrorState
          message={error || "Account was not found."}
          onRetry={() => void load()}
        />
      </main>
    );

  const unusedRoles = roles.filter(
    (role) => !access.some((item) => item.assignment.role === role.id),
  );
  const availableWorkspaces = workspaces.filter(
    (workspace) => workspace.requires_grant,
  );
  return (
    <main className="mx-auto w-full max-w-6xl space-y-5 p-6">
      <Button
        type="button"
        variant="secondary"
        onClick={() => navigate("/portal/administration")}
      >
        <ArrowLeft className="mr-1 h-4 w-4" />
        Back to accounts
      </Button>
      <div>
        <p className="text-xs font-semibold uppercase tracking-wider text-muted">
          Administration / Accounts
        </p>
        <h1 className="text-2xl font-bold text-ink">Manage account</h1>
        <p className="mt-1 text-sm text-muted">
          Username:{" "}
          <span className="font-semibold text-ink">{account.username}</span> ·
          Edit profile details, roles and authorised workspaces.
        </p>
      </div>
      {error && <ErrorState message={error} onRetry={() => void load()} />}
      {notice && (
        <Card
          role="status"
          className="border-emerald-300 bg-emerald-50 text-sm text-emerald-950"
        >
          {notice}
        </Card>
      )}

      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">Profile details</h2>
            <p className="text-xs text-muted">
              Update contact information. Deactivation preserves audit records
              and prevents sign-in.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge
              label={account.account_state}
              tone={account.is_active ? "ok" : "warn"}
            />
            <Button
              type="button"
              variant="secondary"
              disabled={saving}
              onClick={() => void setAccountState()}
            >
              {account.is_active ? (
                <UserX className="mr-1 h-4 w-4" />
              ) : (
                <UserCheck className="mr-1 h-4 w-4" />
              )}
              {account.is_active ? "Deactivate account" : "Restore account"}
            </Button>
          </div>
        </div>
        <form
          onSubmit={saveProfile}
          className="grid grid-cols-1 gap-3 sm:grid-cols-2"
        >
          <FormField id="account-first-name" label="First name" required>
            <input
              id="account-first-name"
              name="first_name"
              defaultValue={account.first_name}
              required
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </FormField>
          <FormField id="account-last-name" label="Last name">
            <input
              id="account-last-name"
              name="last_name"
              defaultValue={account.last_name}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </FormField>
          <FormField id="account-email" label="Email">
            <input
              id="account-email"
              name="email"
              type="email"
              defaultValue={account.email || ""}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </FormField>
          <FormField id="account-phone" label="Phone">
            <input
              id="account-phone"
              name="phone"
              defaultValue={account.phone || ""}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            />
          </FormField>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={saving}>
              {saving ? "Saving…" : "Save profile"}
            </Button>
          </div>
        </form>
      </Card>

      <Card className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">
            Grant new role and dashboard access
          </h2>
          <p className="text-xs text-muted">
            A user needs both a role and a workspace grant to open an authorised
            dashboard.
          </p>
        </div>
        <form
          onSubmit={addAccess}
          className="grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end"
        >
          <FormField id="access-role" label="Role" required>
            <select
              id="access-role"
              value={roleId}
              onChange={(event) => setRoleId(event.target.value)}
              required
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            >
              <option value="">Choose a role</option>
              {unusedRoles.map((role) => (
                <option key={role.id} value={role.id}>
                  {role.code} — {role.name}
                </option>
              ))}
            </select>
          </FormField>
          <FormField
            id="access-workspace"
            label="Authorised dashboard"
            required
          >
            <select
              id="access-workspace"
              value={workspaceId}
              onChange={(event) => setWorkspaceId(event.target.value)}
              required
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
            >
              <option value="">Choose a dashboard</option>
              {availableWorkspaces.map((workspace) => (
                <option key={workspace.id} value={workspace.id}>
                  {workspace.name}
                </option>
              ))}
            </select>
          </FormField>
          <Button type="submit" disabled={saving || !roleId || !workspaceId}>
            <ShieldCheck className="mr-1 h-4 w-4" />
            Grant access
          </Button>
        </form>
      </Card>

      <Card className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">
            Current roles and authorised dashboards
          </h2>
          <p className="text-xs text-muted">
            Removing a role also removes access granted through that role.
          </p>
        </div>
        {access.length === 0 ? (
          <EmptyState
            title="No active access"
            description="Grant a role and dashboard above to allow this account to sign in."
          />
        ) : (
          <div className="space-y-3">
            {access.map(({ assignment, grants }) => {
              const grantedWorkspaceIds = new Set(
                grants
                  .filter((grant) => !grant.revoked_at)
                  .map((grant) => grant.workspace),
              );
              const addableWorkspaces = availableWorkspaces.filter(
                (workspace) => !grantedWorkspaceIds.has(workspace.id),
              );
              return (
                <section
                  key={assignment.id}
                  className="rounded-xl border border-line p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="font-semibold">
                        {assignment.role_code} — {assignment.role_name}
                      </p>
                      <p className="text-xs text-muted">
                        {assignment.department_name
                          ? `Department: ${assignment.department_name}`
                          : "Hospital-wide access"}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={saving}
                      onClick={() => void removeRole(assignment)}
                    >
                      <Trash2 className="mr-1 h-4 w-4" />
                      Remove role
                    </Button>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {grants
                      .filter((grant) => !grant.revoked_at)
                      .map((grant) => (
                        <span
                          key={grant.id}
                          className="inline-flex items-center gap-2 rounded-full border border-line bg-canvas py-1 pl-3 pr-1 text-sm"
                        >
                          {grant.workspace_name}
                          <button
                            type="button"
                            aria-label={`Remove ${grant.workspace_name} access`}
                            disabled={saving}
                            onClick={() =>
                              void removeWorkspace(assignment, grant)
                            }
                            className="rounded-full p-1 text-muted hover:bg-rose-50 hover:text-rose-700"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </span>
                      ))}
                    {grants.filter((grant) => !grant.revoked_at).length ===
                      0 && (
                      <span className="text-sm text-muted">
                        No active dashboard grant
                      </span>
                    )}
                  </div>
                  {addableWorkspaces.length > 0 && (
                    <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
                      <label
                        className="text-sm font-medium"
                        htmlFor={`workspace-${assignment.id}`}
                      >
                        Add dashboard
                      </label>
                      <select
                        id={`workspace-${assignment.id}`}
                        value={workspaceForRole[assignment.id] || ""}
                        onChange={(event) =>
                          setWorkspaceForRole((current) => ({
                            ...current,
                            [assignment.id]: event.target.value,
                          }))
                        }
                        className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
                      >
                        <option value="">Choose a dashboard</option>
                        {addableWorkspaces.map((workspace) => (
                          <option key={workspace.id} value={workspace.id}>
                            {workspace.name}
                          </option>
                        ))}
                      </select>
                      <Button
                        type="button"
                        variant="secondary"
                        disabled={saving || !workspaceForRole[assignment.id]}
                        onClick={() => void addWorkspaceToRole(assignment)}
                      >
                        Add dashboard
                      </Button>
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </Card>
    </main>
  );
}
