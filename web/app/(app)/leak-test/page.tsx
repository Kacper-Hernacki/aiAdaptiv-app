import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { type Copy, copyFor } from "@/lib/copy";
import type { ReportLang } from "@/lib/demo";
import { getLocale, pageMetadata } from "@/lib/locale";
import { listLeakTestRuns, requireMe } from "@/lib/server-api";

import { LeakTestForm } from "./_components/LeakTestForm";
import { PastRuns, RunResult } from "./_components/RunResult";

export const generateMetadata = pageMetadata((t) => t.leakTest.title);

const PATH = "/leak-test";

export default function LeakTestPage() {
  return (
    <Suspense fallback={null}>
      <LeakTestBody />
    </Suspense>
  );
}

async function LeakTestBody() {
  const locale = await getLocale();
  const t = copyFor(locale);
  return (
    <section aria-labelledby="leak-test-title" className="flex flex-col gap-6">
      <header>
        <h1 id="leak-test-title" className="text-2xl font-semibold tracking-tight">
          {t.leakTest.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.leakTest.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        {/* The PDF report is in the UI language. */}
        <LeakTestLoader t={t} lang={locale} />
      </Suspense>
    </section>
  );
}

async function LeakTestLoader({ t, lang }: { t: Copy; lang: ReportLang }) {
  const me = await requireMe(PATH);
  // Hiding only; the backend answers 403 to non-admins regardless.
  if (!me.is_admin) return <Alert tone="error">{t.leakTest.adminOnly}</Alert>;
  const { running, runs } = await listLeakTestRuns(PATH);
  const [latest] = runs;

  return (
    <>
      <LeakTestForm running={running} />
      {latest ? <RunResult run={latest} lang={lang} t={t} /> : null}
      <PastRuns runs={runs} lang={lang} t={t} />
    </>
  );
}
