import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { extractMatErrorMessage, fetchMatNewbornDetail, updateMatNewborn } from "./api";
import type { NewbornCareStatusValue, NewbornRecord } from "./types";

const TERMINAL_NEWBORN_STATUSES = new Set<NewbornCareStatusValue>([
  "discharged",
  "referred_out",
  "expired",
]);

export function MaternityNewbornDetailPanel({
  newbornId,
  canUpdate,
  onClose,
  onUpdated,
}: {
  newbornId: string;
  canUpdate: boolean;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const [record, setRecord] = useState<NewbornRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");
  const [saveErr, setSaveErr] = useState("");

  const [careStatus, setCareStatus] = useState<NewbornCareStatusValue>("rooming_in_stable");
  const [feeding, setFeeding] = useState("breastfeeding");
  const [vitK, setVitK] = useState(false);
  const [bcg, setBcg] = useState(false);
  const [opvZero, setOpvZero] = useState(false);
  const [hepBZero, setHepBZero] = useState(false);
  const [dischargeNotes, setDischargeNotes] = useState("");
  const [followUpDate, setFollowUpDate] = useState("");

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const nb = await fetchMatNewbornDetail(newbornId);
      setRecord(nb);
      setCareStatus(nb.care_status);
      setFeeding(nb.feeding_initiated);
      setVitK(nb.vitamin_k_given);
      setBcg(nb.bcg_given);
      setOpvZero(nb.opv_zero_given);
      setHepBZero(nb.hep_b_zero_given);
      setDischargeNotes(nb.discharge_notes || "");
      setFollowUpDate(nb.follow_up_date || "");
    } catch (err) {
      setRecord(null);
      setError(extractMatErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [newbornId]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  async function handleUpdate(e: FormEvent) {
    e.preventDefault();
    if (!record) return;
    setSaving(true);
    setSaveErr("");
    setSaveMsg("");
    try {
      const updated = await updateMatNewborn(record.id, {
        care_status: careStatus,
        feeding_initiated: feeding,
        vitamin_k_given: vitK,
        bcg_given: bcg,
        opv_zero_given: opvZero,
        hep_b_zero_given: hepBZero,
        discharge_notes: dischargeNotes.trim(),
        follow_up_date: followUpDate || null,
      });
      setRecord(updated);
      setSaveMsg(`Updated newborn record ${updated.newborn_record_number}.`);
      onUpdated();
    } catch (err) {
      setSaveErr(extractMatErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <LoadingState message="Loading newborn clinical record…" />;
  }
  if (error) {
    return <ErrorState message={error} onRetry={() => void loadDetail()} />;
  }
  if (!record) {
    return (
      <EmptyState
        title="Newborn record unavailable"
        description="Select another newborn from the Maternity register."
      />
    );
  }

  const isTerminal = TERMINAL_NEWBORN_STATUSES.has(record.care_status);

  return (
    <Card className="space-y-4 border-pink-300">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line pb-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold">
              {record.newborn_record_number} · {record.newborn_name}
            </h3>
            <StatusBadge
              label={record.care_status}
              tone={isTerminal ? "neutral" : record.care_status === "nicu_admitted" ? "warn" : "ok"}
            />
          </div>
          <p className="mt-1 text-sm text-muted">
            Newborn UHID: <strong className="font-mono">{record.newborn_uhid}</strong> · Mother:{" "}
            <strong>{record.mother_name}</strong> ({record.mother_uhid}) · Birth Order #{record.birth_order} of {record.plurality_total}
          </p>
        </div>
        <div className="flex gap-2">
          <Button type="button" variant="secondary" onClick={() => void loadDetail()}>
            Refresh
          </Button>
          <Button type="button" variant="secondary" onClick={onClose}>
            Back to newborns
          </Button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-sm">
        <div className="rounded-lg border border-line p-3">
          <p className="text-xs text-muted">Delivery Outcome &amp; Time</p>
          <p className="mt-1 font-medium">{record.delivery_outcome}</p>
          <p className="text-xs text-muted">{new Date(record.delivered_at).toLocaleString()}</p>
        </div>
        <div className="rounded-lg border border-line p-3">
          <p className="text-xs text-muted">Anthropometry &amp; Sex</p>
          <p className="mt-1 font-medium">
            {record.birth_weight_grams ? `${record.birth_weight_grams} g` : "—"} · {record.sex}
          </p>
          <p className="text-xs text-muted">
            Length: {record.birth_length_cm ?? "—"} cm · HC: {record.head_circumference_cm ?? "—"} cm
          </p>
        </div>
        <div className="rounded-lg border border-line p-3">
          <p className="text-xs text-muted">APGAR Scores</p>
          <p className="mt-1 font-medium">
            1 min: {record.apgar_1_min ?? "—"} · 5 min: {record.apgar_5_min ?? "—"}
          </p>
          <p className="text-xs text-muted">Crib Bed: {record.crib_bed_code || "None"}</p>
        </div>
        <div className="rounded-lg border border-line p-3">
          <p className="text-xs text-muted">Immunizations &amp; Feeding</p>
          <p className="mt-1 text-xs">
            Vit-K: {record.vitamin_k_given ? "Yes" : "No"} · BCG: {record.bcg_given ? "Yes" : "No"} · OPV-0: {record.opv_zero_given ? "Yes" : "No"} · HepB-0: {record.hep_b_zero_given ? "Yes" : "No"}
          </p>
          <p className="mt-1 text-xs text-muted">Feeding: {record.feeding_initiated}</p>
        </div>
      </div>

      {isTerminal && (
        <p role="status" className="rounded-lg border border-line bg-canvas p-3 text-xs text-muted">
          This newborn record is in terminal status (`{record.care_status}`); further clinical mutations are locked by backend policy.
        </p>
      )}

      {canUpdate && !isTerminal && (
        <form className="space-y-3 rounded-xl border border-line p-4" onSubmit={handleUpdate}>
          <h4 className="font-semibold">Update Newborn Care, Feeding &amp; Immunizations</h4>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-sm">
              Care status
              <select
                aria-label="Newborn care status update"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={careStatus}
                onChange={(e) => setCareStatus(e.target.value as NewbornCareStatusValue)}
              >
                <option value="rooming_in_stable">Rooming-in stable</option>
                <option value="observation_nursery">Observation nursery</option>
                <option value="nicu_admitted">NICU admitted</option>
                <option value="discharged">Discharged</option>
                <option value="referred_out">Referred out</option>
                <option value="expired">Expired</option>
              </select>
            </label>
            <label className="text-sm">
              Feeding initiated
              <select
                aria-label="Newborn feeding update"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={feeding}
                onChange={(e) => setFeeding(e.target.value)}
              >
                <option value="breastfeeding">Breastfeeding</option>
                <option value="expressed_breastmilk">Expressed breast milk</option>
                <option value="formula_medically_indicated">Formula (medically indicated)</option>
                <option value="npo_nicu">NPO / NICU support</option>
              </select>
            </label>
            <label className="text-sm">
              Follow-up date
              <input
                aria-label="Newborn follow-up date"
                type="date"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={followUpDate}
                onChange={(e) => setFollowUpDate(e.target.value)}
              />
            </label>
          </div>

          <div className="flex flex-wrap gap-4 text-sm">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={vitK} onChange={(e) => setVitK(e.target.checked)} />
              Vitamin K given
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={bcg} onChange={(e) => setBcg(e.target.checked)} />
              BCG given
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={opvZero} onChange={(e) => setOpvZero(e.target.checked)} />
              OPV zero given
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={hepBZero} onChange={(e) => setHepBZero(e.target.checked)} />
              Hepatitis B birth dose given
            </label>
          </div>

          <label className="block text-sm">
            Newborn discharge / clinical notes
            <textarea
              className="mt-1 min-h-20 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={dischargeNotes}
              onChange={(e) => setDischargeNotes(e.target.value)}
            />
          </label>

          {saveErr && (
            <p role="alert" className="text-sm text-red-700">
              {saveErr}
            </p>
          )}
          {saveMsg && (
            <p role="status" className="text-sm text-emerald-700">
              {saveMsg}
            </p>
          )}

          <Button type="submit" disabled={saving}>
            {saving ? "Saving newborn care…" : "Save newborn care"}
          </Button>
        </form>
      )}
    </Card>
  );
}
