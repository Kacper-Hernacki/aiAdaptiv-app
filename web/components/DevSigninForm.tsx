import type { Copy } from "@/lib/copy";
import { safeNext } from "@/lib/next-param";

/**
 * Email-only sign-in, shown when the backend reports `dev_login`. A plain form
 * post to the backend's /login/dev; it signs in and answers 303 to `next`
 * (a bad email gets the backend's own login page with the error).
 */
export function DevSigninForm({ next, t }: { next: string; t: Copy }) {
  const id = "dev-signin";
  return (
    <section aria-labelledby={`${id}-heading`} className="flex flex-col gap-3 border-t border-border pt-5">
      <h2 id={`${id}-heading`} className="text-sm font-semibold">
        {t.signin.devHeading}
      </h2>
      <p className="text-xs text-muted">{t.signin.devNote}</p>
      <form action="/login/dev" method="post" className="flex flex-col gap-3">
        <input type="hidden" name="next" value={safeNext(next)} />
        <div>
          <label htmlFor={`${id}-email`} className="label">
            {t.signin.email}
          </label>
          <input id={`${id}-email`} name="email" type="email" autoComplete="email" required className="field" />
        </div>
        <div>
          <label htmlFor={`${id}-name`} className="label">
            {t.signin.name}
          </label>
          <input id={`${id}-name`} name="name" type="text" autoComplete="name" className="field" />
        </div>
        <button type="submit" className="btn btn-primary">
          {t.signin.submit}
        </button>
      </form>
    </section>
  );
}
