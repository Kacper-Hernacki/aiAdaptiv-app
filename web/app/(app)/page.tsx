import { Suspense } from "react";

import { AskChat } from "@/components/AskChat";
import { getCopy, pageMetadata } from "@/lib/locale";
import { getModels, requireMe } from "@/lib/server-api";

export const generateMetadata = pageMetadata((t) => t.ask.title);

export default function AskPage() {
  return (
    <Suspense fallback={null}>
      <AskBody />
    </Suspense>
  );
}

async function AskBody() {
  const t = await getCopy();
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
