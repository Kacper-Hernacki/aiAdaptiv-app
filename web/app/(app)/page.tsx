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
    <Suspense
      fallback={
        <section aria-labelledby="ask-title">
          <h1 id="ask-title" className="page-title">
            {t.ask.title}
          </h1>
          <p className="page-intro">{t.loading}</p>
        </section>
      }
    >
      <AskLoader />
    </Suspense>
  );
}

async function AskLoader() {
  const me = await requireMe("/");
  const models = await getModels("/");
  const name = (me.name || me.email.split("@")[0]).split(" ")[0];
  return <AskChat models={models} name={name} clearanceName={me.clearance_name} />;
}
