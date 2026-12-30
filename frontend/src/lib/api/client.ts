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

  const deadline = response.headers.get("X-NextCare-Session-Deadline");
  if (response.ok && deadline) window.dispatchEvent(new CustomEvent("nextcare:session-deadline", { detail: deadline }));
  const payload = await response.json();
  if (!response.ok) {
    throw payload as ApiErrorEnvelope;
  }
  return payload as ApiSuccessEnvelope<T>;
}
