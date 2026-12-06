/**
 * First-run wizard and admin settings: types, browser calls and pure helpers.
 *
 * The backend decides everything (setup code, admin rights, what may be
 * stored); this module only shapes requests and checks input early so the
 * forms can point at a mistake. Secrets are sent once and never come back:
 * the API returns only their last 4 characters.
 */

import { ApiError, readJson } from "./api";

// ---------------------------------------------------------------------------
// Types (contract with the Python backend, docs/api.md)

/** GET /api/setup/status: 200 while pending, 410 once done. */
export type SetupStatus = { needs_setup: boolean };

export type SignInProviderName = "microsoft" | "google";
export const SIGN_IN_PROVIDERS: readonly SignInProviderName[] = ["microsoft", "google"];

export type SignInProviderSettings = {
  label: string;
  configured: boolean;
  source: "app" | "environment" | null;
  client_id: string | null;
  secret_last4: string | null;
  tenant: string | null;
  redirect_uri: string;
};

export type FastProviderName = "openai" | "anthropic" | "mistral";

export type AdminModel = {
  name: string;
  litellm_model: string;
  external: boolean;
  max_level: number;
  max_level_name: string;
  provider: string;
  api_key_ref: string | null;
  key_last4: string | null;
};

/** GET /api/admin/settings (every PUT answers with the same shape). */
export type AdminSettings = {
  setup_complete: boolean;
  levels: string[];
  domains: Record<string, string>;
  default_clearance: string;
  budgets: { per_user_monthly_usd: number; global_monthly_usd: number };
  models: AdminModel[];
  private_model: boolean;
  fast: { provider: FastProviderName; model: string; key_last4: string | null } | null;
  fast_providers: { name: FastProviderName; label: string; default_model: string }[];
  sign_in: {
    auth_mode: string;
    public_url: string | null;
    providers: Record<SignInProviderName, SignInProviderSettings>;
  };
  secrets_storable: boolean;
};

export type ModelsRequest = {
  private: boolean;
  fast: { provider: FastProviderName; model?: string | null; api_key?: string | null } | null;
};

export type KeyTestResult = { ok: boolean; detail: string };

// ---------------------------------------------------------------------------
// Browser calls (same origin; the rewrites forward /api/* to the backend)

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

async function call<T>(
  fetchImpl: FetchLike,
  path: string,
  method: string,
  body?: unknown,
): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(path, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, null);
  }
  return readJson<T>(res);
}

/** POST /api/setup. On success the browser is signed in as the new admin. */
export function claimSetup(
  input: { code: string; adminEmail: string },
  fetchImpl: FetchLike = fetch,
): Promise<{ admin_email: string; user_id: number }> {
  return call(fetchImpl, "/api/setup", "POST", {
    code: input.code.trim(),
    admin_email: input.adminEmail.trim(),
  });
}

export function loadAdminSettings(fetchImpl: FetchLike = fetch): Promise<AdminSettings> {
  return call(fetchImpl, "/api/admin/settings", "GET");
}

export function saveDomains(
  domains: Record<string, string>,
  fetchImpl: FetchLike = fetch,
): Promise<AdminSettings> {
  return call(fetchImpl, "/api/admin/settings/domains", "PUT", { domains });
}

export function saveBudgets(
  budgets: { per_user_monthly_usd: number; global_monthly_usd: number },
  fetchImpl: FetchLike = fetch,
): Promise<AdminSettings> {
  return call(fetchImpl, "/api/admin/settings/budgets", "PUT", budgets);
}

export function saveSignIn(
  provider: SignInProviderName,
  input: { clientId: string; clientSecret?: string; tenant?: string },
  fetchImpl: FetchLike = fetch,
): Promise<AdminSettings> {
  const body: Record<string, string> = { client_id: input.clientId.trim() };
  // An empty secret field means "keep the stored one": leave it out.
  if (input.clientSecret && input.clientSecret.trim()) body.client_secret = input.clientSecret.trim();
  if (provider === "microsoft" && input.tenant && input.tenant.trim()) body.tenant = input.tenant.trim();
  return call(fetchImpl, `/api/admin/settings/sign-in/${provider}`, "PUT", body);
}

export function removeSignIn(
  provider: SignInProviderName,
  fetchImpl: FetchLike = fetch,
): Promise<AdminSettings> {
  return call(fetchImpl, `/api/admin/settings/sign-in/${provider}`, "DELETE");
}

export function saveModels(request: ModelsRequest, fetchImpl: FetchLike = fetch): Promise<AdminSettings> {
  return call(fetchImpl, "/api/admin/settings/models", "PUT", modelsBody(request));
}

