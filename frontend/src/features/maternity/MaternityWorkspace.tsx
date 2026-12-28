import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import {
  createMatEpisode,
  extractMatErrorMessage,
  fetchMatBloodRequests,
  fetchMatEpisodes,
  fetchMatNewborns,
  fetchMatPostnatalChecks,
  tryFetchMatAdmissionsLookup,
  tryFetchMatBedsLookup,
  tryFetchMatDepartmentsLookup,
  tryFetchMatDoctorsLookup,
  tryFetchMatPatientsLookup,
} from "./api";
import { useMatAttemptIdempotency } from "./idempotency";
import { MaternityEpisodeDetailPanel } from "./MaternityEpisodeDetailPanel";
import { MaternityNewbornDetailPanel } from "./MaternityNewbornDetailPanel";
import { MaternityOverviewPanel } from "./MaternityOverviewPanel";
import type {
  LinkedOptionItem,
  MaternityBloodBankLinkRecord,
  MaternityEpisodeRecord,
  MaternityPostnatalCheckRecord,
  NewbornRecord,
  PaginationMeta,
} from "./types";

type MatWorkspaceTab = "overview" | "episodes" | "newborns" | "postnatal" | "blood" | "billing";

function mapSidebarTabToMatTab(tab?: string): MatWorkspaceTab {
  if (tab === "Maternity Episodes" || tab === "Patients") return "episodes";
  if (tab === "Newborn Register" || tab === "Delivery") return "newborns";
  if (tab === "Postnatal Checkups") return "postnatal";
  if (tab === "Blood Requests") return "blood";
  if (tab === "Billing Traces") return "billing";
  return "overview";
}

function hasMatPerm(
  perms: readonly EffectivePermission[],
  resource: string,
  action: string,
): boolean {
  return perms.some(
    (p) => p.module_code === "FR-MAT" && p.resource_code === resource && p.action === action,
  );
}

