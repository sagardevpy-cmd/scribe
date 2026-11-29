export const KNOWN_ERROR_CODES = [
  "not_authenticated",
  "forbidden",
  "not_found",
  "stale_revision",
  "preview_changed",
  "draft_expired",
  "draft_not_confirmable",
  "workspace_mismatch",
  "insufficient_stock",
  "validation_failed",
  "rate_limited",
  "provider_unavailable",
  "otp_invalid",
  "csrf_failed",
] as const;

export type ApiErrorCode = (typeof KNOWN_ERROR_CODES)[number] | "network_error" | "http_error" | (string & {});

export class ApiError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode;
  readonly details: Record<string, unknown>;
  readonly fields: Record<string, string>;

  constructor(status: number, code: ApiErrorCode, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.fields = extractFields(details);
  }
}

function extractFields(details: Record<string, unknown>): Record<string, string> {
  const raw = details["fields"];
  const out: Record<string, string> = {};
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
      if (typeof value === "string") out[key] = value;
      else if (Array.isArray(value)) out[key] = value.filter((v) => typeof v === "string").join(" ");
    }
  }
  return out;
}

export function isApiError(error: unknown, code?: ApiErrorCode): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code);
}

export function parseErrorBody(status: number, body: unknown): ApiError {
  if (body && typeof body === "object" && "error" in body) {
    const err = body.error;
    if (err && typeof err === "object") {
      const e = err as { code?: unknown; message?: unknown; details?: unknown };
      const code = typeof e.code === "string" ? e.code : "http_error";
      const message = typeof e.message === "string" && e.message ? e.message : fallbackMessage(status);
      const details = e.details && typeof e.details === "object" ? (e.details as Record<string, unknown>) : {};
      return new ApiError(status, code, message, details);
    }
  }
  return new ApiError(status, status === 401 ? "not_authenticated" : "http_error", fallbackMessage(status));
}

function fallbackMessage(status: number): string {
  if (status === 401) return "Please sign in again.";
  if (status === 403) return "You do not have permission to do this.";
  if (status === 404) return "We could not find that.";
  if (status === 429) return "Too many tries. Please wait a little and try again.";
  if (status >= 500) return "The server had a problem. Please try again shortly.";
  return "Something went wrong. Please try again.";
}

export function readCookie(name: string, cookieString: string = typeof document === "undefined" ? "" : document.cookie): string | null {
  for (const part of cookieString.split(";")) {
    const [rawKey, ...rest] = part.trim().split("=");
    if (rawKey === name) {
      try {
        return decodeURIComponent(rest.join("="));
      } catch {
        return rest.join("=");
      }
    }
  }
  return null;
}

const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  workspaceId?: string | null;
  signal?: AbortSignal;
}

async function ensureCsrfToken(): Promise<string | null> {
  const existing = readCookie("ts_csrf");
  if (existing) return existing;
  try {
    await fetch("/api/config", { credentials: "include", headers: { Accept: "application/json" } });
  } catch {
    return null;
  }
  return readCookie("ts_csrf");
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.workspaceId) headers["X-Workspace-Id"] = options.workspaceId;
  if (MUTATING.has(method)) {
    const token = await ensureCsrfToken();
    if (token) headers["X-CSRF-Token"] = token;
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      credentials: "include",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "network_error", "Could not reach TradeScribe. Check your internet connection and try again.");
  }

  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!response.ok) throw parseErrorBody(response.status, body);
  return body as T;
}
