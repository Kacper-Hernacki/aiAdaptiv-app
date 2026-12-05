"use client";

import { useId, useState, type FormEvent } from "react";

import { t } from "@/lib/copy";
import { safeNext } from "@/lib/next-param";

import { Alert } from "./Alert";

/**
 * Email-only sign-in for `auth_mode: dev`. Posts to the backend's
 * /login/dev; a redirect answer means the session cookie is set. Without
 * JavaScript the form posts normally.
 */
export function DevSigninForm({ next }: { next: string }) {
  const id = useId();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    if (!email.includes("@")) {
      setError(t.signin.invalidEmail);
      return;
    }
    setPending(true);
    setError(null);
    const body = new URLSearchParams();
    body.set("email", email);
    body.set("name", String(form.get("name") ?? "").trim());
    body.set("next", next);
    try {
      const res = await fetch("/login/dev", {
        method: "POST",
        body,
        credentials: "same-origin",
        redirect: "manual",
      });
      // Success is a 303; with redirect: "manual" it surfaces as opaqueredirect.
      if (res.type === "opaqueredirect" || res.ok || (res.status >= 300 && res.status < 400)) {
        window.location.assign(safeNext(next));
        return;
      }
      setError(res.status === 400 ? t.signin.invalidEmail : t.signin.failed);
    } catch {
      setError(t.errors.network);
    }
    setPending(false);
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="flex flex-col gap-3 border-t border-border pt-5">
      <h2 id={`${id}-heading`} className="text-sm font-semibold">
        {t.signin.devHeading}
      </h2>
      <p className="text-xs text-muted">{t.signin.devNote}</p>
      <form action="/login/dev" method="post" onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
        <input type="hidden" name="next" value={next} />
        <div>
          <label htmlFor={`${id}-email`} className="label">
            {t.signin.email}
          </label>
          <input
            id={`${id}-email`}
            name="email"
            type="email"
            autoComplete="email"
            required
            className="field"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-error` : undefined}
          />
        </div>
        <div>
          <label htmlFor={`${id}-name`} className="label">
            {t.signin.name}
          </label>
          <input id={`${id}-name`} name="name" type="text" autoComplete="name" className="field" />
        </div>
        {error ? (
          <div id={`${id}-error`}>
            <Alert tone="error">{error}</Alert>
          </div>
        ) : null}
        <button type="submit" className="btn btn-primary" disabled={pending}>
          {pending ? t.signin.submitting : t.signin.submit}
        </button>
      </form>
    </section>
  );
}
