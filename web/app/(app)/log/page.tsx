import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { formatCost, formatDate } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import { getCopy, pageMetadata } from "@/lib/locale";
import { getLog, requireMe } from "@/lib/server-api";
import { withheldProvider } from "@/lib/setup";

export const generateMetadata = pageMetadata((t) => t.log.title);

const PATH = "/log";

export default function LogPage() {
  return (
    <Suspense fallback={null}>
      <LogBody />
    </Suspense>
  );
}

async function LogBody() {
  const t = await getCopy();
  return (
    <section aria-labelledby="log-title" className="flex flex-col gap-6">
      <header>
        <h1 id="log-title" className="page-title">
          {t.log.title}
        </h1>
        <p className="page-intro">{t.log.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <LogLoader t={t} />
      </Suspense>
    </section>
  );
}

async function LogLoader({ t }: { t: Copy }) {
  const me = await requireMe(PATH);
  // Hiding only; the backend answers 403 to non-admins regardless.
  if (!me.is_admin) return <Alert tone="error">{t.log.adminOnly}</Alert>;
  const entries = await getLog(PATH);

  if (entries.length === 0) {
    return (
      <p className="empty">
        {t.log.empty}
      </p>
    );
  }

  return (
    <div className="table-wrap">
      <table className="data-table min-w-[56rem]">
        <caption className="sr-only">{t.log.title}</caption>
        <thead>
          <tr>
            {[
              t.log.colTime,
              t.log.colUser,
              t.log.colQuestion,
              t.log.colModel,
              t.log.colLevel,
              t.log.colDocs,
              t.log.colTokens,
              t.log.colCost,
              t.log.colStatus,
              t.log.colLatency,
            ].map((label) => (
              <th key={label} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {entries.map((row) => {
            const ok = row.status === "ok";
            // Not sent to an external model (step 14): say where it did not go.
            const notSentTo = withheldProvider(row);
            return (
              <tr key={row.id}>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums text-dim">
                  <time dateTime={row.ts ?? undefined}>{formatDate(row.ts)}</time>
                </td>
                <td className="px-3 py-2">{row.user_email ?? row.user_id ?? "–"}</td>
                <td className="max-w-xs px-3 py-2">
                  <p className="line-clamp-3 break-words" title={row.question_redacted ?? undefined}>
                    {row.question_redacted ?? "–"}
                  </p>
                  {notSentTo ? (
                    <p className="tone-stop mt-1 text-xs">
                      {t.log.withheldDocs}:{" "}
                      {(row.withheld?.documents ?? []).map((d) => t.log.withheldDoc(d.id, String(d.level))).join(", ")}
                    </p>
                  ) : row.error ? (
                    <p className="tone-stop mt-1 text-xs">{row.error}</p>
                  ) : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2">{row.model ?? "–"}</td>
                <td className="px-3 py-2 tabular-nums">{row.effective_level ?? "–"}</td>
                <td className="px-3 py-2 tabular-nums">{row.document_ids.length ? row.document_ids.join(", ") : "–"}</td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                  {row.prompt_tokens ?? 0} / {row.completion_tokens ?? 0}
                </td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums">{formatCost(row.cost_usd)}</td>
                <td className="px-3 py-2">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${
                      ok ? "tone-ok border-[rgba(159,210,255,0.25)]" : "tone-stop border-[rgba(240,163,163,0.3)]"
                    }`}
                  >
                    <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
                    {notSentTo ? t.log.didNotGoTo(notSentTo) : (t.log.statuses[row.status] ?? row.status)}
                  </span>
                </td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums text-muted">
                  {row.latency_ms != null ? t.log.latency(row.latency_ms) : "–"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
