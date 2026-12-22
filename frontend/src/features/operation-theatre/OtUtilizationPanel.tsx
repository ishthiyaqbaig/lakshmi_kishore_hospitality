import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { extractOtErrorMessage, fetchOtUtilizationReport } from "./api";
import type { OtHistoryCoverageStatus, OtRoomRecord, OtUtilizationReport } from "./types";

function coverageTone(status?: OtHistoryCoverageStatus): "ok" | "warn" | "neutral" {
  if (status === "complete") return "ok";
  if (status === "partial") return "warn";
  return "neutral";
}

export function OtUtilizationPanel({
  canView,
  rooms,
}: {
  canView: boolean;
  rooms: OtRoomRecord[];
}) {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [roomId, setRoomId] = useState("");
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState("");
  const [error, setError] = useState("");
  const [report, setReport] = useState<OtUtilizationReport | null>(null);

  const loadReport = useCallback(async () => {
    if (!canView) return;
    if (dateFrom && dateTo && dateTo < dateFrom) {
      setValidationError("End date must be on or after start date.");
      return;
    }
    setValidationError("");
    setLoading(true);
    setError("");
    try {
      const data = await fetchOtUtilizationReport({
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        ot_room_id: roomId || undefined,
      });
      setReport(data);
    } catch (err) {
      setError(extractOtErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [canView, dateFrom, dateTo, roomId]);

  useEffect(() => {
    void loadReport();
  }, [loadReport]);

  function handleFilterSubmit(e: FormEvent) {
    e.preventDefault();
    void loadReport();
  }

  if (!canView) {
    return (
      <EmptyState
        title="Utilization report restricted"
        description="Your active FR-OT grant does not include surgery utilization visibility."
      />
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div>
          <h3 className="text-lg font-semibold">OT Utilization Report</h3>
          <p className="text-sm text-muted">
            Hospital-scoped utilization derived strictly from persisted surgery schedules and recorded intraoperative timestamps.
          </p>
        </div>

        <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 lg:items-end" onSubmit={handleFilterSubmit}>
          <label className="text-sm">
            Date from
            <input
              aria-label="Utilization date from"
              type="date"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </label>
          <label className="text-sm">
            Date to
            <input
              aria-label="Utilization date to"
              type="date"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </label>
          <label className="text-sm">
            OT room filter
            <select
              aria-label="Utilization OT room filter"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={roomId}
              onChange={(e) => setRoomId(e.target.value)}
            >
              <option value="">All authorized OT rooms</option>
              {rooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.room_code} · {r.name}
                </option>
              ))}
            </select>
          </label>
          <Button type="submit" disabled={loading}>
            {loading ? "Loading report…" : "Run report"}
          </Button>
        </form>

        {validationError && (
          <p role="alert" className="text-sm text-red-700">
            {validationError}
          </p>
        )}
      </Card>

      {loading && <LoadingState message="Calculating OT utilization metrics…" />}
      {error && <ErrorState message={error} onRetry={() => void loadReport()} />}

      {!loading && !error && report && (
        <>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <Card className="p-4">
              <p className="text-xs text-muted">Total Surgeries</p>
              <p className="mt-1 text-2xl font-bold">{report.summary.total_surgeries}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">Completed</p>
              <p className="mt-1 text-2xl font-bold">{report.summary.completed_count}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">Cancelled</p>
              <p className="mt-1 text-2xl font-bold">{report.summary.cancelled_count}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">Scheduled Mins</p>
              <p className="mt-1 text-2xl font-bold">{report.summary.total_scheduled_minutes}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">Actual Theatre Mins</p>
              <p className="mt-1 text-2xl font-bold">{report.summary.total_actual_theatre_minutes}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">Utilization %</p>
              <p className="mt-1 text-2xl font-bold">
                {report.summary.utilization_rate_percent !== null
                  ? `${report.summary.utilization_rate_percent}%`
                  : "—"}
              </p>
            </Card>
          </div>

          {report.summary.history_coverage_status && (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <Card className="p-4">
                <p className="text-xs text-muted">Verified Occupied Mins</p>
                <p className="mt-1 text-xl font-bold">
                  {report.summary.total_verified_occupied_minutes ?? 0}
                </p>
              </Card>
              <Card className="p-4">
                <p className="text-xs text-muted">Verified Available Mins</p>
                <p className="mt-1 text-xl font-bold">
                  {report.summary.total_verified_available_minutes ?? 0}
                </p>
              </Card>
              <Card className="p-4">
                <p className="text-xs text-muted">Unrecorded Mins</p>
                <p className="mt-1 text-xl font-bold">
                  {report.summary.total_unrecorded_minutes ?? 0}
                </p>
              </Card>
              <Card className="p-4">
                <p className="text-xs text-muted">Historical Room Util %</p>
                <p className="mt-1 text-xl font-bold">
                  {report.summary.history_utilization_rate_percent != null
                    ? `${report.summary.history_utilization_rate_percent}%`
                    : "—"}
                </p>
              </Card>
              <Card className="p-4">
                <p className="text-xs text-muted">History Coverage</p>
                <div className="mt-2">
                  <StatusBadge
                    label={report.summary.history_coverage_status}
                    tone={coverageTone(report.summary.history_coverage_status)}
                  />
                </div>
              </Card>
            </div>
          )}

          {report.rooms.length === 0 ? (
            <EmptyState
              title="No room utilization rows"
              description="No authorized OT rooms or surgery records matched the selected range."
            />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Room</th>
                      <th className="p-2">Status</th>
                      <th className="p-2">Total</th>
                      <th className="p-2">Completed</th>
                      <th className="p-2">Cancelled</th>
                      <th className="p-2">Scheduled Mins</th>
                      <th className="p-2">Actual Mins</th>
                      <th className="p-2">Utilization</th>
                      <th className="p-2">Verified Occ / Avail</th>
                      <th className="p-2">Unrecorded Mins</th>
                      <th className="p-2">History Coverage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.rooms.map((row) => (
                      <tr key={row.ot_room_id} className="border-b border-line/70">
                        <td className="p-2">
                          <span className="font-mono font-semibold">{row.room_code}</span> · {row.name}
                        </td>
                        <td className="p-2">{row.current_status}</td>
                        <td className="p-2">{row.total_surgeries}</td>
                        <td className="p-2">{row.completed_count}</td>
                        <td className="p-2">{row.cancelled_count}</td>
                        <td className="p-2">{row.scheduled_minutes}</td>
                        <td className="p-2">{row.actual_theatre_minutes}</td>
                        <td className="p-2">
                          {row.utilization_rate_percent !== null
                            ? `${row.utilization_rate_percent}%`
                            : "—"}
                        </td>
                        <td className="p-2 text-xs">
                          {row.verified_occupied_minutes ?? 0} / {row.verified_available_minutes ?? 0}
                        </td>
                        <td className="p-2 text-xs">{row.unrecorded_minutes ?? 0}</td>
                        <td className="p-2">
                          <StatusBadge
                            label={row.history_coverage_status ?? "unavailable"}
                            tone={coverageTone(row.history_coverage_status)}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="rounded-lg border border-line bg-canvas p-3 text-xs text-muted space-y-1">
                <p>{report.metrics_basis.scheduled_minutes}</p>
                <p>{report.metrics_basis.actual_theatre_minutes}</p>
                <p>{report.metrics_basis.room_status_history_note}</p>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
