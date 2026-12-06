"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { ApiError, errorMessage } from "@/lib/api";
import { signinPath } from "@/lib/next-param";
import {
  type AdminSettings,
  type DomainRow,
  type FastProviderName,
  SIGN_IN_PROVIDERS,
  type SignInProviderName,
  domainsFromRows,
  maskedSecret,
  removeSignIn,
  rowsFromDomains,
  saveBudgets,
  saveDomains,
  saveModels,
  saveSignIn,
  testKey,
  testSigninHref,
} from "@/lib/setup";

import { Alert } from "./Alert";
import { useCopy } from "./LocaleProvider";

/**
 * The admin settings forms, shared by the first-run wizard (/setup) and the
 * settings page (/settings). Each form saves one section and hands the new
 * settings (the backend's answer) to `onSaved`. Secrets are write-only: the
 * inputs start empty and only the last 4 characters are ever shown.
 */

type Status = { tone: "error" | "success" | "info"; text: string } | null;

type FormProps = {
  settings: AdminSettings;
  onSaved: (settings: AdminSettings) => void;
  /** Where to come back to after signing in again (session expired). */
  returnTo: string;
  submitLabel?: string;
  /** Extra buttons next to submit (wizard navigation). */
  actions?: ReactNode;
};

function useSave(returnTo: string) {
  const t = useCopy();
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<Status>(null);

  async function run<T>(work: () => Promise<T>, success: string = t.settings.saved): Promise<T | null> {
    setPending(true);
    setStatus(null);
    try {
      const result = await work();
      setStatus({ tone: "success", text: success });
      return result;
    } catch (error) {
      if (error instanceof ApiError && error.kind === "unauthorized") {
        window.location.assign(signinPath(returnTo));
        return null;
      }
      setStatus({ tone: "error", text: errorMessage(error, t) });
      return null;
    } finally {
      setPending(false);
    }
  }

  return { pending, status, setStatus, run };
}

