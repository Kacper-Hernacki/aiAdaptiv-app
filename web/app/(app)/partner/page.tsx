import { Suspense } from "react";

import { getCopy, pageMetadata } from "@/lib/locale";
import { partnerUrl } from "@/lib/partner";

export const generateMetadata = pageMetadata((t) => t.partner.title);

/** "Become a design partner": static copy and one external link. No tracking. */
export default function PartnerPage() {
  return (
    <Suspense fallback={null}>
      <PartnerBody />
    </Suspense>
  );
}

async function PartnerBody() {
  const t = await getCopy();
  const href = partnerUrl();
  return (
    <section aria-labelledby="partner-title" className="flex flex-col gap-6">
      <header>
        <h1 id="partner-title" className="text-2xl font-semibold tracking-tight">
          {t.partner.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.partner.intro}</p>
      </header>
      <section aria-labelledby="partner-offer" className="card">
        <h2 id="partner-offer" className="text-lg font-semibold">
          {t.partner.offerHeading}
        </h2>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-sm">
          {t.partner.offer.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="partner-how" className="card">
        <h2 id="partner-how" className="text-lg font-semibold">
          {t.partner.howHeading}
        </h2>
        <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
          {t.partner.how.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ol>
      </section>
      <p className="flex flex-wrap items-center gap-3">
        <a href={href} target="_blank" rel="noopener noreferrer" className="btn btn-primary">
          {t.partner.book}
        </a>
        <span className="text-sm text-muted">{t.partner.privacy}</span>
      </p>
    </section>
  );
}
