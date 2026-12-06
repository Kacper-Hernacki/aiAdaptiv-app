"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";

import { ApiError, ask, errorMessage, formatCost, type AskResponse, type ModelInfo } from "@/lib/api";
import { signinPath } from "@/lib/next-param";

import { BrandMark, LockIcon, MaskIcon, NoteIcon, RouteIcon, SendIcon } from "./icons";
import { LevelBadge } from "./LevelBadge";
import { useCopy } from "./LocaleProvider";

type Turn = {
  id: number;
  question: string;
  model: string;
  answer?: AskResponse;
  error?: { text: string; refused: boolean };
};

const MAX_QUESTION = 4000;

/**
 * A refusal by policy (nothing was sent, or no model may read the documents,
 * or the budget is spent) is shown like the demo's "denied" message; other
 * failures (network, server) as an error.
 */
function isRefusal(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  return error.logStatus === "withheld" || ["forbidden", "no_model", "budget"].includes(error.kind);
}

/**
 * The Ask page's chat, in the look of the landing page demo: an agent header
 * with the model picker, the conversation, suggested questions and a pill
 * composer. Every badge under an answer comes from the real API response.
 */
export function AskChat({ models, name, clearanceName }: { models: ModelInfo[]; name: string; clearanceName: string }) {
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
  }, [turns, pending]);

  async function submit(raw: string) {
    const text = raw.trim();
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
      const failure = { text: errorMessage(error, t), refused: isRefusal(error) };
      setTurns((prev) => prev.map((turn) => (turn.id === id ? { ...turn, error: failure } : turn)));
    } finally {
      setPending(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submit(question);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit(question);
    }
  }

  return (
    <section aria-labelledby="ask-title" className="flex flex-1 flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-border pb-4">
        <span aria-hidden="true" className="grid size-9 flex-none place-items-center rounded-xl bg-[rgba(78,168,255,0.15)]">
          <BrandMark className="size-5 text-accent" />
        </span>
        <div className="min-w-0 flex-1">
          <h1 id="ask-title" className="text-lg font-medium tracking-tight">
            {t.ask.title}
          </h1>
          <p className="text-sm text-muted">{t.ask.intro}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {turns.length > 0 ? (
            <button
              type="button"
              className="rounded-full px-3 py-1.5 text-sm text-muted hover:bg-chip hover:text-foreground disabled:opacity-50"
              onClick={() => setTurns([])}
              disabled={pending}
            >
              {t.ask.clear}
            </button>
          ) : null}
          <label
            htmlFor={`${formId}-m`}
            className="flex items-center gap-2 rounded-full border border-border-strong py-1 pr-1 pl-3 text-sm text-muted"
          >
            <RouteIcon className="size-4 flex-none" />
            <span className="sr-only">{t.ask.model}</span>
            <select
              id={`${formId}-m`}
              name="model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className="max-w-56 rounded-full bg-transparent py-1 pr-2 text-foreground-muted"
            >
              {models.map((m) => (
                <option key={m.name} value={m.name} className="bg-surface">
                  {m.name} ({[m.default ? t.ask.defaultModel : null, m.external ? t.ask.external : null, t.ask.upTo(m.max_level_name)]
                    .filter(Boolean)
                    .join(", ")}
                  )
                </option>
              ))}
            </select>
          </label>
        </div>
      </header>

      <div
        role="log"
        aria-label={t.ask.conversation}
        aria-live="polite"
        aria-busy={pending}
        className="flex flex-1 flex-col gap-5 py-6"
      >
        <AgentBubble>
          <p className="text-foreground-muted">{t.ask.greeting(name, clearanceName)}</p>
        </AgentBubble>
        {turns.map((turn) => (
          <div key={turn.id} className="flex flex-col gap-5">
            <div className="animate-rise self-end rounded-[1rem_1rem_0.3rem_1rem] bg-surface-raised px-4 py-2.5 sm:max-w-[80%]">
              <p className="sr-only">{t.ask.you}:</p>
              <p className="whitespace-pre-wrap">{turn.question}</p>
            </div>
            {turn.answer ? (
              <Answer answer={turn.answer} />
            ) : turn.error ? (
              <AgentBubble>
                {turn.error.refused ? (
                  <p className="flex items-baseline gap-2 text-muted">
                    <LockIcon className="size-4 flex-none translate-y-0.5" />
                    <span>
                      <span className="sr-only">{t.ask.refused}: </span>
                      {turn.error.text}
                    </span>
                  </p>
                ) : (
                  <p className="text-danger">{turn.error.text}</p>
                )}
              </AgentBubble>
            ) : null}
          </div>
        ))}
        {pending ? (
          <AgentBubble>
            <p className="inline-flex gap-1.5 py-2">
              <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-dim" />
              <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-dim [animation-delay:150ms]" />
              <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-dim [animation-delay:300ms]" />
              <span className="sr-only">{t.ask.submitting}</span>
            </p>
          </AgentBubble>
        ) : null}
        <div ref={endRef} />
      </div>

      <div className="sticky bottom-0 flex flex-col gap-2.5 bg-background pt-2 pb-4">
        {turns.length === 0 ? (
          <ul aria-label={t.ask.promptsLabel} className="flex flex-wrap gap-2">
            {t.ask.prompts.map((p) => (
              <li key={p}>
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => void submit(p)}
                  className="rounded-full border border-border-strong bg-input px-3.5 py-1.5 text-sm text-foreground-muted transition-colors hover:border-[rgba(78,168,255,0.6)] hover:text-foreground disabled:opacity-50"
                >
                  {p}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <form
          onSubmit={onSubmit}
          className="flex items-end gap-2 rounded-3xl border border-border-strong bg-input py-1.5 pr-1.5 pl-4 focus-within:border-[rgba(78,168,255,0.6)]"
        >
          <label htmlFor={`${formId}-q`} className="sr-only">
            {t.ask.question}
          </label>
          <textarea
            id={`${formId}-q`}
            name="question"
            required
            rows={1}
            maxLength={MAX_QUESTION}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t.ask.placeholder}
            aria-describedby={`${formId}-hint`}
            className="max-h-40 min-h-9 flex-1 resize-none bg-transparent py-2 text-sm text-foreground [field-sizing:content] placeholder:text-dim focus-visible:outline-none"
          />
          <button
            type="submit"
            aria-label={t.ask.submit}
            title={t.ask.submit}
            disabled={pending || !question.trim()}
            className="grid size-9 flex-none place-items-center rounded-full bg-[var(--button)] text-[var(--button-foreground)] disabled:opacity-50"
          >
            <SendIcon className="size-4 [stroke-width:1.8]" />
          </button>
        </form>
        <p id={`${formId}-hint`} className="px-4 text-xs text-dim">
          {t.ask.hint}
        </p>
      </div>
    </section>
  );
}

function AgentBubble({ children }: { children: ReactNode }) {
  return <div className="animate-rise max-w-full text-[0.95rem] leading-relaxed sm:max-w-[86%]">{children}</div>;
}

const chip = "inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-0.5 text-xs text-muted";

function Answer({ answer }: { answer: AskResponse }) {
  const t = useCopy();
  return (
    <AgentBubble>
      <article>
        <h2 className="sr-only">{t.ask.assistant}</h2>
        <p className="whitespace-pre-wrap text-foreground-muted">{answer.text}</p>

        <h3 className="sr-only">{t.ask.sources}</h3>
        {answer.sources.length ? (
          <ol className="mt-3 flex flex-wrap gap-1.5">
            {answer.sources.map((s) => (
              <li key={`${s.number}-${s.document_id}`}>
                <Link
                  href={`/documents/${s.document_id}`}
                  className={`${chip} text-foreground-muted hover:border-[rgba(78,168,255,0.6)] hover:text-foreground`}
                >
                  <NoteIcon className="size-3.5 flex-none" />
                  <span className="font-mono text-dim">[{s.number}]</span>
                  {s.title}
                </Link>
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-3 text-xs text-dim">{t.ask.noSources}</p>
        )}

        <ul aria-label={t.ask.details} className="mt-2 flex flex-wrap items-center gap-1.5">
          <li className={chip}>
            <RouteIcon className="size-3.5 flex-none" />
            <span className="sr-only">{t.ask.usedModel}:</span>
            {answer.model}
          </li>
          {answer.effective_level_name ? (
            <li className="inline-flex items-center gap-1.5 text-xs text-muted">
              <span className="sr-only">{t.ask.sensitivity}:</span>
              <LevelBadge level={answer.effective_level} name={answer.effective_level_name} small />
            </li>
          ) : null}
          {answer.redactions ? (
            <li className={chip}>
              <MaskIcon className="size-3.5 flex-none" />
              <span className="sr-only">{t.ask.redactedLabel}:</span>
              {t.ask.redacted(answer.redactions)}
            </li>
          ) : null}
          <li className={chip}>
            <span className="sr-only">{t.ask.cost}:</span>
            {formatCost(answer.cost_usd)}
          </li>
          {typeof answer.prompt_tokens === "number" && typeof answer.completion_tokens === "number" ? (
            <li className={chip}>
              <span className="sr-only">{t.ask.tokensLabel}:</span>
              {t.ask.tokens(answer.prompt_tokens, answer.completion_tokens)}
            </li>
          ) : null}
          {typeof answer.log_id === "number" ? <li className={chip}>{t.ask.logRef(answer.log_id)}</li> : null}
        </ul>
      </article>
    </AgentBubble>
  );
}
