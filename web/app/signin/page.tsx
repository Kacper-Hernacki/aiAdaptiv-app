import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { DevSigninForm } from "@/components/DevSigninForm";
import { t } from "@/lib/copy";
import { providerLoginPath, safeNext } from "@/lib/next-param";
import { getSigninState } from "@/lib/server-api";

export const metadata: Metadata = { title: t.signin.title };

export default function SigninPage({ searchParams }: PageProps<"/signin">) {
  return (
    <main id="main" tabIndex={-1} className="flex flex-1 items-center justify-center px-4 py-12">
      <section aria-labelledby="signin-title" className="card w-full max-w-sm">
        <p className="text-sm font-semibold tracking-tight text-muted">{t.appName}</p>
        <h1 id="signin-title" className="mt-1 text-2xl font-semibold tracking-tight">
          {t.signin.title}
        </h1>
        <p className="mt-2 text-sm text-muted">{t.signin.intro}</p>
        <Suspense fallback={<p className="mt-6 text-sm text-muted">{t.loading}</p>}>
          <SigninOptions searchParams={searchParams} />
        </Suspense>
      </section>
    </main>
  );
}

async function SigninOptions({ searchParams }: { searchParams: PageProps<"/signin">["searchParams"] }) {
  const next = safeNext((await searchParams).next);
  const { me, info } = await getSigninState();
  if (me) redirect(next);

  // The backend did not say which providers exist: hand over to its own page.
  if (!info) {
    return (
      <div className="mt-6 flex flex-col gap-3">
        <a href={`/login?next=${encodeURIComponent(next)}`} className="btn btn-primary w-full">
          {t.signin.fallback}
        </a>
      </div>
    );
  }

  const dev = info.auth_mode === "dev";
  return (
    <div className="mt-6 flex flex-col gap-6">
      {info.providers.length ? (
        <ul className="flex flex-col gap-2">
          {info.providers.map((p) => (
            <li key={p.name}>
              {/* Plain <a>: the backend starts the OIDC redirect. */}
              <a href={providerLoginPath(p.name, next)} className="btn btn-secondary w-full">
                {t.signin.continueWith(p.label)}
              </a>
            </li>
          ))}
        </ul>
      ) : dev ? null : (
        <Alert tone="error">{t.signin.noProviders}</Alert>
      )}
      {dev ? <DevSigninForm next={next} /> : null}
    </div>
  );
}
