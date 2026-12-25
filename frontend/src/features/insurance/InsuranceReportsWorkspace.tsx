import { useEffect, useState } from "react";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { getInsuranceClaimStatusReport, listInsurers, listTpas } from "./api";
import type {
  InsuranceClaimStatusReport,
  InsurerMaster,
  TpaMaster,
} from "./types";

const inputClass = "rounded-md border border-line bg-canvas px-3 py-2 text-sm";

export function InsuranceReportsWorkspace() {
  const [report, setReport] = useState<InsuranceClaimStatusReport | null>(null);
  const [insurers, setInsurers] = useState<InsurerMaster[]>([]);
  const [tpas, setTpas] = useState<TpaMaster[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState({
    insurer_id: "",
    tpa_id: "",
    status: "",
    created_from: "",
    created_to: "",
    policy_valid_to_from: "",
    policy_valid_to_to: "",
  });

  async function load(nextFilters = filters) {
    setLoading(true);
    setError(null);
    try {
      const [data, insurerRows, tpaRows] = await Promise.all([
        getInsuranceClaimStatusReport(nextFilters),
        listInsurers(),
        listTpas(),
      ]);
      setReport(data);
      setInsurers(insurerRows);
      setTpas(tpaRows);
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Insurance report could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // Initial load only; filters are submitted explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (loading && report === null)
    return <LoadingState message="Loading Insurance report…" />;
  if (error && report === null) {
    return <ErrorState message={error} onRetry={() => void load()} />;
  }

  return (
    <div className="space-y-4">
      {error && (
        <p className="text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      <section className="rounded-xl border border-line bg-surface p-4">
        <h2 className="font-semibold">
          Insurance claims and pre-authorization report
        </h2>
        <p className="mt-1 text-sm text-muted">
          Summaries use persisted INS records. They do not represent bank
          receipts or Finance ledger postings.
        </p>
        <form
          className="mt-4 flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void load(filters);
          }}
        >
          <label className="flex flex-col gap-1 text-sm">
            <span>Insurer</span>
            <select
              className={inputClass}
              value={filters.insurer_id}
              onChange={(event) =>
                setFilters({ ...filters, insurer_id: event.target.value })
              }
            >
              <option value="">All insurers</option>
              {insurers.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.insurer_code} · {row.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>TPA</span>
            <select
              className={inputClass}
              value={filters.tpa_id}
              onChange={(event) =>
                setFilters({ ...filters, tpa_id: event.target.value })
              }
            >
              <option value="">All TPAs</option>
              {tpas.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.tpa_code} · {row.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Claim status</span>
            <select
              className={inputClass}
              value={filters.status}
              onChange={(event) =>
                setFilters({ ...filters, status: event.target.value })
              }
            >
              <option value="">All statuses</option>
              {[
                "draft",
                "submitted",
                "under_review",
                "query_raised",
                "approved",
                "rejected",
                "resubmitted",
                "settled",
              ].map((status) => (
                <option key={status} value={status}>
                  {status.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Created from</span>
            <input
              className={inputClass}
              type="date"
              value={filters.created_from}
              onChange={(event) =>
                setFilters({ ...filters, created_from: event.target.value })
              }
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Created to</span>
            <input
              className={inputClass}
              type="date"
              value={filters.created_to}
              onChange={(event) =>
                setFilters({ ...filters, created_to: event.target.value })
              }
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Policy expires from</span>
            <input
              className={inputClass}
              type="date"
              value={filters.policy_valid_to_from}
              onChange={(event) =>
                setFilters({
                  ...filters,
                  policy_valid_to_from: event.target.value,
                })
              }
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span>Policy expires to</span>
            <input
              className={inputClass}
              type="date"
              value={filters.policy_valid_to_to}
              onChange={(event) =>
                setFilters({
                  ...filters,
                  policy_valid_to_to: event.target.value,
                })
              }
            />
          </label>
          <Button type="submit" disabled={loading}>
            Apply filters
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={loading}
            onClick={() => void load()}
          >
            Refresh
          </Button>
        </form>
      </section>
      {report && (
        <>
          <section className="rounded-xl border border-line bg-surface p-4">
            <h3 className="font-semibold">
              Claim status summary · {report.claim_count} claims
            </h3>
            {report.claims_by_status.length === 0 ? (
              <p className="mt-3 text-sm text-muted">
                No claims match these filters.
              </p>
            ) : (
              <ReportTable rows={report.claims_by_status} />
            )}
          </section>
          <section className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-line bg-surface p-4">
              <h3 className="font-semibold">By insurer</h3>
              {report.claims_by_insurer.length ? (
                <ReportTable rows={report.claims_by_insurer} />
              ) : (
                <p className="mt-3 text-sm text-muted">
                  No insurer claim rows.
                </p>
              )}
            </div>
            <div className="rounded-xl border border-line bg-surface p-4">
              <h3 className="font-semibold">By TPA</h3>
              {report.claims_by_tpa.length ? (
                <ReportTable rows={report.claims_by_tpa} />
              ) : (
                <p className="mt-3 text-sm text-muted">No TPA claim rows.</p>
              )}
            </div>
          </section>
          <section className="rounded-xl border border-line bg-surface p-4">
            <h3 className="font-semibold">Pre-authorization status</h3>
            {report.preauthorizations_by_status.length ? (
              <ul className="mt-2 flex flex-wrap gap-4 text-sm">
                {report.preauthorizations_by_status.map((row) => (
                  <li key={row.status}>
                    {row.status.replaceAll("_", " ")}: {row.count}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-muted">
                No pre-authorizations match these filters.
              </p>
            )}
          </section>
          <section className="rounded-xl border border-line bg-surface p-4">
            <h3 className="font-semibold">Eligibility verification history</h3>
            {report.eligibility_checks_by_status.length ? (
              <ul className="mt-2 flex flex-wrap gap-4 text-sm">
                {report.eligibility_checks_by_status.map((row) => (
                  <li key={row.status}>
                    {row.status.replaceAll("_", " ")}: {row.count}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-muted">
                No eligibility checks match these filters.
              </p>
            )}
          </section>
          <section className="rounded-xl border border-line bg-surface p-4">
            <h3 className="font-semibold">Policy expiry report</h3>
            {report.policy_expiry_range_required ? (
              <p className="mt-2 text-sm text-muted">
                Set both policy expiry dates above to load a bounded expiry
                report.
              </p>
            ) : report.policy_expiries.length === 0 ? (
              <p className="mt-2 text-sm text-muted">
                No policies expire in this date range.
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b border-line">
                      <th className="p-2">Policy record</th>
                      <th className="p-2">Policy number</th>
                      <th className="p-2">Patient</th>
                      <th className="p-2">Insurer</th>
                      <th className="p-2">Expires</th>
                      <th className="p-2">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.policy_expiries.map((row) => (
                      <tr
                        className="border-b border-line"
                        key={row.policy_record_number}
                      >
                        <td className="p-2">{row.policy_record_number}</td>
                        <td className="p-2">{row.policy_number}</td>
                        <td className="p-2">{row.patient_uhid}</td>
                        <td className="p-2">{row.insurer_code}</td>
                        <td className="p-2">{row.valid_to}</td>
                        <td className="p-2">{row.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <p className="text-xs text-muted">{report.amount_basis}</p>
        </>
      )}
    </div>
  );
}

function ReportTable({
  rows,
}: {
  rows: InsuranceClaimStatusReport["claims_by_status"];
}) {
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[620px] text-left text-sm">
        <thead>
          <tr className="border-b border-line">
            <th className="p-2">Status / group</th>
            <th className="p-2">Count</th>
            <th className="p-2">Claimed</th>
            <th className="p-2">Approved</th>
            <th className="p-2">Settled</th>
            <th className="p-2">Receivable field</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr className="border-b border-line" key={row.key}>
              <td className="p-2">{row.name.replaceAll("_", " ")}</td>
              <td className="p-2">{row.count}</td>
              <td className="p-2">₹{row.claimed_amount}</td>
              <td className="p-2">₹{row.approved_amount}</td>
              <td className="p-2">₹{row.settled_amount}</td>
              <td className="p-2">₹{row.receivable_amount}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
