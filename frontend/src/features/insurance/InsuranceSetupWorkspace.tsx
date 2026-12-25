import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { listPatientsApi } from "@/features/patients/api";
import type { PatientSummary } from "@/features/patients/types";
import {
  createInsuranceEligibility,
  createInsurancePolicy,
  createInsurer,
  createTpa,
  listInsuranceEligibility,
  listInsurancePolicies,
  listInsuranceReceivables,
  listInsurers,
  listTpas,
} from "./api";
import type {
  InsuranceEligibility,
  InsuranceReceivableSummary,
  InsurerMaster,
  PatientInsurancePolicy,
  TpaMaster,
} from "./types";
import { InsuranceReportsWorkspace } from "./InsuranceReportsWorkspace";

export type InsuranceSetupTab =
  "Insurers" | "TPAs" | "Policies" | "Eligibility" | "Receivables" | "Reports";
type Row =
  | InsurerMaster
  | TpaMaster
  | PatientInsurancePolicy
  | InsuranceEligibility
  | InsuranceReceivableSummary;

const fieldClass =
  "w-full rounded-md border border-line bg-canvas px-3 py-2 text-sm";

function Field({
  label,
  name,
  type = "text",
  required = false,
  defaultValue,
  min,
  max,
  step,
}: {
  label: string;
  name: string;
  type?: string;
  required?: boolean;
  defaultValue?: string;
  min?: string;
  max?: string;
  step?: string;
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1 text-sm">
      <span>{label}</span>
      <input
        className={fieldClass}
        name={name}
        type={type}
        required={required}
        defaultValue={defaultValue}
        min={min}
        max={max}
        step={step}
      />
    </label>
  );
}

function SubmitRow({ busy }: { busy: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <Button type="submit" disabled={busy}>
        {busy ? "Saving…" : "Save record"}
      </Button>
      <span className="text-xs text-muted">
        Backend permission checks apply to every request.
      </span>
    </div>
  );
}

function messageOf(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "The request could not be completed.";
}

