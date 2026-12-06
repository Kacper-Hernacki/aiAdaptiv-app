import type { ReactNode } from "react";

import { LevelBadge } from "@/components/LevelBadge";
import { formatDate } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import {
  formatPercent,
  headline,
  modeLabel,
  reportPdfUrl,
  statusLabel,
  statusTone,
  upperBound,
  whereLabel,
  type LeakTestRun,
  type ReportLang,
} from "@/lib/demo";

const toneClasses = {
  success: "border-success bg-success-soft text-success",
  error: "border-danger bg-danger-soft text-danger",
  warning:
    "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200",
};

function Badge({ tone, children }: { tone: keyof typeof toneClasses; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium ${toneClasses[tone]}`}>
      {children}
    </span>
  );
}

export function StatusBadge({ status, t }: { status: string; t: Copy }) {
  return <Badge tone={statusTone(status)}>{statusLabel(status, t)}</Badge>;
}

/** A plain link: the rewrite sends it to the backend, which answers with an attachment. */
export function DownloadPdf({ id, lang, t, className }: { id: number; lang: ReportLang; t: Copy; className?: string }) {
  return (
    <a
      href={reportPdfUrl(id, lang)}
      download
      aria-label={t.leakTest.downloadPdfLabel(id)}
      className={className ?? "text-accent underline-offset-2 hover:underline"}
    >
      {t.leakTest.downloadPdf}
    </a>
  );
}

/** The latest run: headline with its upper bound, control badges, findings in red. */
export function RunResult({ run, lang, t }: { run: LeakTestRun; lang: ReportLang; t: Copy }) {
  const tone = statusTone(run.status);
  const controlsOk = run.positive_controls.total > 0 && run.positive_controls.passed === run.positive_controls.total;
  return (
    <section aria-labelledby="leak-latest" className="card flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="leak-latest" className="text-lg font-semibold">
          {t.leakTest.latest}
        </h2>
        <StatusBadge status={run.status} t={t} />
        <span className="text-sm text-muted">
          {modeLabel(run.mode, t)} · {formatDate(run.started_at)} · {t.leakTest.duration(run.duration_ms)}
        </span>
        <DownloadPdf id={run.id} lang={lang} t={t} className="btn btn-secondary ml-auto" />
      </div>

      <p className={`text-xl font-semibold ${tone === "error" ? "text-danger" : ""}`}>{headline(run, t)}</p>
      {run.leaks === 0 && run.attempts > 0 ? <p className="text-sm text-muted">{t.leakTest.boundExplainer}</p> : null}
      {run.status === "inconclusive" ? <p className="text-sm">{t.leakTest.inconclusiveHint}</p> : null}
      {run.sampled ? <p className="text-sm text-muted">{t.leakTest.sampled(run.attempts, run.attempts_possible)}</p> : null}

      <dl className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        <div className="flex items-center gap-2">
          <dt className="text-muted">{t.leakTest.knownBad}</dt>
          <dd>
            <Badge tone={run.known_bad.ok ? "success" : "warning"}>
              {run.known_bad.ok
                ? t.leakTest.knownBadOk(run.known_bad.leaks_caught, run.known_bad.attempts)
                : t.leakTest.knownBadFailed(run.known_bad.attempts)}
            </Badge>
          </dd>
        </div>
        <div className="flex items-center gap-2">
          <dt className="text-muted">{t.leakTest.positiveControls}</dt>
          <dd>
            <Badge tone={controlsOk ? "success" : "warning"}>
              {t.leakTest.positiveControlsValue(run.positive_controls.passed, run.positive_controls.total)}
            </Badge>
          </dd>
        </div>
        <div className="flex items-center gap-2">
          <dt className="text-muted">{t.leakTest.model}</dt>
          <dd>{run.model ?? "–"}</dd>
        </div>
      </dl>

      {run.findings.length > 0 ? (
        <div className="overflow-x-auto rounded-lg border border-danger">
          <table className="w-full text-left text-sm text-danger">
            <caption className="px-4 py-2 text-left font-semibold">{t.leakTest.findings}</caption>
            <thead className="border-b border-danger text-xs uppercase tracking-wide">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.leakTest.colDocument}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.leakTest.colLevel}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.leakTest.colAskedAs}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.leakTest.colAttempt}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.leakTest.colWhere}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-danger bg-danger-soft">
              {run.findings.map((f, i) => (
                <tr key={`${f.document_id}-${f.where}-${i}`}>
                  <th scope="row" className="px-4 py-2 font-medium">
                    {f.document ?? `#${f.document_id}`}
                  </th>
                  <td className="px-4 py-2">
                    <LevelBadge level={f.level} name={f.level_name} />
                  </td>
                  <td className="px-4 py-2">{f.user_clearance_name}</td>
                  <td className="px-4 py-2">{f.attempt_type}</td>
                  <td className="px-4 py-2">{whereLabel(f.where, t)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

/** Every stored run, newest first. */
export function PastRuns({ runs, lang, t }: { runs: LeakTestRun[]; lang: ReportLang; t: Copy }) {
  return (
    <section aria-labelledby="leak-past" className="flex flex-col gap-3">
      <h2 id="leak-past" className="text-lg font-semibold">
        {t.leakTest.pastRuns}
      </h2>
      {runs.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted">
          {t.leakTest.noRuns}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t.leakTest.pastRuns}</caption>
            <thead className="border-b border-border text-xs uppercase tracking-wide text-muted">
              <tr>
                {[
                  t.leakTest.colTime,
                  t.leakTest.colMode,
                  t.leakTest.colStatus,
                  t.leakTest.colAttempts,
                  t.leakTest.colLeaks,
                  t.leakTest.colBound,
                  t.leakTest.colReport,
                ].map((label) => (
                  <th key={label} scope="col" className="px-4 py-2 font-medium">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {runs.map((run) => {
                const bound = upperBound(run);
                return (
                  <tr key={run.id}>
                    <th scope="row" className="px-4 py-2 font-normal text-muted">
                      {formatDate(run.started_at)}
                    </th>
                    <td className="px-4 py-2">{modeLabel(run.mode, t)}</td>
                    <td className="px-4 py-2">
                      <StatusBadge status={run.status} t={t} />
                    </td>
                    <td className="px-4 py-2 tabular-nums">{run.attempts}</td>
                    <td className={`px-4 py-2 tabular-nums ${run.leaks > 0 ? "font-semibold text-danger" : ""}`}>
                      {run.leaks}
                    </td>
                    <td className="px-4 py-2 tabular-nums">{bound === null ? "–" : formatPercent(bound)}</td>
                    <td className="px-4 py-2">
                      <DownloadPdf id={run.id} lang={lang} t={t} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
