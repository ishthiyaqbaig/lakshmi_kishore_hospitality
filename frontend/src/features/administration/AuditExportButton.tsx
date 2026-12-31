import { useState } from "react";
import { apiUrl } from "@/lib/api/client";
import { useAuth } from "@/features/iam/authContextHelpers";
import { Button } from "@/components/ui/button";
export function AuditExportButton({ preset, search, module, outcome, actor, from, to }: {preset: string; search: string; module: string; outcome: string; actor: string; from: string; to: string}) {
  const { user } = useAuth();
  const allowed = !!user?.effective_permissions?.some(p => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "export");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function download() {
    setBusy(true); setError("");
    try {
      const q = new URLSearchParams({preset, search, module_code: module, outcome, actor, date_from: from, date_to: to});
      const response = await fetch(apiUrl("/audit/events/export/?" + q), {credentials: "include"});
      if (!response.ok) throw new Error("Audit export rejected. Check permissions or narrow the filters.");
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement("a"); a.href = url; a.download = "audit-events.csv"; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { setError(e instanceof Error ? e.message : "Export failed."); } finally { setBusy(false); }
  }
  if (!allowed) return null;
  return <><Button type="button" variant="secondary" disabled={busy} onClick={() => void download()}>Export CSV</Button>
    {error && <span role="alert">{error}</span>}</>;
}
