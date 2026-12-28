import { Button } from "@/components/ui/button";

import type { PatientDetail } from "./types";

function formatIssuedDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" }).format(date);
}

export function PatientIdCard({ patient }: { patient: PatientDetail }) {
  const ageOrDob = patient.date_of_birth
    ? `DOB ${patient.date_of_birth}`
    : patient.approximate_age !== null
      ? `Approx. age ${patient.approximate_age}`
      : "Age / DOB not recorded";

  return (
    <section className="space-y-3 rounded-xl border border-line bg-canvas/60 p-4" aria-labelledby="pat-card-heading">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 id="pat-card-heading" className="font-bold text-ink">Patient identification card · draft</h4>
          <p className="text-xs text-muted">Proposed fields and print format await owner approval.</p>
        </div>
        <Button type="button" variant="secondary" className="pat-card-print-action" onClick={() => window.print()}>
          Print draft preview
        </Button>
      </div>
      <article className="pat-id-card-print mx-auto w-full max-w-[3.5in] rounded-xl border-2 border-primary bg-white p-5 text-ink shadow-sm">
        <div className="border-b border-line pb-3 text-center">
          <p className="text-[10px] font-bold uppercase tracking-widest text-primary">Draft · not an issued identity card</p>
          <h5 className="mt-1 text-sm font-bold">{patient.hospital_name || "Hospital name unavailable"}</h5>
        </div>
        <div className="space-y-3 py-4 text-xs">
          <div><span className="block text-muted">Patient name</span><strong className="text-base">{patient.full_name}</strong></div>
          <div><span className="block text-muted">UHID</span><strong className="font-mono text-base">{patient.uhid}</strong></div>
          <div><span className="block text-muted">Age / date of birth</span><strong>{ageOrDob}</strong></div>
          <div><span className="block text-muted">Registration date</span><strong>{formatIssuedDate(patient.registered_at)}</strong></div>
        </div>
      </article>
    </section>
  );
}
