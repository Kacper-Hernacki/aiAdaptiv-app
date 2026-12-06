import "server-only";

import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import {
  ApiError,
  type AuthProviders,
  readJson,
  type DocumentDetail,
  type DocumentSummary,
  type Levels,
  type LogEntry,
  type Me,
  type ModelInfo,
} from "./api";
import type { LeakTestList, SampleStatus } from "./demo";
import { signinPath } from "./next-param";
import type { AdminSettings, SetupStatus } from "./setup";

/**
 * Server-side calls to the backend. The incoming request's cookie is forwarded
 * so the backend sees the user's own session; the backend decides what they may
 * see. A 401 sends the user to /signin?next=<the page they were on>.
 */

function apiUrl(): string {
  return (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
}

async function backendFetch(path: string): Promise<Response> {
  const incoming = await headers();
  const cookie = incoming.get("cookie");
  const forwarded: Record<string, string> = { Accept: "application/json" };
  if (cookie) forwarded.Cookie = cookie;
  const lang = incoming.get("accept-language");
  if (lang) forwarded["Accept-Language"] = lang;
  try {
    return await fetch(`${apiUrl()}${path}`, { headers: forwarded, cache: "no-store" });
  } catch {
    throw new ApiError(0, null);
  }
}

/**
 * GET a backend JSON path for the page at `next`.
 * 401 → redirect to sign-in; 404 → this route's not-found page.
 */
async function get<T>(path: string, next: string): Promise<T> {
  const res = await backendFetch(path);
  try {
    return await readJson<T>(res);
  } catch (error) {
    if (error instanceof ApiError && error.kind === "unauthorized") redirect(signinPath(next));
    if (error instanceof ApiError && error.kind === "not_found") notFound();
    throw error;
  }
}

/** The signed-in user, or null (no redirect). Deduplicated per request. */
export const getMeOrNull = cache(async (): Promise<Me | null> => {
  const res = await backendFetch("/api/me");
  if (res.status === 401) return null;
  return readJson<Me>(res);
});

/** The signed-in user; redirects to sign-in when there is none. */
export async function requireMe(next: string): Promise<Me> {
  const me = await getMeOrNull();
  if (!me) redirect(signinPath(next));
  return me;
}

/**
 * For /signin: the current user (null when signed out) and the public sign-in
 * options. `providers` is null when the backend could not be asked; the page
 * then links to the backend's own login page.
 */
export async function getSigninState(): Promise<{ me: Me | null; providers: AuthProviders | null }> {
  const [me, providers] = await Promise.all([
    getMeOrNull().catch(() => null),
    backendFetch("/api/auth/providers")
      .then((res) => readJson<AuthProviders>(res))
      .catch(() => null),
  ]);
  return { me, providers };
}

export const getModels = (next: string) => get<ModelInfo[]>("/api/models", next);
export const getLevels = (next: string) => get<Levels>("/api/levels", next);
export const listDocuments = (next: string) => get<DocumentSummary[]>("/api/documents", next);
export const getDocument = (id: number, next: string) =>
  get<DocumentDetail>(`/api/documents/${encodeURIComponent(String(id))}`, next);
export const getLog = (next: string, limit = 100) => get<LogEntry[]>(`/api/log?limit=${limit}`, next);
export const getSampleStatus = (next: string) => get<SampleStatus>("/api/admin/sample", next);
export const listLeakTestRuns = (next: string, limit = 20) =>
  get<LeakTestList>(`/api/admin/leak-test?limit=${limit}`, next);

/** GET /api/setup/status (public). 410 means setup is done. Null when unreachable. */
export async function getSetupStatus(): Promise<SetupStatus | null> {
  try {
    const res = await backendFetch("/api/setup/status");
    if (res.status === 410) return { needs_setup: false };
    return await readJson<SetupStatus>(res);
  } catch {
    return null;
  }
}

export const getAdminSettings = (next: string) => get<AdminSettings>("/api/admin/settings", next);
