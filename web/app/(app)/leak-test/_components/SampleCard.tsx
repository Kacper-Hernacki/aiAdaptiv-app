"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { Alert } from "@/components/Alert";
import { LevelBadge } from "@/components/LevelBadge";
import { useCopy } from "@/components/LocaleProvider";
import { ApiError, errorMessage } from "@/lib/api";
import { loadSample, removeSample, type SampleStatus } from "@/lib/demo";
import { signinPath } from "@/lib/next-param";

/** Documents page card (admins): load the sample company, or, once loaded,
 * questions to try as different users, removal and a link to the leak test. */
export function SampleCard({ status }: { status: SampleStatus }) {
  const t = useCopy();
  const router = useRouter();
  const id = useId();
  const [pending, setPending] = useState<"load" | "remove" | null>(null);
  const [message, setMessage] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const loaded = status.loaded > 0;

  async function act(kind: "load" | "remove") {
    setPending(kind);
    setMessage(null);
    try {
      if (kind === "load") {
        await loadSample();
      } else {
        const { removed } = await removeSample();
        setMessage({ tone: "success", text: t.sample.removed(removed) });
      }
      router.refresh();
    } catch (error) {
      if (error instanceof ApiError && error.kind === "unauthorized") {
        window.location.assign(signinPath("/documents"));
        return;
      }
      setMessage({ tone: "error", text: errorMessage(error, t) });
    } finally {
      setPending(null);
    }
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card flex flex-col gap-4">
      <div>
        <h2 id={`${id}-heading`} className="text-lg font-semibold">
          {loaded ? t.sample.loadedHeading(status.company) : t.sample.heading}
        </h2>
        <p className="mt-1 text-sm text-muted">
          {loaded ? t.sample.loaded(status.loaded, status.total) : t.sample.intro(status.company)}
        </p>
      </div>

      {loaded && status.suggested_questions.length > 0 ? (
        <div>
          <h3 className="text-sm font-semibold">{t.sample.tryHeading}</h3>
          <p className="mt-1 text-xs text-muted">{t.sample.tryHint}</p>
          <ul className="mt-2 flex flex-col gap-2 text-sm">
            {status.suggested_questions.map((q) => (
              <li key={`${q.ask_as}-${q.question}`} className="flex flex-col gap-1">
                <span className="flex flex-wrap items-center gap-2 text-xs text-muted">
                  {t.sample.askAs(q.ask_as_name)}
                  <LevelBadge level={q.ask_as} name={q.ask_as_name} />
                  {q.expect === "withheld"
                    ? t.sample.expectWithheld(q.document_level_name)
                    : t.sample.expectAnswered}
                </span>
                <q>{q.question}</q>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        {loaded ? (
          <button type="button" className="btn btn-secondary" disabled={pending !== null} onClick={() => act("remove")}>
            {pending === "remove" ? t.sample.removing : t.sample.remove}
          </button>
        ) : (
          <button type="button" className="btn btn-primary" disabled={pending !== null} onClick={() => act("load")}>
            {pending === "load" ? t.sample.loading : t.sample.load}
          </button>
        )}
        <Link href="/leak-test" className="text-sm text-accent underline-offset-2 hover:underline">
          {t.sample.leakTestLink}
        </Link>
        {message ? <Alert tone={message.tone}>{message.text}</Alert> : null}
      </div>
    </section>
  );
}
