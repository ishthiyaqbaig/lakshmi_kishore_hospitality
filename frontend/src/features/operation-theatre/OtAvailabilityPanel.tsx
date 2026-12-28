import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { checkOtAvailability, extractOtErrorMessage } from "./api";
import type { LinkedOptionItem, OtAvailabilityResult, OtRoomRecord } from "./types";

const WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function OtAvailabilityPanel({
  rooms,
  doctors,
  doctorLookupUnavailable,
  doctorLookupError,
}: {
  rooms: OtRoomRecord[];
  doctors: LinkedOptionItem[];
  doctorLookupUnavailable: boolean;
  doctorLookupError?: string | null;
}) {
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [roomId, setRoomId] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState("");
  const [apiError, setApiError] = useState("");
  const [result, setResult] = useState<OtAvailabilityResult | null>(null);
  const [hasSubmitted, setHasSubmitted] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const runCheck = useCallback(
    async (s: string, e: string, rId: string, dId: string) => {
      if (!s || !e) {
        setValidationError("Start time and end time are required.");
        return;
      }
      if (new Date(e) <= new Date(s)) {
        setValidationError("End time must be strictly after start time.");
        return;
      }
      setValidationError("");
      setApiError("");
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      try {
        const res = await checkOtAvailability(
          {
            start_at: s,
            end_at: e,
            ot_room_id: rId.trim() || undefined,
            doctor_id: dId.trim() || undefined,
          },
          controller.signal,
        );
        if (!controller.signal.aborted) {
          setResult(res);
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        setResult(null);
        setApiError(extractOtErrorMessage(err));
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [],
  );

  // Debounced re-evaluation ONLY after user has initiated an availability check
  // so typing inputs never fires on every keystroke.
  useEffect(() => {
    if (!hasSubmitted) return;
    if (!startAt || !endAt || new Date(endAt) <= new Date(startAt)) {
      if (startAt && endAt && new Date(endAt) <= new Date(startAt)) {
        setValidationError("End time must be strictly after start time.");
      }
      return;
    }
    const timer = setTimeout(() => {
      void runCheck(startAt, endAt, roomId, doctorId);
    }, 350);
    return () => clearTimeout(timer);
  }, [doctorId, endAt, hasSubmitted, roomId, runCheck, startAt]);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setHasSubmitted(true);
    void runCheck(startAt, endAt, roomId, doctorId);
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <div>
          <h3 className="text-lg font-semibold">OT Room & Clinician Availability Check</h3>
          <p className="text-sm text-muted">
            Check theatre room conflicts, surgeon/anaesthetist surgical bookings, and OPD fixed schedules.
          </p>
        </div>

        <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5 lg:items-end" onSubmit={handleSubmit}>
          <label className="text-sm">
            Start time *
            <input
              aria-label="Availability start time"
              type="datetime-local"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={startAt}
              onChange={(e) => setStartAt(e.target.value)}
              required
            />
          </label>
          <label className="text-sm">
            End time *
            <input
              aria-label="Availability end time"
              type="datetime-local"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={endAt}
              onChange={(e) => setEndAt(e.target.value)}
              required
            />
          </label>
          <label className="text-sm">
            OT room
            <select
              aria-label="Availability OT room"
              className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
              value={roomId}
              onChange={(e) => setRoomId(e.target.value)}
            >
              <option value="">Any OT room</option>
              {rooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.room_code} · {r.name}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            {!doctorLookupUnavailable && doctors.length > 0
              ? "Surgeon / Doctor"
              : "Surgeon / Doctor (UUID Fallback)"}
            {!doctorLookupUnavailable && doctors.length > 0 ? (
              <select
                aria-label="Availability surgeon"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                value={doctorId}
                onChange={(e) => setDoctorId(e.target.value)}
              >
                <option value="">Any clinician</option>
                {doctors.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                aria-label="Availability surgeon UUID"
                className="mt-1 w-full rounded-lg border border-line bg-surface px-3 py-2"
                placeholder="DoctorProfile UUID Fallback (optional)"
                value={doctorId}
                onChange={(e) => setDoctorId(e.target.value)}
              />
            )}
          </label>
          <Button type="submit" disabled={loading}>
            {loading ? "Checking…" : "Check availability"}
          </Button>
        </form>

        {doctorLookupUnavailable && doctorLookupError && (
          <p className="text-xs text-amber-800">
            Clinician directory lookup restricted/unavailable ({doctorLookupError}); UUID fallback input is shown.
          </p>
        )}

        {validationError && (
          <p role="alert" className="text-sm text-red-700">
            {validationError}
          </p>
        )}
      </Card>

      {loading && <LoadingState message="Checking theatre and clinician schedules…" />}
      {apiError && <ErrorState message={apiError} onRetry={() => void runCheck(startAt, endAt, roomId, doctorId)} />}

      {!loading && !apiError && !result && (
        <EmptyState
          title="No availability check run yet"
          description="Select a valid start and end window and submit to check theatre and surgeon conflicts."
        />
      )}

      {!loading && !apiError && result && (
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">
            <Card className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold">Theatre Room Status</span>
                <StatusBadge
                  label={result.room_available ? "Room Available" : "Room Conflict"}
                  tone={result.room_available ? "ok" : "error"}
                />
              </div>
              <p className="text-xs text-muted">
                Window: {new Date(result.start_at).toLocaleString()} –{" "}
                {new Date(result.end_at).toLocaleString()}
              </p>
              {result.room_conflicts.length === 0 ? (
                <p className="text-sm text-muted">No overlapping theatre room bookings.</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {result.room_conflicts.map((c) => (
                    <li key={c.surgery_id} className="rounded border border-red-200 bg-red-50 p-2">
                      <strong>{c.surgery_number}</strong> ({c.status}):{" "}
                      {new Date(c.scheduled_start_at).toLocaleString()} –{" "}
                      {new Date(c.scheduled_end_at).toLocaleString()}
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold">Surgeon / Anaesthetist Status</span>
                <StatusBadge
                  label={result.surgeon_available ? "Clinician Available" : "Clinician Conflict"}
                  tone={result.surgeon_available ? "ok" : "error"}
                />
              </div>
              {result.surgeon_conflicts.length === 0 ? (
                <p className="text-sm text-muted">No overlapping surgical clinician assignments.</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {result.surgeon_conflicts.map((c) => (
                    <li key={c.surgery_id} className="rounded border border-red-200 bg-red-50 p-2">
                      <strong>{c.surgery_number}</strong> in {c.ot_room_code}:{" "}
                      {new Date(c.scheduled_start_at).toLocaleString()} –{" "}
                      {new Date(c.scheduled_end_at).toLocaleString()}
                    </li>
                  ))}
                </ul>
              )}
              {result.opd_schedules.length > 0 && (
                <div className="pt-2 border-t border-line">
                  <p className="text-xs font-semibold uppercase text-muted">
                    Clinician OPD Fixed Schedules
                  </p>
                  <ul className="mt-1 space-y-1 text-xs text-muted">
                    {result.opd_schedules.map((sch, idx) => (
                      <li key={idx}>
                        {WEEKDAY_NAMES[sch.weekday] ?? `Day ${sch.weekday}`}: {sch.start_time} –{" "}
                        {sch.end_time}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