export function testKey(
  input: { provider: FastProviderName; apiKey?: string; model?: string },
  fetchImpl: FetchLike = fetch,
): Promise<KeyTestResult> {
  const body: Record<string, string> = { provider: input.provider };
  if (input.apiKey && input.apiKey.trim()) body.api_key = input.apiKey.trim();
  if (input.model && input.model.trim()) body.model = input.model.trim();
  return call(fetchImpl, "/api/admin/settings/models/test", "POST", body);
}

// ---------------------------------------------------------------------------
// Pure helpers

/** The wizard's steps, in order. Step 1 claims setup; 2-4 use the settings API. */
export const WIZARD_STEPS = ["code", "signin", "domains", "model"] as const;
export type WizardStep = (typeof WIZARD_STEPS)[number];

/** `?step=` from the URL, for the return from "Test sign-in". Unknown → null. */
export function parseStep(value: unknown): WizardStep | null {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" && (WIZARD_STEPS as readonly string[]).includes(raw)
    ? (raw as WizardStep)
    : null;
}

export function nextStep(step: WizardStep): WizardStep | null {
  const i = WIZARD_STEPS.indexOf(step);
  return i >= 0 && i < WIZARD_STEPS.length - 1 ? WIZARD_STEPS[i + 1] : null;
}

export function previousStep(step: WizardStep): WizardStep | null {
  const i = WIZARD_STEPS.indexOf(step);
  return i > 0 ? WIZARD_STEPS[i - 1] : null;
}

/**
 * Where the wizard starts. Before setup: the code. After setup, an admin
 * resumes at `requested` (never back at the spent code); anyone else sees
 * "already set up" (null).
 */
export function initialStep(
  needsSetup: boolean,
  isAdmin: boolean,
  requested: WizardStep | null,
): WizardStep | null {
  if (needsSetup) return "code";
  if (!isAdmin) return null;
  return requested && requested !== "code" ? requested : "signin";
}

/**
 * "Test sign-in": the backend's provider login, coming back to the wizard's
 * next step. A full navigation (the backend answers with a redirect).
 */
export function testSigninHref(provider: SignInProviderName, returnTo = "/setup?step=domains"): string {
  return `/login/${provider}?next=${encodeURIComponent(returnTo)}`;
}

const DOMAIN_RE = /^(?=.{3,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;

export type DomainRow = { domain: string; level: string };

export type DomainCheck =
  | { ok: true; domains: Record<string, string> }
  | { ok: false; error: { kind: "bad"; domain: string } | { kind: "duplicate"; domain: string } };

/** Normalise a domain as the backend does: trim, lower case, no leading "@". */
export function normalizeDomain(raw: string): string {
  return raw.trim().toLowerCase().replace(/^@+/, "");
}

/** Rows from the form → the PUT body. Empty rows are skipped. */
export function domainsFromRows(rows: DomainRow[], levels: string[]): DomainCheck {
  const domains: Record<string, string> = {};
  for (const row of rows) {
    const domain = normalizeDomain(row.domain);
    if (!domain) continue;
    if (!DOMAIN_RE.test(domain) || !levels.includes(row.level)) {
      return { ok: false, error: { kind: "bad", domain: row.domain.trim() } };
    }
    if (domain in domains) return { ok: false, error: { kind: "duplicate", domain } };
    domains[domain] = row.level;
  }
  return { ok: true, domains };
}

export function rowsFromDomains(domains: Record<string, string>): DomainRow[] {
  return Object.entries(domains).map(([domain, level]) => ({ domain, level }));
}

/** The models PUT body; a blank key or model is left out (the backend keeps the stored key). */
export function modelsBody(request: ModelsRequest): ModelsRequest {
  if (!request.fast) return { private: request.private, fast: null };
  const fast: NonNullable<ModelsRequest["fast"]> = { provider: request.fast.provider };
  const key = request.fast.api_key?.trim();
  const model = request.fast.model?.trim();
  if (key) fast.api_key = key;
  if (model) fast.model = model;
  return { private: request.private, fast };
}

/** What a stored secret looks like on screen: dots and its last 4 characters. */
export function maskedSecret(last4: string | null | undefined): string {
  return last4 ? `••••${last4}` : "••••";
}

/** The provider label for a withheld log row ("OpenAI"), or null. */
export function withheldProvider(entry: { status: string; withheld?: { provider: string } | null }): string | null {
  return entry.status === "withheld" && entry.withheld ? entry.withheld.provider : null;
}
