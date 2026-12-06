import Link from "next/link";
import { Suspense } from "react";

import { DeleteDocumentButton } from "@/components/DeleteDocumentButton";
import { LevelBadge } from "@/components/LevelBadge";
import { UploadForm } from "@/components/UploadForm";
import { formatDate } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import { getCopy, pageMetadata } from "@/lib/locale";
import { getLevels, getSampleStatus, listDocuments, requireMe } from "@/lib/server-api";

import { SampleCard } from "../leak-test/_components/SampleCard";

export const generateMetadata = pageMetadata((t) => t.documents.title);

const PATH = "/documents";

export default function DocumentsPage() {
  return (
    <Suspense fallback={null}>
      <DocumentsBody />
    </Suspense>
  );
}

async function DocumentsBody() {
  const t = await getCopy();
  return (
    <section aria-labelledby="documents-title" className="flex flex-col gap-6">
      <header>
        <h1 id="documents-title" className="text-2xl font-semibold tracking-tight">
          {t.documents.title}
        </h1>
        <p className="mt-1 text-sm text-muted">{t.documents.intro}</p>
      </header>
      <Suspense fallback={<p className="text-sm text-muted">{t.loading}</p>}>
        <DocumentsLoader t={t} />
      </Suspense>
    </section>
  );
}

async function DocumentsLoader({ t }: { t: Copy }) {
  const me = await requireMe(PATH);
  const [documents, levels, sample] = await Promise.all([
    listDocuments(PATH),
    // Only admins can upload, so only they need the level picker.
    me.is_admin ? getLevels(PATH) : Promise.resolve(null),
    // The sample card is for admins: offered while there are no documents, kept while loaded.
    me.is_admin ? getSampleStatus(PATH).catch(() => null) : Promise.resolve(null),
  ]);
  const showSample = sample !== null && (documents.length === 0 || sample.loaded > 0);

  return (
    <>
      {showSample ? <SampleCard status={sample} /> : null}
      {me.is_admin && !showSample ? (
        <p className="text-sm">
          <Link href="/leak-test" className="text-accent underline-offset-2 hover:underline">
            {t.sample.leakTestLink}
          </Link>
        </p>
      ) : null}
      {me.is_admin && levels ? <UploadForm levels={levels.upload_levels} /> : null}

      {documents.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted">
          {t.documents.empty}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t.documents.title}</caption>
            <thead className="border-b border-border text-xs uppercase tracking-wide text-muted">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.documents.colTitle}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t.documents.colLevel}
                </th>
                <th scope="col" className="hidden px-4 py-2 font-medium md:table-cell">
                  {t.documents.colFile}
                </th>
                <th scope="col" className="hidden px-4 py-2 text-right font-medium sm:table-cell">
                  {t.documents.colChunks}
                </th>
                <th scope="col" className="hidden px-4 py-2 font-medium lg:table-cell">
                  {t.documents.colAdded}
                </th>
                {me.is_admin ? (
                  <th scope="col" className="px-4 py-2 font-medium">
                    <span className="sr-only">{t.documents.colActions}</span>
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {documents.map((doc) => (
                <tr key={doc.id}>
                  <th scope="row" className="px-4 py-3 font-medium">
                    <Link href={`/documents/${doc.id}`} className="text-accent underline-offset-2 hover:underline">
                      {doc.title || doc.filename}
                    </Link>
                  </th>
                  <td className="px-4 py-3">
                    <LevelBadge level={doc.level} name={doc.level_name} />
                  </td>
                  <td className="hidden px-4 py-3 text-muted md:table-cell">{doc.filename}</td>
                  <td className="hidden px-4 py-3 text-right tabular-nums text-muted sm:table-cell">
                    {doc.chunks ?? "–"}
                  </td>
                  <td className="hidden px-4 py-3 text-muted lg:table-cell">{formatDate(doc.created_at)}</td>
                  {me.is_admin ? (
                    <td className="px-4 py-3 text-right">
                      <DeleteDocumentButton id={doc.id} title={doc.title || doc.filename} />
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
