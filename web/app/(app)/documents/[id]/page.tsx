import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DeleteDocumentButton } from "@/components/DeleteDocumentButton";
import { LevelBadge } from "@/components/LevelBadge";
import { formatDate } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import { getCopy, pageMetadata } from "@/lib/locale";
import { getDocument, requireMe } from "@/lib/server-api";

export const generateMetadata = pageMetadata((t) => t.documents.title);

export default function DocumentPage({ params }: PageProps<"/documents/[id]">) {
  return (
    <Suspense fallback={null}>
      <DocumentBody params={params} />
    </Suspense>
  );
}

async function DocumentBody({ params }: { params: Promise<{ id: string }> }) {
  const t = await getCopy();
  return (
    <article className="flex flex-col gap-6">
      <p className="text-sm">
        <Link href="/documents" className="text-accent underline-offset-2 hover:underline">
          ← {t.documents.back}
        </Link>
      </p>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <DocumentLoader params={params} t={t} />
      </Suspense>
    </article>
  );
}

async function DocumentLoader({ params, t }: { params: Promise<{ id: string }>; t: Copy }) {
  const { id: raw } = await params;
  const id = Number(raw);
  if (!/^\d+$/.test(raw) || !Number.isSafeInteger(id)) notFound();
  const path = `/documents/${id}`;
  const me = await requireMe(path);
  const doc = await getDocument(id, path);
  const title = doc.title || doc.filename;

  return (
    <>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted">
            <LevelBadge level={doc.level} name={doc.level_name} />
            <span>{doc.filename}</span>
            <span aria-hidden="true">·</span>
            <time dateTime={doc.created_at ?? undefined}>{formatDate(doc.created_at)}</time>
          </p>
        </div>
        {me.is_admin ? <DeleteDocumentButton id={doc.id} title={title} redirectTo="/documents" /> : null}
      </header>

      <section aria-labelledby="content-heading" className="card">
        <h2 id="content-heading" className="text-sm font-semibold uppercase tracking-wide text-muted">
          {t.documents.content}
        </h2>
        {doc.chunk_texts.length ? (
          <div className="mt-3 flex flex-col gap-4">
            {doc.chunk_texts.map((text, i) => (
              <p key={i} className="whitespace-pre-wrap leading-relaxed">
                {text}
              </p>
            ))}
          </div>
        ) : (
          <p className="mt-3 text-sm text-muted">{t.documents.noContent}</p>
        )}
      </section>
    </>
  );
}
