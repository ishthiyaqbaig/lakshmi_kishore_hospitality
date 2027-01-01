import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import type { EffectivePermission } from "@/features/modules/moduleRegistry";
import {
  extractOtErrorMessage,
  fetchOtRooms,
  fetchOtSurgeries,
  scheduleOtSurgery,
  tryFetchAdmissionsLookup,
  tryFetchDoctorsLookup,
  tryFetchPatientsLookup,
} from "./api";
import { useAttemptIdempotency } from "./idempotency";
import { OtAvailabilityPanel } from "./OtAvailabilityPanel";
import { OtChecklistPanel } from "./OtChecklistPanel";
import { OtDashboardPanel } from "./OtDashboardPanel";
import { OtRoomsPanel } from "./OtRoomsPanel";
import { OtSurgeryDetailPanel } from "./OtSurgeryDetailPanel";
import { OtUtilizationPanel } from "./OtUtilizationPanel";
import type {
  LinkedOptionItem,
  OtLateralityValue,
  OtRoomRecord,
  OtSurgeryRecord,
  OtUrgencyValue,
  PaginationMeta,
} from "./types";

export type OtWorkspaceTab =
  | "overview"
  | "worklist"
  | "checklists"
  | "rooms"
  | "availability"
  | "utilization";

const VALID_SUBVIEWS = new Set<OtWorkspaceTab>(["rooms", "availability", "utilization"]);

function mapSidebarTabToOtView(tab?: string): OtWorkspaceTab {
  if (tab === "Checklists") return "checklists";
  if (tab === "Schedule") return "worklist";
  if (tab === "Theatre Rooms") return "rooms";
  if (tab === "Availability Check") return "availability";
  if (tab === "Utilization Report") return "utilization";
  return "overview";
}

function hasPerm(
  perms: readonly EffectivePermission[],
  resource: string,
  action: string,
): boolean {
  return perms.some(
    (p) => p.module_code === "FR-OT" && p.resource_code === resource && p.action === action,
  );
}

