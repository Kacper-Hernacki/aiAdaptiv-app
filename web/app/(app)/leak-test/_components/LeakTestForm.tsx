"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Alert } from "@/components/Alert";
import { useCopy } from "@/components/LocaleProvider";
import { ApiError, errorMessage } from "@/lib/api";
import { runLeakTest, type LeakTestMode } from "@/lib/demo";
import { signinPath } from "@/lib/next-param";

/** Mode switch, real-model opt-in and the run button. The result is stored by
 * the backend; refreshing the page shows it as the latest run. */
export function LeakTestForm({ running }: { running: boolean }) {
  const t = useCopy();
  const router = useRouter();
  const id = useId();
  const [mode, setMode] = useState<LeakTestMode>("sample");
  const [realModel, setRealModel] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await runLeakTest({ mode, realModel });
      router.refresh();
    } catch (err) {
      if (err instanceof ApiError && err.kind === "unauthorized") {
        window.location.assign(signinPath("/leak-test"));
        return;
      }
      setError(errorMessage(err, t));
    } finally {
      setPending(false);
    }
  }

  const modes: { value: LeakTestMode; label: string; hint: string }[] = [
    { value: "sample", label: t.leakTest.modeSample, hint: t.leakTest.modeSampleHint },
    { value: "my_documents", label: t.leakTest.modeMine, hint: t.leakTest.modeMineHint },
  ];

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.leakTest.formHeading}
      </h2>
      <form onSubmit={onSubmit} className="mt-4 flex flex-col gap-4">
        <fieldset className="flex flex-col gap-3">
          <legend className="label">{t.leakTest.modeLegend}</legend>
          {modes.map((m) => (
            <label key={m.value} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="mode"
                value={m.value}
                checked={mode === m.value}
                onChange={() => setMode(m.value)}
                className="mt-1"
              />
              <span>
                <span className="font-medium">{m.label}</span>
                <span className="block text-muted">{m.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={realModel}
            onChange={(event) => setRealModel(event.target.checked)}
            className="mt-1"
          />
          <span>
            <span className="font-medium">{t.leakTest.realModel}</span>
            <span className="block text-muted">{t.leakTest.realModelHint}</span>
          </span>
        </label>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? t.leakTest.running : t.leakTest.run}
          </button>
          {running && !pending ? <Alert>{t.leakTest.runningElsewhere}</Alert> : null}
          {error ? <Alert tone="error">{error}</Alert> : null}
        </div>
      </form>
    </section>
  );
}
