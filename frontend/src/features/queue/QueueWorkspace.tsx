import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  Bell,
  CheckCircle2,
  Monitor,
  RefreshCw,
} from "lucide-react";

import { DataTable } from "@/components/shared/DataTable";
import { FormField } from "@/components/shared/FormControls";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { ApiErrorEnvelope } from "@/lib/api/client";
import { buildWebSocketUrl, type RealtimeEnvelope } from "@/lib/realtime/socket";

import { listAppointmentDoctorsApi } from "@/features/appointments/api";
import type { DoctorProfileItem } from "@/features/appointments/types";
import { listPatientsApi } from "@/features/patients/api";
import type { PatientSummary, PreferredLanguage } from "@/features/patients/types";

import {
  callQueueTokenApi,
  createQueueIdempotencyKey,
  createQueueTokenApi,
  ensureWalkInEncounterApi,
  getQueueDisplayApi,
  listQueueTokensApi,
  recallQueueTokenApi,
  skipQueueTokenApi,
  updateQueueTokenPriorityApi,
} from "./api";
import type { QueueDisplayBoard, QueueTokenItem, QueueTokenStatus } from "./types";

const LABELS = {
  en: {
    heading: "Queue & Token Management",
    subtitle:
      "Manage department OPD queue tokens, walk-in tokens, call/recall/skip transitions, and zero-PHI queue display board.",
    issueTitle: "Issue walk-in queue token",
    patientLabel: "Patient",
    deptDoctorLabel: "Doctor / department",
    counterLabel: "Allowlisted counter label (optional)",
    priorityLabel: "Priority (1 highest – 5 lowest)",
    issueButton: "Issue token",
    issuingButton: "Issuing...",
    tokensTitle: "Department queue worklist",
    statusFilter: "Filter status",
    boardTitle: "Queue display board",
    boardNote: "Shows token numbers and counters only. Patient details stay private.",
    callAction: "Call",
    recallAction: "Recall",
    skipAction: "Skip",
    linkEncounterAction: "Link Encounter",
    linkEncounterSubmit: "Confirm link encounter",
    linkingButton: "Linking...",
  },
  te: {
    heading: "క్యూ మరియు టోకెన్ నిర్వహణ (Queue Management)",
    subtitle:
      "OPD క్యూ టోకెన్లు, వాక్-ఇన్ టోకెన్లు, కాల్/రీకాల్/స్కిప్ చర్యలు మరియు సురక్షిత డిస్‌ప్లే బోర్డును నిర్వహించండి.",
    issueTitle: "వాక్-ఇన్ క్యూ టోకెన్ జారీ చేయండి",
    patientLabel: "రోగి (Patient)",
    deptDoctorLabel: "వైద్యుడు / విభాగం",
    counterLabel: "అనుమతించబడిన కౌంటర్ పేరు (ఐచ్ఛికం)",
    priorityLabel: "ప్రాధాన్యత (1–5)",
    issueButton: "టోకెన్ జారీ చేయండి",
    issuingButton: "జారీ అవుతోంది...",
    tokensTitle: "విభాగం క్యూ జాబితా",
    statusFilter: "స్థితి వడపోత",
    boardTitle: "క్యూ డిస్‌ప్లే బోర్డ్",
    boardNote: "టోకెన్ నంబర్లు మరియు కౌంటర్లు మాత్రమే చూపిస్తుంది. రోగి వివరాలు గోప్యంగా ఉంటాయి.",
    callAction: "పిలువు (Call)",
    recallAction: "మళ్లీ పిలువు (Recall)",
    skipAction: "దాటు (Skip)",
    linkEncounterAction: "ఎన్కౌంటర్ లింక్",
    linkEncounterSubmit: "ఎన్కౌంటర్ లింక్ నిర్ధారించండి",
    linkingButton: "లింక్ అవుతోంది...",
  },
};

