import { useEffect, useState, type FormEvent } from "react";

import { FormField } from "@/components/shared/FormControls";
import { ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { GovernanceCard as Card } from "./GovernanceCard";
import { useAuth } from "@/features/iam/authContextHelpers";
import { extractApiErrorMessage, getHospitalProfile, patchHospitalProfile, type HospitalProfile, type HospitalProfilePatch } from "./api";

const editableFields: { key: keyof HospitalProfilePatch; label: string; multiline?: boolean; type?: string }[] = [
  { key: "hospital_name", label: "Hospital name" },
  { key: "registration_number", label: "Registration number" },
  { key: "address_line", label: "Address", multiline: true },
  { key: "district", label: "District" },
  { key: "state", label: "State" },
  { key: "pin_code", label: "PIN code" },
  { key: "contact_number", label: "Contact number", type: "tel" },
  { key: "emergency_number", label: "Emergency contact number", type: "tel" },
  { key: "email", label: "Email address", type: "email" },
  { key: "website", label: "Website", type: "url" },
  { key: "tax_registration", label: "Tax registration" },
  { key: "timezone_name", label: "IANA timezone" },
];

export function HospitalProfilePage() {
  const { user } = useAuth();
  const canUpdate = Boolean(user?.effective_permissions?.some((permission) =>
    permission.module_code === "FR-ADM" && permission.resource_code === "master_data" && permission.action === "configure",
  ));
  const [profile, setProfile] = useState<HospitalProfile | null>(null);
  const [draft, setDraft] = useState<HospitalProfilePatch>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    setLoading(true); setError(null);
    try {
      const current = await getHospitalProfile();
      setProfile(current);
      setDraft(Object.fromEntries(editableFields.map(({ key }) => [key, current[key] ?? ""])) as HospitalProfilePatch);
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setLoading(false); }
  }

  useEffect(() => { void load(); }, []);

  function cancel() {
    if (!profile) return;
    setDraft(Object.fromEntries(editableFields.map(({ key }) => [key, profile[key] ?? ""])) as HospitalProfilePatch);
    setNotice(null); setError(null);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!canUpdate) return;
    setSaving(true); setError(null); setNotice(null);
    try {
      const changed = Object.fromEntries(
        Object.entries(draft).filter(([key, value]) => {
          const current = profile?.[key as keyof HospitalProfile];
          return String(value ?? "") !== String(current ?? "");
        }),
      ) as HospitalProfilePatch;
      if (Object.keys(changed).length === 0) {
        setError("Make at least one profile change before saving.");
        setSaving(false);
        return;
      }
      const updated = await patchHospitalProfile(changed);
      setProfile(updated);
      setDraft(Object.fromEntries(editableFields.map(({ key }) => [key, updated[key] ?? ""])) as HospitalProfilePatch);
      setNotice("Hospital profile updated successfully.");
    } catch (err) { setError(extractApiErrorMessage(err)); }
    finally { setSaving(false); }
  }

  return <div className="space-y-5">
    <Card>
      <h2 className="text-xl font-semibold">Hospital Profile</h2>
      <p className="mt-1 text-sm text-muted">Review the active hospital identity and update permitted contact and address details.</p>
    </Card>
    {loading ? <LoadingState message="Loading hospital profile…" /> : error && !profile ? <ErrorState message={error} /> : profile ? <form onSubmit={(event) => void save(event)} className="space-y-5">
      <Card className="space-y-4">
        <div><h3 className="font-semibold">Hospital identity</h3><p className="text-xs text-muted">Identifiers are read-only and remain controlled by the hospital record.</p></div>
        <div className="grid gap-4 md:grid-cols-2">
          <FormField id="hospital-code" label="Hospital code"><input id="hospital-code" value={profile.hospital_code} readOnly className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-muted" /></FormField>
          <FormField id="hospital-id" label="Profile ID"><input id="hospital-id" value={profile.id} readOnly className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-muted" /></FormField>
        </div>
      </Card>
      <Card className="space-y-4">
        <h3 className="font-semibold">Profile details</h3>
        <div className="grid gap-4 md:grid-cols-2">
          {editableFields.map(({ key, label, multiline, type }) => <FormField key={key} id={`hospital-${key}`} label={label}>
            {multiline ? <textarea id={`hospital-${key}`} value={draft[key] ?? ""} disabled={!canUpdate} onChange={(event) => setDraft((current) => ({ ...current, [key]: event.target.value }))} rows={3} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" /> : <input id={`hospital-${key}`} type={type ?? "text"} value={draft[key] ?? ""} disabled={!canUpdate} onChange={(event) => setDraft((current) => ({ ...current, [key]: event.target.value }))} className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm" />}
          </FormField>)}
        </div>
        {profile.currency_code || profile.timezone_name ? <p className="text-xs text-muted">Currency: {profile.currency_code} · Timezone: {profile.timezone_name}</p> : null}
      </Card>
      {error ? <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p> : null}
      {notice ? <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p> : null}
      {canUpdate ? <div className="flex flex-wrap justify-end gap-2"><Button type="button" variant="secondary" onClick={cancel} disabled={saving}>Cancel</Button><Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save changes"}</Button></div> : <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">You have read-only access to this profile.</p>}
    </form> : null}
  </div>;
}
