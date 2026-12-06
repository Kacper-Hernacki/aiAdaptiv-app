"use client";

import { useState, type FormEvent } from "react";

import { useCopy } from "./LocaleProvider";


/**
 * POSTs to the backend /logout (which clears the session cookie), then goes to
 * /signin. Without JavaScript the form posts normally and the backend redirects.
 */
export function SignOutButton() {
  const t = useCopy();
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    try {
      await fetch("/logout", { method: "POST", credentials: "same-origin", redirect: "manual" });
    } finally {
      // A full page load on purpose: it drops the client router cache, which
      // still holds the previous user's pages.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/signin");
    }
  }

  return (
    <form action="/logout" method="post" onSubmit={onSubmit}>
      <button type="submit" className="btn btn-secondary" disabled={pending}>
        {pending ? t.header.signingOut : t.header.signOut}
      </button>
    </form>
  );
}
