import { isMockMode, mockApiRequest } from "@/services/mock/provider";

export interface ApiSuccessEnvelope<T> {
  data: T;
  meta: {
    request_id: string | null;
    timestamp: string;
    pagination: Record<string, unknown> | null;
  };
  links: Record<string, string | null> | null;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details: unknown;
    request_id: string | null;
    retryable: boolean;
    field_errors: Record<string, string[]> | null;
  };
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

/** Resolve an API-relative download URL using the same base as apiRequest. */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path) || path.startsWith("/api/")) return path;
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(^| )${name}=([^;]+)`));
  return match ? decodeURIComponent(match[2]) : null;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<ApiSuccessEnvelope<T>> {
  return requestJson<T>(path, options, true);
}

/** Use the authenticated backend directly even when the app-wide preview mode is enabled. */
export async function apiRequestLive<T>(
  path: string,
  options: RequestInit = {},
): Promise<ApiSuccessEnvelope<T>> {
  return requestJson<T>(path, options, false);
}

async function requestJson<T>(
  path: string,
  options: RequestInit,
  allowConfiguredMock: boolean,
): Promise<ApiSuccessEnvelope<T>> {
  if (allowConfiguredMock && isMockMode) {
    return mockApiRequest<T>(path, options);
  }
  const url = path.startsWith("/api/") ? path : `${API_BASE}${path}`;
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");

  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrfToken = getCookie("csrftoken");
    if (csrfToken) {
      headers.set("X-CSRFToken", csrfToken);
    }
  }

  const response = await fetch(url, {
    ...options,
    headers,
    credentials: "include",
  });

  const rawBody = await response.text();
  let payload: unknown = null;
  if (rawBody) {
    try {
      payload = JSON.parse(rawBody);
    } catch {
      payload = null;
    }
  }
  const deadline = response.headers.get("X-NextCare-Session-Deadline");
  if (response.ok && deadline) window.dispatchEvent(new CustomEvent("nextcare:session-deadline", { detail: deadline }));
  if (!response.ok) {
    if (payload && typeof payload === "object" && "error" in payload) {
      throw payload as ApiErrorEnvelope;
    }
    throw {
      error: {
        code: `HTTP_${response.status}`,
        message:
          response.status === 404
            ? "The requested service endpoint is unavailable on this server."
            : response.status >= 500
              ? "The backend service is temporarily unavailable. Please try again."
              : response.statusText || `Request failed with status ${response.status}.`,
        details: null,
        request_id: null,
        retryable: response.status >= 500,
        field_errors: null,
      },
    } satisfies ApiErrorEnvelope;
  }
  if (!payload || typeof payload !== "object") {
    throw {
      error: {
        code: "INVALID_RESPONSE",
        message: "The server returned an unexpected response format.",
        details: null,
        request_id: null,
        retryable: false,
        field_errors: null,
      },
    } satisfies ApiErrorEnvelope;
  }
  return payload as ApiSuccessEnvelope<T>;
}
