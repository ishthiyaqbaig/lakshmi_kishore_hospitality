import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { extractMatErrorMessage, fetchMatDashboard } from "./api";
import type { MaternityDashboardSummary } from "./types";

export function MaternityOverviewPanel({
  canView,
  canViewNewborns,
  onSelectTab,
}: {
  canView: boolean;
  canViewNewborns: boolean;
  onSelectTab: (tab: "episodes" | "newborns" | "postnatal" | "blood" | "billing") => void;
}) {
  const [summary, setSummary] = useState<MaternityDashboardSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadSummary = useCallback(async () => {
    if (!canView) return;
    setLoading(true);
    setError("");
    try {
      setSummary(await fetchMatDashboard());
    } catch (err) {
      setSummary(null);
      setError(extractMatErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [canView]);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  if (!canView) {
    return (
      <EmptyState
        title="Maternity overview restricted"
        description="Your active FR-MAT grant does not include admission view permission."
      />
    );
  }

  if (loading) {
    return <LoadingState message="Loading Maternity & Newborn overview metrics…" />;
  }

  if (error) {
    return <ErrorState message={error} onRetry={() => void loadSummary()} />;
  }

  if (!summary) {
    return (
      <EmptyState
        title="Overview metrics unavailable"
        description="No persisted maternity summary data was returned."
      />
    );
  }

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold">Maternity &amp; Newborn Operational Census</h3>
          <p className="text-sm text-muted">
            Hospital- &amp; department-scoped live census computed strictly from persisted FR-MAT records.
          </p>
        </div>
        <Button type="button" variant="secondary" onClick={() => void loadSummary()}>
          Refresh overview
        </Button>
      </Card>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <p className="text-xs text-muted">Active Episodes</p>
          <p className="mt-1 text-2xl font-bold">{summary.active_episodes_count}</p>
          <p className="mt-1 text-xs text-muted">
            Antenatal: {summary.antenatal_admitted_count} · In Labour: {summary.in_labour_count} · Postnatal: {summary.delivered_postnatal_count}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs text-muted">High-Risk / Critical Active</p>
          <p className="mt-1 text-2xl font-bold text-amber-800">{summary.high_risk_active_count}</p>
          <p className="mt-1 text-xs text-muted">Discharged total: {summary.discharged_count}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs text-muted">Registered Newborns</p>
          <p className="mt-1 text-2xl font-bold">
            {canViewNewborns && summary.total_newborns_count !== null
              ? summary.total_newborns_count
              : "Restricted"}
          </p>
          {canViewNewborns && summary.total_newborns_count !== null && (
            <p className="mt-1 text-xs text-muted">
              Rooming-in: {summary.rooming_in_newborns_count ?? 0} · NICU: {summary.nicu_admitted_newborns_count ?? 0}
            </p>
          )}
        </Card>
        <Card className="p-4">
          <p className="text-xs text-muted">Postnatal Escalations / Blood Requests</p>
          <p className="mt-1 text-2xl font-bold">
            {summary.postnatal_escalations_count} / {summary.blood_requests_count}
          </p>
          <p className="mt-1 text-xs text-muted">Flagged escalations · Linked BBK requests</p>
        </Card>
      </div>

      {!summary.bbk_fulfillment_available && (
        <div
          role="status"
          className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950"
        >
          <strong>Blood Bank fulfillment policy gate:</strong> Obstetric blood requests link into FR-BBK intake (`pending_review`), while cross-match and blood-unit issue remain fail-closed (`424 BBK_FULFILLMENT_UNAVAILABLE`) pending clinical transfusion governance approval.
        </div>
      )}

      <Card className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => onSelectTab("episodes")}>
          Open Maternity Episodes
        </Button>
        {canViewNewborns && (
          <Button type="button" variant="secondary" onClick={() => onSelectTab("newborns")}>
            Open Newborn Register
          </Button>
        )}
        <Button type="button" variant="secondary" onClick={() => onSelectTab("postnatal")}>
          Open Postnatal Checkups
        </Button>
        <Button type="button" variant="secondary" onClick={() => onSelectTab("blood")}>
          Open Blood Requests
        </Button>
        <Button type="button" variant="secondary" onClick={() => onSelectTab("billing")}>
          Open Billing Traces
        </Button>
      </Card>
    </div>
  );
}
