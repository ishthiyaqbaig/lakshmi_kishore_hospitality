import { useEffect, useState } from "react";
import { listIamPermissions, type IamPermissionCatalogItem } from "./api";
import { extractApiErrorMessage } from "@/features/iam/authContextHelpers";
export function PermissionCatalogPanel() {
  const [rows, setRows] = useState<IamPermissionCatalogItem[]>([]);
  const [error, setError] = useState("");
  useEffect(() => { void listIamPermissions().then(setRows).catch(e => setError(extractApiErrorMessage(e))); }, []);
  return <details className="account-permission-catalog"><summary>Permission catalogue</summary><div className="space-y-2">
    {error && <p role="alert">{error}</p>}
    {rows.length ? <ul className="max-h-64 overflow-auto">{rows.map(r => <li className="border-b border-line p-2" key={r.id}>
      {r.module_code} · {r.resource_code} · {r.action}</li>)}</ul> : <p className="text-muted">No permissions available.</p>}
  </div></details>;
}
