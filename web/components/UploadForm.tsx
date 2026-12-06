"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent } from "react";

import { ApiError, errorMessage, uploadDocument } from "@/lib/api";
import { signinPath } from "@/lib/next-param";

import { Alert } from "./Alert";
import { useCopy } from "./LocaleProvider";

/**
 * Admin upload. `levels` is the backend's `upload_levels` (levels at or below
 * the admin's clearance); the backend re-checks it on every upload.
 */
export function UploadForm({ levels }: { levels: string[] }) {
  const t = useCopy();
  const router = useRouter();
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<{ tone: "error" | "success"; text: string } | null>(null);

  if (levels.length === 0) return null;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const file = data.get("file");
    if (!(file instanceof File) || file.size === 0) {
      setStatus({ tone: "error", text: t.documents.chooseFile });
      return;
    }
    setPending(true);
    setStatus(null);
    try {
      const doc = await uploadDocument({
        file,
        title: String(data.get("title") ?? "").trim(),
        level: String(data.get("level") ?? ""),
      });
      setStatus({ tone: "success", text: t.documents.uploaded(doc.title || doc.filename) });
      formRef.current?.reset();
      router.refresh();
    } catch (error) {
      if (error instanceof ApiError && error.kind === "unauthorized") {
        window.location.assign(signinPath("/documents"));
        return;
      }
      setStatus({ tone: "error", text: errorMessage(error, t) });
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-labelledby={`${id}-heading`} className="card">
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {t.documents.uploadHeading}
      </h2>
      <form ref={formRef} onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label htmlFor={`${id}-file`} className="label">
            {t.documents.uploadFile}
          </label>
          <input id={`${id}-file`} name="file" type="file" required className="field" />
        </div>
        <div>
          <label htmlFor={`${id}-title`} className="label">
            {t.documents.uploadTitle}
          </label>
          <input id={`${id}-title`} name="title" type="text" maxLength={300} className="field" />
        </div>
        <div>
          <label htmlFor={`${id}-level`} className="label">
            {t.documents.uploadLevel}
          </label>
          <select
            id={`${id}-level`}
            name="level"
            required
            defaultValue={levels[0]}
            aria-describedby={`${id}-level-hint`}
            className="field"
          >
            {levels.map((level) => (
              <option key={level} value={level}>
                {level}
              </option>
            ))}
          </select>
          <p id={`${id}-level-hint`} className="mt-1 text-xs text-muted">
            {t.documents.uploadLevelHint}
          </p>
        </div>
        <div className="flex flex-col gap-3 sm:col-span-2 sm:flex-row sm:items-center">
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? t.documents.uploading : t.documents.uploadSubmit}
          </button>
          {status ? <Alert tone={status.tone}>{status.text}</Alert> : null}
        </div>
      </form>
    </section>
  );
}
