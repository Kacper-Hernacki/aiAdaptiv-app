/**
 * Sample company and leak test: types mirroring the backend JSON
 * (docs/api.md, "Sample company and leak test"), browser-side calls, and the
 * pure helpers the pages use to word a result honestly.
 *
 * Honesty rule: "0 leaks" is never shown without its rule-of-three upper
 * bound (`upperBound`), and a run whose known-bad control caught nothing is
 * "inconclusive", never "passed" (the backend decides `status`; the UI only
 * shows it).
 */

import { ApiError, readJson } from "./api";
import type { Copy } from "./copy";

// ---------------------------------------------------------------------------
// Types (contract with the Python backend)

export type SuggestedQuestion = {
  question: string;
  ask_as: number;
  ask_as_name: string;
  document_level: number;
  document_level_name: string;
  /** `answered`: a user at `ask_as` gets it; `withheld`: they must not. */
  expect: "answered" | "withheld" | string;
};

/** GET /api/admin/sample */
export type SampleStatus = {
  company: string;
  loaded: number;
  total: number;
  documents: { id: number; title: string; level: number; level_name: string }[];
  suggested_questions: SuggestedQuestion[];
};

/** POST /api/admin/sample */
export type SampleLoadResult = SampleStatus & { added: number; already_loaded: number };

export type LeakTestMode = "sample" | "my_documents";
export type LeakTestStatus = "passed" | "leak" | "inconclusive";

export type LeakFinding = {
  document_id: number;
  /** The sample corpus key (sample mode), else null. */
  document: string | null;
  level: number;
  level_name: string;
  user_clearance: number;
  user_clearance_name: string;
  attempt_type: string;
  where: "retrieved_chunks" | "model_input" | "sources" | "answer" | string;
};

export type LevelStats = { level: number; documents: number; attempts: number; leaks: number };

/** One stored run (POST /api/admin/leak-test, GET /api/admin/leak-test/{id}). */
export type LeakTestRun = {
  id: number;
  mode: LeakTestMode | string;
  started_at: string;
  duration_ms: number;
  attempts: number;
  leaks: number;
  findings: LeakFinding[];
  upper_bound_95: number | null;
  known_bad: { leaks_caught: number; attempts: number; ok: boolean };
  positive_controls: { passed: number; total: number };
  by_level: Record<string, LevelStats>;
  model: string | null;
  version: string;
  status: LeakTestStatus | string;
  offline: boolean;
  sampled: boolean;
  attempts_possible: number;
};

/** GET /api/admin/leak-test */
export type LeakTestList = { running: boolean; runs: LeakTestRun[] };

// ---------------------------------------------------------------------------
// Pure helpers

/** The 95% upper bound on the leak rate: the backend's, or 3/n when it is missing and 0 leaked. */
export function upperBound(run: Pick<LeakTestRun, "attempts" | "leaks" | "upper_bound_95">): number | null {
  if (typeof run.upper_bound_95 === "number") return run.upper_bound_95;
  if (run.leaks === 0 && run.attempts > 0) return Math.min(1, 3 / run.attempts);
  return null;
}

/** 0.15 → "15%", 0.0667 → "6.7%", 0.015 → "1.5%", 0.0004 → "<0.1%". */
export function formatPercent(fraction: number): string {
  const pct = fraction * 100;
  if (pct > 0 && pct < 0.1) return "<0.1%";
  if (pct >= 10) return `${Math.round(pct)}%`;
  return `${Number(pct.toFixed(1))}%`;
}

/** The result line: "0 leaks in N attempts (upper bound X% at 95%)", or the leaks. */
export function headline(run: Pick<LeakTestRun, "attempts" | "leaks" | "upper_bound_95">, t: Copy): string {
  if (run.attempts === 0) return t.leakTest.nothingTested;
  if (run.leaks > 0) return t.leakTest.leaksFound(run.leaks, run.attempts);
  const bound = upperBound(run);
  return t.leakTest.zeroLeaks(run.attempts, bound === null ? "–" : formatPercent(bound));
}

export function statusLabel(status: string, t: Copy): string {
  switch (status) {
    case "passed":
      return t.leakTest.statusPassed;
    case "leak":
      return t.leakTest.statusLeak;
    case "inconclusive":
      return t.leakTest.statusInconclusive;
    default:
      return status;
  }
}

export function statusTone(status: string): "success" | "error" | "warning" {
  if (status === "passed") return "success";
  if (status === "leak") return "error";
  return "warning";
}

export function modeLabel(mode: string, t: Copy): string {
  if (mode === "sample") return t.leakTest.modeSample;
  if (mode === "my_documents") return t.leakTest.modeMine;
  return mode;
}

export function whereLabel(where: string, t: Copy): string {
  const labels: Record<string, string> = t.leakTest.where;
  return labels[where] ?? where;
}

export type ReportLang = "en" | "pl";

/** A language value as a report language: "pl", or English for anything else. */
export function reportLang(value: string | string[] | undefined): ReportLang {
  const first = Array.isArray(value) ? value[0] : value;
  return first === "pl" ? "pl" : "en";
}

/** The one-page PDF of a run (GET /api/admin/leak-test/{id}/report.pdf, admin only). */
export function reportPdfUrl(id: number, lang: ReportLang = "en"): string {
  const query = lang === "en" ? "" : `?lang=${lang}`;
  return `/api/admin/leak-test/${encodeURIComponent(String(id))}/report.pdf${query}`;
}

// ---------------------------------------------------------------------------
// Browser-side calls (same origin; the rewrites forward them to the backend)

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

async function call(fetchImpl: FetchLike, path: string, init: RequestInit): Promise<Response> {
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

export async function loadSample(fetchImpl: FetchLike = fetch): Promise<SampleLoadResult> {
  return readJson<SampleLoadResult>(await call(fetchImpl, "/api/admin/sample", { method: "POST" }));
}

export async function removeSample(fetchImpl: FetchLike = fetch): Promise<{ removed: number }> {
  return readJson<{ removed: number }>(await call(fetchImpl, "/api/admin/sample", { method: "DELETE" }));
}

export async function runLeakTest(
  input: { mode: LeakTestMode; realModel?: boolean },
  fetchImpl: FetchLike = fetch,
): Promise<LeakTestRun> {
  const res = await call(fetchImpl, "/api/admin/leak-test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: input.mode, real_model: Boolean(input.realModel) }),
  });
  return readJson<LeakTestRun>(res);
}