export function MaternityWorkspace({
  effectivePermissions,
  roleCode,
  activeTab: externalTab,
  onSelectPortalTab,
}: {
  effectivePermissions: readonly EffectivePermission[];
  roleCode: string;
  activeTab?: string;
  onSelectPortalTab?: (tab: MatWorkspaceTab) => void;
}) {
  const canViewAdmissions = hasMatPerm(effectivePermissions, "admission", "view");
  const canCreateAdmission = hasMatPerm(effectivePermissions, "admission", "create");
  const canViewNewborns = hasMatPerm(effectivePermissions, "newborn", "view");
  const canUpdateNewborn = hasMatPerm(effectivePermissions, "newborn", "update");
  const canViewPostnatal = hasMatPerm(effectivePermissions, "postnatal", "view");
  const canViewBlood = hasMatPerm(effectivePermissions, "blood_request", "view");

  const [localTab, setLocalTab] = useState<MatWorkspaceTab>(
    canViewAdmissions ? "overview" : canViewNewborns ? "newborns" : "overview",
  );
  const activeTab: MatWorkspaceTab =
    externalTab !== undefined ? mapSidebarTabToMatTab(externalTab) : localTab;

  function setActiveTab(next: MatWorkspaceTab) {
    setLocalTab(next);
    onSelectPortalTab?.(next);
  }
  const [selectedEpisodeId, setSelectedEpisodeId] = useState<string | null>(null);
  const [selectedEpisodeSection, setSelectedEpisodeSection] = useState<
    "overview" | "labour" | "newborns" | "postnatal" | "blood" | "billing" | "discharge"
  >("overview");
  const [selectedNewbornId, setSelectedNewbornId] = useState<string | null>(null);

  // External linked selectors + explicit permission errors
  const [patients, setPatients] = useState<LinkedOptionItem[]>([]);
  const [patientLookupUnavailable, setPatientLookupUnavailable] = useState(false);
  const [patientLookupError, setPatientLookupError] = useState<string | null>(null);

  const [admissions, setAdmissions] = useState<LinkedOptionItem[]>([]);
  const [admissionLookupUnavailable, setAdmissionLookupUnavailable] = useState(false);
  const [admissionLookupError, setAdmissionLookupError] = useState<string | null>(null);

  const [doctors, setDoctors] = useState<LinkedOptionItem[]>([]);
  const [doctorLookupUnavailable, setDoctorLookupUnavailable] = useState(false);
  const [doctorLookupError, setDoctorLookupError] = useState<string | null>(null);

  const [beds, setBeds] = useState<LinkedOptionItem[]>([]);
  const [bedLookupUnavailable, setBedLookupUnavailable] = useState(false);
  const [bedLookupError, setBedLookupError] = useState<string | null>(null);

  const [departments, setDepartments] = useState<LinkedOptionItem[]>([]);
  const [deptLookupUnavailable, setDeptLookupUnavailable] = useState(false);
  const [deptLookupError, setDeptLookupError] = useState<string | null>(null);

  // Episodes tab state
  const [episodes, setEpisodes] = useState<MaternityEpisodeRecord[]>([]);
  const [epPagination, setEpPagination] = useState<PaginationMeta | null>(null);
  const [epPage, setEpPage] = useState(1);
  const [epSearchInput, setEpSearchInput] = useState("");
  const [epAppliedSearch, setEpAppliedSearch] = useState("");
  const [epStatusFilter, setEpStatusFilter] = useState("");
  const [epRiskFilter, setEpRiskFilter] = useState("");
  const [epLoading, setEpLoading] = useState(false);
  const [epError, setEpError] = useState("");

  // Create episode form state
  const [showCreateEp, setShowCreateEp] = useState(false);
  const [newPatientId, setNewPatientId] = useState("");
  const [newAdmissionId, setNewAdmissionId] = useState("");
  const [newDeptId, setNewDeptId] = useState("");
  const [newBedId, setNewBedId] = useState("");
  const [newObstId, setNewObstId] = useState("");
  const [newIndication, setNewIndication] = useState("");
  const [newGravida, setNewGravida] = useState("1");
  const [newPara, setNewPara] = useState("0");
  const [newLiving, setNewLiving] = useState("0");
  const [newAbortions, setNewAbortions] = useState("0");
  const [newGaWeeks, setNewGaWeeks] = useState("");
  const [newGaDays, setNewGaDays] = useState("");
  const [newEddDate, setNewEddDate] = useState("");
  const [newRiskCategory, setNewRiskCategory] = useState("low_risk");
  const [newRhStatus, setNewRhStatus] = useState("unknown");
  const [newAntenatalNotes, setNewAntenatalNotes] = useState("");
  const [creatingEp, setCreatingEp] = useState(false);
  const [createEpError, setCreateEpError] = useState("");
  const [createEpSuccess, setCreateEpSuccess] = useState("");

  // Newborns register tab state
  const [newborns, setNewborns] = useState<NewbornRecord[]>([]);
  const [nbPagination, setNbPagination] = useState<PaginationMeta | null>(null);
  const [nbPage, setNbPage] = useState(1);
  const [nbSearchInput, setNbSearchInput] = useState("");
  const [nbAppliedSearch, setNbAppliedSearch] = useState("");
  const [nbCareFilter, setNbCareFilter] = useState("");
  const [nbLoading, setNbLoading] = useState(false);
  const [nbError, setNbError] = useState("");

  // Postnatal checkups tab state
  const [postnatalList, setPostnatalList] = useState<MaternityPostnatalCheckRecord[]>([]);
  const [pnPagination, setPnPagination] = useState<PaginationMeta | null>(null);
  const [pnPage, setPnPage] = useState(1);
  const [pnSubjectFilter, setPnSubjectFilter] = useState("");
  const [pnEscFilter, setPnEscFilter] = useState("");
  const [pnLoading, setPnLoading] = useState(false);
  const [pnError, setPnError] = useState("");

  // Blood requests tab state
  const [bloodList, setBloodList] = useState<MaternityBloodBankLinkRecord[]>([]);
  const [brPagination, setBrPagination] = useState<PaginationMeta | null>(null);
  const [brPage, setBrPage] = useState(1);
  const [brPriorityFilter, setBrPriorityFilter] = useState("");
  const [brLoading, setBrLoading] = useState(false);
  const [brError, setBrError] = useState("");

  // Billing trace episode selector state
  const [billingEpisodeId, setBillingEpisodeId] = useState("");

  const { getKey, resetKey } = useMatAttemptIdempotency();

  const loadPatients = useCallback(() => {
    void tryFetchMatPatientsLookup().then((r) => {
      setPatients(r.items);
      setPatientLookupUnavailable(r.unavailable);
      setPatientLookupError(r.errorMessage);
    });
  }, []);

  const loadAdmissions = useCallback(() => {
    void tryFetchMatAdmissionsLookup().then((r) => {
      setAdmissions(r.items);
      setAdmissionLookupUnavailable(r.unavailable);
      setAdmissionLookupError(r.errorMessage);
    });
  }, []);

  const loadDoctors = useCallback(() => {
    void tryFetchMatDoctorsLookup().then((r) => {
      setDoctors(r.items);
      setDoctorLookupUnavailable(r.unavailable);
      setDoctorLookupError(r.errorMessage);
    });
  }, []);

  const loadBeds = useCallback(() => {
    void tryFetchMatBedsLookup().then((r) => {
      setBeds(r.items);
      setBedLookupUnavailable(r.unavailable);
      setBedLookupError(r.errorMessage);
    });
  }, []);

  const loadDepartments = useCallback(() => {
    void tryFetchMatDepartmentsLookup().then((r) => {
      setDepartments(r.items);
      setDeptLookupUnavailable(r.unavailable);
      setDeptLookupError(r.errorMessage);
    });
  }, []);

  useEffect(() => {
    if (!canViewAdmissions && !canCreateAdmission) return;
    loadPatients();
    loadAdmissions();
    loadDoctors();
    loadBeds();
    loadDepartments();
  }, [canCreateAdmission, canViewAdmissions, loadAdmissions, loadBeds, loadDepartments, loadDoctors, loadPatients]);

  const loadEpisodes = useCallback(async () => {
    if (!canViewAdmissions) return;
    setEpLoading(true);
    setEpError("");
    try {
      const res = await fetchMatEpisodes({
        page: epPage,
        page_size: 20,
        search: epAppliedSearch,
        status: epStatusFilter,
        risk_category: epRiskFilter,
      });
      setEpisodes(res.items);
      setEpPagination(res.pagination);
      if (!billingEpisodeId && res.items.length > 0) {
        setBillingEpisodeId(res.items[0].id);
      }
    } catch (err) {
      setEpError(extractMatErrorMessage(err));
    } finally {
      setEpLoading(false);
    }
  }, [billingEpisodeId, canViewAdmissions, epAppliedSearch, epPage, epRiskFilter, epStatusFilter]);

  useEffect(() => {
    void loadEpisodes();
  }, [loadEpisodes]);

  const loadNewborns = useCallback(async () => {
    if (!canViewNewborns) return;
    setNbLoading(true);
    setNbError("");
    try {
      const res = await fetchMatNewborns({
        page: nbPage,
        page_size: 20,
        search: nbAppliedSearch,
        care_status: nbCareFilter,
      });
      setNewborns(res.items);
      setNbPagination(res.pagination);
    } catch (err) {
      setNbError(extractMatErrorMessage(err));
    } finally {
      setNbLoading(false);
    }
  }, [canViewNewborns, nbAppliedSearch, nbCareFilter, nbPage]);

  useEffect(() => {
    if (activeTab === "newborns") {
      void loadNewborns();
    }
  }, [activeTab, loadNewborns]);

  const loadPostnatal = useCallback(async () => {
    if (!canViewPostnatal) return;
    setPnLoading(true);
    setPnError("");
    try {
      const res = await fetchMatPostnatalChecks({
        page: pnPage,
        page_size: 20,
        subject_type: pnSubjectFilter,
        escalation_needed: pnEscFilter,
      });
      setPostnatalList(res.items);
      setPnPagination(res.pagination);
    } catch (err) {
      setPnError(extractMatErrorMessage(err));
    } finally {
      setPnLoading(false);
    }
  }, [canViewPostnatal, pnEscFilter, pnPage, pnSubjectFilter]);

  useEffect(() => {
    if (activeTab === "postnatal") {
      void loadPostnatal();
    }
  }, [activeTab, loadPostnatal]);

  const loadBloodRequests = useCallback(async () => {
    if (!canViewBlood) return;
    setBrLoading(true);
    setBrError("");
    try {
      const res = await fetchMatBloodRequests({
        page: brPage,
        page_size: 20,
        priority: brPriorityFilter,
      });
      setBloodList(res.items);
      setBrPagination(res.pagination);
    } catch (err) {
      setBrError(extractMatErrorMessage(err));
    } finally {
      setBrLoading(false);
    }
  }, [brPage, brPriorityFilter, canViewBlood]);

  useEffect(() => {
    if (activeTab === "blood") {
      void loadBloodRequests();
    }
  }, [activeTab, loadBloodRequests]);

  async function handleCreateEpisode(e: FormEvent) {
    e.preventDefault();
    setCreateEpError("");
    setCreateEpSuccess("");
    if (!newIndication.trim()) {
      setCreateEpError("Admission indication is required.");
      return;
    }
    if (!newPatientId.trim() && !newAdmissionId.trim()) {
      setCreateEpError("Provide a maternal patient or an active inpatient admission.");
      return;
    }

    const payload: Record<string, unknown> = {
      admission_indication: newIndication.trim(),
      gravida: Number(newGravida || "1"),
      para: Number(newPara || "0"),
      living_children: Number(newLiving || "0"),
      abortions: Number(newAbortions || "0"),
      risk_category: newRiskCategory,
      rh_status: newRhStatus,
      antenatal_notes: newAntenatalNotes.trim(),
    };
    if (newPatientId.trim()) payload.patient_id = newPatientId.trim();
    if (newAdmissionId.trim()) payload.admission_id = newAdmissionId.trim();
    if (newDeptId.trim()) payload.department_id = newDeptId.trim();
    if (newBedId.trim()) payload.bed_id = newBedId.trim();
    if (newObstId.trim()) payload.attending_obstetrician_id = newObstId.trim();
    if (newGaWeeks !== "") payload.gestational_age_weeks = Number(newGaWeeks);
    if (newGaDays !== "") payload.gestational_age_days = Number(newGaDays);
    if (newEddDate) payload.edd_date = newEddDate;

    const scope = "mat_episode_create";
    const key = getKey(scope, payload);
    setCreatingEp(true);
    try {
      const created = await createMatEpisode(payload, key);
      resetKey(scope);
      setCreateEpSuccess(`Opened maternity episode ${created.episode_number}.`);
      setNewIndication("");
      setNewAntenatalNotes("");
      setShowCreateEp(false);
      setSelectedEpisodeId(created.id);
      setSelectedEpisodeSection("overview");
      await loadEpisodes();
    } catch (err) {
      setCreateEpError(extractMatErrorMessage(err));
    } finally {
      setCreatingEp(false);
    }
  }

  function openEpisodeSection(
    epId: string,
    sec: "overview" | "labour" | "newborns" | "postnatal" | "blood" | "billing" | "discharge" = "overview",
  ) {
    setActiveTab("episodes");
    setSelectedNewbornId(null);
    setSelectedEpisodeId(epId);
    setSelectedEpisodeSection(sec);
  }

  return (
    <div className="space-y-4">
      <nav className="flex flex-wrap gap-2" aria-label="Maternity workspace tabs">
        {(
          [
            ["overview", "Overview", canViewAdmissions],
            ["episodes", "Maternity Episodes", canViewAdmissions],
            ["newborns", "Newborn Register", canViewNewborns],
            ["postnatal", "Postnatal Checkups", canViewPostnatal],
            ["blood", "Blood Requests", canViewBlood],
            ["billing", "Billing Traces", canViewAdmissions],
          ] as Array<[MatWorkspaceTab, string, boolean]>
        )
          .filter(([, , allowed]) => allowed)
          .map(([tab, label]) => (
            <button
              key={tab}
              type="button"
              aria-current={activeTab === tab ? "page" : undefined}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
                activeTab === tab
                  ? "border-primary bg-primary text-primary-foreground shadow-sm"
                  : "border-line text-ink hover:bg-canvas"
              }`}
              onClick={() => {
                setActiveTab(tab);
                setSelectedNewbornId(null);
              }}
            >
              {label}
            </button>
          ))}
      </nav>

      {activeTab === "overview" && (
        <MaternityOverviewPanel
          canView={canViewAdmissions}
          canViewNewborns={canViewNewborns}
          onSelectTab={(nextTab) => {
            setActiveTab(nextTab);
            setSelectedNewbornId(null);
          }}
        />
      )}

      {activeTab === "episodes" && (
        <div className="space-y-4">
          {selectedEpisodeId && (
            <MaternityEpisodeDetailPanel
              episodeId={selectedEpisodeId}
              initialSection={selectedEpisodeSection}
              effectivePermissions={effectivePermissions}
              beds={beds}
              bedLookupUnavailable={bedLookupUnavailable}
              bedLookupError={bedLookupError}
              onRetryBedLookup={loadBeds}
              doctors={doctors}
              doctorLookupUnavailable={doctorLookupUnavailable}
              doctorLookupError={doctorLookupError}
              onSelectNewborn={(nbId) => {
                setSelectedNewbornId(nbId);
                setActiveTab("newborns");
              }}
              onClose={() => setSelectedEpisodeId(null)}
              onUpdated={() => void loadEpisodes()}
            />
          )}

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold">Maternity Episodes &amp; Antenatal Census</h3>
                <p className="text-sm text-muted">
                  Live database episodes linked to IPD admissions, labour outcomes, newborns, and postnatal care.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {canCreateAdmission && (
                  <Button type="button" onClick={() => setShowCreateEp((v) => !v)}>
                    {showCreateEp ? "Close episode form" : "Open maternity episode"}
                  </Button>
                )}
                <Button type="button" variant="secondary" onClick={() => void loadEpisodes()}>
                  Refresh episodes
                </Button>
              </div>
            </div>

            <form
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5 lg:items-end"
              onSubmit={(e) => {
                e.preventDefault();
                setEpPage(1);
                setEpAppliedSearch(epSearchInput.trim());
              }}
            >
              <label className="text-sm lg:col-span-2">
                Search episodes
                <input
                  aria-label="Search maternity episodes"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  placeholder="Episode #, Mother UHID, Mother name, Admission #"
                  value={epSearchInput}
                  onChange={(e) => setEpSearchInput(e.target.value)}
                />
              </label>
              <label className="text-sm">
                Status
                <select
                  aria-label="Episode status filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={epStatusFilter}
                  onChange={(e) => {
                    setEpStatusFilter(e.target.value);
                    setEpPage(1);
                  }}
                >
                  <option value="">All statuses</option>
                  <option value="antenatal_admitted">Antenatal Admitted</option>
                  <option value="in_labour">In Labour</option>
                  <option value="delivered_postnatal">Delivered / Postnatal</option>
                  <option value="discharged">Discharged</option>
                  <option value="referred_out">Referred Out</option>
                  <option value="cancelled">Cancelled</option>
                </select>
              </label>
              <label className="text-sm">
                Risk category
                <select
                  aria-label="Episode risk filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={epRiskFilter}
                  onChange={(e) => {
                    setEpRiskFilter(e.target.value);
                    setEpPage(1);
                  }}
                >
                  <option value="">All risks</option>
                  <option value="low_risk">Low Risk</option>
                  <option value="moderate_risk">Moderate Risk</option>
                  <option value="high_risk">High Risk</option>
                  <option value="critical">Critical</option>
                </select>
              </label>
              <div className="flex gap-2">
                <Button type="submit">Apply</Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setEpSearchInput("");
                    setEpAppliedSearch("");
                    setEpStatusFilter("");
                    setEpRiskFilter("");
                    setEpPage(1);
                  }}
                >
                  Clear
                </Button>
              </div>
            </form>

            {createEpSuccess && (
              <p role="status" className="text-sm text-emerald-700">
                {createEpSuccess}
              </p>
            )}
          </Card>

          {showCreateEp && canCreateAdmission && (
            <Card className="space-y-3 border-teal-300">
              <h4 className="font-semibold">Open Maternity Episode</h4>

              {(patientLookupUnavailable ||
                admissionLookupUnavailable ||
                doctorLookupUnavailable ||
                bedLookupUnavailable ||
                deptLookupUnavailable) && (
                <div role="status" className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                  <p className="font-semibold">
                    External directory permission/lookup errors in {roleCode} (`maternity` workspace) — enter authorized UUIDs below or retry:
                  </p>
                  {patientLookupUnavailable && (
                    <div className="flex items-center justify-between gap-2">
                      <span>Patients (`/patients/`): {patientLookupError}</span>
                      <Button type="button" variant="secondary" className="px-2 py-0.5 text-xs" onClick={loadPatients}>Retry patients</Button>
                    </div>
                  )}
                  {bedLookupUnavailable && (
                    <div className="flex items-center justify-between gap-2">
                      <span>Beds (`/beds/`): {bedLookupError}</span>
                      <Button type="button" variant="secondary" className="px-2 py-0.5 text-xs" onClick={loadBeds}>Retry beds</Button>
                    </div>
                  )}
                  {deptLookupUnavailable && (
                    <div className="flex items-center justify-between gap-2">
                      <span>Departments (`/admin/departments/`): {deptLookupError}</span>
                      <Button type="button" variant="secondary" className="px-2 py-0.5 text-xs" onClick={loadDepartments}>Retry departments</Button>
                    </div>
                  )}
                  {doctorLookupUnavailable && (
                    <div className="flex items-center justify-between gap-2">
                      <span>Doctors (`/appointments/doctors/`): {doctorLookupError}</span>
                      <Button type="button" variant="secondary" className="px-2 py-0.5 text-xs" onClick={loadDoctors}>Retry doctors</Button>
                    </div>
                  )}
                  {admissionLookupUnavailable && (
                    <div className="flex items-center justify-between gap-2">
                      <span>IPD Admissions (`/ipd/admissions/`): {admissionLookupError}</span>
                      <Button type="button" variant="secondary" className="px-2 py-0.5 text-xs" onClick={loadAdmissions}>Retry admissions</Button>
                    </div>
                  )}
                </div>
              )}

              <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" onSubmit={handleCreateEpisode}>
                <label className="text-sm">
                  {!patientLookupUnavailable && patients.length > 0 ? "Mother patient" : "Mother patient (UUID)"}
                  {!patientLookupUnavailable && patients.length > 0 ? (
                    <select aria-label="Mother patient selector" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newPatientId} onChange={(e) => setNewPatientId(e.target.value)}>
                      <option value="">Select maternal patient…</option>
                      {patients.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                    </select>
                  ) : (
                    <input aria-label="Mother patient UUID" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" placeholder="Patient UUID (or select admission)" value={newPatientId} onChange={(e) => setNewPatientId(e.target.value)} />
                  )}
                </label>

                <label className="text-sm">
                  {!admissionLookupUnavailable && admissions.length > 0 ? "Existing IPD admission (optional)" : "Existing IPD admission UUID (optional)"}
                  {!admissionLookupUnavailable && admissions.length > 0 ? (
                    <select aria-label="IPD admission selector" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newAdmissionId} onChange={(e) => setNewAdmissionId(e.target.value)}>
                      <option value="">Direct maternity admission</option>
                      {admissions.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                    </select>
                  ) : (
                    <input aria-label="IPD admission UUID" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" placeholder="Admission UUID (optional)" value={newAdmissionId} onChange={(e) => setNewAdmissionId(e.target.value)} />
                  )}
                </label>

                <label className="text-sm">
                  {!bedLookupUnavailable && beds.length > 0 ? "Maternity bed" : "Maternity bed (UUID)"}
                  {!bedLookupUnavailable && beds.length > 0 ? (
                    <select aria-label="Maternity bed selector" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newBedId} onChange={(e) => setNewBedId(e.target.value)}>
                      <option value="">Assign bed later / optional</option>
                      {beds.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
                    </select>
                  ) : (
                    <input aria-label="Maternity bed UUID" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" placeholder="Clean Maternity Bed UUID (optional)" value={newBedId} onChange={(e) => setNewBedId(e.target.value)} />
                  )}
                </label>

                <label className="text-sm">
                  {!deptLookupUnavailable && departments.length > 0 ? "Department" : "Department (UUID)"}
                  {!deptLookupUnavailable && departments.length > 0 ? (
                    <select aria-label="Maternity department selector" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newDeptId} onChange={(e) => setNewDeptId(e.target.value)}>
                      <option value="">Default Maternity / user department</option>
                      {departments.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
                    </select>
                  ) : (
                    <input aria-label="Maternity department UUID" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" placeholder="Department UUID (optional)" value={newDeptId} onChange={(e) => setNewDeptId(e.target.value)} />
                  )}
                </label>

                <label className="text-sm">
                  {!doctorLookupUnavailable && doctors.length > 0 ? "Attending obstetrician" : "Attending obstetrician (UUID)"}
                  {!doctorLookupUnavailable && doctors.length > 0 ? (
                    <select aria-label="Attending obstetrician selector" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newObstId} onChange={(e) => setNewObstId(e.target.value)}>
                      <option value="">Current clinician (if DoctorProfile)</option>
                      {doctors.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
                    </select>
                  ) : (
                    <input aria-label="Attending obstetrician UUID" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" placeholder="DoctorProfile UUID (optional for doctors)" value={newObstId} onChange={(e) => setNewObstId(e.target.value)} />
                  )}
                </label>

                <label className="text-sm">
                  Risk category
                  <select className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newRiskCategory} onChange={(e) => setNewRiskCategory(e.target.value)}>
                    <option value="low_risk">Low risk</option>
                    <option value="moderate_risk">Moderate risk</option>
                    <option value="high_risk">High risk</option>
                    <option value="critical">Critical</option>
                  </select>
                </label>

                <label className="text-sm">
                  Gravida / Para / Living / Abortions
                  <div className="mt-1 grid grid-cols-4 gap-1">
                    <input aria-label="Gravida" type="number" min={1} className="rounded border border-line px-2 py-1.5" value={newGravida} onChange={(e) => setNewGravida(e.target.value)} title="Gravida" />
                    <input aria-label="Para" type="number" min={0} className="rounded border border-line px-2 py-1.5" value={newPara} onChange={(e) => setNewPara(e.target.value)} title="Para" />
                    <input aria-label="Living children" type="number" min={0} className="rounded border border-line px-2 py-1.5" value={newLiving} onChange={(e) => setNewLiving(e.target.value)} title="Living" />
                    <input aria-label="Abortions" type="number" min={0} className="rounded border border-line px-2 py-1.5" value={newAbortions} onChange={(e) => setNewAbortions(e.target.value)} title="Abortions" />
                  </div>
                </label>

                <label className="text-sm">
                  Gestation (weeks + days)
                  <div className="mt-1 grid grid-cols-2 gap-2">
                    <input aria-label="Gestation weeks" type="number" min={0} max={45} placeholder="Weeks" className="rounded border border-line px-2 py-1.5" value={newGaWeeks} onChange={(e) => setNewGaWeeks(e.target.value)} />
                    <input aria-label="Gestation days" type="number" min={0} max={6} placeholder="Days" className="rounded border border-line px-2 py-1.5" value={newGaDays} onChange={(e) => setNewGaDays(e.target.value)} />
                  </div>
                </label>

                <label className="text-sm">
                  EDD / Rh status
                  <div className="mt-1 grid grid-cols-2 gap-2">
                    <input aria-label="Estimated due date" type="date" className="rounded border border-line px-2 py-1.5" value={newEddDate} onChange={(e) => setNewEddDate(e.target.value)} />
                    <select aria-label="Rh status" className="rounded border border-line bg-surface px-2 py-1.5" value={newRhStatus} onChange={(e) => setNewRhStatus(e.target.value)}>
                      <option value="unknown">Rh Unknown</option>
                      <option value="positive">Rh Positive</option>
                      <option value="negative">Rh Negative</option>
                    </select>
                  </div>
                </label>

                <label className="text-sm sm:col-span-2 lg:col-span-3">
                  Admission indication *
                  <textarea aria-label="Admission indication" className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newIndication} onChange={(e) => setNewIndication(e.target.value)} required />
                </label>

                <label className="text-sm sm:col-span-2 lg:col-span-3">
                  Antenatal notes
                  <textarea className="mt-1 min-h-16 w-full rounded-lg border border-line bg-surface px-3 py-2" value={newAntenatalNotes} onChange={(e) => setNewAntenatalNotes(e.target.value)} />
                </label>

                {createEpError && (
                  <p role="alert" className="sm:col-span-2 lg:col-span-3 rounded border border-red-300 bg-red-50 p-2 text-sm text-red-900">
                    {createEpError}
                  </p>
                )}

                <div className="sm:col-span-2 lg:col-span-3">
                  <Button type="submit" disabled={creatingEp}>
                    {creatingEp ? "Opening episode…" : "Confirm maternity episode"}
                  </Button>
                </div>
              </form>
            </Card>
          )}

          {epLoading ? (
            <LoadingState message="Loading maternity episodes…" />
          ) : epError ? (
            <ErrorState message={epError} onRetry={() => void loadEpisodes()} />
          ) : episodes.length === 0 ? (
            <EmptyState
              title="No matching maternity episodes"
              description="No persisted maternity episodes matched the active filters."
            />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[780px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Episode #</th>
                      <th className="p-2">Mother</th>
                      <th className="p-2">GA / EDD</th>
                      <th className="p-2">Risk</th>
                      <th className="p-2">Status</th>
                      <th className="p-2">Newborns</th>
                      <th className="p-2">Bed</th>
                      <th className="p-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {episodes.map((ep) => (
                      <tr key={ep.id} className="border-b border-line/70">
                        <td className="p-2 font-mono font-semibold">{ep.episode_number}</td>
                        <td className="p-2">
                          <div>{ep.mother_name}</div>
                          <div className="text-xs text-muted">{ep.mother_uhid}</div>
                        </td>
                        <td className="p-2 text-xs">
                          <div>{ep.gestational_age_weeks !== null ? `${ep.gestational_age_weeks}w ${ep.gestational_age_days ?? 0}d` : "—"}</div>
                          <div className="text-muted">{ep.edd_date || "—"}</div>
                        </td>
                        <td className="p-2">
                          <StatusBadge
                            label={ep.risk_category}
                            tone={ep.risk_category === "critical" ? "error" : ep.risk_category === "high_risk" ? "warn" : "ok"}
                          />
                        </td>
                        <td className="p-2">
                          <StatusBadge
                            label={ep.status}
                            tone={ep.status === "cancelled" ? "error" : ep.status === "discharged" ? "ok" : "neutral"}
                          />
                        </td>
                        <td className="p-2">{ep.newborn_count}</td>
                        <td className="p-2 text-xs">{ep.current_bed_code || "—"}</td>
                        <td className="p-2">
                          <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={() => openEpisodeSection(ep.id, "overview")}>
                            Open episode
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {epPagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>
                    Page {epPagination.page} of {epPagination.total_pages} ({epPagination.total_count} episodes)
                  </span>
                  <div className="flex gap-2">
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!epPagination.has_previous} onClick={() => setEpPage((p) => Math.max(1, p - 1))}>
                      Previous
                    </Button>
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!epPagination.has_next} onClick={() => setEpPage((p) => p + 1)}>
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "newborns" && (
        <div className="space-y-4">
          {selectedNewbornId && (
            <MaternityNewbornDetailPanel
              newbornId={selectedNewbornId}
              canUpdate={canUpdateNewborn}
              onClose={() => setSelectedNewbornId(null)}
              onUpdated={() => void loadNewborns()}
            />
          )}

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold">Newborn Register</h3>
                <p className="text-sm text-muted">
                  Hospital- &amp; department-scoped newborn birth records linked to maternal UHID and guardian lineage.
                </p>
              </div>
              <Button type="button" variant="secondary" onClick={() => void loadNewborns()}>
                Refresh newborns
              </Button>
            </div>

            <form
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 lg:items-end"
              onSubmit={(e) => {
                e.preventDefault();
                setNbPage(1);
                setNbAppliedSearch(nbSearchInput.trim());
              }}
            >
              <label className="text-sm lg:col-span-2">
                Search newborns
                <input
                  aria-label="Search newborns"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  placeholder="Newborn #, Newborn UHID, Mother UHID, Episode #"
                  value={nbSearchInput}
                  onChange={(e) => setNbSearchInput(e.target.value)}
                />
              </label>
              <label className="text-sm">
                Care status
                <select
                  aria-label="Newborn care status filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={nbCareFilter}
                  onChange={(e) => {
                    setNbCareFilter(e.target.value);
                    setNbPage(1);
                  }}
                >
                  <option value="">All care statuses</option>
                  <option value="rooming_in_stable">Rooming-in stable</option>
                  <option value="observation_nursery">Observation nursery</option>
                  <option value="nicu_admitted">NICU admitted</option>
                  <option value="discharged">Discharged</option>
                  <option value="referred_out">Referred out</option>
                  <option value="expired">Expired</option>
                </select>
              </label>
              <Button type="submit">Apply</Button>
            </form>
          </Card>

          {nbLoading ? (
            <LoadingState message="Loading newborn records…" />
          ) : nbError ? (
            <ErrorState message={nbError} onRetry={() => void loadNewborns()} />
          ) : newborns.length === 0 ? (
            <EmptyState title="No newborn records found" description="No authorized newborn birth records match your filters." />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[740px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Record #</th>
                      <th className="p-2">Newborn / UHID</th>
                      <th className="p-2">Mother / Episode</th>
                      <th className="p-2">Birth Order</th>
                      <th className="p-2">Weight / APGAR</th>
                      <th className="p-2">Status</th>
                      <th className="p-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {newborns.map((nb) => (
                      <tr key={nb.id} className="border-b border-line/70">
                        <td className="p-2 font-mono font-semibold">{nb.newborn_record_number}</td>
                        <td className="p-2">
                          <div>{nb.newborn_name}</div>
                          <div className="text-xs font-mono text-muted">{nb.newborn_uhid}</div>
                        </td>
                        <td className="p-2 text-xs">
                          <div>{nb.mother_name} ({nb.mother_uhid})</div>
                          <div className="font-mono text-muted">{nb.episode_number || nb.episode}</div>
                        </td>
                        <td className="p-2">#{nb.birth_order}/{nb.plurality_total}</td>
                        <td className="p-2 text-xs">
                          {nb.birth_weight_grams ? `${nb.birth_weight_grams} g` : "—"} · {nb.apgar_1_min ?? "—"}/{nb.apgar_5_min ?? "—"}
                        </td>
                        <td className="p-2"><StatusBadge label={nb.care_status} tone={nb.care_status === "nicu_admitted" ? "warn" : "ok"} /></td>
                        <td className="p-2">
                          <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={() => setSelectedNewbornId(nb.id)}>
                            Open newborn detail
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {nbPagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>Page {nbPagination.page} of {nbPagination.total_pages} ({nbPagination.total_count} newborns)</span>
                  <div className="flex gap-2">
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!nbPagination.has_previous} onClick={() => setNbPage((p) => Math.max(1, p - 1))}>Previous</Button>
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!nbPagination.has_next} onClick={() => setNbPage((p) => p + 1)}>Next</Button>
                  </div>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "postnatal" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold">Postnatal Checkups</h3>
                <p className="text-sm text-muted">Maternal and authorized newborn postnatal monitoring synchronized with Nursing.</p>
              </div>
              <Button type="button" variant="secondary" onClick={() => void loadPostnatal()}>Refresh checkups</Button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-sm">
                Subject type
                <select aria-label="Postnatal subject filter" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnSubjectFilter} onChange={(e) => { setPnSubjectFilter(e.target.value); setPnPage(1); }}>
                  <option value="">All authorized subjects</option>
                  <option value="maternal">Maternal</option>
                  {canViewNewborns && <option value="newborn">Newborn</option>}
                </select>
              </label>
              <label className="text-sm">
                Escalation filter
                <select aria-label="Postnatal escalation filter" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={pnEscFilter} onChange={(e) => { setPnEscFilter(e.target.value); setPnPage(1); }}>
                  <option value="">All checks</option>
                  <option value="true">Escalations only</option>
                  <option value="false">Routine non-escalated</option>
                </select>
              </label>
            </div>
          </Card>

          {pnLoading ? (
            <LoadingState message="Loading postnatal checkups…" />
          ) : pnError ? (
            <ErrorState message={pnError} onRetry={() => void loadPostnatal()} />
          ) : postnatalList.length === 0 ? (
            <EmptyState title="No postnatal checkups found" description="Open an episode to record maternal or newborn postnatal checks." />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Check #</th>
                      <th className="p-2">Episode</th>
                      <th className="p-2">Subject</th>
                      <th className="p-2">Vitals</th>
                      <th className="p-2">Escalation</th>
                      <th className="p-2">Recorded</th>
                      <th className="p-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {postnatalList.map((chk) => (
                      <tr key={chk.id} className="border-b border-line/70">
                        <td className="p-2 font-mono font-semibold">{chk.check_number}</td>
                        <td className="p-2 font-mono text-xs">{chk.episode_number || chk.episode}</td>
                        <td className="p-2 text-xs">{chk.subject_type}{chk.newborn_record_number ? ` (${chk.newborn_record_number})` : ""}</td>
                        <td className="p-2 text-xs">T:{chk.temperature_c ?? "—"} P:{chk.pulse_bpm ?? "—"} BP:{chk.systolic_bp_mmhg ?? "—"}/{chk.diastolic_bp_mmhg ?? "—"}</td>
                        <td className="p-2"><StatusBadge label={chk.escalation_needed ? "Escalated" : "Routine"} tone={chk.escalation_needed ? "error" : "ok"} /></td>
                        <td className="p-2 text-xs">{new Date(chk.recorded_at).toLocaleString()}</td>
                        <td className="p-2">
                          <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={() => openEpisodeSection(chk.episode, "postnatal")}>
                            Open episode
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {pnPagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>Page {pnPagination.page} of {pnPagination.total_pages} ({pnPagination.total_count} checkups)</span>
                  <div className="flex gap-2">
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!pnPagination.has_previous} onClick={() => setPnPage((p) => Math.max(1, p - 1))}>Previous</Button>
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!pnPagination.has_next} onClick={() => setPnPage((p) => p + 1)}>Next</Button>
                  </div>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "blood" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold">Obstetric Blood Request Tracking</h3>
                <p className="text-sm text-muted">FR-BBK intake links scoped to authorized maternity episodes (`424` fail-closed on unit issue).</p>
              </div>
              <Button type="button" variant="secondary" onClick={() => void loadBloodRequests()}>Refresh requests</Button>
            </div>
            <label className="block max-w-xs text-sm">
              Priority filter
              <select aria-label="Blood priority filter" className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2" value={brPriorityFilter} onChange={(e) => { setBrPriorityFilter(e.target.value); setBrPage(1); }}>
                <option value="">All priorities</option>
                <option value="routine">Routine</option>
                <option value="urgent">Urgent</option>
              </select>
            </label>
          </Card>

          {brLoading ? (
            <LoadingState message="Loading obstetric blood requests…" />
          ) : brError ? (
            <ErrorState message={brError} onRetry={() => void loadBloodRequests()} />
          ) : bloodList.length === 0 ? (
            <EmptyState title="No obstetric blood requests found" description="Open a maternity episode to submit/link a Blood Bank request." />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Episode</th>
                      <th className="p-2">Mother UHID</th>
                      <th className="p-2">Component &amp; Qty</th>
                      <th className="p-2">Category</th>
                      <th className="p-2">Priority</th>
                      <th className="p-2">BBK Status</th>
                      <th className="p-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bloodList.map((br) => (
                      <tr key={br.id} className="border-b border-line/70">
                        <td className="p-2 font-mono text-xs">{br.episode_number || br.episode}</td>
                        <td className="p-2 font-mono text-xs">{br.mother_uhid || "—"}</td>
                        <td className="p-2">{br.component} × {br.quantity}</td>
                        <td className="p-2 text-xs">{br.indication_category}</td>
                        <td className="p-2"><StatusBadge label={br.priority} tone={br.priority === "urgent" ? "warn" : "neutral"} /></td>
                        <td className="p-2"><StatusBadge label={br.status} tone="warn" /></td>
                        <td className="p-2">
                          <Button type="button" variant="secondary" className="px-2 py-1 text-xs" onClick={() => openEpisodeSection(br.episode, "blood")}>
                            Open in episode
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {brPagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>Page {brPagination.page} of {brPagination.total_pages} ({brPagination.total_count} requests)</span>
                  <div className="flex gap-2">
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!brPagination.has_previous} onClick={() => setBrPage((p) => Math.max(1, p - 1))}>Previous</Button>
                    <Button type="button" variant="secondary" className="px-2 py-1 text-xs" disabled={!brPagination.has_next} onClick={() => setBrPage((p) => p + 1)}>Next</Button>
                  </div>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "billing" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h3 className="text-lg font-semibold">Maternity Billing Trace &amp; Charge Ledger</h3>
            <p className="text-sm text-muted">Select an authorized episode to inspect persisted charge traces (`MaternityBillingTrace`) and post tariff-verified IPD charges.</p>
            <label className="block max-w-md text-sm">
              Maternity episode
              <select
                aria-label="Billing trace episode selector"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={billingEpisodeId}
                onChange={(e) => setBillingEpisodeId(e.target.value)}
              >
                <option value="">Select episode…</option>
                {episodes.map((ep) => (
                  <option key={ep.id} value={ep.id}>
                    {ep.episode_number} · {ep.mother_name} ({ep.status})
                  </option>
                ))}
              </select>
            </label>
          </Card>

          {billingEpisodeId ? (
            <MaternityEpisodeDetailPanel
              episodeId={billingEpisodeId}
              initialSection="billing"
              effectivePermissions={effectivePermissions}
              beds={beds}
              bedLookupUnavailable={bedLookupUnavailable}
              bedLookupError={bedLookupError}
              onRetryBedLookup={loadBeds}
              doctors={doctors}
              doctorLookupUnavailable={doctorLookupUnavailable}
              doctorLookupError={doctorLookupError}
              onSelectNewborn={(nbId) => {
                setSelectedNewbornId(nbId);
                setActiveTab("newborns");
              }}
              onClose={() => setActiveTab("overview")}
              onUpdated={() => void loadEpisodes()}
            />
          ) : (
            <EmptyState title="No maternity episodes loaded" description="Open Maternity Episodes or create an episode to manage billing traces." />
          )}
        </div>
      )}
    </div>
  );
}
