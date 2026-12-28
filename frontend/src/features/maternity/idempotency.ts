import { useRef } from "react";

export function generateMatUuid(): string {
  if (typeof globalThis.crypto?.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  const hex = `${Date.now().toString(16).padStart(12, "0")}${Math.random().toString(16).slice(2).padEnd(20, "0")}`.slice(0, 32);
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-8${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

/**
 * Maintains a stable Idempotency-Key (and optional secondary UUID such as BBK submission_id)
 * for a logical user attempt so identical retries reuse the exact same key while modified payloads
 * or subsequent attempts receive a fresh key.
 */
export function useMatAttemptIdempotency() {
  const keysRef = useRef<Map<string, { fingerprint: string; key: string }>>(new Map());

  function getKey(scope: string, payload: unknown): string {
    const fingerprint = JSON.stringify(payload ?? null);
    const existing = keysRef.current.get(scope);
    if (existing && existing.fingerprint === fingerprint) {
      return existing.key;
    }
    const nextKey = generateMatUuid();
    keysRef.current.set(scope, { fingerprint, key: nextKey });
    return nextKey;
  }

  function resetKey(scope: string): void {
    keysRef.current.delete(scope);
  }

  return { getKey, resetKey };
}
