import type { Metadata } from "next";
import { Suspense } from "react";

import { AskChat } from "@/components/AskChat";
import { t } from "@/lib/copy";
import { getModels, requireMe } from "@/lib/server-api";

export const metadata: Metadata = { title: t.ask.title };

export default function AskPage() {
  return (
    <section aria-labelledby="ask-title" className="flex flex-col gap-6">
      <header>
        <h1 id="ask-title" className="text-2xl font-semibold tracking-tight">
          {t.ask.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.ask.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <AskLoader />
      </Suspense>
    </section>
  );
}

async function AskLoader() {
  await requireMe("/");
  const models = await getModels("/");
  return <AskChat models={models} />;
}