export function InsuranceSetupWorkspace({
  activeTab,
}: {
  activeTab: InsuranceSetupTab;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [insurers, setInsurers] = useState<InsurerMaster[]>([]);
  const [tpas, setTpas] = useState<TpaMaster[]>([]);
  const [policies, setPolicies] = useState<PatientInsurancePolicy[]>([]);
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [patientSearch, setPatientSearch] = useState("");
  const [masterSearch, setMasterSearch] = useState("");
  const [masterActiveFilter, setMasterActiveFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editingMaster, setEditingMaster] = useState<
    InsurerMaster | TpaMaster | null
  >(null);
  const submissionKey = useRef<{ fingerprint: string; key: string } | null>(
    null,
  );
  const submissionPending = useRef(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (activeTab === "Insurers") {
        const data = await listInsurers();
        setRows(data);
        setInsurers(data);
      } else if (activeTab === "TPAs") {
        const [data, insurerRows] = await Promise.all([
          listTpas(),
          listInsurers(),
        ]);
        setRows(data);
        setTpas(data);
        setInsurers(insurerRows);
      } else if (activeTab === "Policies") {
        const [data, insurerRows, tpaRows] = await Promise.all([
          listInsurancePolicies(),
          listInsurers(),
          listTpas(),
        ]);
        setRows(data);
        setPolicies(data);
        setInsurers(insurerRows);
        setTpas(tpaRows);
      } else if (activeTab === "Receivables") {
        setRows(await listInsuranceReceivables());
      } else if (activeTab === "Reports") {
        setRows([]);
      } else {
        const [data, policyRows] = await Promise.all([
          listInsuranceEligibility(),
          listInsurancePolicies(),
        ]);
        setRows(data);
        setPolicies(policyRows);
      }
    } catch (loadError) {
      setError(messageOf(loadError));
    } finally {
      setLoading(false);
    }
  }, [activeTab]);

  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    setEditingMaster(null);
  }, [activeTab]);
  useEffect(() => {
    const query = patientSearch.trim();
    if (activeTab !== "Policies" || query.length < 2) {
      setPatients([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void listPatientsApi({ search: query, page: 1, page_size: 20 })
        .then((response) => {
          if (!cancelled) setPatients(response.data);
        })
        .catch((searchError: unknown) => {
          if (!cancelled) setError(messageOf(searchError));
        });
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeTab, patientSearch]);

  if (activeTab === "Reports") return <InsuranceReportsWorkspace />;

  const visibleRows = rows.filter((row) => {
    if (activeTab !== "Insurers" && activeTab !== "TPAs") return true;
    const query = masterSearch.trim().toLocaleLowerCase();
    const code =
      "insurer_code" in row
        ? row.insurer_code
        : "tpa_code" in row
          ? row.tpa_code
          : "";
    const name = "name" in row ? row.name : "";
    const active = "is_active" in row ? row.is_active : null;
    return (
      (!query || `${code} ${name}`.toLocaleLowerCase().includes(query)) &&
      (masterActiveFilter === "all" || String(active) === masterActiveFilter)
    );
  });

  async function submit(
    event: FormEvent<HTMLFormElement>,
    action: (data: FormData, idempotencyKey: string) => Promise<unknown>,
  ) {
    event.preventDefault();
    if (submissionPending.current) return;
    const formElement = event.currentTarget;
    const formData = new FormData(formElement);
    submissionPending.current = true;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const fingerprintBytes = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(JSON.stringify([...formData.entries()])),
      );
      const fingerprint = Array.from(new Uint8Array(fingerprintBytes), (byte) =>
        byte.toString(16).padStart(2, "0"),
      ).join("");
      const idempotencyKey =
        submissionKey.current?.fingerprint === fingerprint
          ? submissionKey.current.key
          : crypto.randomUUID();
      submissionKey.current = { fingerprint, key: idempotencyKey };
      await action(formData, idempotencyKey);
      submissionKey.current = null;
      setNotice(
        "Record saved. The displayed values come from the hospital API.",
      );
      formElement.reset();
      setEditingMaster(null);
      await load();
    } catch (saveError) {
      setError(messageOf(saveError));
    } finally {
      submissionPending.current = false;
      setSaving(false);
    }
  }

  async function deactivateMaster(row: InsurerMaster | TpaMaster) {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      if ("insurer_type" in row) {
        await createInsurer(
          {
            insurer_code: row.insurer_code,
            name: row.name,
            insurer_type: row.insurer_type,
            payer_category: row.payer_category,
            irdai_registration_no: row.irdai_registration_no,
            supports_cashless: row.supports_cashless,
            external_adapter_key: "fail_closed",
            contact_email: row.contact_email,
            helpline_number: row.helpline_number,
            is_active: false,
          },
          crypto.randomUUID(),
        );
      } else {
        await createTpa(
          {
            tpa_code: row.tpa_code,
            name: row.name,
            license_number: row.license_number,
            insurer_id: row.insurer,
            helpline_number: row.helpline_number,
            is_active: false,
          },
          crypto.randomUUID(),
        );
      }
      setNotice("Record deactivated. Historical links have been preserved.");
      await load();
    } catch (saveError) {
      setError(messageOf(saveError));
    } finally {
      setSaving(false);
    }
  }

  const editingInsurer =
    editingMaster && "insurer_type" in editingMaster ? editingMaster : null;
  const editingTpa =
    editingMaster && "tpa_code" in editingMaster ? editingMaster : null;
  const form =
    activeTab === "Receivables" ? (
      <p className="text-sm text-muted">
        Totals come from persisted insurance claims and settlement records.
        Reconcile individual claims against their canonical Billing invoice
        before adjustment.
      </p>
    ) : activeTab === "Insurers" ? (
      <form
        key={`insurer-${editingInsurer?.id ?? "new"}`}
        className="grid gap-3 md:grid-cols-2"
        onSubmit={(event) =>
          void submit(event, (data, idempotencyKey) =>
            createInsurer(
              {
                insurer_code: String(data.get("insurer_code") ?? "").trim(),
                name: String(data.get("name") ?? "").trim(),
                insurer_type: String(
                  data.get("insurer_type") ?? "private_insurer",
                ),
                payer_category: String(
                  data.get("payer_category") ?? "INSURANCE",
                ).trim(),
                irdai_registration_no: String(
                  data.get("irdai_registration_no") ?? "",
                ).trim(),
                supports_cashless: data.get("supports_cashless") === "on",
                contact_email: String(data.get("contact_email") ?? "").trim(),
                helpline_number: String(
                  data.get("helpline_number") ?? "",
                ).trim(),
                external_adapter_key: "fail_closed",
                is_active: data.get("is_active") === "on",
              },
              idempotencyKey,
            ),
          )
        }
      >
        <Field
          label="Insurer code"
          name="insurer_code"
          required
          defaultValue={editingInsurer?.insurer_code ?? ""}
        />
        <Field
          label="Insurer name"
          name="name"
          required
          defaultValue={editingInsurer?.name ?? ""}
        />
        <label className="flex flex-col gap-1 text-sm">
          <span>Insurer type</span>
          <select
            className={fieldClass}
            name="insurer_type"
            defaultValue={editingInsurer?.insurer_type ?? "private_insurer"}
          >
            <option value="private_insurer">Private insurer</option>
            <option value="corporate_payer">Corporate payer</option>
            <option value="govt_scheme_partner">
              Government scheme partner
            </option>
          </select>
        </label>
        <Field
          label="Payer category"
          name="payer_category"
          defaultValue={editingInsurer?.payer_category ?? "INSURANCE"}
          required
        />
        <Field
          label="Registration reference"
          name="irdai_registration_no"
          defaultValue={editingInsurer?.irdai_registration_no ?? ""}
        />
        <Field
          label="Contact email"
          name="contact_email"
          type="email"
          defaultValue={editingInsurer?.contact_email ?? ""}
        />
        <Field
          label="Helpline"
          name="helpline_number"
          defaultValue={editingInsurer?.helpline_number ?? ""}
        />
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            name="supports_cashless"
            defaultChecked={editingInsurer?.supports_cashless ?? false}
          />
          Cashless supported (confirm from contract)
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            name="is_active"
            defaultChecked={editingInsurer?.is_active ?? !editingMaster}
          />{" "}
          Active
        </label>
        <div className="md:col-span-2">
          <SubmitRow busy={saving} />
        </div>
      </form>
    ) : activeTab === "TPAs" ? (
      <form
        key={`tpa-${editingTpa?.id ?? "new"}`}
        className="grid gap-3 md:grid-cols-2"
        onSubmit={(event) =>
          void submit(event, (data, idempotencyKey) =>
            createTpa(
              {
                tpa_code: String(data.get("tpa_code") ?? "").trim(),
                name: String(data.get("name") ?? "").trim(),
                license_number: String(data.get("license_number") ?? "").trim(),
                insurer_id: String(data.get("insurer_id") ?? "") || null,
                helpline_number: String(
                  data.get("helpline_number") ?? "",
                ).trim(),
                is_active: data.get("is_active") === "on",
              },
              idempotencyKey,
            ),
          )
        }
      >
        <Field
          label="TPA code"
          name="tpa_code"
          required
          defaultValue={editingTpa?.tpa_code ?? ""}
        />
        <Field
          label="TPA name"
          name="name"
          required
          defaultValue={editingTpa?.name ?? ""}
        />
        <Field
          label="License reference"
          name="license_number"
          defaultValue={editingTpa?.license_number ?? ""}
        />
        <label className="flex flex-col gap-1 text-sm">
          <span>Associated insurer (optional)</span>
          <select
            className={fieldClass}
            name="insurer_id"
            defaultValue={editingTpa?.insurer ?? ""}
          >
            <option value="">No association</option>
            {insurers.map((insurer) => (
              <option key={insurer.id} value={insurer.id}>
                {insurer.insurer_code} · {insurer.name}
              </option>
            ))}
          </select>
        </label>
        <Field
          label="Helpline"
          name="helpline_number"
          defaultValue={editingTpa?.helpline_number ?? ""}
        />
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            name="is_active"
            defaultChecked={editingTpa?.is_active ?? !editingMaster}
          />{" "}
          Active
        </label>
        <div className="md:col-span-2">
          <SubmitRow busy={saving} />
        </div>
      </form>
    ) : activeTab === "Policies" ? (
      <form
        className="grid gap-3 md:grid-cols-2"
        onSubmit={(event) =>
          void submit(event, (data, idempotencyKey) =>
            createInsurancePolicy(
              {
                patient_id: String(data.get("patient_id") ?? ""),
                insurer_id: String(data.get("insurer_id") ?? ""),
                tpa_id: String(data.get("tpa_id") ?? "") || null,
                policy_number: String(data.get("policy_number") ?? "").trim(),
                member_id: String(data.get("member_id") ?? "").trim(),
                group_policy_name: String(
                  data.get("group_policy_name") ?? "",
                ).trim(),
                plan_name: String(data.get("plan_name") ?? "").trim(),
                holder_relationship: String(
                  data.get("holder_relationship") ?? "self",
                ),
                sum_insured: String(data.get("sum_insured") ?? ""),
                copay_percentage: String(data.get("copay_percentage") ?? ""),
                valid_from: String(data.get("valid_from") ?? ""),
                valid_to: String(data.get("valid_to") ?? ""),
                cashless_eligible: data.get("cashless_eligible") === "on",
              },
              idempotencyKey,
            ),
          )
        }
      >
        <label className="flex flex-col gap-1 text-sm">
          <span>Find patient by name or UHID</span>
          <input
            className={fieldClass}
            value={patientSearch}
            onChange={(event) => setPatientSearch(event.target.value)}
            minLength={2}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>Patient</span>
          <select
            className={fieldClass}
            name="patient_id"
            required
            defaultValue=""
          >
            <option value="" disabled>
              Search and select patient
            </option>
            {patients.map((patient) => (
              <option key={patient.id} value={patient.id}>
                {patient.uhid} · {patient.full_name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>Insurer</span>
          <select
            className={fieldClass}
            name="insurer_id"
            required
            defaultValue=""
          >
            <option value="" disabled>
              Select insurer
            </option>
            {insurers
              .filter((item) => item.is_active)
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.insurer_code} · {item.name}
                </option>
              ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>TPA (optional)</span>
          <select className={fieldClass} name="tpa_id" defaultValue="">
            <option value="">None</option>
            {tpas
              .filter((item) => item.is_active)
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.tpa_code} · {item.name}
                </option>
              ))}
          </select>
        </label>
        <Field label="Policy number" name="policy_number" required />
        <Field label="Member ID" name="member_id" />
        <Field label="Group policy name" name="group_policy_name" />
        <Field label="Plan name" name="plan_name" />
        <label className="flex flex-col gap-1 text-sm">
          <span>Holder relationship</span>
          <select className={fieldClass} name="holder_relationship">
            <option value="self">Self</option>
            <option value="spouse">Spouse</option>
            <option value="child">Child</option>
            <option value="parent">Parent</option>
            <option value="other">Other</option>
          </select>
        </label>
        <Field
          label="Sum insured (from policy document)"
          name="sum_insured"
          type="number"
          min="0"
          step="0.01"
          required
        />
        <Field
          label="Co-payment percentage (from policy document)"
          name="copay_percentage"
          type="number"
          min="0"
          max="100"
          step="0.01"
          required
        />
        <Field label="Valid from" name="valid_from" type="date" required />
        <Field label="Valid to" name="valid_to" type="date" required />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="cashless_eligible" />
          Cashless eligible (confirm from policy)
        </label>
        <p className="text-xs text-muted md:col-span-2">
          Enter coverage values exactly as documented. Saving a policy does not
          verify eligibility or approve coverage.
        </p>
        <div className="md:col-span-2">
          <SubmitRow busy={saving} />
        </div>
      </form>
    ) : (
      <form
        className="grid gap-3 md:grid-cols-2"
        onSubmit={(event) =>
          void submit(event, (data, idempotencyKey) =>
            createInsuranceEligibility(
              {
                patient_id: String(data.get("patient_id") ?? ""),
                policy_id: String(data.get("policy_id") ?? ""),
                verification_mode: String(
                  data.get("verification_mode") ?? "staff_documented",
                ),
                eligibility_status: String(
                  data.get("eligibility_status") ?? "documented_unverified",
                ),
                external_reference: String(
                  data.get("external_reference") ?? "",
                ).trim(),
                remarks: String(data.get("remarks") ?? "").trim(),
              },
              idempotencyKey,
            ),
          )
        }
      >
        <label className="flex flex-col gap-1 text-sm">
          <span>Patient policy</span>
          <select
            className={fieldClass}
            name="policy_id"
            required
            defaultValue=""
          >
            <option value="" disabled>
              Select policy
            </option>
            {policies.map((policy) => (
              <option key={policy.id} value={policy.id}>
                {policy.patient_uhid} · {policy.policy_number} · {policy.status}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>Verification source</span>
          <select className={fieldClass} name="verification_mode">
            <option value="staff_documented">Staff documented</option>
            <option value="manual_card_sighting">Manual card sighting</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span>Recorded status</span>
          <select className={fieldClass} name="eligibility_status">
            <option value="documented_unverified">
              Documented · unverified
            </option>
            <option value="manual_sighting_recorded">
              Manual sighting recorded · unverified
            </option>
            <option value="pending_payer_verification">
              Pending payer verification
            </option>
          </select>
        </label>
        <Field
          label="Reference from source document (optional)"
          name="external_reference"
        />
        <label className="flex flex-col gap-1 text-sm md:col-span-2">
          <span>Remarks</span>
          <textarea className={fieldClass} name="remarks" rows={3} />
        </label>
        <p className="text-xs text-muted md:col-span-2">
          This form records evidence only. It does not contact a payer or mark
          coverage approved.
        </p>
        <div className="md:col-span-2">
          <SubmitRow busy={saving} />
        </div>
      </form>
    );

  if (loading && rows.length === 0)
    return <LoadingState message="Loading insurance records…" />;

  return (
    <div className="space-y-4">
      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">{activeTab}</h2>
            <p className="text-sm text-muted">
              Hospital-scoped insurance records. External payer connections
              remain disabled.
            </p>
          </div>
          <Button variant="secondary" onClick={() => void load()}>
            Refresh
          </Button>
        </div>
        {error && (
          <ErrorState title="Insurance request failed" message={error} />
        )}
        {notice && (
          <p
            className="rounded border border-green-300 bg-green-50 p-3 text-sm text-green-900"
            role="status"
          >
            {notice}
          </p>
        )}
        {form}
      </Card>
      <Card className="space-y-3">
        <h3 className="font-semibold">Existing records ({rows.length})</h3>
        {(activeTab === "Insurers" || activeTab === "TPAs") && (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 text-sm">
              <span>Search code or name</span>
              <input
                className={fieldClass}
                value={masterSearch}
                onChange={(event) => setMasterSearch(event.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span>Master status</span>
              <select
                className={fieldClass}
                value={masterActiveFilter}
                onChange={(event) => setMasterActiveFilter(event.target.value)}
              >
                <option value="all">All</option>
                <option value="true">Active</option>
                <option value="false">Inactive</option>
              </select>
            </label>
          </div>
        )}
        {visibleRows.length === 0 ? (
          <EmptyState
            title={`No ${activeTab.toLowerCase()} records`}
            description="Records from the authenticated hospital will appear here."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead>
                <tr className="border-b border-line">
                  <th className="p-2">Reference</th>
                  <th className="p-2">Name / Patient</th>
                  <th className="p-2">Insurer / Policy</th>
                  <th className="p-2">Status / Details</th>
                  <th className="p-2">Dates</th>
                  {(activeTab === "Insurers" || activeTab === "TPAs") && (
                    <th className="p-2">Actions</th>
                  )}
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row) => {
                  const id = "insurer_id" in row ? row.insurer_id : row.id;
                  const reference =
                    "policy_record_number" in row
                      ? row.policy_record_number
                      : "eligibility_number" in row
                        ? row.eligibility_number
                        : "tpa_code" in row
                          ? row.tpa_code
                          : row.insurer_code;
                  const title =
                    "name" in row
                      ? row.name
                      : "insurer_name" in row
                        ? row.insurer_name
                        : row.patient_uhid;
                  const insurer =
                    "total_claims" in row
                      ? `${row.total_claims} claims`
                      : "policy_record_number" in row
                        ? row.insurer_code
                        : "eligibility_number" in row
                          ? row.policy_number
                          : "tpa_code" in row
                            ? (row.insurer_code ?? "Unlinked")
                            : row.insurer_type;
                  const status =
                    "total_receivable_outstanding" in row
                      ? `Outstanding ₹${row.total_receivable_outstanding}`
                      : "is_active" in row
                        ? row.is_active
                          ? "Active"
                          : "Inactive"
                        : "status" in row
                          ? row.status
                          : row.eligibility_status;
                  const dates =
                    "total_claims" in row
                      ? `Claimed ₹${row.total_claimed_amount} · Settled ₹${row.total_settled_amount}`
                      : "valid_from" in row
                        ? `${row.valid_from} – ${row.valid_to}`
                        : "checked_at" in row
                          ? new Date(row.checked_at).toLocaleDateString()
                          : "—";
                  const configurableMaster =
                    (activeTab === "Insurers" && "insurer_code" in row) ||
                    (activeTab === "TPAs" && "tpa_code" in row);
                  return (
                    <tr className="border-b border-line" key={id}>
                      <td className="p-2 font-medium">{reference}</td>
                      <td className="p-2">{title}</td>
                      <td className="p-2">{insurer}</td>
                      <td className="p-2">
                        {status}
                        {"is_coverage_approved" in row && (
                          <span className="ml-2 text-xs text-muted">
                            · Coverage not approved
                          </span>
                        )}
                      </td>
                      <td className="p-2">{dates}</td>
                      {configurableMaster && (
                        <td className="p-2">
                          <div className="flex gap-2">
                            <Button
                              type="button"
                              variant="secondary"
                              onClick={() =>
                                setEditingMaster(
                                  row as InsurerMaster | TpaMaster,
                                )
                              }
                            >
                              Edit
                            </Button>
                            {"is_active" in row && row.is_active && (
                              <Button
                                type="button"
                                variant="danger"
                                disabled={saving}
                                onClick={() =>
                                  void deactivateMaster(
                                    row as InsurerMaster | TpaMaster,
                                  )
                                }
                              >
                                Deactivate
                              </Button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
