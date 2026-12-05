import "server-only";

import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import {
  ApiError,
  readJson,
  signinInfoFrom,
  type DocumentDetail,
  type DocumentSummary,
  type Levels,
  type LogEntry,
  type Me,
  type ModelInfo,
  type SigninInfo,
} from "./api";
import { signinPath } from "./next-param";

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
 * Sign-in options for /signin, read from /api/me. When signed in, returns the
 * user so the page can send them on; otherwise whatever the 401 body offers.
 */
export async function getSigninState(): Promise<{ me: Me | null; info: SigninInfo | null }> {
  let res: Response;
  try {
    res = await backendFetch("/api/me");
  } catch {
    return { me: null, info: null };
  }
  if (res.ok) {
    const me = (await res.json()) as Me;
    return { me, info: signinInfoFrom(me) };
  }
  const body: unknown = await res.json().catch(() => null);
  return { me: null, info: signinInfoFrom(body) };
}

export const getModels = (next: string) => get<ModelInfo[]>("/api/models", next);
export const getLevels = (next: string) => get<Levels>("/api/levels", next);
export const listDocuments = (next: string) => get<DocumentSummary[]>("/api/documents", next);
export const getDocument = (id: number, next: string) =>
  get<DocumentDetail>(`/api/documents/${encodeURIComponent(String(id))}`, next);
export const getLog = (next: string, limit = 100) => get<LogEntry[]>(`/api/log?limit=${limit}`, next);
