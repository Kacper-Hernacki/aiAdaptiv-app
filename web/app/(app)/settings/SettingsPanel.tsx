"use client";

import { useState } from "react";

import { BudgetsForm, DomainsForm, ModelsForm, SignInForm } from "@/components/SettingsForms";
import type { AdminSettings } from "@/lib/setup";

const PATH = "/settings";

/** The settings sections; each save returns the new settings for all of them. */
export function SettingsPanel({ initial }: { initial: AdminSettings }) {
  const [settings, setSettings] = useState(initial);
  return (
    <div className="flex flex-col gap-6">
      <SignInForm settings={settings} onSaved={setSettings} returnTo={PATH} testReturnTo={PATH} />
      <DomainsForm settings={settings} onSaved={setSettings} returnTo={PATH} />
      <BudgetsForm settings={settings} onSaved={setSettings} returnTo={PATH} />
      <ModelsForm settings={settings} onSaved={setSettings} returnTo={PATH} />
    </div>
  );
}
