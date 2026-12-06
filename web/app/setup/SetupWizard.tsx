"use client";

import Link from "next/link";
import { useEffect, useId, useState, type FormEvent } from "react";

import { Alert } from "@/components/Alert";
import { useCopy } from "@/components/LocaleProvider";
import { DomainsForm, ModelsForm, SignInForm } from "@/components/SettingsForms";
import { ApiError, errorMessage } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import {
  type AdminSettings,
  type WizardStep,
  WIZARD_STEPS,
  claimSetup,
  loadAdminSettings,
  nextStep,
  previousStep,
} from "@/lib/setup";

const RETURN_TO = "/setup";

export function SetupWizard({ initialStep }: { initialStep: WizardStep }) {
  const t = useCopy();
  const [step, setStep] = useState<WizardStep>(initialStep);
  const [settings, setSettings] = useState<AdminSettings | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [claimedAs, setClaimedAs] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  // Steps 2-4 need the settings; the claim (step 1) signs the browser in first.
  const needsSettings = step !== "code" && settings === null;
  useEffect(() => {
    if (!needsSettings) return;
    let cancelled = false;
    loadAdminSettings()
      .then((loaded) => {
        if (!cancelled) setSettings(loaded);
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoadError(errorMessage(error, t) || t.setup.loadFailed);
      });
    return () => {
      cancelled = true;
    };
  }, [needsSettings, t]);

  const go = (target: WizardStep | null) => {
    if (target) setStep(target);
    else setDone(true);
  };

  const index = WIZARD_STEPS.indexOf(step);
  const nav = (
    <>
      {previousStep(step) && previousStep(step) !== "code" ? (
        <button type="button" className="btn btn-secondary" onClick={() => go(previousStep(step))}>
          {t.setup.back}
        </button>
      ) : null}
      <button type="button" className="btn btn-secondary" onClick={() => go(nextStep(step))}>
        {nextStep(step) ? t.setup.skip : t.setup.finish}
      </button>
    </>
  );

  if (done) {
    return (
      <div className="card flex flex-col gap-3">
        <Alert tone="success">{t.setup.finished}</Alert>
        <div className="flex flex-wrap gap-2">
          <Link href="/" className="btn btn-primary">
            {t.setup.goAsk}
          </Link>
          <Link href="/settings" className="btn btn-secondary">
            {t.setup.toSettings}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <nav aria-label={t.setup.stepsLabel}>
        <ol className="flex flex-wrap gap-2 text-sm">
          {t.setup.steps.map((label, i) => (
            <li
              key={label}
              aria-current={i === index ? "step" : undefined}
              className={`rounded-full border px-3 py-1 ${
                i === index ? "border-foreground font-medium" : "border-border text-muted"
              }`}
            >
              {i + 1}. {label}
            </li>
          ))}
        </ol>
        <p className="mt-2 text-xs text-muted">{t.setup.stepOf(index + 1, WIZARD_STEPS.length)}</p>
      </nav>

      {claimedAs ? <Alert tone="success">{t.setup.claimed(claimedAs)}</Alert> : null}

      {step === "code" ? (
        <CodeStep
          onClaimed={(email) => {
            setClaimedAs(email);
            go("signin");
          }}
        />
      ) : loadError ? (
        <Alert tone="error">{loadError}</Alert>
      ) : !settings ? (
        <p className="text-sm text-muted">{t.loading}</p>
      ) : step === "signin" ? (
        <SignInForm
          settings={settings}
          onSaved={setSettings}
          returnTo={`${RETURN_TO}?step=signin`}
          testReturnTo={`${RETURN_TO}?step=domains`}
          actions={nav}
        />
      ) : step === "domains" ? (
        <DomainsForm
          settings={settings}
          onSaved={(saved) => {
            setSettings(saved);
            go(nextStep(step));
          }}
          returnTo={`${RETURN_TO}?step=domains`}
          submitLabel={t.setup.next}
          actions={nav}
        />
      ) : (
        <ModelsForm
          settings={settings}
          onSaved={(saved) => {
            setSettings(saved);
            go(null);
          }}
          returnTo={`${RETURN_TO}?step=model`}
          submitLabel={t.setup.finish}
          actions={nav}
        />
      )}
    </div>
  );
}

function CodeStep({ onClaimed }: { onClaimed: (email: string) => void }) {
  const t = useCopy();
  const id = useId();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setPending(true);
    setError(null);
    try {
      const claimed = await claimSetup({
        code: String(data.get("code") ?? ""),
        adminEmail: String(data.get("email") ?? ""),
      });
      onClaimed(claimed.admin_email);
    } catch (err) {
      setError(claimError(err, t));
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.setup.codeHeading}
      </h2>
      <p className="mt-1 text-sm text-muted">{t.setup.codeIntro}</p>
      <form onSubmit={onSubmit} className="mt-4 flex flex-col gap-4">
        <div>
          <label htmlFor={`${id}-code`} className="label">
            {t.setup.code}
          </label>
          <input
            id={`${id}-code`}
            name="code"
            type="password"
            required
            autoComplete="one-time-code"
            spellCheck={false}
            className="field font-mono"
          />
        </div>
        <div>
          <label htmlFor={`${id}-email`} className="label">
            {t.setup.adminEmail}
          </label>
          <input
            id={`${id}-email`}
            name="email"
            type="email"
            required
            autoComplete="email"
            aria-describedby={`${id}-email-hint`}
            className="field"
          />
          <p id={`${id}-email-hint`} className="mt-1 text-xs text-muted">
            {t.setup.adminEmailHint}
          </p>
        </div>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? t.setup.claiming : t.setup.claim}
          </button>
          {error ? <Alert tone="error">{error}</Alert> : null}
        </div>
      </form>
    </section>
  );
}

function claimError(error: unknown, t: Copy): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return t.setup.wrongCode;
    if (error.status === 410) return t.setup.alreadyDone;
    if (error.status === 429) return t.setup.tooMany;
    if (error.status === 503) return t.setup.noCode;
  }
  return errorMessage(error, t);
}
