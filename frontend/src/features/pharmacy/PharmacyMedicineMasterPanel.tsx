import { useCallback, useEffect, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { extractRxApiError, listMedicinesApi } from "@/features/prescriptions/api";
import type { MedicineRecord } from "@/features/prescriptions/types";

const DOSAGE_FORMS = [
  "",
  "tablet",
  "capsule",
  "syrup",
  "suspension",
  "injection",
  "inhaler",
  "drops",
  "ointment",
  "powder",
  "solution",
];

const ROUTES = ["", "oral", "iv", "im", "sc", "topical", "inhalation", "sublingual", "ophthalmic", "otic"];

export function PharmacyMedicineMasterPanel() {
  const [search, setSearch] = useState("");
  const [committedSearch, setCommittedSearch] = useState("");
  const [dosageForm, setDosageForm] = useState("");
  const [route, setRoute] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrevious, setHasPrevious] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [medicines, setMedicines] = useState<MedicineRecord[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [selectedId, setSelectedId] = useState<string>("");

  const loadMedicines = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listMedicinesApi({
        search: committedSearch || undefined,
        dosage_form: dosageForm || undefined,
        route: route || undefined,
        page,
        page_size: "50",
      });
      setMedicines(res.items);
      setTotalCount(res.totalCount);
      setTotalPages(res.totalPages ?? 1);
      setHasNext(Boolean(res.hasNext));
      setHasPrevious(Boolean(res.hasPrevious));
      setSelectedId((prev) => (res.items.some((m) => m.id === prev) ? prev : res.items[0]?.id ?? ""));
    } catch (err) {
      setError(extractRxApiError(err, "Could not load active formulary medicines."));
    } finally {
      setLoading(false);
    }
  }, [committedSearch, dosageForm, page, route]);

  useEffect(() => {
    void loadMedicines();
  }, [loadMedicines]);

  const selected = medicines.find((m) => m.id === selectedId) ?? null;

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-semibold text-ink">Active Medicine Formulary</h3>
            <p className="text-xs text-muted">
              Read-only pharmacy catalog view ({totalCount} active medicine{totalCount === 1 ? "" : "s"}). Creating, editing, or configuring billing-service mappings requires Hospital Administrator (R-01) authorization.
            </p>
          </div>
          <Button type="button" variant="secondary" onClick={() => void loadMedicines()}>
            Refresh catalog
          </Button>
        </div>

        <form
          className="grid grid-cols-1 gap-3 md:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            setCommittedSearch(search.trim());
          }}
        >
          <label className="text-xs font-medium text-ink md:col-span-2">
            Search medicine
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Code, generic name, brand, or strength"
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </label>
          <label className="text-xs font-medium text-ink">
            Dosage form
            <select
              value={dosageForm}
              onChange={(e) => {
                setPage(1);
                setDosageForm(e.target.value);
              }}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All forms</option>
              {DOSAGE_FORMS.filter(Boolean).map((form) => (
                <option key={form} value={form}>
                  {form}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-medium text-ink">
            Route
            <select
              value={route}
              onChange={(e) => {
                setPage(1);
                setRoute(e.target.value);
              }}
              className="mt-1 block w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value="">All routes</option>
              {ROUTES.filter(Boolean).map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>
          <div className="flex gap-2 md:col-span-4">
            <Button type="submit" variant="secondary">
              Search formulary
            </Button>
            {(committedSearch || dosageForm || route) && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  setSearch("");
                  setCommittedSearch("");
                  setDosageForm("");
                  setRoute("");
                  setPage(1);
                }}
              >
                Clear filters
              </Button>
            )}
          </div>
        </form>
      </Card>

      {error && <ErrorState message={error} onRetry={() => void loadMedicines()} />}
      {loading && <LoadingState message="Loading active formulary medicines..." />}

      {!loading && !error && medicines.length === 0 && (
        <EmptyState
          title="No formulary medicines matched"
          description="Try clearing search or dosage-form filters."
        />
      )}

      {!loading && !error && medicines.length > 0 && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="space-y-2 lg:col-span-2">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-line text-xs uppercase text-muted">
                  <tr>
                    <th className="px-2 py-2">Code</th>
                    <th className="px-2 py-2">Generic / Brand</th>
                    <th className="px-2 py-2">Strength & Form</th>
                    <th className="px-2 py-2">Default Route</th>
                    <th className="px-2 py-2">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {medicines.map((med) => (
                    <tr
                      key={med.id}
                      onClick={() => setSelectedId(med.id)}
                      className={`cursor-pointer ${med.id === selectedId ? "bg-primary/5" : "hover:bg-canvas"}`}
                    >
                      <td className="px-2 py-2 font-mono text-xs font-semibold">{med.medicine_code}</td>
                      <td className="px-2 py-2">
                        <div className="font-medium text-ink">{med.generic_name}</div>
                        {med.brand_name && <div className="text-xs text-muted">{med.brand_name}</div>}
                      </td>
                      <td className="px-2 py-2 text-xs text-muted">
                        {med.strength || "—"} · {med.dosage_form}
                      </td>
                      <td className="px-2 py-2 text-xs">{med.default_route || "—"}</td>
                      <td className="px-2 py-2">
                        <StatusBadge
                          label={med.is_active ? "Active" : "Inactive"}
                          tone={med.is_active ? "ok" : "warn"}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-muted">
              <span>
                Page {page} of {Math.max(1, totalPages)} ({totalCount} medicine{totalCount === 1 ? "" : "s"})
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  disabled={!hasPrevious || loading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={!hasNext || loading}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </Card>

          {selected && (
            <Card className="space-y-3" aria-label="Selected medicine details">
              <div>
                <p className="font-mono text-xs font-semibold text-primary">{selected.medicine_code}</p>
                <h4 className="text-base font-bold text-ink">{selected.generic_name}</h4>
                {selected.brand_name && <p className="text-sm text-muted">Brand: {selected.brand_name}</p>}
              </div>
              <dl className="grid grid-cols-2 gap-2 text-xs">
                <div>
                  <dt className="text-muted">Strength</dt>
                  <dd className="font-medium text-ink">{selected.strength || "—"}</dd>
                </div>
                <div>
                  <dt className="text-muted">Dosage form</dt>
                  <dd className="font-medium text-ink">{selected.dosage_form}</dd>
                </div>
                <div>
                  <dt className="text-muted">Default route</dt>
                  <dd className="font-medium text-ink">{selected.default_route || "—"}</dd>
                </div>
                <div>
                  <dt className="text-muted">Applicable routes</dt>
                  <dd className="font-medium text-ink">
                    {selected.applicable_routes.length ? selected.applicable_routes.join(", ") : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Manufacturer</dt>
                  <dd className="font-medium text-ink">{selected.manufacturer || "—"}</dd>
                </div>
                <div>
                  <dt className="text-muted">Schedule / Category</dt>
                  <dd className="font-medium text-ink">{selected.schedule_category || "—"}</dd>
                </div>
              </dl>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
