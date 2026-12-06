"use client";

import { useEffect } from "react";

import { useCopy } from "@/components/LocaleProvider";

export default function AppError({ error, retry }: { error: unknown; retry: () => void }) {
  const t = useCopy();
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <section aria-labelledby="error-title" role="alert" className="card flex flex-col items-start gap-3">
      <h1 id="error-title" className="text-xl font-semibold">
        {t.errors.title}
      </h1>
      <p className="text-sm text-muted">{t.errors.backendDown}</p>
      <button type="button" className="btn btn-primary" onClick={() => retry()}>
        {t.errors.retry}
      </button>
    </section>
  );
}
