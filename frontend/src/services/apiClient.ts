import { ApiError, TokenPairResponse } from "@/types/api";

const DEFAULT_BASE_URL = "http://localhost:8000/api/v1";

export function getApiBaseUrl(): string {
  return (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/+$/, "") || DEFAULT_BASE_URL;
}

let inMemoryAccessToken: string | null = null;
const REFRESH_STORAGE_KEY = "ifi_refresh_token";
let refreshPromise: Promise<string | null> | null = null;
let onSessionExpired: (() => void) | null = null;

export function setSessionExpiredHandler(handler: (() => void) | null): void {
  onSessionExpired = handler;
}

export function setAuthTokens(tokens: TokenPairResponse | null): void {
  if (!tokens) {
    inMemoryAccessToken = null;
    try {
      sessionStorage.removeItem(REFRESH_STORAGE_KEY);
    } catch {
      // ignore storage unavailability
    }
    return;
  }
  inMemoryAccessToken = tokens.access_token;
  try {
    sessionStorage.setItem(REFRESH_STORAGE_KEY, tokens.refresh_token);
  } catch {
    // ignore
  }
}

export function getStoredRefreshToken(): string | null {
  try {
    return sessionStorage.getItem(REFRESH_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

/**
 * Each refresh token works once, and using it twice ends the session on the server.
 * So every caller shares one request. Call this instead of /auth/refresh.
 */
export async function attemptTokenRefresh(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  const rt = getStoredRefreshToken();
  if (!rt) return null;

  refreshPromise = (async () => {
    try {
      const resp = await fetch(`${getApiBaseUrl()}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!resp.ok) {
        setAuthTokens(null);
        onSessionExpired?.();
        return null;
      }
      const data = (await resp.json()) as TokenPairResponse;
      setAuthTokens(data);
      return data.access_token;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  skipAuth?: boolean;
}

export async function apiRequest<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const url = `${getApiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
  const buildHeaders = (token: string | null): Record<string, string> => {
    const h: Record<string, string> = {};
    if (opts.body !== undefined) {
      h["Content-Type"] = "application/json";
    }
    if (!opts.skipAuth && token) {
      h["Authorization"] = `Bearer ${token}`;
    }
    return h;
  };

  let resp: Response;
  try {
    resp = await fetch(url, {
      method: opts.method ?? "GET",
      headers: buildHeaders(inMemoryAccessToken),
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError(0, "BACKEND_UNAVAILABLE", "Backend service is unreachable.", true);
  }

  if (resp.status === 401 && !opts.skipAuth && path !== "/auth/refresh" && path !== "/auth/login") {
    const refreshed = await attemptTokenRefresh();
    if (refreshed) {
      resp = await fetch(url, {
        method: opts.method ?? "GET",
        headers: buildHeaders(refreshed),
        body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
        signal: opts.signal,
      });
    }
  }

  if (!resp.ok) {
    let code = `HTTP_${resp.status}`;
    let message = resp.statusText || "Request failed";
    try {
      const errJson = await resp.json();
      if (errJson?.error) {
        code = errJson.error.code || code;
        message = errJson.error.message || message;
      } else if (errJson?.detail) {
        message = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, code, message, false);
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}
