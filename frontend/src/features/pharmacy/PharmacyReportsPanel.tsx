import { useCallback, useEffect, useState } from "react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  extractRxApiError,
  getPharmacyStockReportApi,
  type PharmacyStockReport,
} from "@/features/prescriptions/api";

export function PharmacyReportsPanel() {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [committedFrom, setCommittedFrom] = useState("");
  const [committedTo, setCommittedTo] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<PharmacyStockReport | null>(null);

  const loadReport = useCallback(async (fromDate: string, toDate: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await getPharmacyStockReportApi({
        date_from: fromDate || undefined,
        date_to: toDate || undefined,
      });
      setReport(res);
    } catch (err) {
      setError(extractRxApiError(err, "Could not load pharmacy operational report."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadReport("", "");
  }, [loadReport]);

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-ink">Pharmacy Prescribing & Stock Report</h3>
            <p className="text-xs text-muted">
              Live data from <code>/api/v1/reports/pharmacy-stock/</code>. Reports prescription and catalog counts separately from stock/dispense snapshots; financial sales revenue is not fabricated here.
            </p>
          </div>
          <Button type="button" variant="secondary" onClick={() => void loadReport(committedFrom, committedTo)}>
            Refresh report
          </Button>
        </div>

        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (dateFrom && dateTo && dateFrom > dateTo) {
              setError("From date must be on or before To date.");
              return;
            }
            setCommittedFrom(dateFrom);
            setCommittedTo(dateTo);
            void loadReport(dateFrom, dateTo);
          }}
        >
          <label className="text-xs font-medium text-ink">
            From date
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="mt-1 block rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            To date
            <input
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="mt-1 block rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
            />
          </label>
          <Button type="submit" variant="secondary">
            Apply period
          </Button>
        </form>
      </Card>

      {error && <ErrorState message={error} onRetry={() => void loadReport(committedFrom, committedTo)} />}
      {loading && <LoadingState message="Loading pharmacy report..." />}

      {!loading && !error && report && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Card className="space-y-1">
              <p className="text-xs text-muted">Active Formulary SKUs</p>
              <p className="text-xl font-bold text-ink">{report.medicine_catalog.active_medicines}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Finalized Rx (Period)</p>
              <p className="text-xl font-bold text-ink">{report.prescription_metrics.finalized_prescriptions_in_period}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Finalized Rx Lines</p>
              <p className="text-xl font-bold text-ink">{report.prescription_metrics.finalized_line_items_in_period}</p>
            </Card>
            <Card className="space-y-1">
              <p className="text-xs text-muted">Dispensed Rx Count</p>
              <p className="text-xl font-bold text-ink">
                {report.stock_and_dispensing_metrics.dispensed_prescriptions_count ?? "Unavailable"}
              </p>
            </Card>
          </div>

          <Card className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-semibold text-ink">
                Period: {report.date_from} to {report.date_to}
              </h4>
              <StatusBadge
                label={`Source: ${report.source_status}`}
                tone={report.source_status === "complete" ? "ok" : "warn"}
              />
            </div>
            <p className="text-xs text-muted">{report.stock_and_dispensing_metrics.note}</p>
            {report.stock_and_dispensing_metrics.unavailable_sources.length > 0 && (
              <ul className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                {report.stock_and_dispensing_metrics.unavailable_sources.map((src) => (
                  <li key={`${src.module_code}-${src.reason}`}>
                    <strong>{src.module_code}:</strong> {src.reason}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="space-y-2">
            <h4 className="text-sm font-semibold text-ink">Top Prescribed Medicines in Period</h4>
            {report.prescription_metrics.top_prescribed_medicines.length === 0 ? (
              <p className="text-sm text-muted">No finalized prescription lines recorded in this period.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-line text-xs uppercase text-muted">
                    <tr>
                      <th className="px-2 py-2">Code</th>
                      <th className="px-2 py-2">Medicine</th>
                      <th className="px-2 py-2">Rx Lines</th>
                      <th className="px-2 py-2">Prescribed Qty</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {report.prescription_metrics.top_prescribed_medicines.map((row) => (
                      <tr key={row.medicine_code}>
                        <td className="px-2 py-2 font-mono text-xs">{row.medicine_code}</td>
                        <td className="px-2 py-2">{row.medicine_name}</td>
                        <td className="px-2 py-2 font-mono text-xs">{row.prescription_line_count}</td>
                        <td className="px-2 py-2 font-mono text-xs">{row.total_quantity_prescribed}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
