import type { Metadata } from "next";
import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { t } from "@/lib/copy";
import { reportLang } from "@/lib/demo";
import { listLeakTestRuns, requireMe } from "@/lib/server-api";

import { LeakTestForm } from "./_components/LeakTestForm";
import { PastRuns, RunResult } from "./_components/RunResult";

export const metadata: Metadata = { title: t.leakTest.title };

const PATH = "/leak-test";

export default function LeakTestPage({ searchParams }: PageProps<"/leak-test">) {
  return (
    <section aria-labelledby="leak-test-title" className="flex flex-col gap-6">
      <header>
        <h1 id="leak-test-title" className="text-2xl font-semibold tracking-tight">
          {t.leakTest.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.leakTest.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <LeakTestLoader searchParams={searchParams} />
      </Suspense>
    </section>
  );
}

async function LeakTestLoader({ searchParams }: { searchParams: PageProps<"/leak-test">["searchParams"] }) {
  const me = await requireMe(PATH);
  // Language of the PDF report: `?lang=pl`, default English (step 12 ties it to the UI locale).
  const lang = reportLang((await searchParams).lang);
  // Hiding only; the backend answers 403 to non-admins regardless.
  if (!me.is_admin) return <Alert tone="error">{t.leakTest.adminOnly}</Alert>;
  const { running, runs } = await listLeakTestRuns(PATH);
  const [latest] = runs;

  return (
    <>
      <LeakTestForm running={running} />
      {latest ? <RunResult run={latest} lang={lang} /> : null}
      <PastRuns runs={runs} lang={lang} />
    </>
  );
}
