import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import { t } from "@/lib/copy";
import { getMeOrNull, getSetupStatus } from "@/lib/server-api";
import { initialStep, parseStep } from "@/lib/setup";

import { SetupWizard } from "./SetupWizard";

export const metadata: Metadata = { title: t.setup.title };

/**
 * First-run wizard. Step 1 claims the installation with the setup code (the
 * backend signs the claimant in as the first admin); steps 2-4 use the admin
 * settings API. After setup, only an admin can come back here (for example
 * from "Test sign-in" with ?step=domains); everyone else is told it is done.
 */
export default function SetupPage({ searchParams }: PageProps<"/setup">) {
  return (
    <main id="main" tabIndex={-1} className="flex flex-1 justify-center px-4 py-10">
      <section aria-labelledby="setup-title" className="flex w-full max-w-2xl flex-col gap-6">
        <header>
          <p className="text-sm font-semibold tracking-tight text-muted">{t.appName}</p>
          <h1 id="setup-title" className="mt-1 text-2xl font-semibold tracking-tight">
            {t.setup.title}
          </h1>
          <p className="mt-2 text-sm text-muted">{t.setup.intro}</p>
        </header>
        <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
          <SetupLoader searchParams={searchParams} />
        </Suspense>
      </section>
    </main>
  );
}

async function SetupLoader({ searchParams }: { searchParams: PageProps<"/setup">["searchParams"] }) {
  const requested = parseStep((await searchParams).step);
  const [status, me] = await Promise.all([getSetupStatus(), getMeOrNull().catch(() => null)]);
  if (!status) return <Alert tone="error">{t.errors.backendDown}</Alert>;

  const start = initialStep(status.needs_setup, Boolean(me?.is_admin), requested);
  if (!start) {
    return (
      <div className="card flex flex-col gap-3">
        <p className="font-medium">{t.setup.alreadyDone}</p>
        <p className="text-sm text-muted">{t.setup.alreadyDoneSignIn}</p>
        <div className="flex flex-wrap gap-2">
          {me ? (
            <Link href="/" className="btn btn-secondary">
              {t.setup.goAsk}
            </Link>
          ) : (
            <Link href="/signin?next=%2Fsettings" className="btn btn-primary">
              {t.setup.toSignin}
            </Link>
          )}
        </div>
      </div>
    );
  }
  return <SetupWizard initialStep={start} />;
}
