"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ApiError, deleteDocument, errorMessage } from "@/lib/api";
import { signinPath } from "@/lib/next-param";

import { useCopy } from "./LocaleProvider";

/** Two-step delete: "Delete" reveals an inline confirmation. */
export function DeleteDocumentButton({
  id,
  title,
  redirectTo,
}: {
  id: number;
  title: string;
  /** Where to go after deleting; refreshes the current page when omitted. */
  redirectTo?: string;
}) {
  const t = useCopy();
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (confirming) cancelRef.current?.focus();
  }, [confirming]);

  async function onConfirm() {
    setPending(true);
    setError(null);
    try {
      await deleteDocument(id);
      if (redirectTo) router.push(redirectTo);
      else router.refresh();
      setConfirming(false);
    } catch (err) {
      if (err instanceof ApiError && err.kind === "unauthorized") {
        window.location.assign(signinPath(window.location.pathname));
        return;
      }
      setError(errorMessage(err, t));
    } finally {
      setPending(false);
    }
  }

  if (!confirming) {
    return (
      <button
        type="button"
        className="btn btn-danger"
        onClick={() => setConfirming(true)}
        aria-label={`${t.documents.delete}: ${title}`}
      >
        {t.documents.delete}
      </button>
    );
  }

  return (
    <div role="group" aria-label={t.documents.deleteConfirm(title)} className="inline-flex flex-col items-end gap-2">
      <p className="text-left text-sm">{t.documents.deleteConfirm(title)}</p>
      <div className="flex gap-2">
        <button
          ref={cancelRef}
          type="button"
          className="btn btn-secondary"
          onClick={() => setConfirming(false)}
          disabled={pending}
        >
          {t.documents.cancel}
        </button>
        <button type="button" className="btn btn-danger" onClick={onConfirm} disabled={pending}>
          {pending ? t.documents.deleting : t.documents.confirmDelete}
        </button>
      </div>
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
