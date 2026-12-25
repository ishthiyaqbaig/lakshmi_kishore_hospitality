import { useEffect, useState } from "react";

import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { listPrescriptionsApi } from "@/features/prescriptions/api";
import type { PrescriptionRecord } from "@/features/prescriptions/types";
import { mockDispensePrescription } from "@/services/mock/provider";

const contacts: Record<string, { phone: string; email: string }> = {
  "pat-ananya": { phone: "9876543210", email: "ananya.rao@example.com" },
  "pat-rahul": { phone: "9876543211", email: "rahul.kumar@example.com" },
};

export function PharmacyBillingHandoff({ prescriptionId }: { prescriptionId: string }) {
  const [prescription, setPrescription] = useState<PrescriptionRecord | null>(null);
  const [failed, setFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [stockMessage, setStockMessage] = useState<string | null>(null);

  useEffect(() => {
    listPrescriptionsApi({ status: "finalized", page_size: "50" })
      .then((result) => setPrescription(result.items.find((item) => item.id === prescriptionId) ?? null))
      .catch(() => setFailed(true));
  }, [prescriptionId]);

  if (failed || prescription === null && !saved) return failed ? <ErrorState message="Could not load the prescription for billing." /> : <LoadingState message="Preparing medicine bill..." />;
  if (!prescription) return <ErrorState message="The selected prescription is not available for billing." />;

  const contact = contacts[prescription.patient_id] ?? { phone: "Not recorded", email: "Not recorded" };
  const total = prescription.items.reduce((sum, item, index) => sum + Number(item.quantity ?? 1) * (index === 0 ? 12 : 18), 0);
  const saveInvoice = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const deductions = await mockDispensePrescription(
        prescription.prescription_number,
        prescription.items.map((item) => ({ medicine: item.medicine_name_snapshot, quantity: Number(item.quantity ?? 1) })),
      );
      setSaved(true);
      setStockMessage(deductions.map((item) => `${item.medicine}: ${item.remaining} remaining`).join(" · "));
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Could not update inventory.");
    } finally {
      setSaving(false);
    }
  };
  return <div className="space-y-5">
    <section className="v4-hero rounded-3xl p-7 text-white"><p className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">Billing dashboard</p><h2 className="mt-2 text-2xl font-bold">Medicine invoice</h2><p className="mt-2 text-sm text-[#e1f6f6]">Create and print a bill from the selected pharmacy prescription.</p></section>
    <Card className="space-y-4" aria-label="Medicine invoice">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3"><div><p className="text-sm font-semibold text-primary">LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL</p><h3 className="text-xl font-bold text-ink">Medicine invoice</h3><p className="text-sm text-muted">{prescription.prescription_number} · {prescription.patient_name}</p></div><div className="flex gap-2"><Button type="button" variant="secondary" disabled={saved || saving} onClick={() => void saveInvoice()}>{saving ? "Saving..." : saved ? "Invoice saved" : "Save invoice"}</Button><Button type="button" onClick={() => window.print()}>Print invoice</Button></div></div>
      {saved && <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">Invoice saved and inventory updated. {stockMessage}</p>}
      {saveError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">{saveError}</p>}
      <div className="grid grid-cols-1 gap-3 rounded-xl bg-canvas p-4 text-sm sm:grid-cols-2"><div><span className="block text-xs uppercase text-muted">Patient name</span><strong>{prescription.patient_name}</strong></div><div><span className="block text-xs uppercase text-muted">Hospital ID</span><strong>{prescription.patient_uhid}</strong></div><div><span className="block text-xs uppercase text-muted">Mobile number</span><strong>{contact.phone}</strong></div><div><span className="block text-xs uppercase text-muted">Email</span><strong>{contact.email}</strong></div></div>
      <div className="overflow-x-auto rounded-xl border border-line"><table className="w-full text-left text-sm"><thead className="border-b border-line bg-canvas text-xs uppercase text-muted"><tr><th className="px-3 py-2">Medicine</th><th className="px-3 py-2">Qty</th><th className="px-3 py-2">Amount</th></tr></thead><tbody>{prescription.items.map((item, index) => <tr key={item.id} className="border-b border-line last:border-0"><td className="px-3 py-2 font-medium">{item.medicine_name_snapshot} {item.strength_snapshot && `(${item.strength_snapshot})`}</td><td className="px-3 py-2">{item.quantity ?? 1}</td><td className="px-3 py-2">₹{Number(item.quantity ?? 1) * (index === 0 ? 12 : 18)}</td></tr>)}</tbody></table></div>
      <div className="flex justify-end"><p className="text-lg font-bold text-ink">Total: ₹{total}</p></div>
    </Card>
  </div>;
}
