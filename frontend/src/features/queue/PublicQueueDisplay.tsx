import { useCallback, useEffect, useRef, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/shared/StateViews";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { PreferredLanguage } from "@/features/patients/types";

import { getPublicQueueDisplayApi } from "./api";
import type { PublicQueueDisplayBoard, PublicQueueDisplayTokenItem } from "./types";

function speakToken(token: PublicQueueDisplayTokenItem, language: PreferredLanguage): boolean {
  if (
    typeof window === "undefined" ||
    !("speechSynthesis" in window) ||
    typeof SpeechSynthesisUtterance === "undefined"
  ) return false;
  try {
    const utterance = new SpeechSynthesisUtterance(
      language === "te"
        ? `టోకెన్ ${token.display_token}, ${token.counter_label || "కౌంటర్"} వద్దకు రండి`
        : `Token ${token.display_token}, please proceed to ${token.counter_label || "the counter"}`,
    );
    utterance.lang = language === "te" ? "te-IN" : "en-IN";
    window.speechSynthesis.speak(utterance);
    return true;
  } catch {
    return false;
  }
}

export function PublicQueueDisplay({
  language = "en",
}: {
  language?: PreferredLanguage;
}) {
  const [board, setBoard] = useState<PublicQueueDisplayBoard | null>(null);
  const [departmentId, setDepartmentId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const announcedRef = useRef<Set<string> | null>(null);
  const departmentRef = useRef<string | null>(null);
  const speechSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof SpeechSynthesisUtterance !== "undefined";

  const refresh = useCallback(async (targetDepartmentId?: string, silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const response = await getPublicQueueDisplayApi(
        targetDepartmentId ? { department_id: targetDepartmentId } : {},
      );
      setBoard(response.data);
      setDepartmentId(response.data.department_id);
    } catch (err) {
      setError(
        err && typeof err === "object" && "error" in err
          ? (err as { error?: { message?: string } }).error?.message || "Queue display is unavailable."
          : "Queue display is unavailable.",
      );
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh("");
  }, [refresh]);

  useEffect(() => {
    if (!departmentId) return;
    const timer = window.setInterval(() => void refresh(departmentId, true), 10_000);
    return () => window.clearInterval(timer);
  }, [departmentId, refresh]);

  useEffect(() => {
    if (!board) return;
    const current = board.now_serving
      .filter((token) => token.status === "called" || token.status === "recalled")
      .map((token) => `${token.display_token}:${token.status}`);
    const previous = announcedRef.current;
    if (departmentRef.current !== board.department_id) {
      departmentRef.current = board.department_id;
      announcedRef.current = new Set(current);
      return;
    }
    announcedRef.current = new Set(current);
    if (!voiceEnabled || previous === null) return;
    for (const token of board.now_serving) {
      const key = `${token.display_token}:${token.status}`;
      if ((token.status === "called" || token.status === "recalled") && !previous.has(key)) {
        if (!speakToken(token, language)) {
          setSpeechError(
            language === "te"
              ? "ఈ పరికరంలో వాయిస్ ప్రకటనలు అందుబాటులో లేవు. తెరపై టోకెన్‌ను చూడండి."
              : "Voice announcements could not start on this device. Use the on-screen token.",
          );
          setVoiceEnabled(false);
          break;
        }
      }
    }
  }, [board, language, voiceEnabled]);

  const isTelugu = language === "te";
  return (
    <main className="min-h-screen bg-canvas p-4 text-ink md:p-8">
      <div className="mx-auto max-w-6xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-3xl font-bold">
              {isTelugu ? "రోగుల క్యూలు" : "Patient Queue Display"}
            </h1>
            <p className="mt-1 text-muted">
              {isTelugu ? "టోకెన్ సమాచారం మాత్రమే చూపబడుతుంది" : "Token information only; patient details are private."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {board && (
              <select
                aria-label={isTelugu ? "విభాగం" : "Department"}
                value={departmentId}
                onChange={(event) => {
                  announcedRef.current = null;
                  setDepartmentId(event.target.value);
                  void refresh(event.target.value);
                }}
                className="rounded-lg border border-line bg-surface px-3 py-2"
              >
                {board.departments.map((department) => (
                  <option key={department.id} value={department.id}>{department.name}</option>
                ))}
              </select>
            )}
            <Button
              type="button"
              variant="secondary"
              aria-pressed={voiceEnabled}
              disabled={!speechSupported}
              onClick={() => {
                if (!speechSupported) return;
                setSpeechError(null);
                if (voiceEnabled) window.speechSynthesis.cancel();
                setVoiceEnabled((enabled) => !enabled);
              }}
            >
              {!speechSupported
                ? (isTelugu ? "వాయిస్ ప్రకటనలు అందుబాటులో లేవు" : "Voice announcements unavailable")
                : voiceEnabled
                ? (isTelugu ? "ప్రకటనలు ఆపండి" : "Turn announcements off")
                : (isTelugu ? "తెలుగు ప్రకటనలు ప్రారంభించండి" : "Enable voice announcements")}
            </Button>
            <Button type="button" variant="secondary" onClick={() => void refresh(departmentId)}>
              {isTelugu ? "రిఫ్రెష్" : "Refresh"}
            </Button>
          </div>
        </header>

        {error && <ErrorState message={error} />}
        {speechError && <p role="status" className="text-sm text-muted">{speechError}</p>}
        {!speechSupported && (
          <p role="status" className="text-sm text-muted">
            {isTelugu ? "వాయిస్ మద్దతు లేదు; తెరపై టోకెన్ సమాచారం అందుబాటులో ఉంటుంది." : "This device does not support speech; token information remains available on screen."}
          </p>
        )}
        {loading && !board ? (
          <LoadingState message={isTelugu ? "క్యూను లోడ్ చేస్తోంది..." : "Loading public queue..."} />
        ) : board ? (
          <>
            <h2 className="text-xl font-semibold">{board.department_name}</h2>
            <div className="grid gap-6 lg:grid-cols-2">
              <Card className="min-h-64 space-y-4">
                <h2 className="text-xl font-semibold">{isTelugu ? "ఇప్పుడు పిలుస్తున్నారు" : "Now Serving"}</h2>
                {board.now_serving.length ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    {board.now_serving.map((token) => (
                      <div key={`${token.display_token}-${token.status}`} className="rounded-xl border border-primary bg-primary/5 p-5 text-center">
                        <div className="text-4xl font-extrabold tracking-wide">{token.display_token}</div>
                        <div className="mt-2 text-lg">{token.counter_label || (isTelugu ? "కౌంటర్" : "Counter")}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <EmptyState title={isTelugu ? "ప్రస్తుతం టోకెన్ లేదు" : "No token is being called"} description="" />
                )}
              </Card>
              <Card className="min-h-64 space-y-4">
                <h2 className="text-xl font-semibold">{isTelugu ? "తదుపరి క్యూలో" : "Waiting Next"}</h2>
                {board.waiting_next.length ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    {board.waiting_next.map((token) => (
                      <div key={`${token.display_token}-${token.status}`} className="rounded-xl border border-line bg-surface p-5 text-center">
                        <div className="text-3xl font-bold tracking-wide">{token.display_token}</div>
                        <div className="mt-2">{token.counter_label || (isTelugu ? "కౌంటర్" : "Counter")}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <EmptyState title={isTelugu ? "వేచి ఉన్న టోకెన్లు లేవు" : "No waiting tokens"} description="" />
                )}
              </Card>
            </div>
            <p className="text-center text-sm text-muted">
              {isTelugu ? "వ్యక్తిగత లేదా వైద్య సమాచారం ఈ తెరపై చూపబడదు." : "No patient names, UHIDs, or clinical details are displayed."}
            </p>
          </>
        ) : null}
      </div>
    </main>
  );
}