function extractErr(err: unknown): string {
  if (err && typeof err === "object" && "error" in err) {
    const apiErr = err as ApiErrorEnvelope;
    return apiErr.error?.message || "Queue request failed.";
  }
  return "Unable to reach NextCare Queue API.";
}

function tokenTone(status: QueueTokenStatus): "ok" | "warn" | "error" | "neutral" {
  switch (status) {
    case "called":
    case "recalled":
    case "in_service":
    case "completed":
      return "ok";
    case "waiting":
    case "skipped":
      return "warn";
    case "cancelled":
      return "error";
    default:
      return "neutral";
  }
}

export function QueueWorkspace({
  language = "en",
}: {
  language?: PreferredLanguage;
}) {
  const t = LABELS[language];

  const [doctors, setDoctors] = useState<DoctorProfileItem[]>([]);
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [patientQuery, setPatientQuery] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState("");
  const [selectedDoctorId, setSelectedDoctorId] = useState("");
  const [selectedCounterLabel, setSelectedCounterLabel] = useState("");
  const [priority, setPriority] = useState(3);

  const [tokens, setTokens] = useState<QueueTokenItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [board, setBoard] = useState<QueueDisplayBoard | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const [loadingInit, setLoadingInit] = useState(true);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [skipTarget, setSkipTarget] = useState<QueueTokenItem | null>(null);
  const [skipReason, setSkipReason] = useState("");
  const [linkTarget, setLinkTarget] = useState<QueueTokenItem | null>(null);
  const [linkDoctorId, setLinkDoctorId] = useState("");
  const [linkVisitType, setLinkVisitType] = useState<"new" | "follow_up" | "urgent">("new");
  const [linkReason, setLinkReason] = useState("");
  const [linkingEncounter, setLinkingEncounter] = useState(false);
  const [priorityTarget, setPriorityTarget] = useState<QueueTokenItem | null>(null);
  const [priorityValue, setPriorityValue] = useState(3);
  const [savingPriority, setSavingPriority] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const createIdempRef = useRef<{ fp: string; key: string } | null>(null);

  const selectedDoctor = doctors.find((d) => d.id === selectedDoctorId) || doctors[0] || null;
  const activeDeptId = selectedDoctor?.department_id;

  const loadMasters = useCallback(async () => {
    setLoadingInit(true);
    try {
      const [docRes, patRes] = await Promise.all([
        listAppointmentDoctorsApi({ available_only: true, page_size: 50 }),
        listPatientsApi({ page_size: 20 }),
      ]);
      setDoctors(docRes.items);
      if (docRes.items.length > 0) {
        const firstDocId = docRes.items[0].id;
        setSelectedDoctorId((prev) => prev || firstDocId);
      }
      setPatients(patRes.data);
      if (patRes.data.length > 0) {
        const firstPatId = patRes.data[0].id;
        setSelectedPatientId((prev) => prev || firstPatId);
      }
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLoadingInit(false);
    }
  }, []);

  const loadQueueAndBoard = useCallback(async () => {
    setLoadingQueue(true);
    try {
      const [tokRes, boardRes] = await Promise.all([
        listQueueTokensApi({
          department_id: activeDeptId,
          status: statusFilter || undefined,
          page_size: 50,
        }),
        getQueueDisplayApi({ department_id: activeDeptId }),
      ]);
      setTokens(tokRes.items);
      setTotalCount(tokRes.totalCount);
      setBoard(boardRes.data);
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLoadingQueue(false);
    }
  }, [activeDeptId, statusFilter]);

  useEffect(() => {
    void loadMasters();
  }, [loadMasters]);

  useEffect(() => {
    if (loadingInit) return;
    void loadQueueAndBoard();
  }, [loadQueueAndBoard, loadingInit]);

  // Scoped WebSocket invalidation listener -> authoritative REST resync
  useEffect(() => {
    if (typeof WebSocket === "undefined") return;
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(buildWebSocketUrl("/workspace/reception/"));
    } catch {
      return;
    }
    socket.onopen = () => {
      setWsConnected(true);
      void loadQueueAndBoard();
    };
    socket.onmessage = (event) => {
      try {
        const msg = JSON.parse(String(event.data)) as RealtimeEnvelope;
        if (
          msg.event_type?.startsWith("queue.token.") ||
          msg.event_type === "appointment.status_changed"
        ) {
          void loadQueueAndBoard();
        }
      } catch {
        // Ignore malformed non-JSON control messages
      }
    };
    socket.onclose = () => {
      setWsConnected(false);
    };
    return () => {
      socket?.close();
    };
  }, [loadQueueAndBoard]);

  const handleIssueToken = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!selectedPatientId || !selectedDoctor) {
      setError("Select patient and department/doctor to issue a queue token.");
      return;
    }
    const payload = {
      patient_id: selectedPatientId,
      department_id: selectedDoctor.department_id,
      doctor_id: selectedDoctor.id,
      priority,
      counter_label: selectedCounterLabel.trim() || undefined,
    };
    const fp = JSON.stringify(payload);
    if (!createIdempRef.current || createIdempRef.current.fp !== fp) {
      createIdempRef.current = {
        fp,
        key: createQueueIdempotencyKey("token"),
      };
    }
    setIssuing(true);
    try {
      const res = await createQueueTokenApi(payload, createIdempRef.current.key);
      createIdempRef.current = null;
      setNotice(`Token ${res.data.display_token} issued (${res.data.status}).`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setIssuing(false);
    }
  };

  const handleSearchPatients = async () => {
    const query = patientQuery.trim();
    if (!query) {
      setError("Enter a patient name, UHID, or phone number to search.");
      return;
    }
    setError(null);
    try {
      const response = await listPatientsApi({ search: query, page_size: 20 });
      setPatients(response.data);
      setSelectedPatientId(response.data[0]?.id || "");
      if (response.data.length === 0) setNotice("No matching patients found.");
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleCall = async (token: QueueTokenItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await callQueueTokenApi(token.id, {
        counter_label: selectedCounterLabel.trim() || undefined,
        expected_version: token.version,
      });
      setNotice(`Token ${res.data.display_token} called.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleRecall = async (token: QueueTokenItem) => {
    setError(null);
    setNotice(null);
    try {
      const res = await recallQueueTokenApi(token.id, {
        counter_label: selectedCounterLabel.trim() || undefined,
        expected_version: token.version,
      });
      setNotice(`Token ${res.data.display_token} recalled.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleConfirmSkip = async (e: FormEvent) => {
    e.preventDefault();
    if (!skipTarget) return;
    const cleaned = skipReason.trim();
    if (!cleaned) {
      setError("Skip reason is required.");
      return;
    }
    setError(null);
    try {
      const res = await skipQueueTokenApi(skipTarget.id, {
        reason: cleaned,
        expected_version: skipTarget.version,
      });
      setSkipTarget(null);
      setSkipReason("");
      setNotice(`Token ${res.data.display_token} marked skipped.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    }
  };

  const handleConfirmPriority = async (e: FormEvent) => {
    e.preventDefault();
    if (!priorityTarget) return;
    setError(null);
    setSavingPriority(true);
    try {
      const res = await updateQueueTokenPriorityApi(priorityTarget.id, {
        priority: priorityValue,
        expected_version: priorityTarget.version,
      });
      setPriorityTarget(null);
      setNotice(`Token ${res.data.display_token} priority updated.`);
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setSavingPriority(false);
    }
  };

  const handleOpenLinkEncounter = (token: QueueTokenItem) => {
    setLinkTarget(token);
    setLinkDoctorId(token.doctor_id || selectedDoctor?.id || "");
    setLinkVisitType("new");
    setLinkReason("");
    setError(null);
  };

  const handleConfirmLinkEncounter = async (e: FormEvent) => {
    e.preventDefault();
    if (!linkTarget) return;
    setError(null);
    setNotice(null);
    const chosenDoctor = linkDoctorId || linkTarget.doctor_id || undefined;
    if (!linkTarget.doctor_id && !chosenDoctor) {
      setError("Select a doctor before linking an encounter to this walk-in token.");
      return;
    }
    setLinkingEncounter(true);
    try {
      const res = await ensureWalkInEncounterApi(
        linkTarget.id,
        {
          doctor_id: chosenDoctor,
          visit_type: linkVisitType,
          reason: linkReason.trim(),
          expected_version: linkTarget.version,
        },
        createQueueIdempotencyKey("walkin-enc"),
      );
      setLinkTarget(null);
      setNotice(
        `Encounter ${res.data.encounter_number} linked to ${res.data.queue_token.display_token}.`,
      );
      await loadQueueAndBoard();
    } catch (err) {
      setError(extractErr(err));
    } finally {
      setLinkingEncounter(false);
    }
  };

  if (loadingInit) {
    return <LoadingState message="Loading department queue masters..." />;
  }

  return (
    <div className="space-y-6">
      <Card className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bell className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-lg font-bold text-ink">{t.heading}</h2>
          </div>
          <StatusBadge
            label={wsConnected ? "Live WS Sync" : "REST Sync Ready"}
            tone={wsConnected ? "ok" : "neutral"}
          />
        </div>
        <p className="text-sm text-muted">{t.subtitle}</p>
      </Card>

      {error && <ErrorState message={error} />}

      {notice && (
        <Card
          role="status"
          className="flex items-center gap-2 border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="text-sm font-medium">{notice}</span>
        </Card>
      )}

      <Card className="space-y-4">
        <h3 className="text-base font-semibold text-ink">{t.issueTitle}</h3>
        <form onSubmit={(e) => void handleIssueToken(e)} className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <FormField id="que-patient-search" label="Search patient (UHID / name / phone)">
            <div className="flex gap-2">
              <input
                id="que-patient-search"
                type="search"
                value={patientQuery}
                onChange={(event) => setPatientQuery(event.target.value)}
                placeholder="UHID or patient name"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
              <Button type="button" variant="secondary" onClick={() => void handleSearchPatients()}>
                Find
              </Button>
            </div>
          </FormField>
          <FormField id="que-patient-id" label={t.patientLabel} required>
            <select
              id="que-patient-id"
              value={selectedPatientId}
              onChange={(e) => setSelectedPatientId(e.target.value)}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              {patients.length === 0 && <option value="">No active patients found</option>}
              {patients.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.uhid} — {p.full_name}
                </option>
              ))}
            </select>
          </FormField>

          <FormField id="que-doctor-id" label={t.deptDoctorLabel} required>
            <select
              id="que-doctor-id"
              value={selectedDoctorId}
              onChange={(e) => setSelectedDoctorId(e.target.value)}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              {doctors.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.display_name} ({d.department_name})
                </option>
              ))}
            </select>
          </FormField>

          <FormField id="que-counter-label" label={t.counterLabel}>
            <input
              id="que-counter-label"
              type="text"
              maxLength={40}
              value={selectedCounterLabel}
              onChange={(e) => setSelectedCounterLabel(e.target.value)}
              placeholder="OPD Room 1"
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            />
          </FormField>

          <FormField id="que-priority" label={t.priorityLabel}>
            <select
              id="que-priority"
              value={priority}
              onChange={(e) => setPriority(Number(e.target.value))}
              className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
            >
              <option value={1}>1 — Emergency</option>
              <option value={2}>2 — Urgent</option>
              <option value={3}>3 — Normal</option>
              <option value={4}>4 — Follow-up</option>
              <option value={5}>5 — Routine</option>
            </select>
          </FormField>

          <div className="md:col-span-2 flex justify-end">
            <Button type="submit" disabled={issuing || !selectedPatientId || !selectedDoctor}>
              {issuing ? t.issuingButton : t.issueButton}
            </Button>
          </div>
        </form>
      </Card>

      {linkTarget && (
        <Card className="space-y-3 border-primary">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Link Walk-In Encounter — {linkTarget.display_token}
            </h3>
            <Button
              type="button"
              variant="secondary"
              onClick={() => setLinkTarget(null)}
            >
              Close
            </Button>
          </div>
          <form
            onSubmit={(e) => void handleConfirmLinkEncounter(e)}
            className="grid grid-cols-1 gap-3 md:grid-cols-3"
          >
            <FormField id="que-link-doctor" label="Assigned doctor" required>
              <select
                id="que-link-doctor"
                value={linkDoctorId}
                disabled={Boolean(linkTarget.doctor_id)}
                onChange={(e) => setLinkDoctorId(e.target.value)}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink disabled:opacity-60"
              >
                {doctors
                  .filter((d) => d.department_id === linkTarget.department_id)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.display_name} ({d.department_code})
                    </option>
                  ))}
              </select>
            </FormField>

            <FormField id="que-link-visit-type" label="Visit type">
              <select
                id="que-link-visit-type"
                value={linkVisitType}
                onChange={(e) =>
                  setLinkVisitType(
                    e.target.value as "new" | "follow_up" | "urgent",
                  )
                }
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value="new">New consultation</option>
                <option value="follow_up">Follow-up</option>
                <option value="urgent">Urgent</option>
              </select>
            </FormField>

            <FormField id="que-link-reason" label="Operational reason (optional)">
              <input
                id="que-link-reason"
                type="text"
                maxLength={300}
                value={linkReason}
                onChange={(e) => setLinkReason(e.target.value)}
                placeholder="Walk-in chief complaint summary"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>

            <div className="md:col-span-3 flex justify-end">
              <Button type="submit" disabled={linkingEncounter}>
                {linkingEncounter ? t.linkingButton : t.linkEncounterSubmit}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {skipTarget && (
        <Card className="space-y-3 border-amber-300">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Skip token {skipTarget.display_token}
            </h3>
            <Button type="button" variant="secondary" onClick={() => setSkipTarget(null)}>
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmSkip(e)} className="space-y-3">
            <FormField id="que-skip-reason" label="Skip reason" required>
              <input
                id="que-skip-reason"
                type="text"
                value={skipReason}
                onChange={(e) => setSkipReason(e.target.value)}
                placeholder="Reason token was skipped"
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              />
            </FormField>
            <div className="flex justify-end">
              <Button type="submit">Confirm skip</Button>
            </div>
          </form>
        </Card>
      )}

      {priorityTarget && (
        <Card className="space-y-3 border-primary">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-ink">
              Adjust priority for {priorityTarget.display_token}
            </h3>
            <Button type="button" variant="secondary" onClick={() => setPriorityTarget(null)}>
              Close
            </Button>
          </div>
          <form onSubmit={(e) => void handleConfirmPriority(e)} className="space-y-3">
            <FormField id="que-token-priority" label={t.priorityLabel} required>
              <select
                id="que-token-priority"
                aria-label="New token priority"
                value={priorityValue}
                onChange={(e) => setPriorityValue(Number(e.target.value))}
                className="w-full rounded-lg border border-line bg-canvas px-3 py-2 text-sm text-ink"
              >
                <option value={1}>1 — Emergency</option>
                <option value={2}>2 — Urgent</option>
                <option value={3}>3 — Normal</option>
                <option value={4}>4 — Follow-up</option>
                <option value={5}>5 — Routine</option>
              </select>
            </FormField>
            <div className="flex justify-end">
              <Button type="submit" disabled={savingPriority}>
                {savingPriority ? "Saving..." : "Save priority"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-ink">
            {t.tokensTitle} ({totalCount})
          </h3>
          <div className="flex items-center gap-2">
            <select
              aria-label={t.statusFilter}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-lg border border-line bg-canvas px-3 py-1.5 text-sm text-ink"
            >
              <option value="">All statuses</option>
              <option value="waiting">Waiting</option>
              <option value="called">Called</option>
              <option value="recalled">Recalled</option>
              <option value="skipped">Skipped</option>
              <option value="in_service">In service</option>
              <option value="completed">Completed</option>
            </select>
            <Button type="button" variant="secondary" onClick={() => void loadQueueAndBoard()}>
              <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
              Refresh
            </Button>
          </div>
        </div>

        {loadingQueue ? (
          <LoadingState message="Refreshing queue tokens..." />
        ) : tokens.length === 0 ? (
          <EmptyState
            title="No queue tokens yet"
            description="Check in a scheduled appointment or issue a walk-in token."
          />
        ) : (
          <DataTable
            rows={tokens}
            rowKey={(r) => r.id}
            columns={[
              {
                key: "token",
                header: "Token",
                render: (r) => <span className="font-mono font-semibold">{r.display_token}</span>,
              },
              {
                key: "patient",
                header: "Patient",
                render: (r) => (
                  <div>
                    <div className="font-medium text-ink">{r.patient_name}</div>
                    <div className="text-xs text-muted">{r.uhid}</div>
                  </div>
                ),
              },
              {
                key: "counter",
                header: "Counter",
                render: (r) => <span className="text-xs">{r.counter_label || "—"}</span>,
              },
              {
                key: "status",
                header: "Status",
                render: (r) => (
                  <div className="flex flex-col gap-1">
                    <StatusBadge label={r.status} tone={tokenTone(r.status)} />
                    {r.encounter_id && (
                      <span className="text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                        Encounter linked
                      </span>
                    )}
                  </div>
                ),
              },
              {
                key: "actions",
                header: "Actions",
                render: (r) => (
                  <select
                    aria-label={`Actions for token ${r.display_token}`}
                    defaultValue=""
                    className="min-w-[150px] rounded-lg border border-line bg-canvas px-3 py-2 text-sm font-medium text-ink"
                    onChange={(event) => {
                      const action = event.target.value;
                      event.currentTarget.value = "";
                      if (action === "link") handleOpenLinkEncounter(r);
                      if (action === "call") void handleCall(r);
                      if (action === "recall") void handleRecall(r);
                      if (action === "skip") {
                        setSkipTarget(r);
                        setSkipReason("");
                      }
                      if (action === "priority") {
                        setPriorityTarget(r);
                        setPriorityValue(r.priority);
                      }
                    }}
                  >
                    <option value="" disabled>Choose action</option>
                    {!r.encounter_id && r.status !== "completed" && r.status !== "cancelled" && <option value="link">{t.linkEncounterAction}</option>}
                    {r.status === "waiting" && <option value="call">{t.callAction}</option>}
                    {(r.status === "called" || r.status === "skipped") && <option value="recall">{t.recallAction}</option>}
                    {(r.status === "waiting" || r.status === "called" || r.status === "recalled") && <option value="skip">{t.skipAction}</option>}
                    {(r.status === "waiting" || r.status === "called" || r.status === "recalled" || r.status === "skipped") && <option value="priority">Adjust priority</option>}
                  </select>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Card className="space-y-3" aria-label="Zero-PHI Queue Display Board">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Monitor className="h-4 w-4 text-primary" aria-hidden="true" />
            <h3 className="text-base font-semibold text-ink">{t.boardTitle}</h3>
          </div>
          {board && <span className="text-xs text-muted">{board.department_name}</span>}
        </div>
        <p className="text-xs text-muted">{t.boardNote}</p>

        {!board || board.tokens.length === 0 ? (
          <p className="text-sm text-muted">No active tokens on display board.</p>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3">
            {board.tokens.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between rounded-xl border border-line bg-canvas p-3"
              >
                <div>
                  <div className="font-mono text-base font-bold text-ink">
                    {item.display_token}
                  </div>
                  <div className="text-xs text-muted">
                    {item.counter_label || "General Queue"}
                  </div>
                </div>
                <StatusBadge label={item.status} tone={tokenTone(item.status)} />
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
