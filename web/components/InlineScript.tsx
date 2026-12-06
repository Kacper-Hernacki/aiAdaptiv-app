"use client";

/**
 * A script that runs while the HTML is parsed (before first paint) on a full
 * page load. The type flips to text/plain in the browser so React neither
 * warns about nor re-runs it (see the Next.js guide "Preventing flash before
 * hydration").
 */
export function InlineScript({ html }: { html: string }) {
  return (
    <script
      type={typeof window === "undefined" ? "text/javascript" : "text/plain"}
      suppressHydrationWarning
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
