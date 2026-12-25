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

export function apiUrl(path: string): string {
  return path.startsWith("/api/") ? path : `${API_BASE}${path}`;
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
  const url = apiUrl(path);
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

  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json()
    : { error: { code: `HTTP_${response.status}`, message: response.statusText || "The server returned an unexpected response.", details: null, request_id: null, retryable: response.status >= 500, field_errors: null } };
  if (!response.ok) {
    if (response.status === 401) {
      throw { ...(payload as ApiErrorEnvelope), error: { ...(payload as ApiErrorEnvelope).error, message: "Your session has expired or is not authenticated. Sign in again, then retry." } } as ApiErrorEnvelope;
    }
    if (response.status === 403) {
      throw { ...(payload as ApiErrorEnvelope), error: { ...(payload as ApiErrorEnvelope).error, message: "You are signed in but are not authorized for this scope. An administrator must assign your account to the Supply Chain workspace and store." } } as ApiErrorEnvelope;
    }
    throw payload as ApiErrorEnvelope;
  }
  return payload as ApiSuccessEnvelope<T>;
}
