import { redirect } from "next/navigation";
import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { DevSigninForm } from "@/components/DevSigninForm";
import { LanguageSwitch } from "@/components/LanguageSwitch";
import type { Copy } from "@/lib/copy";
import { getCopy, pageMetadata } from "@/lib/locale";
import { providerLoginHref, safeNext } from "@/lib/next-param";
import { getSetupStatus, getSigninState } from "@/lib/server-api";

export const generateMetadata = pageMetadata((t) => t.signin.title);

export default function SigninPage({ searchParams }: PageProps<"/signin">) {
  return (
    <main id="main" tabIndex={-1} className="flex flex-1 items-center justify-center px-4 py-12">
      <Suspense fallback={null}>
        <SigninBody searchParams={searchParams} />
      </Suspense>
    </main>
  );
}

async function SigninBody({ searchParams }: { searchParams: PageProps<"/signin">["searchParams"] }) {
  const t = await getCopy();
  return (
    <section aria-labelledby="signin-title" className="card w-full max-w-sm">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm font-semibold tracking-tight text-muted">{t.appName}</p>
        <LanguageSwitch />
      </div>
      <h1 id="signin-title" className="mt-1 text-2xl font-semibold tracking-tight">
        {t.signin.title}
      </h1>
      <p className="mt-2 text-sm text-muted">{t.signin.intro}</p>
      <Suspense fallback={<p className="mt-6 text-sm text-muted">{t.loading}</p>}>
        <SigninOptions searchParams={searchParams} t={t} />
      </Suspense>
    </section>
  );
}

async function SigninOptions({ searchParams, t }: { searchParams: PageProps<"/signin">["searchParams"]; t: Copy }) {
  const next = safeNext((await searchParams).next);
  const [{ me, providers: options }, setup] = await Promise.all([getSigninState(), getSetupStatus()]);
  if (me) redirect(next);

  // A new installation: point at the wizard (the setup code makes the first admin).
  const firstRun = setup?.needs_setup ? (
    <Alert tone="info">
      {t.signin.firstRun}{" "}
      <a href="/setup" className="font-medium underline">
        {t.signin.firstRunLink}
      </a>
    </Alert>
  ) : null;

  // /api/auth/providers could not be read: hand over to the backend's own page.
  if (!options) {
    return (
      <div className="mt-6 flex flex-col gap-3">
        <Alert tone="error">{t.errors.backendDown}</Alert>
        <a href={`/login?next=${encodeURIComponent(next)}`} className="btn btn-primary w-full">
          {t.signin.fallback}
        </a>
      </div>
    );
  }

  const links = options.providers
    .map((p) => ({ ...p, href: providerLoginHref(p.login_url, next) }))
    .filter((p): p is typeof p & { href: string } => p.href !== null);

  return (
    <div className="mt-6 flex flex-col gap-6">
      {firstRun}
      {links.length ? (
        <ul className="flex flex-col gap-2">
          {links.map((p) => (
            <li key={p.name}>
              {/* Plain <a>: a full navigation, the backend starts the OIDC redirect. */}
              <a href={p.href} className="btn btn-secondary w-full">
                {t.signin.continueWith(p.label)}
              </a>
            </li>
          ))}
        </ul>
      ) : options.dev_login ? null : (
        <Alert tone="error">{t.signin.noProviders}</Alert>
      )}
      {options.dev_login ? <DevSigninForm next={next} t={t} /> : null}
    </div>
  );
}
