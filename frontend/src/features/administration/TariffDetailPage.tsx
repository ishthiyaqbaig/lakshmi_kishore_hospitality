import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { FormField } from "@/components/shared/FormControls";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { createTariffRevision, extractApiErrorMessage, listTariffHistory, listTariffs, patchTariff, type AdminTariff } from "./api";

const formatDate = (value: string | null) => value ? new Date(value).toLocaleString() : "No end date";

export function TariffDetailPage() {
  const { tariffId } = useParams();
  const navigate = useNavigate();
  const [tariff, setTariff] = useState<AdminTariff | null>(null);
  const [history, setHistory] = useState<AdminTariff[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = async () => {
    try {
      const current = (await listTariffs()).find((item) => item.id === tariffId) ?? null;
      setTariff(current);
      if (current) setHistory(await listTariffHistory(current.id));
    } catch (err) { setError(extractApiErrorMessage(err)); }
  };
  useEffect(() => { void load(); }, [tariffId]);
  if (!tariff) return <main className="p-6">{error ? <ErrorState message={error || "Tariff not found"} onRetry={() => void load()} /> : <LoadingState message="Loading tariff details…" />}</main>;
  const currentTariff = tariff;

  async function saveStatus(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const data = new FormData(e.currentTarget);
    try { setTariff(await patchTariff(currentTariff.id, { effective_to: data.get("effective_to") ? new Date(String(data.get("effective_to"))).toISOString() : null, is_active: data.get("active") === "on" })); await load(); } catch (err) { setError(extractApiErrorMessage(err)); }
  }
  async function schedule(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); const data = new FormData(e.currentTarget);
    try { const next = await createTariffRevision(currentTariff.id, { unit_price: String(data.get("unit_price")), effective_from: new Date(String(data.get("effective_from"))).toISOString(), effective_to: data.get("effective_to") ? new Date(String(data.get("effective_to"))).toISOString() : null }); navigate(`/portal/administration/tariffs/${next.id}`); } catch (err) { setError(extractApiErrorMessage(err)); }
  }

  return <main className="mx-auto max-w-6xl space-y-6 p-6">
    <Button variant="secondary" onClick={() => navigate("/portal/administration")}>Back to tariffs</Button>
    <section className="rounded-2xl bg-primary p-6 text-primary-foreground"><p className="text-xs font-semibold uppercase tracking-wider opacity-80">Tariff management</p><h1 className="mt-1 text-3xl font-bold">{tariff.service_code}</h1><p className="mt-2 text-sm opacity-90">{tariff.service_name || "Service"} · {tariff.payer_category} · Current rate: ₹{tariff.unit_price}</p></section>
    {error && <ErrorState message={error} onRetry={() => setError(null)} />}
    <div className="grid gap-6 lg:grid-cols-5">
      <Card className="space-y-5 lg:col-span-3"><div><h2 className="text-lg font-semibold">Schedule updated price</h2><p className="text-sm text-muted">A new version is created. Existing billed charges keep their original tariff and rate.</p></div><form onSubmit={schedule} className="grid gap-4 md:grid-cols-2"><FormField id="revision-price" label="New unit price (INR)" required><input id="revision-price" name="unit_price" type="number" min="0" step="0.01" defaultValue={tariff.unit_price} className="w-full rounded-lg border px-3 py-2" /></FormField><FormField id="revision-from" label="Effective from" required><input id="revision-from" name="effective_from" type="datetime-local" required className="w-full rounded-lg border px-3 py-2" /></FormField><FormField id="revision-to" label="Effective until"><input id="revision-to" name="effective_to" type="datetime-local" className="w-full rounded-lg border px-3 py-2" /></FormField><div className="flex items-end"><Button className="w-full" type="submit">Schedule tariff update</Button></div></form></Card>
      <Card className="space-y-6 lg:col-span-2">
        <div className="border-b border-line pb-4"><h2 className="text-lg font-semibold">Current availability</h2><p className="mt-1 text-sm leading-6 text-muted">Set when this tariff stops resolving for new charges, or turn it off immediately.</p></div>
        <form onSubmit={saveStatus} className="space-y-5">
          <FormField id="tariff-to" label="Effective until"><input id="tariff-to" name="effective_to" type="datetime-local" defaultValue={tariff.effective_to?.slice(0, 16) || ""} className="w-full rounded-lg border border-line bg-canvas px-3 py-2.5" /></FormField>
          <label className="flex items-center justify-between gap-4 rounded-xl border border-line bg-canvas px-4 py-3.5"><span><span className="block font-medium">Active tariff</span><span className="mt-0.5 block text-xs text-muted">Allow this rate to resolve within its validity period.</span></span><input name="active" type="checkbox" defaultChecked={tariff.is_active} className="h-5 w-5 shrink-0" /></label>
          <Button className="w-full" type="submit">Save availability</Button>
        </form>
      </Card>
    </div>
    <Card className="space-y-4"><div><h2 className="text-lg font-semibold">Price version history</h2><p className="text-sm text-muted">All rates for this service and payer category. The resolver selects the active rate for the charge date.</p></div><div className="overflow-x-auto"><table className="w-full min-w-[650px] text-sm"><thead className="border-b text-left text-muted"><tr><th className="p-3">Price</th><th className="p-3">Effective from</th><th className="p-3">Effective until</th><th className="p-3">Status</th></tr></thead><tbody>{history.map((item) => <tr className="border-b border-line last:border-0" key={item.id}><td className="p-3 font-semibold">₹{item.unit_price}</td><td className="p-3">{formatDate(item.effective_from)}</td><td className="p-3">{formatDate(item.effective_to)}</td><td className="p-3"><span className={item.is_active ? "rounded-full bg-success/10 px-2 py-1 text-xs font-medium text-success" : "rounded-full bg-muted px-2 py-1 text-xs font-medium"}>{item.is_active ? "Active" : "Inactive"}</span></td></tr>)}</tbody></table></div></Card>
  </main>;
}
