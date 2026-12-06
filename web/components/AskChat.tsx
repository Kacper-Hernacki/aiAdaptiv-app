"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { ApiError, ask, errorMessage, formatCost, type AskResponse, type ModelInfo } from "@/lib/api";
import { signinPath } from "@/lib/next-param";

import { Alert } from "./Alert";
import { LevelBadge } from "./LevelBadge";
import { useCopy } from "./LocaleProvider";

type Turn = {
  id: number;
  question: string;
  model: string;
  answer?: AskResponse;
  error?: string;
};

const MAX_QUESTION = 4000;

export function AskChat({ models }: { models: ModelInfo[] }) {
  const t = useCopy();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  // The backend marks one model as the default; start with it selected.
  const [model, setModel] = useState(() => (models.find((m) => m.default) ?? models[0])?.name ?? "");
  const [pending, setPending] = useState(false);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);
  const formId = useId();

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" });
  }, [turns]);

  async function submit() {
    const text = question.trim();
    if (!text || pending) return;
    const id = nextId.current++;
    setTurns((prev) => [...prev, { id, question: text, model }]);
    setQuestion("");
    setPending(true);
    try {
      const answer = await ask({ question: text, model: model || null });
      setTurns((prev) => prev.map((turn) => (turn.id === id ? { ...turn, answer } : turn)));
    } catch (error) {
      if (error instanceof ApiError && error.kind === "unauthorized") {
        window.location.assign(signinPath("/"));
        return;
      }
      setTurns((prev) => prev.map((turn) => (turn.id === id ? { ...turn, error: errorMessage(error, t) } : turn)));
    } finally {
      setPending(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submit();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <section aria-label={t.ask.conversation} aria-live="polite" aria-busy={pending} className="flex flex-col gap-4">
        {turns.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted">
            {t.ask.empty}
          </p>
        ) : (
          <ol className="flex flex-col gap-6">
            {turns.map((turn) => (
              <li key={turn.id} className="flex flex-col gap-3">
                <div className="self-end rounded-lg bg-accent px-4 py-2 text-accent-foreground sm:max-w-[80%]">
                  <p className="sr-only">{t.ask.you}:</p>
                  <p className="whitespace-pre-wrap">{turn.question}</p>
                </div>
                {turn.answer ? (
                  <AnswerCard answer={turn.answer} />
                ) : turn.error ? (
                  <Alert tone="error">{turn.error}</Alert>
                ) : (
                  <p className="text-sm text-muted">{t.ask.submitting}</p>
                )}
              </li>
            ))}
          </ol>
        )}
        <div ref={endRef} />
      </section>

      <form id={formId} onSubmit={onSubmit} className="card flex flex-col gap-3">
        <div>
          <label htmlFor={`${formId}-q`} className="label">
            {t.ask.question}
          </label>
          <textarea
            id={`${formId}-q`}
            name="question"
            required
            rows={3}
            maxLength={MAX_QUESTION}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t.ask.placeholder}
            aria-describedby={`${formId}-hint`}
            className="field resize-y"
          />
          <p id={`${formId}-hint`} className="mt-1 text-xs text-muted">
            {t.ask.hint}
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-48 flex-1 sm:flex-none">
            <label htmlFor={`${formId}-m`} className="label">
              {t.ask.model}
            </label>
            <select
              id={`${formId}-m`}
              name="model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className="field"
            >
              {models.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.name} ({[m.default ? t.ask.defaultModel : null, m.external ? t.ask.external : null, t.ask.upTo(m.max_level_name)]
                    .filter(Boolean)
                    .join(", ")}
                  )
                </option>
              ))}
            </select>
          </div>
          <div className="ml-auto flex gap-2">
            {turns.length > 0 ? (
              <button type="button" className="btn btn-secondary" onClick={() => setTurns([])} disabled={pending}>
                {t.ask.clear}
              </button>
            ) : null}
            <button type="submit" className="btn btn-primary" disabled={pending || !question.trim()}>
              {pending ? t.ask.submitting : t.ask.submit}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}

function AnswerCard({ answer }: { answer: AskResponse }) {
  const t = useCopy();
  return (
    <article className="card flex flex-col gap-4">
      <h2 className="sr-only">{t.ask.assistant}</h2>
      <p className="whitespace-pre-wrap leading-relaxed">{answer.text}</p>

      <section aria-label={t.ask.sources}>
        <h3 className="text-sm font-semibold">{t.ask.sources}</h3>
        {answer.sources.length ? (
          <ol className="mt-1 flex flex-col gap-1 text-sm">
            {answer.sources.map((s) => (
              <li key={`${s.number}-${s.document_id}`} className="flex gap-2">
                <span className="font-mono text-muted">[{s.number}]</span>
                <Link href={`/documents/${s.document_id}`} className="text-accent underline-offset-2 hover:underline">
                  {s.title}
                </Link>
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-1 text-sm text-muted">{t.ask.noSources}</p>
        )}
      </section>

      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 border-t border-border pt-3 text-xs text-muted">
        <dt>{t.ask.usedModel}</dt>
        <dd className="text-foreground">{answer.model}</dd>
        <dt>{t.ask.cost}</dt>
        <dd className="text-foreground">{formatCost(answer.cost_usd)}</dd>
        {answer.effective_level_name ? (
          <>
            <dt>{t.ask.sensitivity}</dt>
            <dd>
              <LevelBadge level={answer.effective_level} name={answer.effective_level_name} />
            </dd>
          </>
        ) : null}
        {typeof answer.prompt_tokens === "number" && typeof answer.completion_tokens === "number" ? (
          <>
            <dt>{t.ask.tokensLabel}</dt>
            <dd className="text-foreground">{t.ask.tokens(answer.prompt_tokens, answer.completion_tokens)}</dd>
          </>
        ) : null}
        {answer.redactions ? (
          <>
            <dt>{t.ask.redactedLabel}</dt>
            <dd className="text-foreground">{t.ask.redacted(answer.redactions)}</dd>
          </>
        ) : null}
        {typeof answer.log_id === "number" ? (
          <>
            <dt>{t.nav.log}</dt>
            <dd className="text-foreground">#{answer.log_id}</dd>
          </>
        ) : null}
      </dl>
    </article>
  );
}
