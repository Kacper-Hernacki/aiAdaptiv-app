import { Suspense } from "react";

import { Header } from "@/components/Header";
import { PartnerCta } from "@/components/PartnerCta";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <>
      <Header />
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <Suspense fallback={null}>
          <PartnerCta />
        </Suspense>
        {children}
      </main>
    </>
  );
}
