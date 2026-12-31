import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { apiRequest } from "@/lib/api/client";
import { useAuth, extractApiErrorMessage } from "@/features/iam/authContextHelpers";

type AuditRow = {
  id: string;
  event_time: string;
  actor_username?: string | null;
  actor_role_code?: string;
  module_code: string;
  action: string;
  resource_type: string;
  outcome: string;
  reason?: string;
  request_id?: string | null;
  after_snapshot?: Record<string, unknown> | null;
};

const PRESETS = [
  { key: "", label: "All activity" },
  { key: "login", label: "Login history" },
  { key: "clinical", label: "Clinical access" },
  { key: "financial", label: "Financial" },
  { key: "permissions", label: "Permissions" },
  { key: "exports", label: "Data exports" },
  { key: "system_failures", label: "System errors" },
] as const;

export function SystemAuditPanel() {
  const { user } = useAuth();
  const canViewAudit = !!user?.effective_permissions?.some(
    (p) => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "view"
  );
  const canExportAudit = !!user?.effective_permissions?.some(
    (p) => p.module_code === "FR-SYS" && p.resource_code === "audit" && p.action === "export"
  );

  const [preset, setPreset] = useState<string>("");
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadEvents = useCallback(async () => {
    if (!canViewAudit) return;
    setLoading(true);
    setError("");
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: "15" });
      if (preset && preset !== "system_failures") qs.set("preset", preset);
      if (search.trim()) qs.set("search", search.trim());
      if (dateFrom) qs.set("date_from", dateFrom);
      if (dateTo) qs.set("date_to", dateTo);
      const endpoint = preset === "system_failures" ? `/audit/errors/?${qs}` : `/audit/events/?${qs}`;
      const res = await apiRequest<AuditRow[]>(endpoint);
      setRows(res.data);
      const meta = res.meta as { pagination?: { total_pages?: number } } | undefined;
      setTotalPages(Number(meta?.pagination?.total_pages ?? 1));
    } catch (e) {
      setError(extractApiErrorMessage(e));
    } finally {
      setLoading(false);
    }
  }, [canViewAudit, preset, search, dateFrom, dateTo, page]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  function onFilterSubmit(e: FormEvent) {
    e.preventDefault();
    setPage(1);
    void loadEvents();
  }

  function exportCsv() {
    const qs = new URLSearchParams();
    if (preset) qs.set("preset", preset);
    if (search.trim()) qs.set("search", search.trim());
    if (dateFrom) qs.set("date_from", dateFrom);
    if (dateTo) qs.set("date_to", dateTo);
    window.open(`/api/v1/audit/events/export/?${qs.toString()}`, "_blank", "noopener");
  }

  if (!canViewAudit) {
    return null;
  }

  return (
    <Card className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldAlert size={18} />
          <h2 className="font-semibold">Audit trail &amp; system error logs</h2>
        </div>
        <div className="flex gap-2">
          {canExportAudit && (
            <Button variant="secondary" onClick={exportCsv}>
              Export CSV
            </Button>
          )}
          <Button variant="secondary" onClick={() => void loadEvents()}>
            Refresh
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Audit trail presets">
        {PRESETS.map((p) => (
          <Button
            key={p.key || "all"}
            variant={preset === p.key ? "default" : "secondary"}
            onClick={() => {
              setPreset(p.key);
              setPage(1);
            }}
          >
            {p.label}
          </Button>
        ))}
      </div>

      <form onSubmit={onFilterSubmit} className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          Search
          <input
            className="block border p-2"
            placeholder="Action, actor, resource"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <label className="text-sm">
          From
          <input
            type="date"
            className="block border p-2"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
        </label>
        <label className="text-sm">
          To
          <input
            type="date"
            className="block border p-2"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
        </label>
        <Button type="submit" disabled={loading}>
          Apply
        </Button>
      </form>

      {error && <p role="alert">{error}</p>}

      {loading ? (
        <p className="text-muted">Loading audit records…</p>
      ) : rows.length ? (
        <div className="space-y-2">
          {rows.map((r) => (
            <div key={r.id} className="rounded border border-line p-3 text-sm">
              <div className="flex flex-wrap justify-between gap-2">
                <strong>
                  {r.module_code} · {r.action} ({r.outcome})
                </strong>
                <span className="text-muted">{new Date(r.event_time).toLocaleString()}</span>
              </div>
              <p className="text-muted">
                Resource: {r.resource_type} · Actor: {r.actor_username || r.actor_role_code || "system"}
                {r.reason ? ` · Reason: ${r.reason}` : ""}
              </p>
            </div>
          ))}
          <div className="flex items-center justify-between pt-2 text-sm">
            <span>
              Page {page} of {totalPages}
            </span>
            <div className="flex gap-2">
              <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                Previous
              </Button>
              <Button
                variant="secondary"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <p className="text-muted">No matching audit or error records found.</p>
      )}
    </Card>
  );
}