function Footer({ pending, label, status, actions }: { pending: boolean; label: string; status: Status; actions?: ReactNode }) {
  const t = useCopy();
  return (
    <div className="flex flex-col gap-3 sm:col-span-2 sm:flex-row sm:flex-wrap sm:items-center">
      <button type="submit" className="btn btn-primary" disabled={pending}>
        {pending ? t.settings.saving : label}
      </button>
      {actions}
      {status ? <Alert tone={status.tone}>{status.text}</Alert> : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sign-in

export function SignInForm({ settings, onSaved, returnTo, submitLabel, actions, testReturnTo }: FormProps & { testReturnTo: string }) {
  const t = useCopy();
  const id = useId();
  const providers = settings.sign_in.providers;
  const initial = SIGN_IN_PROVIDERS.find((p) => providers[p].source === "app") ?? "microsoft";
  const [provider, setProvider] = useState<SignInProviderName>(initial);
  const current = providers[provider];
  const { pending, status, setStatus, run } = useSave(returnTo);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const saved = await run(() =>
      saveSignIn(provider, {
        clientId: String(data.get("client_id") ?? ""),
        clientSecret: String(data.get("client_secret") ?? ""),
        tenant: String(data.get("tenant") ?? ""),
      }),
    );
    if (saved) {
      form.reset();
      onSaved(saved);
    }
  }

  async function onRemove() {
    const saved = await run(() => removeSignIn(provider));
    if (saved) onSaved(saved);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.settings.signinHeading}
      </h2>
      <p className="mt-1 text-sm text-muted">{t.settings.signinIntro}</p>
      <p className="mt-1 text-xs text-muted">{t.settings.authMode(settings.sign_in.auth_mode)}</p>
      {!settings.secrets_storable ? (
        <div className="mt-3">
          <Alert tone="error">{t.settings.secretsBlocked}</Alert>
        </div>
      ) : null}
      <form key={provider} onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
        <fieldset className="sm:col-span-2">
          <legend className="label">{t.settings.provider}</legend>
          <div className="flex flex-wrap gap-4 text-sm">
            {SIGN_IN_PROVIDERS.map((name) => (
              <label key={name} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="provider"
                  value={name}
                  checked={provider === name}
                  onChange={() => {
                    setProvider(name);
                    setStatus(null);
                  }}
                />
                {providers[name].label}
                <span className="text-xs text-muted">
                  {providers[name].configured
                    ? `${t.settings.configured}${providers[name].source === "environment" ? ` (${t.settings.fromEnvironment})` : ""}`
                    : t.settings.notConfigured}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="sm:col-span-2">
          <label htmlFor={`${id}-redirect`} className="label">
            {t.settings.redirectUri}
          </label>
          <input id={`${id}-redirect`} readOnly value={current.redirect_uri} className="field font-mono text-xs" aria-describedby={`${id}-redirect-hint`} />
          <p id={`${id}-redirect-hint`} className="mt-1 text-xs text-muted">
            {settings.sign_in.public_url ? t.settings.redirectUriHint : t.settings.noPublicUrl}
          </p>
        </div>
        <div>
          <label htmlFor={`${id}-client-id`} className="label">
            {t.settings.clientId}
          </label>
          <input
            id={`${id}-client-id`}
            name="client_id"
            required
            defaultValue={current.client_id ?? ""}
            autoComplete="off"
            spellCheck={false}
            className="field"
          />
        </div>
        <div>
          <label htmlFor={`${id}-client-secret`} className="label">
            {t.settings.clientSecret}
          </label>
          <input
            id={`${id}-client-secret`}
            name="client_secret"
            type="password"
            autoComplete="new-password"
            required={!current.secret_last4}
            placeholder={current.secret_last4 ? maskedSecret(current.secret_last4) : undefined}
            aria-describedby={current.secret_last4 ? `${id}-secret-hint` : undefined}
            className="field"
          />
          {current.secret_last4 ? (
            <p id={`${id}-secret-hint`} className="mt-1 text-xs text-muted">
              {t.settings.clientSecretKeep(current.secret_last4)}
            </p>
          ) : null}
        </div>
        {provider === "microsoft" ? (
          <div className="sm:col-span-2">
            <label htmlFor={`${id}-tenant`} className="label">
              {t.settings.tenant}
            </label>
            <input
              id={`${id}-tenant`}
              name="tenant"
              defaultValue={current.tenant ?? ""}
              placeholder="common"
              autoComplete="off"
              spellCheck={false}
              aria-describedby={`${id}-tenant-hint`}
              className="field"
            />
            <p id={`${id}-tenant-hint`} className="mt-1 text-xs text-muted">
              {t.settings.tenantHint}
            </p>
          </div>
        ) : null}
        <Footer
          pending={pending}
          label={submitLabel ?? t.settings.save}
          status={status}
          actions={
            <>
              {current.configured ? (
                // Plain <a>: a full navigation, the backend starts the OIDC redirect.
                <a href={testSigninHref(provider, testReturnTo)} className="btn btn-secondary" title={t.settings.testSigninHint}>
                  {t.settings.testSignin}
                </a>
              ) : null}
              {current.source === "app" ? (
                <button type="button" className="btn btn-secondary" disabled={pending} onClick={onRemove}>
                  {t.settings.remove}
                </button>
              ) : null}
              {actions}
            </>
          }
        />
      </form>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Company domains

export function DomainsForm({ settings, onSaved, returnTo, submitLabel, actions }: FormProps) {
  const t = useCopy();
  const id = useId();
  const levels = settings.levels;
  const [rows, setRows] = useState<DomainRow[]>(() => {
    const existing = rowsFromDomains(settings.domains);
    return existing.length ? existing : [{ domain: "", level: settings.default_clearance }];
  });
  const { pending, status, setStatus, run } = useSave(returnTo);

  function update(index: number, change: Partial<DomainRow>) {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, ...change } : row)));
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const checked = domainsFromRows(rows, levels);
    if (!checked.ok) {
      const { kind, domain } = checked.error;
      setStatus({ tone: "error", text: kind === "bad" ? t.settings.badDomain(domain) : t.settings.duplicateDomain(domain) });
      return;
    }
    const saved = await run(() => saveDomains(checked.domains));
    if (saved) onSaved(saved);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.settings.domainsHeading}
      </h2>
      <p className="mt-1 text-sm text-muted">{t.settings.domainsIntro}</p>
      <p className="mt-1 text-xs text-muted">{t.settings.levelsAre(levels.join(", "))}</p>
      <form onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
        <ul className="flex flex-col gap-3 sm:col-span-2">
          {rows.map((row, index) => (
            <li key={index} className="flex flex-wrap items-end gap-3">
              <div className="min-w-48 flex-1">
                <label htmlFor={`${id}-domain-${index}`} className="label">
                  {t.settings.domain}
                </label>
                <input
                  id={`${id}-domain-${index}`}
                  value={row.domain}
                  placeholder={t.settings.domainPlaceholder}
                  autoComplete="off"
                  spellCheck={false}
                  onChange={(e) => update(index, { domain: e.target.value })}
                  className="field"
                />
              </div>
              <div>
                <label htmlFor={`${id}-level-${index}`} className="label">
                  {t.settings.level}
                </label>
                <select
                  id={`${id}-level-${index}`}
                  value={row.level}
                  onChange={(e) => update(index, { level: e.target.value })}
                  className="field"
                >
                  {levels.map((level) => (
                    <option key={level} value={level}>
                      {level}
                    </option>
                  ))}
                </select>
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setRows((current) => current.filter((_, i) => i !== index))}
              >
                {t.settings.removeDomain(row.domain)}
              </button>
            </li>
          ))}
        </ul>
        <div className="sm:col-span-2">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setRows((current) => [...current, { domain: "", level: settings.default_clearance }])}
          >
            {t.settings.addDomain}
          </button>
        </div>
        <Footer pending={pending} label={submitLabel ?? t.settings.save} status={status} actions={actions} />
      </form>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Budgets

export function BudgetsForm({ settings, onSaved, returnTo, submitLabel, actions }: FormProps) {
  const t = useCopy();
  const id = useId();
  const { pending, status, run } = useSave(returnTo);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const saved = await run(() =>
      saveBudgets({
        per_user_monthly_usd: Number(data.get("per_user")),
        global_monthly_usd: Number(data.get("global")),
      }),
    );
    if (saved) onSaved(saved);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.settings.budgetsHeading}
      </h2>
      <form onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${id}-per-user`} className="label">
            {t.settings.perUser}
          </label>
          <input
            id={`${id}-per-user`}
            name="per_user"
            type="number"
            min={0}
            step="0.01"
            required
            defaultValue={settings.budgets.per_user_monthly_usd}
            className="field"
          />
        </div>
        <div>
          <label htmlFor={`${id}-global`} className="label">
            {t.settings.global}
          </label>
          <input
            id={`${id}-global`}
            name="global"
            type="number"
            min={0}
            step="0.01"
            required
            defaultValue={settings.budgets.global_monthly_usd}
            className="field"
          />
        </div>
        <Footer pending={pending} label={submitLabel ?? t.settings.save} status={status} actions={actions} />
      </form>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Models

export function ModelsForm({ settings, onSaved, returnTo, submitLabel, actions }: FormProps) {
  const t = useCopy();
  const id = useId();
  const [usePrivate, setUsePrivate] = useState(settings.private_model);
  const [useFast, setUseFast] = useState(settings.fast !== null);
  const [provider, setProvider] = useState<FastProviderName>(settings.fast?.provider ?? "openai");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("");
  const [keyStatus, setKeyStatus] = useState<Status>(null);
  const [testing, setTesting] = useState(false);
  const { pending, status, setStatus, run } = useSave(returnTo);

  const preset = settings.fast_providers.find((p) => p.name === provider);
  const storedLast4 = settings.fast?.provider === provider ? settings.fast.key_last4 : null;

  async function onTest() {
    if (!apiKey.trim() && !storedLast4) {
      setKeyStatus({ tone: "error", text: t.settings.pasteKey });
      return;
    }
    setTesting(true);
    setKeyStatus(null);
    try {
      const result = await testKey({ provider, apiKey, model });
      setKeyStatus(
        result.ok
          ? { tone: "success", text: t.settings.keyOk(result.detail) }
          : { tone: "error", text: t.settings.keyFailed(result.detail) },
      );
    } catch (error) {
      setKeyStatus({ tone: "error", text: errorMessage(error, t) });
    } finally {
      setTesting(false);
    }
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!usePrivate && !useFast) {
      setStatus({ tone: "error", text: t.settings.chooseModel });
      return;
    }
    if (useFast && !apiKey.trim() && !storedLast4) {
      setStatus({ tone: "error", text: t.settings.pasteKey });
      return;
    }
    const saved = await run(() =>
      saveModels({
        private: usePrivate,
        fast: useFast ? { provider, api_key: apiKey, model } : null,
      }),
    );
    if (saved) {
      setApiKey("");
      onSaved(saved);
    }
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.settings.modelsHeading}
      </h2>
      <p className="mt-1 text-sm text-muted">{t.settings.modelsIntro}</p>
      {settings.models.length ? (
        <div className="mt-3 text-sm">
          <p className="font-medium">{t.settings.current}</p>
          <ul className="mt-1 list-disc pl-5 text-muted">
            {settings.models.map((m) => (
              <li key={m.name}>
                {m.name} ({m.provider}
                {m.external ? `, ${t.settings.external}` : ""}, {t.settings.upTo(m.max_level_name)}
                {m.key_last4 ? `, ${maskedSecret(m.key_last4)}` : ""})
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <form onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
        <label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input type="checkbox" checked={usePrivate} onChange={(e) => setUsePrivate(e.target.checked)} className="mt-1" />
          <span>
            <span className="font-medium">{t.settings.privateLabel}</span>
            <span className="block text-xs text-muted">{t.settings.privateHint}</span>
          </span>
        </label>
        <label className="flex items-start gap-2 text-sm sm:col-span-2">
          <input type="checkbox" checked={useFast} onChange={(e) => setUseFast(e.target.checked)} className="mt-1" />
          <span>
            <span className="font-medium">{t.settings.fastLabel}</span>
            <span className="block text-xs text-muted">{t.settings.fastHint}</span>
          </span>
        </label>
        {useFast ? (
          <>
            {!settings.secrets_storable ? (
              <div className="sm:col-span-2">
                <Alert tone="error">{t.settings.secretsBlocked}</Alert>
              </div>
            ) : null}
            <div>
              <label htmlFor={`${id}-provider`} className="label">
                {t.settings.provider}
              </label>
              <select
                id={`${id}-provider`}
                value={provider}
                onChange={(e) => {
                  setProvider(e.target.value as FastProviderName);
                  setKeyStatus(null);
                }}
                className="field"
              >
                {settings.fast_providers.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor={`${id}-key`} className="label">
                {t.settings.apiKey}
              </label>
              <input
                id={`${id}-key`}
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                autoComplete="new-password"
                spellCheck={false}
                placeholder={storedLast4 ? maskedSecret(storedLast4) : undefined}
                aria-describedby={storedLast4 ? `${id}-key-hint` : undefined}
                className="field"
              />
              {storedLast4 ? (
                <p id={`${id}-key-hint`} className="mt-1 text-xs text-muted">
                  {t.settings.apiKeyStored(storedLast4)}
                </p>
              ) : null}
            </div>
            <div className="sm:col-span-2">
              <label htmlFor={`${id}-model`} className="label">
                {t.settings.modelId}
              </label>
              <input
                id={`${id}-model`}
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={preset?.default_model}
                autoComplete="off"
                spellCheck={false}
                aria-describedby={`${id}-model-hint`}
                className="field"
              />
              <p id={`${id}-model-hint`} className="mt-1 text-xs text-muted">
                {t.settings.modelIdHint(preset?.default_model ?? "")}
              </p>
            </div>
            <div className="flex flex-col gap-2 sm:col-span-2 sm:flex-row sm:items-center">
              <button type="button" className="btn btn-secondary" disabled={testing} onClick={onTest}>
                {testing ? t.settings.testingKey : t.settings.testKey}
              </button>
              {keyStatus ? <Alert tone={keyStatus.tone}>{keyStatus.text}</Alert> : null}
            </div>
            {!usePrivate ? <p className="text-xs text-muted sm:col-span-2">{t.settings.withheldNote}</p> : null}
          </>
        ) : null}
        <Footer pending={pending} label={submitLabel ?? t.settings.save} status={status} actions={actions} />
      </form>
    </section>
  );
}
