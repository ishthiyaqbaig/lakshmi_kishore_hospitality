import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { CalendarClock, Plus, Power, UserPlus } from "lucide-react";

import { FormField } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  listDepartments,
  listServiceCatalog,
  listSpecializations,
  type AdminDepartment,
  type AdminServiceCatalogItem,
  type AdminSpecialization,
} from "@/features/administration/api";
import type { DashboardLanguage } from "@/lib/i18n/translations";
import type { ApiErrorEnvelope } from "@/lib/api/client";

import {
  createAppointmentIdempotencyKey,
  createDoctorProfileApi,
  createDoctorScheduleApi,
  listAppointmentDoctorsApi,
  listDoctorSchedulesApi,
  listEligibleDoctorStaffApi,
  updateDoctorProfileApi,
  updateDoctorScheduleApi,
} from "./api";
import type {
  DoctorProfileItem,
  DoctorScheduleSummary,
  EligibleStaffUser,
} from "./types";

const WEEKDAYS = {
  en: ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
  te: ["", "సోమవారం", "మంగళవారం", "బుధవారం", "గురువారం", "శుక్రవారం", "శనివారం", "ఆదివారం"],
};

const TEXT = {
  en: {
    profilesHeading: "Doctor Profiles & Weekly Schedules",
    profilesSub:
      "Create doctor scheduling profiles from active staff accounts, toggle booking availability, and manage weekly IST OPD windows.",
    newProfileTitle: "Add Doctor Profile",
    staffUserLabel: "Active staff account",
    regNumberLabel: "Medical registration #",
    deptLabel: "Clinical department",
    specLabel: "Specialization (optional)",
    durationLabel: "Slot duration (min)",
    roomLabel: "OPD room label",
    serviceLabel: "Default consultation service",
    addDoctorBtn: "Create doctor profile",
    savingDoctorBtn: "Creating...",
    doctorListTitle: "Configured Doctor Profiles",
    schedulesFor: "Weekly OPD Schedules for",
    selectDoctorPrompt: "Select a doctor profile to view or edit weekly schedules.",
    weekdayLabel: "Weekday",
    startTimeLabel: "Start time (IST)",
    endTimeLabel: "End time (IST)",
    effectiveFromLabel: "Effective from",
    effectiveToLabel: "Effective to (optional)",
    addScheduleBtn: "Add schedule window",
    savingScheduleBtn: "Adding...",
    pauseBooking: "Pause booking",
    enableBooking: "Enable booking",
    deactivate: "Deactivate",
    activate: "Activate",
    available: "Available",
    paused: "Paused",
    active: "Active",
    inactive: "Inactive",
  },
  te: {
    profilesHeading: "వైద్యుల ప్రొఫైల్స్ & వారపు షెడ్యూల్స్",
    profilesSub:
      "క్రియాశీల సిబ్బంది ఖాతాల నుండి డాక్టర్ ప్రొఫైల్స్ సృష్టించండి, బుకింగ్ లభ్యతను మార్చండి మరియు వారపు IST షెడ్యూల్స్ నిర్వహించండి.",
    newProfileTitle: "కొత్త డాక్టర్ ప్రొఫైల్ జోడించండి",
    staffUserLabel: "సిబ్బంది ఖాతా",
    regNumberLabel: "వైద్య నమోదు సంఖ్య",
    deptLabel: "క్లినికల్ విభాగం",
    specLabel: "స్పెషలైజేషన్ (ఐచ్ఛికం)",
    durationLabel: "స్లాట్ వ్యవధి (నిమిషాలు)",
    roomLabel: "OPD గది లేబుల్",
    serviceLabel: "డిఫాల్ట్ కన్సల్టేషన్ సేవ",
    addDoctorBtn: "డాక్టర్ ప్రొఫైల్ సృష్టించండి",
    savingDoctorBtn: "సృష్టిస్తోంది...",
    doctorListTitle: "నమోదైన డాక్టర్ ప్రొఫైల్స్",
    schedulesFor: "వారపు OPD షెడ్యూల్స్:",
    selectDoctorPrompt: "వారపు షెడ్యూల్స్ చూడటానికి ఒక డాక్టర్ ప్రొఫైల్‌ను ఎంచుకోండి.",
    weekdayLabel: "వారం రోజు",
    startTimeLabel: "ప్రారంభ సమయం (IST)",
    endTimeLabel: "ముగింపు సమయం (IST)",
    effectiveFromLabel: "అమలు ప్రారంభ తేదీ",
    effectiveToLabel: "అమలు ముగింపు తేదీ (ఐచ్ఛికం)",
    addScheduleBtn: "షెడ్యూల్ జోడించండి",
    savingScheduleBtn: "జోడిస్తోంది...",
    pauseBooking: "బుకింగ్ ఆపండి",
    enableBooking: "బుకింగ్ ప్రారంభించండి",
    deactivate: "నిష్క్రియం చేయి",
    activate: "సక్రియం చేయి",
    available: "అందుబాటులో",
    paused: "నిలిపివేయబడింది",
    active: "సక్రియం",
    inactive: "నిష్క్రియం",
  },
};

