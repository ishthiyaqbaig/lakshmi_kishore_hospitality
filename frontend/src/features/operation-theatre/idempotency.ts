import { useRef } from "react";

function generateUuid(): string {
  if (typeof globalThis.crypto?.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `ot-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Maintains a stable Idempotency-Key for a logical attempt so retries of an
 * identical payload reuse the exact same key while modified payloads or new
 * attempts after success receive a fresh key.
 */
export function useAttemptIdempotency() {
  const keysRef = useRef<Map<string, { fingerprint: string; key: string }>>(new Map());

  function getKey(scope: string, payload: unknown): string {
    const fingerprint = JSON.stringify(payload ?? null);
    const existing = keysRef.current.get(scope);
    if (existing && existing.fingerprint === fingerprint) {
      return existing.key;
    }
    const nextKey = generateUuid();
    keysRef.current.set(scope, { fingerprint, key: nextKey });
    return nextKey;
  }

  function resetKey(scope: string): void {
    keysRef.current.delete(scope);
  }

  return { getKey, resetKey };
}
