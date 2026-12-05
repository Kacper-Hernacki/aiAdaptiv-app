/**
 * Backend API: types, error handling and browser-side calls.
 *
 * Every type that mirrors a backend JSON shape lives here, so contract changes
 * touch one file. Server components use lib/server-api.ts, which builds on the
 * same `readJson` / `ApiError`.
 *
 * The backend enforces access levels, budgets and model routing. Nothing here
 * is a security check; the UI only hides what a user cannot use.
 */

import { t } from "./copy";

// ---------------------------------------------------------------------------
// Types (contract with the Python backend)

export type Provider = { name: string; label: string };

/** GET /api/me */
export type Me = {
  id: number;
  email: string;
  name: string | null;
  clearance: number;
  clearance_name: string;
  is_admin: boolean;
  auth_mode: "dev" | "oidc" | string;
  providers: Provider[];
};

/** GET /api/levels */
export type Levels = {
  levels: string[];
  upload_levels: string[];
};

/** GET /api/models */
export type ModelInfo = {
  name: string;
  external: boolean;
  max_level_name: string;
};

export type Source = { number: number; document_id: number; title: string };

/** POST /api/ask */
export type AskRequest = { question: string; model?: string | null };

export type AskResponse = {
  text: string;
  sources: Source[];
  model: string;
  cost_usd: number;
  effective_level?: number;
  effective_level_name?: string;
  redactions?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  latency_ms?: number;
  log_id?: number;
};

/** GET /api/documents (list items) */
export type DocumentSummary = {
  id: number;
  title: string;
  filename: string;
  mime: string;
  level: number;
  level_name: string;
  uploaded_by: number | null;
  created_at: string | null;
  chunks?: number;
};

/** GET /api/documents/{id} */
export type DocumentDetail = DocumentSummary & { chunk_texts: string[] };

/** GET /api/log (admin) */
export type LogEntry = {
  id: number;
  ts: string | null;
  user_id: number | null;
  user_email: string | null;
  question_redacted: string | null;
  model: string | null;
  effective_level: number | null;
  document_ids: number[];
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number;
  redactions: number | null;
  status: string;
  error: string | null;
  latency_ms: number | null;
};

/**
 * What the sign-in page needs before a session exists. Taken from /api/me's
 * 401 body when the backend includes it there (see `signinInfoFrom`).
 */
export type SigninInfo = { auth_mode: string | null; providers: Provider[] };

// ---------------------------------------------------------------------------
// Errors

export type ApiErrorKind =
  | "unauthorized" // 401
  | "forbidden" // 403
  | "not_found" // 404
  | "too_large" // 413
  | "unsupported" // 415
  | "invalid" // 422
  | "budget" // 429
  | "no_model" // 503
  | "bad_request" // 400 and other 4xx
  | "server" // 5xx
  | "network"; // no response at all