function todayIso(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function formatErr(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const e = err as ApiErrorEnvelope;
    return e.error?.message || "Operation failed.";
  }
  return "Request failed.";
}

export function DoctorScheduleManager({
  language = "en",
  onChanged,
}: {
  language?: DashboardLanguage;
  onChanged?: () => void;
}) {
  const t = TEXT[language === "te" ? "te" : "en"];
  const dayNames = WEEKDAYS[language === "te" ? "te" : "en"];

  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [selectedDoctorId, setSelectedDoctorId] = useState("");
  const [schedules, setSchedules] = useState<DoctorScheduleSummary[]>([]);
  const [eligibleStaff, setEligibleStaff] = useState<EligibleStaffUser[]>([]);
  const [departments, setDepartments] = useState<AdminDepartment[]>([]);
  const [specializations, setSpecializations] = useState<AdminSpecialization[]>([]);
  const [services, setServices] = useState<AdminServiceCatalogItem[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create DoctorProfile form
  const [staffUserId, setStaffUserId] = useState("");
  const [regNumber, setRegNumber] = useState("");
  const [deptId, setDeptId] = useState("");
  const [specId, setSpecId] = useState("");
  const [durationMin, setDurationMin] = useState(15);
  const [roomLabel, setRoomLabel] = useState("OPD Room 1");
  const [defaultSvcCode, setDefaultSvcCode] = useState("CONS-OPD-GEN");
  const [submittingDoc, setSubmittingDoc] = useState(false);

  // Create DoctorSchedule form
  const [weekday, setWeekday] = useState(1);
  const [startTime, setStartTime] = useState("09:00");
  const [endTime, setEndTime] = useState("12:00");
  const [slotDuration, setSlotDuration] = useState(15);
  const [effectiveFrom, setEffectiveFrom] = useState(todayIso);
  const [effectiveTo, setEffectiveTo] = useState("");
  const [submittingSched, setSubmittingSched] = useState(false);

  const docIdempRef = useRef<{ fp: string; key: string } | null>(null);
  const schedIdempRef = useRef<{ fp: string; key: string } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [docRes, staffRes, deptRes, specRes, svcRes] = await Promise.all([
        listAppointmentDoctorsApi({ include_inactive_schedules: true, page_size: 100 }),
        listEligibleDoctorStaffApi(),
        listDepartments(),
        listSpecializations(),
        listServiceCatalog(),
      ]);
      setDoctors(docRes.items);
      if (docRes.items.length > 0) {
        setSelectedDoctorId((prev) => prev || docRes.items[0].id);
      }
      setEligibleStaff(staffRes);
      if (staffRes.length > 0) {
        setStaffUserId((prev) => prev || staffRes[0].id);
      }
      const clinicalDepts = deptRes.filter((d) => d.is_clinical && d.is_active);
      setDepartments(clinicalDepts);
      if (clinicalDepts.length > 0) {
        setDeptId((prev) => prev || clinicalDepts[0].id);
      }
      setSpecializations(specRes.filter((s) => s.is_active));
      const consultServices = svcRes.filter(
        (s) => s.is_active && s.service_category.toUpperCase() === "CONSULTATION",
      );
      setServices(consultServices);
      if (consultServices.length > 0) {
        setDefaultSvcCode((prev) => prev || consultServices[0].service_code);
      }
    } catch (err) {
      setError(formatErr(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadSchedules = useCallback(async (doctorId: string) => {
    if (!doctorId) {
      setSchedules([]);
      return;
    }
    try {
      const rows = await listDoctorSchedulesApi(doctorId);
      setSchedules(rows);
    } catch (err) {
      setError(formatErr(err));
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (selectedDoctorId) {
      void loadSchedules(selectedDoctorId);
    }
  }, [loadSchedules, selectedDoctorId]);

  const selectedDoctor = doctors.find((d) => d.id === selectedDoctorId) || null;

  const handleCreateDoctor = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!staffUserId || !regNumber.trim() || !deptId) {
      setError("Staff user, registration number, and clinical department are required.");
      return;
    }
    const payload = {
      user_id: staffUserId,
      registration_number: regNumber.trim(),
      department_id: deptId,
      specialization_id: specId || null,
      consultation_duration_minutes: durationMin,
      consultation_room_label: roomLabel.trim(),
      default_service_code: defaultSvcCode.trim(),
      is_available_for_booking: true,
    };
    const fp = JSON.stringify(payload);
    if (!docIdempRef.current || docIdempRef.current.fp !== fp) {
      docIdempRef.current = { fp, key: createAppointmentIdempotencyKey("docprof") };
    }
    setSubmittingDoc(true);
    try {
      const res = await createDoctorProfileApi(payload, docIdempRef.current.key);
      docIdempRef.current = null;
      setRegNumber("");
      setSelectedDoctorId(res.data.id);
      setNotice(`Doctor profile created for ${res.data.display_name}.`);
      await loadAll();
      onChanged?.();
    } catch (err) {
      setError(formatErr(err));
    } finally {
      setSubmittingDoc(false);
    }
  };

  const handleToggleDoctorAvailability = async (doc: DoctorProfileItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await updateDoctorProfileApi(doc.id, {
        is_available_for_booking: !doc.is_available_for_booking,
      });
      setDoctors((prev) => prev.map((d) => (d.id === doc.id ? res.data : d)));
      setNotice(
        `${res.data.display_name}: ${res.data.is_available_for_booking ? "booking enabled" : "booking paused"}.`,
      );
      onChanged?.();
    } catch (err) {
      setError(formatErr(err));
    }
  };

  const handleCreateSchedule = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!selectedDoctor) return;

    const payload = {
      weekday,
      start_time: startTime,
      end_time: endTime,
      slot_duration_minutes: slotDuration,
      effective_from: effectiveFrom,
      effective_to: effectiveTo.trim() ? effectiveTo.trim() : null,
      is_active: true,
    };
    const fp = `${selectedDoctor.id}:${JSON.stringify(payload)}`;
    if (!schedIdempRef.current || schedIdempRef.current.fp !== fp) {
      schedIdempRef.current = { fp, key: createAppointmentIdempotencyKey("sched") };
    }
    setSubmittingSched(true);
    try {
      await createDoctorScheduleApi(selectedDoctor.id, payload, schedIdempRef.current.key);
      schedIdempRef.current = null;
      setNotice(`Schedule added for ${selectedDoctor.display_name} (${dayNames[weekday]} ${startTime}–${endTime}).`);
      await Promise.all([loadSchedules(selectedDoctor.id), loadAll()]);
      onChanged?.();
    } catch (err) {
      setError(formatErr(err));
    } finally {
      setSubmittingSched(false);
    }
  };

  const handleToggleSchedule = async (sched: DoctorScheduleSummary) => {
    if (!selectedDoctor) return;
    setError(null);
    setNotice(null);
    try {
      await updateDoctorScheduleApi(sched.id, { is_active: !sched.is_active });
      await Promise.all([loadSchedules(selectedDoctor.id), loadAll()]);
      setNotice(`Schedule ${sched.is_active ? "deactivated" : "activated"}.`);
      onChanged?.();
    } catch (err) {
      setError(formatErr(err));
    }
  };

  if (loading) return <LoadingState message="Loading doctor profiles and schedules..." />;

  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-lg font-semibold text-ink">{t.profilesHeading}</h3>
        <p className="text-sm text-muted">{t.profilesSub}</p>
      </div>

      {error && <ErrorState message={error} onRetry={() => void loadAll()} />}
      {notice && (
        <div
          role="status"
          className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900"
        >
          {notice}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card className="space-y-4">
          <div className="flex items-center gap-2">
            <UserPlus className="h-4 w-4 text-primary" aria-hidden="true" />
            <h4 className="text-base font-semibold text-ink">{t.newProfileTitle}</h4>
          </div>
          {eligibleStaff.length === 0 ? (
            <EmptyState
              title="No unassigned active staff users"
              description="All active staff accounts already have a DoctorProfile configured."
            />
          ) : (
            <form onSubmit={(e) => void handleCreateDoctor(e)} className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <FormField id="doc-staff-user" label={t.staffUserLabel} required>
                  <select
                    id="doc-staff-user"
                    value={staffUserId}
                    onChange={(e) => setStaffUserId(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  >
                    {eligibleStaff.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.full_name} ({u.username})
                      </option>
                    ))}
                  </select>
                </FormField>

                <FormField id="doc-reg-no" label={t.regNumberLabel} required>
                  <input
                    id="doc-reg-no"
                    type="text"
                    value={regNumber}
                    onChange={(e) => setRegNumber(e.target.value)}
                    placeholder="APMC-2026-101"
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  />
                </FormField>

                <FormField id="doc-dept" label={t.deptLabel} required>
                  <select
                    id="doc-dept"
                    value={deptId}
                    onChange={(e) => setDeptId(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  >
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name} ({d.code})
                      </option>
                    ))}
                  </select>
                </FormField>

                <FormField id="doc-spec" label={t.specLabel}>
                  <select
                    id="doc-spec"
                    value={specId}
                    onChange={(e) => setSpecId(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  >
                    <option value="">None</option>
                    {specializations.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </FormField>

                <FormField id="doc-duration" label={t.durationLabel}>
                  <input
                    id="doc-duration"
                    type="number"
                    min={5}
                    max={120}
                    value={durationMin}
                    onChange={(e) => setDurationMin(Number(e.target.value) || 15)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  />
                </FormField>

                <FormField id="doc-room" label={t.roomLabel}>
                  <input
                    id="doc-room"
                    type="text"
                    value={roomLabel}
                    onChange={(e) => setRoomLabel(e.target.value)}
                    className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                  />
                </FormField>
              </div>

              <FormField id="doc-service" label={t.serviceLabel}>
                <select
                  id="doc-service"
                  value={defaultSvcCode}
                  onChange={(e) => setDefaultSvcCode(e.target.value)}
                  className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
                >
                  <option value="">None</option>
                  {services.map((s) => (
                    <option key={s.id} value={s.service_code}>
                      {s.service_code} — {s.name}
                    </option>
                  ))}
                </select>
              </FormField>

              <div className="flex justify-end">
                <Button type="submit" disabled={submittingDoc}>
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {submittingDoc ? t.savingDoctorBtn : t.addDoctorBtn}
                </Button>
              </div>
            </form>
          )}
        </Card>

        <Card className="space-y-3">
          <h4 className="text-base font-semibold text-ink">
            {t.doctorListTitle} ({doctors.length})
          </h4>
          {doctors.length === 0 ? (
            <EmptyState
              title="No doctor profiles found"
              description="Create a doctor profile to configure OPD scheduling."
            />
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
              {doctors.map((doc) => {
                const isSelected = doc.id === selectedDoctorId;
                return (
                  <div
                    key={doc.id}
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 ${
                      isSelected ? "border-primary bg-primary/5" : "border-line bg-canvas"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedDoctorId(doc.id)}
                      className="text-left"
                    >
                      <div className="font-medium text-ink">{doc.display_name}</div>
                      <div className="text-xs text-muted">
                        {doc.department_name} • {doc.registration_number} •{" "}
                        {doc.consultation_duration_minutes}m
                      </div>
                    </button>
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={doc.is_available_for_booking ? t.available : t.paused}
                        tone={doc.is_available_for_booking ? "ok" : "warn"}
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => void handleToggleDoctorAvailability(doc)}
                      >
                        <Power className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        {doc.is_available_for_booking ? t.pauseBooking : t.enableBooking}
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      </div>

      <Card className="space-y-4">
        <div className="flex items-center gap-2">
          <CalendarClock className="h-4 w-4 text-primary" aria-hidden="true" />
          <h4 className="text-base font-semibold text-ink">
            {selectedDoctor
              ? `${t.schedulesFor} ${selectedDoctor.display_name}`
              : t.selectDoctorPrompt}
          </h4>
        </div>

        {selectedDoctor && (
          <>
            <form
              onSubmit={(e) => void handleCreateSchedule(e)}
              className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-canvas p-4 md:grid-cols-6"
            >
              <FormField id="sched-weekday" label={t.weekdayLabel}>
                <select
                  id="sched-weekday"
                  value={weekday}
                  onChange={(e) => setWeekday(Number(e.target.value))}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                >
                  {[1, 2, 3, 4, 5, 6, 7].map((d) => (
                    <option key={d} value={d}>
                      {dayNames[d]}
                    </option>
                  ))}
                </select>
              </FormField>

              <FormField id="sched-start" label={t.startTimeLabel}>
                <input
                  id="sched-start"
                  type="time"
                  value={startTime}
                  onChange={(e) => setStartTime(e.target.value)}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="sched-end" label={t.endTimeLabel}>
                <input
                  id="sched-end"
                  type="time"
                  value={endTime}
                  onChange={(e) => setEndTime(e.target.value)}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="sched-slot-min" label={t.durationLabel}>
                <input
                  id="sched-slot-min"
                  type="number"
                  min={5}
                  max={120}
                  value={slotDuration}
                  onChange={(e) => setSlotDuration(Number(e.target.value) || 15)}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="sched-eff-from" label={t.effectiveFromLabel}>
                <input
                  id="sched-eff-from"
                  type="date"
                  value={effectiveFrom}
                  onChange={(e) => setEffectiveFrom(e.target.value)}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                />
              </FormField>

              <FormField id="sched-eff-to" label={t.effectiveToLabel}>
                <input
                  id="sched-eff-to"
                  type="date"
                  value={effectiveTo}
                  onChange={(e) => setEffectiveTo(e.target.value)}
                  className="w-full rounded-lg border border-line bg-card px-2.5 py-2 text-sm text-ink"
                />
              </FormField>

              <div className="md:col-span-6 flex justify-end">
                <Button type="submit" disabled={submittingSched}>
                  <Plus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {submittingSched ? t.savingScheduleBtn : t.addScheduleBtn}
                </Button>
              </div>
            </form>

            {schedules.length === 0 ? (
              <EmptyState
                title="No schedules configured"
                description="Add at least one weekly IST OPD schedule window above to enable slot generation."
              />
            ) : (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {schedules.map((s) => (
                  <div
                    key={s.id}
                    className="flex items-center justify-between rounded-xl border border-line bg-canvas p-3"
                  >
                    <div>
                      <div className="font-medium text-ink">
                        {dayNames[s.weekday]} • {s.start_time}–{s.end_time}
                      </div>
                      <div className="text-xs text-muted">
                        {s.slot_duration_minutes}m slots • from {s.effective_from}
                        {s.effective_to ? ` to ${s.effective_to}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={s.is_active ? t.active : t.inactive}
                        tone={s.is_active ? "ok" : "neutral"}
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => void handleToggleSchedule(s)}
                      >
                        {s.is_active ? t.deactivate : t.activate}
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </Card>
    </div>
  );
}
