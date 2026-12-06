import type { ReactNode } from "react";

/**
 * Inline status message. `error` is announced assertively (role="alert"),
 * `success`/`info` politely (role="status").
 */
export function Alert({
  tone = "info",
  children,
}: {
  tone?: "error" | "success" | "info";
  children: ReactNode;
}) {
  const styles = {
    error: "border-danger bg-danger-soft text-danger",
    success: "border-success bg-success-soft text-success",
    info: "border-border bg-surface text-foreground",
  }[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={`rounded-xl border px-3.5 py-2.5 text-sm ${styles}`}>
      {children}
    </div>
  );
}
