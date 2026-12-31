import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import type { IamRoleCatalogItem } from "./api";

type Binding = { permission: string; module: string; resource: string; action: string; scope: string; enabled: boolean; delegable: boolean };
const bindingKey = (b: Binding) => b.permission + ":" + b.scope;
const bindingLabel = (b: Binding) => b.module + " · " + b.resource + " · " + b.action + " · " + b.scope;

export function RolePolicyPanel({ roles, roleId, embedded = false }: {
  roles: IamRoleCatalogItem[]; roleId?: string; embedded?: boolean;
}) {
  const { user, activeWorkspace } = useAuth();
  const allowed = !!user?.effective_permissions?.some(p => p.module_code === "FR-IAM" && p.resource_code === "roles" && p.action === "configure");
  const canView = allowed || !!user?.effective_permissions?.some(p => p.module_code === "FR-IAM" && p.resource_code === "roles" && p.action === "view");
  const [selectedRole, setRole] = useState("");
  const role = roleId ?? selectedRole;
  const roleRef = useRef(role);
  roleRef.current = role;
  const [bindings, setBindings] = useState<Binding[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [action, setAction] = useState<"enable" | "disable">("enable");
  const [search, setSearch] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const ownRole = !!role && roles.find(r => r.id === role)?.code === activeWorkspace?.role_code;

  async function load(id: string) {
    setBindings([]);
    if (!id) return;
    setLoading(true);
    try {
      const r = await apiRequest<{bindings: Binding[]}>("/auth/role-policy/?role=" + encodeURIComponent(id));
      if (roleRef.current === id) setBindings(r.data.bindings);
    } catch (e) { if (roleRef.current === id) setError(extractApiErrorMessage(e)); }
    finally { if (roleRef.current === id) setLoading(false); }
  }
  useEffect(() => {
    setSelected([]); setSearch(""); setError(""); setNotice(""); setReason("");
    if (canView) void load(role);
  }, [role, canView]);

  async function change(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!allowed || ownRole || !reason.trim() || busy) return;
    const targets = bindings.filter(b => b.delegable && selected.includes(bindingKey(b)) && b.enabled !== (action === "enable"));
    if (!targets.length) return;
    setBusy(true); setError(""); setNotice("");
    const failed: string[] = [];
    let failureMessage = "";
    for (const b of targets) {
      try {
        await apiRequest("/auth/role-policy/", {method: "PUT", body: JSON.stringify({
          role, permission: b.permission, scope: b.scope, enabled: action === "enable", reason: reason.trim(),
        })});
      } catch (err) {
        failed.push(bindingKey(b));
        failureMessage = extractApiErrorMessage(err);
      }
    }
    if (roleRef.current === role) {
      await load(role);
      setSelected(failed);
      setNotice((targets.length - failed.length) + " of " + targets.length + " permissions updated.");
      if (failed.length) setError(failureMessage);
      else setReason("");
    }
    setBusy(false);
  }
  const visible = bindings.filter(b => bindingLabel(b).toLowerCase().includes(search.toLowerCase().trim()));
  const selectable = visible.filter(b => b.delegable);
  const pending = bindings.filter(b => b.delegable && selected.includes(bindingKey(b)) && b.enabled !== (action === "enable")).length;
  const content = <>
    {!embedded && <h2 className="text-lg font-semibold">Hospital role permissions</h2>}
    <p className="text-sm text-muted">Permissions apply to everyone with this role at the hospital.</p>
    {!allowed && <p className="text-sm text-muted">Read-only access. Role configuration permission is required to make changes.</p>}
    {allowed && <p className="text-sm text-muted">Changes require recent MFA. <Link to="/account/security" className="text-primary underline">Account security</Link></p>}
    {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    {notice && <p role="status" className="text-sm text-muted">{notice}</p>}
    {canView && <>
      {!embedded && <label>Role<select className="block w-full rounded-lg border border-line bg-canvas p-2" value={role} onChange={e => setRole(e.target.value)}>
        <option value="">Select a role</option>{roles.filter(r => r.is_active).map(r => <option key={r.id} value={r.id}>{r.code} · {r.name}</option>)}</select></label>}
      {embedded && role && <p className="text-sm text-muted">Selected role · {roles.find(r => r.id === role)?.name ?? "Unavailable"}</p>}
      {ownRole && <p className="text-sm text-muted">Your active role is protected from changes.</p>}
      {loading && <p className="text-sm text-muted">Loading permissions…</p>}
      {!loading && role && !bindings.length && !error && <p className="text-sm text-muted">No permissions available for this role.</p>}
      {bindings.length > 0 && allowed && !ownRole && <form onSubmit={change} className="space-y-3">
        <details className="account-permission-picker">
          <summary>Permissions · {selected.length} selected</summary>
          <div className="account-permission-picker-body">
            <label>Search permissions<input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Module, resource or action" /></label>
            <div className="account-picker-actions">
              <button type="button" onClick={() => setSelected(old => [...new Set([...old, ...selectable.map(bindingKey)])])}>Select visible</button>
              <button type="button" onClick={() => setSelected([])}>Clear selection</button>
            </div>
            <div className="account-permission-options">
              {visible.length ? visible.map(b => <label key={bindingKey(b)} className="account-permission-option">
                <input type="checkbox" disabled={!b.delegable || busy} checked={selected.includes(bindingKey(b))}
                  onChange={() => setSelected(old => old.includes(bindingKey(b)) ? old.filter(k => k !== bindingKey(b)) : [...old, bindingKey(b)])} />
                <span>{bindingLabel(b)}</span><small>{b.enabled ? "Enabled" : "Disabled"}</small>
              </label>) : <p className="text-sm text-muted">No matching permissions.</p>}
            </div>
          </div>
        </details>
        <label>Action<select value={action} onChange={e => setAction(e.target.value as "enable" | "disable")} className="block w-full rounded-lg border border-line bg-canvas p-2">
          <option value="enable">Enable selected permissions</option><option value="disable">Disable selected permissions</option></select></label>
        <label>Reason<input required value={reason} onChange={e => setReason(e.target.value)} className="block w-full rounded-lg border border-line bg-canvas p-2" /></label>
        <Button disabled={busy || !pending || !reason.trim()}>{busy ? "Applying…" : "Apply to selected permissions"}</Button>
      </form>}
      {bindings.length > 0 && (!allowed || ownRole) && <details className="account-permission-picker">
        <summary>View permission status</summary><div className="account-permission-options">
          {bindings.map(b => <div key={bindingKey(b)} className="account-permission-option"><span>{bindingLabel(b)}</span><small>{b.enabled ? "Enabled" : "Disabled"}</small></div>)}
        </div>
      </details>}
    </>}
  </>;
  if (embedded) return <details className="account-role-disclosure">
    <summary><span>Role permission settings</span><small>Hospital-wide role policy</small></summary>
    <div className="account-role-settings space-y-3">{content}</div>
  </details>;
  return <Card className="space-y-4 p-5">{content}</Card>;
}
