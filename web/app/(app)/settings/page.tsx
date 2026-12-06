import { Suspense } from "react";

import { Alert } from "@/components/Alert";
import type { Copy } from "@/lib/copy";
import { getCopy, pageMetadata } from "@/lib/locale";
import { getAdminSettings, requireMe } from "@/lib/server-api";

import { SettingsPanel } from "./SettingsPanel";

export const generateMetadata = pageMetadata((t) => t.settings.title);

const PATH = "/settings";

/** Admin settings: sign-in, company domains, budgets and models. */
export default function SettingsPage() {
  return (
    <Suspense fallback={null}>
      <SettingsBody />
    </Suspense>
  );
}

async function SettingsBody() {
  const t = await getCopy();
  return (
    <section aria-labelledby="settings-title" className="flex flex-col gap-6">
      <header>
        <h1 id="settings-title" className="text-2xl font-semibold tracking-tight">
          {t.settings.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.settings.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <SettingsLoader t={t} />
      </Suspense>
    </section>
  );
}

async function SettingsLoader({ t }: { t: Copy }) {
  const me = await requireMe(PATH);
  // Hiding only; the backend answers 403 to non-admins regardless.
  if (!me.is_admin) return <Alert tone="error">{t.settings.adminOnly}</Alert>;
  const settings = await getAdminSettings(PATH);
  return <SettingsPanel initial={settings} />;
}