export function errorKind(status: number): ApiErrorKind {
  switch (status) {
    case 0:
      return "network";
    case 400:
      return "bad_request";
    case 401:
      return "unauthorized";
    case 403:
      return "forbidden";
    case 404:
      return "not_found";
    case 413:
      return "too_large";
    case 415:
      return "unsupported";
    case 422:
      return "invalid";
    case 429:
      return "budget";
    case 503:
      return "no_model";
    default:
      return status >= 500 ? "server" : "bad_request";
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly kind: ApiErrorKind;
  /** Backend `detail`, when it sent a readable one. */
  readonly detail: string | null;
  /** Request-log id for chat errors, so admins can find the entry. */
  readonly logId: number | null;
  /** Parsed error body (may be null). */
  readonly body: unknown;

  constructor(status: number, detail: string | null, logId: number | null = null, body: unknown = null) {
    super(detail ?? `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.kind = errorKind(status);
    this.detail = detail;
    this.logId = logId;
    this.body = body;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * The readable message in a FastAPI error body: `{"detail": "..."}`, or the
 * validation form `{"detail": [{"msg": "..."}]}`.
 */
export function detailFrom(body: unknown): string | null {
  if (!isRecord(body)) return null;
  const { detail } = body;
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (isRecord(item) && typeof item.msg === "string" ? item.msg : null))
      .filter((m): m is string => Boolean(m));
    if (messages.length) return messages.join("; ");
  }
  return null;
}

function logIdFrom(body: unknown): number | null {
  if (isRecord(body) && typeof body.log_id === "number") return body.log_id;
  return null;
}

async function readBody(res: Response): Promise<unknown> {
  const text = await res.text().catch(() => "");
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

/** The error a non-2xx response stands for. */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  const body = await readBody(res);
  return new ApiError(res.status, detailFrom(body), logIdFrom(body), body);
}

/** Parse a JSON response, or throw `ApiError` for a non-2xx one. */
export async function readJson<T>(res: Response): Promise<T> {
  if (!res.ok) throw await errorFromResponse(res);
  if (res.status === 204) return undefined as T;
  const body = await readBody(res);
  if (body === null || typeof body === "string") {
    throw new ApiError(res.status, "The server sent an unexpected response.", null, body);
  }
  return body as T;
}

/**
 * The message to show for an error. Statuses with a clear meaning get our own
 * wording; for 400/403/413/415/422 the backend's `detail` is more specific
 * (e.g. "cannot upload a document above your own clearance"), so it wins.
 */
export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return t.errors.network;
  const withLog = (text: string) => (error.logId ? `${text} (${t.ask.logRef(error.logId)})` : text);
  switch (error.kind) {
    case "network":
      return t.errors.network;
    case "unauthorized":
      return t.errors.unauthorized;
    case "budget":
      return withLog(t.errors.budget);
    case "no_model":
      return withLog(t.errors.noModel);
    case "server":
      return withLog(t.errors.server);
    case "not_found":
      return error.detail ?? t.errors.notFound;
    case "forbidden":
      return error.detail ?? t.errors.forbidden;
    case "too_large":
      return error.detail ?? t.errors.tooLarge;
    case "unsupported":
      return error.detail ?? t.errors.unsupported;
    case "invalid":
      return error.detail ?? t.errors.invalid;
    case "bad_request":
      return withLog(error.detail ?? t.errors.badRequest);
  }
}

/** Normalize providers given as names or as `{name, label}` objects. */
export function normalizeProviders(value: unknown): Provider[] {
  if (!Array.isArray(value)) return [];
  const providers: Provider[] = [];
  for (const item of value) {
    if (typeof item === "string" && item) {
      providers.push({ name: item, label: item.charAt(0).toUpperCase() + item.slice(1) });
    } else if (isRecord(item) && typeof item.name === "string" && item.name) {
      const label = typeof item.label === "string" && item.label ? item.label : item.name;
      providers.push({ name: item.name, label });
    }
  }
  return providers;
}

/** Sign-in options from a /api/me body (a 200 body, or a 401 body that carries them). */
export function signinInfoFrom(body: unknown): SigninInfo | null {
  if (!isRecord(body)) return null;
  const source = isRecord(body.detail) ? body.detail : body;
  const hasMode = typeof source.auth_mode === "string";
  const hasProviders = Array.isArray(source.providers);
  if (!hasMode && !hasProviders) return null;
  return {
    auth_mode: hasMode ? (source.auth_mode as string) : null,
    providers: normalizeProviders(source.providers),
  };
}

// ---------------------------------------------------------------------------
// Browser-side calls (same origin; the rewrites forward them to the backend)

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

async function send(fetchImpl: FetchLike, path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetchImpl(path, {
      credentials: "same-origin",
      ...init,
      headers: { Accept: "application/json", ...(init.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, null);
  }
}

export async function ask(body: AskRequest, fetchImpl: FetchLike = fetch): Promise<AskResponse> {
  const res = await send(fetchImpl, "/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: body.question, model: body.model || null }),
  });
  return readJson<AskResponse>(res);
}

export async function uploadDocument(
  input: { file: File; title: string; level: string },
  fetchImpl: FetchLike = fetch,
): Promise<DocumentSummary> {
  const form = new FormData();
  form.append("file", input.file);
  form.append("title", input.title);
  form.append("level", input.level);
  const res = await send(fetchImpl, "/api/documents", { method: "POST", body: form });
  return readJson<DocumentSummary>(res);
}

export async function deleteDocument(id: number, fetchImpl: FetchLike = fetch): Promise<void> {
  const res = await send(fetchImpl, `/api/documents/${encodeURIComponent(String(id))}`, {
    method: "DELETE",
  });
  if (!res.ok) throw await errorFromResponse(res);
}

// ---------------------------------------------------------------------------
// Formatting

export function formatCost(usd: number | null | undefined): string {
  const value = typeof usd === "number" && Number.isFinite(usd) ? usd : 0;
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(6)}`;
  return `$${value.toFixed(4)}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}
