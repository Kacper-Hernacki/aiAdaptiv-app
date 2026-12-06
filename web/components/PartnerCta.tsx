import { getCopy } from "@/lib/locale";
import { partnerUrl, shouldShowPartnerCta } from "@/lib/partner";
import { getMeOrNull } from "@/lib/server-api";

import { PartnerCtaBanner } from "./PartnerCtaBanner";

/**
 * Design-partner banner for admins (PLAN.md step 15). Non-admins get nothing
 * rendered at all; the dismissal is remembered in the admin's browser.
 * Render inside <Suspense> (it reads the session).
 */
export async function PartnerCta() {
  const me = await getMeOrNull().catch(() => null);
  // Admin check here; the dismissal is checked in the browser.
  if (!shouldShowPartnerCta(me, false)) return null;
  const t = await getCopy();
  return <PartnerCtaBanner href={partnerUrl()} copy={t.partner} />;
}