export function OperationTheatreWorkspace({
  effectivePermissions,
  roleCode,
  activeTab: externalTab,
  activeSubView,
  onSelectView,
}: {
  effectivePermissions: readonly EffectivePermission[];
  roleCode: string;
  activeTab?: string;
  activeSubView?: string | null;
  onSelectView?: (view: OtWorkspaceTab) => void;
}) {
  const canViewSurgeries = hasPerm(effectivePermissions, "surgery", "view");
  const canCreateSurgery = hasPerm(effectivePermissions, "surgery", "create");
  const canViewRooms = hasPerm(effectivePermissions, "room", "view");
  const canConfigureRooms = hasPerm(effectivePermissions, "room", "configure");
  const canCleanRooms = hasPerm(effectivePermissions, "room", "update");
  const canViewChecklist = hasPerm(effectivePermissions, "checklist", "view");
  const canUpdateChecklist = hasPerm(effectivePermissions, "checklist", "update");

  const [localTab, setLocalTab] = useState<OtWorkspaceTab>(
    canViewSurgeries ? "worklist" : canViewRooms ? "rooms" : "worklist",
  );
  const resolvedSubView =
    activeSubView && VALID_SUBVIEWS.has(activeSubView as OtWorkspaceTab)
      ? (activeSubView as OtWorkspaceTab)
      : null;
  const activeTab: OtWorkspaceTab =
    externalTab !== undefined
      ? resolvedSubView ?? mapSidebarTabToOtView(externalTab)
      : localTab;

  function selectView(view: OtWorkspaceTab) {
    setLocalTab(view);
    onSelectView?.(view);
  }
  const [selectedSurgeryId, setSelectedSurgeryId] = useState<string | null>(null);

  // Shared lookup caches
  const [rooms, setRooms] = useState<OtRoomRecord[]>([]);
  const [loadingRooms, setLoadingRooms] = useState(false);
  const [roomsError, setRoomsError] = useState("");
  const [patients, setPatients] = useState<LinkedOptionItem[]>([]);
  const [patientLookupUnavailable, setPatientLookupUnavailable] = useState(false);
  const [patientLookupError, setPatientLookupError] = useState<string | null>(null);
  const [admissions, setAdmissions] = useState<LinkedOptionItem[]>([]);
  const [admissionLookupUnavailable, setAdmissionLookupUnavailable] = useState(false);
  const [admissionLookupError, setAdmissionLookupError] = useState<string | null>(null);
  const [doctors, setDoctors] = useState<LinkedOptionItem[]>([]);
  const [doctorLookupUnavailable, setDoctorLookupUnavailable] = useState(false);
  const [doctorLookupError, setDoctorLookupError] = useState<string | null>(null);

  // Worklist query & state
  const [surgeries, setSurgeries] = useState<OtSurgeryRecord[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta | null>(null);
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [urgencyFilter, setUrgencyFilter] = useState("");
  const [roomFilter, setRoomFilter] = useState("");
  const [loadingList, setLoadingList] = useState(false);
  const [listError, setListError] = useState("");

  // Schedule form state
  const [showSchedule, setShowSchedule] = useState(false);
  const [schedPatientId, setSchedPatientId] = useState("");
  const [schedAdmissionId, setSchedAdmissionId] = useState("");
  const [schedEncounterId, setSchedEncounterId] = useState("");
  const [schedRoomId, setSchedRoomId] = useState("");
  const [schedSurgeonId, setSchedSurgeonId] = useState("");
  const [schedAnaId, setSchedAnaId] = useState("");
  const [schedProcedureName, setSchedProcedureName] = useState("");
  const [schedProcedureCode, setSchedProcedureCode] = useState("");
  const [schedDiagnosis, setSchedDiagnosis] = useState("");
  const [schedStart, setSchedStart] = useState("");
  const [schedEnd, setSchedEnd] = useState("");
  const [schedUrgency, setSchedUrgency] = useState<OtUrgencyValue>("elective");
  const [schedLaterality, setSchedLaterality] = useState<OtLateralityValue>("not_applicable");
  const [schedServiceCode, setSchedServiceCode] = useState("");
  const [schedNotes, setSchedNotes] = useState("");
  const [scheduling, setScheduling] = useState(false);
  const [scheduleError, setScheduleError] = useState("");
  const [scheduleSuccess, setScheduleSuccess] = useState("");

  const { getKey, resetKey } = useAttemptIdempotency();

  const loadLookupRooms = useCallback(async () => {
    if (!canViewRooms) return;
    setLoadingRooms(true);
    setRoomsError("");
    try {
      const res = await fetchOtRooms({ page: 1, page_size: 100 });
      setRooms(res.items);
    } catch (err) {
      setRoomsError(extractOtErrorMessage(err));
    } finally {
      setLoadingRooms(false);
    }
  }, [canViewRooms]);

  useEffect(() => {
    void loadLookupRooms();
  }, [loadLookupRooms]);

  useEffect(() => {
    if (!canViewSurgeries && !canCreateSurgery) return;
    void tryFetchPatientsLookup().then((r) => {
      setPatients(r.items);
      setPatientLookupUnavailable(r.unavailable);
      setPatientLookupError(r.errorMessage);
    });
    void tryFetchAdmissionsLookup().then((r) => {
      setAdmissions(r.items);
      setAdmissionLookupUnavailable(r.unavailable);
      setAdmissionLookupError(r.errorMessage);
    });
    void tryFetchDoctorsLookup().then((r) => {
      setDoctors(r.items);
      setDoctorLookupUnavailable(r.unavailable);
      setDoctorLookupError(r.errorMessage);
    });
  }, [canCreateSurgery, canViewSurgeries]);

  const loadSurgeries = useCallback(async () => {
    if (!canViewSurgeries) return;
    setLoadingList(true);
    setListError("");
    try {
      const res = await fetchOtSurgeries({
        page,
        page_size: 20,
        search: appliedSearch,
        status: statusFilter,
        urgency: urgencyFilter,
        ot_room_id: roomFilter,
      });
      setSurgeries(res.items);
      setPagination(res.pagination);
    } catch (err) {
      setListError(extractOtErrorMessage(err));
    } finally {
      setLoadingList(false);
    }
  }, [appliedSearch, canViewSurgeries, page, roomFilter, statusFilter, urgencyFilter]);

  useEffect(() => {
    void loadSurgeries();
  }, [loadSurgeries]);

  function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    setPage(1);
    setAppliedSearch(searchInput.trim());
  }

  function handleClearFilters() {
    setSearchInput("");
    setAppliedSearch("");
    setStatusFilter("");
    setUrgencyFilter("");
    setRoomFilter("");
    setPage(1);
  }

  async function handleScheduleSubmit(e: FormEvent) {
    e.preventDefault();
    setScheduleError("");
    setScheduleSuccess("");

    if (!schedAdmissionId.trim() && !schedEncounterId.trim() && !schedPatientId.trim()) {
      setScheduleError("Provide a patient, admission, or encounter ID.");
      return;
    }
    if (!schedRoomId.trim() || !schedSurgeonId.trim()) {
      setScheduleError("OT room and primary surgeon are required.");
      return;
    }
    if (!schedStart || !schedEnd || new Date(schedEnd) <= new Date(schedStart)) {
      setScheduleError("Scheduled end time must be strictly after start time.");
      return;
    }

    const payload: Record<string, unknown> = {
      ot_room_id: schedRoomId.trim(),
      primary_surgeon_id: schedSurgeonId.trim(),
      procedure_name: schedProcedureName.trim(),
      procedure_code: schedProcedureCode.trim(),
      preop_diagnosis: schedDiagnosis.trim(),
      scheduled_start_at: schedStart,
      scheduled_end_at: schedEnd,
      urgency: schedUrgency,
      laterality: schedLaterality,
      service_code: schedServiceCode.trim(),
      notes: schedNotes.trim(),
    };
    if (schedAdmissionId.trim()) payload.admission_id = schedAdmissionId.trim();
    if (schedEncounterId.trim()) payload.encounter_id = schedEncounterId.trim();
    if (schedPatientId.trim()) payload.patient_id = schedPatientId.trim();
    if (schedAnaId.trim()) payload.anaesthetist_id = schedAnaId.trim();

    const idempKey = getKey("ot:schedule", payload);
    setScheduling(true);
    try {
      const created = await scheduleOtSurgery(payload, idempKey);
      resetKey("ot:schedule");
      setScheduleSuccess(`Surgery ${created.surgery_number} scheduled (${created.status}).`);
      setSchedProcedureName("");
      setSchedProcedureCode("");
      setSchedDiagnosis("");
      setSchedNotes("");
      setShowSchedule(false);
      await loadSurgeries();
    } catch (err) {
      setScheduleError(extractOtErrorMessage(err));
    } finally {
      setScheduling(false);
    }
  }

  if (!canViewSurgeries && !canViewRooms && !canViewChecklist) {
    return (
      <Card role="status">
        <h3 className="font-semibold">No authorized Operation Theatre views</h3>
        <p className="mt-1 text-sm text-muted">
          The active backend workspace grant does not include FR-OT surgery, room, or checklist view permissions.
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <nav className="flex flex-wrap gap-2" aria-label="Operation Theatre workspace tabs">
        <button
          type="button"
          aria-current={activeTab === "overview" ? "page" : undefined}
          className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
            activeTab === "overview"
              ? "border-primary bg-primary text-primary-foreground shadow-sm"
              : "border-line text-ink hover:bg-canvas"
          }`}
          onClick={() => selectView("overview")}
        >
          OT Dashboard
        </button>
        {canViewSurgeries && (
          <button
            type="button"
            aria-current={activeTab === "worklist" ? "page" : undefined}
            className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
              activeTab === "worklist"
                ? "border-primary bg-primary text-primary-foreground shadow-sm"
                : "border-line text-ink hover:bg-canvas"
            }`}
            onClick={() => selectView("worklist")}
          >
            Surgery Worklist
          </button>
        )}
        {canViewChecklist && (
          <button
            type="button"
            aria-current={activeTab === "checklists" ? "page" : undefined}
            className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
              activeTab === "checklists"
                ? "border-primary bg-primary text-primary-foreground shadow-sm"
                : "border-line text-ink hover:bg-canvas"
            }`}
            onClick={() => selectView("checklists")}
          >
            OT Checklists
          </button>
        )}
        {canViewRooms && (
          <button
            type="button"
            aria-current={activeTab === "rooms" ? "page" : undefined}
            className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
              activeTab === "rooms"
                ? "border-primary bg-primary text-primary-foreground shadow-sm"
                : "border-line text-ink hover:bg-canvas"
            }`}
            onClick={() => selectView("rooms")}
          >
            Theatre Rooms
          </button>
        )}
        {canViewSurgeries && (
          <>
            <button
              type="button"
              aria-current={activeTab === "availability" ? "page" : undefined}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
                activeTab === "availability"
                  ? "border-primary bg-primary text-primary-foreground shadow-sm"
                  : "border-line text-ink hover:bg-canvas"
              }`}
              onClick={() => selectView("availability")}
            >
              Availability Check
            </button>
            <button
              type="button"
              aria-current={activeTab === "utilization" ? "page" : undefined}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
                activeTab === "utilization"
                  ? "border-primary bg-primary text-primary-foreground shadow-sm"
                  : "border-line text-ink hover:bg-canvas"
              }`}
              onClick={() => selectView("utilization")}
            >
              Utilization Report
            </button>
          </>
        )}
      </nav>

      {activeTab === "overview" && (
        <OtDashboardPanel
          surgeries={surgeries}
          totalSurgeriesCount={pagination?.total_count ?? null}
          rooms={rooms}
          loadingSurgeries={loadingList}
          surgeriesError={listError}
          loadingRooms={loadingRooms}
          roomsError={roomsError}
          canViewSurgeries={canViewSurgeries}
          canViewRooms={canViewRooms}
          canViewChecklist={canViewChecklist}
          roleCode={roleCode}
          onRefresh={() => {
            void loadSurgeries();
            void loadLookupRooms();
          }}
          onNavigateView={(view) => selectView(view)}
          onOpenSurgery={(surgeryId, view) => {
            setSelectedSurgeryId(surgeryId);
            selectView(view);
          }}
        />
      )}

      {activeTab === "checklists" && (
        <OtChecklistPanel
          surgeries={surgeries}
          loadingList={loadingList}
          listError={listError}
          selectedSurgeryId={selectedSurgeryId}
          onSelectSurgeryId={(id) => setSelectedSurgeryId(id)}
          canViewSurgeries={canViewSurgeries}
          canViewChecklist={canViewChecklist}
          canUpdateChecklist={canUpdateChecklist}
          onRefreshList={() => void loadSurgeries()}
          onOpenInWorklist={(id) => {
            setSelectedSurgeryId(id);
            selectView("worklist");
          }}
          onUpdated={() => {
            void loadSurgeries();
            void loadLookupRooms();
          }}
        />
      )}

      {activeTab === "worklist" && !canViewSurgeries && (
        <EmptyState
          title="Surgery worklist restricted"
          description="Your active FR-OT grant does not include surgical case schedule visibility."
        />
      )}

      {activeTab === "worklist" && canViewSurgeries && (
        <div className="space-y-4">
          {selectedSurgeryId ? (
            <OtSurgeryDetailPanel
              surgeryId={selectedSurgeryId}
              effectivePermissions={effectivePermissions}
              rooms={rooms}
              doctors={doctors}
              doctorLookupUnavailable={doctorLookupUnavailable}
              onClose={() => setSelectedSurgeryId(null)}
              onUpdated={() => {
                void loadSurgeries();
                void loadLookupRooms();
              }}
            />
          ) : null}

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-lg font-semibold">Surgical Case Schedule</h3>
                <p className="text-sm text-muted">
                  Live database schedule with conflict-free theatre & surgeon slots and safety gates.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {canCreateSurgery && (
                  <Button type="button" onClick={() => setShowSchedule((v) => !v)}>
                    {showSchedule ? "Close booking form" : "Schedule surgery"}
                  </Button>
                )}
                <Button type="button" variant="secondary" onClick={() => void loadSurgeries()}>
                  Refresh list
                </Button>
              </div>
            </div>

            <form
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6 lg:items-end"
              onSubmit={handleSearchSubmit}
            >
              <label className="text-sm lg:col-span-2">
                Search cases
                <input
                  aria-label="Search OT cases"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  placeholder="Surgery #, UHID, patient, procedure, room"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                />
              </label>
              <label className="text-sm">
                Status
                <select
                  aria-label="Surgery status filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={statusFilter}
                  onChange={(e) => {
                    setStatusFilter(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value="">All statuses</option>
                  <option value="active">All active cases</option>
                  <option value="scheduled">Scheduled</option>
                  <option value="preop_ready">Pre-Op Ready</option>
                  <option value="in_theatre">In Theatre</option>
                  <option value="recovery">PACU Recovery</option>
                  <option value="completed">Completed</option>
                  <option value="postponed">Postponed</option>
                  <option value="cancelled">Cancelled</option>
                </select>
              </label>
              <label className="text-sm">
                Urgency
                <select
                  aria-label="Surgery urgency filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={urgencyFilter}
                  onChange={(e) => {
                    setUrgencyFilter(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value="">All urgencies</option>
                  <option value="elective">Elective</option>
                  <option value="urgent">Urgent</option>
                  <option value="emergency">Emergency</option>
                </select>
              </label>
              <label className="text-sm">
                Theatre room
                <select
                  aria-label="Surgery room filter"
                  className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                  value={roomFilter}
                  onChange={(e) => {
                    setRoomFilter(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value="">All rooms</option>
                  {rooms.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.room_code}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex gap-2">
                <Button type="submit">Apply</Button>
                <Button type="button" variant="secondary" onClick={handleClearFilters}>
                  Clear
                </Button>
              </div>
            </form>

            {scheduleSuccess && (
              <p role="status" className="text-sm text-emerald-700">
                {scheduleSuccess}
              </p>
            )}
          </Card>

          {showSchedule && canCreateSurgery && (
            <Card className="space-y-3 border-teal-300">
              <div>
                <h4 className="font-semibold">Schedule OT Surgery</h4>
                {(patientLookupUnavailable || admissionLookupUnavailable || doctorLookupUnavailable) && (
                  <div
                    role="status"
                    className="mt-2 space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950"
                  >
                    <p className="font-medium">
                      External directory selector(s) returned restricted/unavailable responses from {roleCode} OT workspace; UUID fallback inputs are active below:
                    </p>
                    {patientLookupUnavailable && (
                      <p>
                        Patient lookup (`/patients/`): {patientLookupError || "Unavailable"}
                      </p>
                    )}
                    {admissionLookupUnavailable && (
                      <p>
                        Admission lookup (`/ipd/admissions/`): {admissionLookupError || "Unavailable"}
                      </p>
                    )}
                    {doctorLookupUnavailable && (
                      <p>
                        Doctor lookup (`/appointments/doctors/`): {doctorLookupError || "Unavailable"}
                      </p>
                    )}
                  </div>
                )}
              </div>
              <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" onSubmit={handleScheduleSubmit}>
                <label className="text-sm">
                  {!patientLookupUnavailable && patients.length > 0
                    ? "Patient"
                    : "Patient (UUID Fallback)"}
                  {!patientLookupUnavailable && patients.length > 0 ? (
                    <select
                      aria-label="Schedule patient selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedPatientId}
                      onChange={(e) => setSchedPatientId(e.target.value)}
                    >
                      <option value="">Select patient…</option>
                      {patients.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="Schedule patient UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Patient UUID Fallback (or select admission)"
                      value={schedPatientId}
                      onChange={(e) => setSchedPatientId(e.target.value)}
                    />
                  )}
                </label>

                <label className="text-sm">
                  {!admissionLookupUnavailable && admissions.length > 0
                    ? "Inpatient admission (IPD)"
                    : "Inpatient admission (UUID Fallback)"}
                  {!admissionLookupUnavailable && admissions.length > 0 ? (
                    <select
                      aria-label="Schedule admission selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedAdmissionId}
                      onChange={(e) => setSchedAdmissionId(e.target.value)}
                    >
                      <option value="">Day-care / OPD (optional)</option>
                      {admissions.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="Schedule admission UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Admission UUID Fallback (optional)"
                      value={schedAdmissionId}
                      onChange={(e) => setSchedAdmissionId(e.target.value)}
                    />
                  )}
                </label>

                <label className="text-sm">
                  OT room *
                  <select
                    aria-label="Schedule OT room selector"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedRoomId}
                    onChange={(e) => setSchedRoomId(e.target.value)}
                    required
                  >
                    <option value="">Select OT room…</option>
                    {rooms.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.room_code} · {r.name} ({r.status})
                      </option>
                    ))}
                  </select>
                </label>

                <label className="text-sm">
                  {!doctorLookupUnavailable && doctors.length > 0
                    ? "Primary surgeon *"
                    : "Primary surgeon * (UUID Fallback)"}
                  {!doctorLookupUnavailable && doctors.length > 0 ? (
                    <select
                      aria-label="Schedule primary surgeon selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedSurgeonId}
                      onChange={(e) => setSchedSurgeonId(e.target.value)}
                      required
                    >
                      <option value="">Select surgeon…</option>
                      {doctors.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="Schedule primary surgeon UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Primary surgeon DoctorProfile UUID Fallback *"
                      value={schedSurgeonId}
                      onChange={(e) => setSchedSurgeonId(e.target.value)}
                      required
                    />
                  )}
                </label>

                <label className="text-sm">
                  {!doctorLookupUnavailable && doctors.length > 0
                    ? "Anaesthetist"
                    : "Anaesthetist (UUID Fallback)"}
                  {!doctorLookupUnavailable && doctors.length > 0 ? (
                    <select
                      aria-label="Schedule anaesthetist selector"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedAnaId}
                      onChange={(e) => setSchedAnaId(e.target.value)}
                    >
                      <option value="">Assign later / optional</option>
                      {doctors.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      aria-label="Schedule anaesthetist UUID"
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      placeholder="Anaesthetist DoctorProfile UUID (optional)"
                      value={schedAnaId}
                      onChange={(e) => setSchedAnaId(e.target.value)}
                    />
                  )}
                </label>

                <label className="text-sm">
                  Encounter ID (optional)
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    placeholder="OPD Encounter UUID (optional)"
                    value={schedEncounterId}
                    onChange={(e) => setSchedEncounterId(e.target.value)}
                  />
                </label>

                <label className="text-sm sm:col-span-2">
                  Procedure name *
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedProcedureName}
                    onChange={(e) => setSchedProcedureName(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Procedure code
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedProcedureCode}
                    onChange={(e) => setSchedProcedureCode(e.target.value)}
                  />
                </label>
                <label className="text-sm sm:col-span-2">
                  Pre-operative diagnosis *
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedDiagnosis}
                    onChange={(e) => setSchedDiagnosis(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Service code (tariff)
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedServiceCode}
                    onChange={(e) => setSchedServiceCode(e.target.value)}
                  />
                </label>

                <label className="text-sm">
                  Scheduled start *
                  <input
                    aria-label="Scheduled start"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedStart}
                    onChange={(e) => setSchedStart(e.target.value)}
                    required
                  />
                </label>
                <label className="text-sm">
                  Scheduled end *
                  <input
                    aria-label="Scheduled end"
                    type="datetime-local"
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedEnd}
                    onChange={(e) => setSchedEnd(e.target.value)}
                    required
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="text-sm">
                    Urgency
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedUrgency}
                      onChange={(e) => setSchedUrgency(e.target.value as OtUrgencyValue)}
                    >
                      <option value="elective">Elective</option>
                      <option value="urgent">Urgent</option>
                      <option value="emergency">Emergency</option>
                    </select>
                  </label>
                  <label className="text-sm">
                    Laterality
                    <select
                      className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                      value={schedLaterality}
                      onChange={(e) => setSchedLaterality(e.target.value as OtLateralityValue)}
                    >
                      <option value="not_applicable">N/A</option>
                      <option value="left">Left</option>
                      <option value="right">Right</option>
                      <option value="bilateral">Bilateral</option>
                    </select>
                  </label>
                </div>

                <label className="text-sm sm:col-span-2 lg:col-span-3">
                  Scheduling notes
                  <textarea
                    className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                    value={schedNotes}
                    onChange={(e) => setSchedNotes(e.target.value)}
                  />
                </label>

                {scheduleError && (
                  <p role="alert" className="sm:col-span-2 lg:col-span-3 rounded border border-red-300 bg-red-50 p-2 text-sm text-red-900">
                    {scheduleError}
                  </p>
                )}

                <div className="sm:col-span-2 lg:col-span-3">
                  <Button type="submit" disabled={scheduling}>
                    {scheduling ? "Scheduling…" : "Confirm surgery schedule"}
                  </Button>
                </div>
              </form>
            </Card>
          )}

          {loadingList ? (
            <LoadingState message="Loading Operation Theatre worklist…" />
          ) : listError ? (
            <ErrorState message={listError} onRetry={() => void loadSurgeries()} />
          ) : surgeries.length === 0 ? (
            <EmptyState
              title="No matching OT surgeries"
              description="No Operation Theatre cases match the active filters or workspace scope."
            />
          ) : (
            <Card className="space-y-3">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[780px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase text-muted">
                      <th className="p-2">Surgery #</th>
                      <th className="p-2">Patient</th>
                      <th className="p-2">Procedure</th>
                      <th className="p-2">Room</th>
                      <th className="p-2">Surgeon</th>
                      <th className="p-2">Scheduled</th>
                      <th className="p-2">Gates (C/P/S/W)</th>
                      <th className="p-2">Status</th>
                      <th className="p-2">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {surgeries.map((s) => (
                      <tr key={s.id} className="border-b border-line/70">
                        <td className="p-2 font-mono font-semibold">{s.surgery_number}</td>
                        <td className="p-2">
                          <div>{s.patient_name}</div>
                          <div className="text-xs text-muted">{s.patient_uhid}</div>
                        </td>
                        <td className="p-2">
                          <div>{s.procedure_name}</div>
                          <div className="text-xs text-muted capitalize">{s.urgency}</div>
                        </td>
                        <td className="p-2">{s.ot_room_code}</td>
                        <td className="p-2">{s.primary_surgeon_name}</td>
                        <td className="p-2 text-xs">
                          {new Date(s.scheduled_start_at).toLocaleString()}
                        </td>
                        <td className="p-2 font-mono text-xs">
                          {[
                            s.consent_verified ? "C" : "-",
                            s.preop_assessment_completed ? "P" : "-",
                            s.cssd_sterile_verified ? "S" : "-",
                            s.who_checklist_completed ? "W" : "-",
                          ].join("/")}
                        </td>
                        <td className="p-2">
                          <StatusBadge
                            label={s.status}
                            tone={
                              s.status === "cancelled"
                                ? "error"
                                : s.status === "completed"
                                  ? "ok"
                                  : "neutral"
                            }
                          />
                        </td>
                        <td className="p-2">
                          <Button
                            type="button"
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            onClick={() => setSelectedSurgeryId(s.id)}
                          >
                            {selectedSurgeryId === s.id ? "Viewing" : "Open clinical detail"}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {pagination && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                  <span>
                    Page {pagination.page} of {pagination.total_pages} ({pagination.total_count} surgeries)
                  </span>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={!pagination.has_previous}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={!pagination.has_next}
                      onClick={() => setPage((p) => p + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {activeTab === "rooms" && (
        <OtRoomsPanel
          canView={canViewRooms}
          canConfigure={canConfigureRooms}
          canClean={canCleanRooms}
          roleCode={roleCode}
          onRoomsChanged={() => void loadLookupRooms()}
        />
      )}

      {activeTab === "availability" && (
        <OtAvailabilityPanel
          rooms={rooms}
          doctors={doctors}
          doctorLookupUnavailable={doctorLookupUnavailable}
          doctorLookupError={doctorLookupError}
        />
      )}

      {activeTab === "utilization" && (
        <OtUtilizationPanel canView={canViewSurgeries} rooms={rooms} />
      )}
    </div>
  );
}
