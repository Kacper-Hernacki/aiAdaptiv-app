import Link from "next/link";
import { Suspense } from "react";

import { getCopy } from "@/lib/locale";

export default function NotFound() {
  return (
    <main id="main" tabIndex={-1} className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-3 px-4 py-12 sm:px-6">
      <Suspense fallback={null}>
        <NotFoundBody />
      </Suspense>
    </main>
  );
}

async function NotFoundBody() {
  const t = await getCopy();
  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight">{t.errors.notFoundTitle}</h1>
      <p className="text-sm text-muted">{t.errors.notFound}</p>
      <p>
        <Link href="/" className="text-accent underline-offset-2 hover:underline">
          {t.nav.ask}
        </Link>
      </p>
    </>
  );
}
