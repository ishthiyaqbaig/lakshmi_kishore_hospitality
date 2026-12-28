import { Card } from "@/components/ui/card";

export function PharmacyBillingHandoff({ prescriptionId }: { prescriptionId: string }) {
  return (
    <div className="space-y-5">
      <section className="v4-hero rounded-3xl p-7 text-white">
        <p className="text-xs font-semibold uppercase tracking-wider text-[#b7f2ee]">
          Billing handoff status
        </p>
        <h2 className="mt-2 text-2xl font-bold">Pharmacy billing handoff</h2>
        <p className="mt-2 text-sm text-[#e1f6f6]">
          Pharmacy charges are posted through backend tariff resolution when medicines are dispensed.
        </p>
      </section>
      <Card className="space-y-3 border-amber-300 bg-amber-50/70" aria-label="Medicine invoice">
        <h3 className="text-base font-semibold text-amber-950">
          Direct prescription-to-invoice mock handoff disabled
        </h3>
        <p className="text-sm text-amber-950" role="alert">
          Prescription reference <code>{prescriptionId || "—"}</code> cannot be billed via local browser mock dispensing. Dispense medicines in the Pharmacy workspace so the backend emits authoritative <code>billing.charge_requested.v1</code> charges into Billing Invoices &amp; Charges (FR-BIL, Intern 3).
        </p>
      </Card>
    </div>
  );
}
