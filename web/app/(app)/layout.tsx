import { Suspense } from "react";

import { Header } from "@/components/Header";
import { PartnerCta } from "@/components/PartnerCta";

/** The signed-in app: the demo's sidebar on the left, the page on the canvas. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-dvh flex-1">
      <Header />
      <main id="main" tabIndex={-1} className="flex min-w-0 flex-1 flex-col">
        <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-4 py-6 sm:px-8 sm:py-8">
          <Suspense fallback={null}>
            <PartnerCta />
          </Suspense>
          {children}
        </div>
      </main>
    </div>
  );
}
