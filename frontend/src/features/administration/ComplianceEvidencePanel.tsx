import { useCallback, useEffect, useState, type FormEvent } from "react";
import { FileCheck2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";

type EvidenceRow = {
  id: string;
  evidence_number: string;
  title: string;
  category: string;
  source_module: string;
  source_reference: string;
  status: string;
  retention_policy_code: string;
  retention_days: number | null;
  created_at: string;
};

export function ComplianceEvidencePanel() {
  const { user } = useAuth();
  const canView = !!user?.effective_permissions?.some(
    (p) => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "view"
  );
  const canConfigure = !!user?.effective_permissions?.some(
    (p) => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "configure"
  );
  const canExport = !!user?.effective_permissions?.some(
    (p) => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "export"
  );

  const [rows, setRows] = useState<EvidenceRow[]>([]);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("security");
  const [sourceRef, setSourceRef] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!canView) return;
    setError("");
    try {
      const res = await apiRequest<EvidenceRow[]>("/audit/compliance-evidence/");
      setRows(res.data);
    } catch (e) {
      setError(extractApiErrorMessage(e));
    }
  }, [canView]);

  useEffect(() => {
    void load();
  }, [load]);

  async function register(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest("/audit/compliance-evidence/", {
        method: "POST",
        body: JSON.stringify({ title, category, source_reference: sourceRef }),
      });
      setTitle("");
      setSourceRef("");
      await load();
    } catch (err) {
      setError(extractApiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!canView) return null;

  return (
    <Card className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileCheck2 size={18} />
          <h2 className="font-semibold">Security &amp; compliance evidence register (GOV-022)</h2>
        </div>
        {canExport && (
          <Button
            variant="secondary"
            onClick={() => window.open("/api/v1/audit/compliance-evidence/export/", "_blank", "noopener")}
          >
            Export CSV
          </Button>
        )}
      </div>
      <p className="text-sm text-muted">
        Retention disposal remains inactive until hospital retention policy is approved.
      </p>
      {error && <p role="alert">{error}</p>}
      {canConfigure && (
        <form onSubmit={register} className="flex flex-wrap items-end gap-3">
          <label className="text-sm">
            Evidence title
            <input
              className="block border p-2"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="text-sm">
            Category
            <select
              className="block border p-2"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="security">Security</option>
              <option value="privacy">Privacy</option>
              <option value="clinical_governance">Clinical governance</option>
              <option value="financial_audit">Financial audit</option>
              <option value="backup_retention">Backup retention</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label className="text-sm">
            Source reference
            <input
              className="block border p-2"
              value={sourceRef}
              onChange={(e) => setSourceRef(e.target.value)}
            />
          </label>
          <Button type="submit" disabled={busy}>
            Register evidence
          </Button>
        </form>
      )}
      {rows.length ? (
        <div className="space-y-2">
          {rows.map((r) => (
            <div key={r.id} className="rounded border border-line p-3 text-sm">
              <strong>
                {r.evidence_number} · {r.title}
              </strong>
              <p className="text-muted">
                Category: {r.category} · Status: {r.status} · Source: {r.source_module}
                {r.source_reference ? ` (${r.source_reference})` : ""}
              </p>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-muted">No compliance evidence records registered.</p>
      )}
    </Card>
  );
}
