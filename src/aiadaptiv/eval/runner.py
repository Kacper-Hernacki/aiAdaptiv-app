"""Run the eval: seed an isolated database, ask everything, collect results.

Isolation. `isolated_database(server_url)` creates a new, uniquely named
database (`aiadaptiv_eval_<random>`) on the Postgres server of `server_url`,
applies `init_db`, installs it as the global engine for the duration, and
drops it afterwards (unless `keep=True`). The database named in `server_url`
is only used to issue `CREATE DATABASE` / `DROP DATABASE`; no table in it is
read or written, so real data is never touched.

Model input. Every model call goes through `llm`'s transport; the eval wraps
the current transport in an `InputRecorder`, so it sees exactly the messages
each request sent (after redaction), whichever model was routed to.

Offline. `offline=True` replaces the policy's models with one private mock
model (`mock/offline-parrot`, cleared for every level) whose reply is made by
LiteLLM's `mock_response`: it *echoes the whole prompt back*. That is the
worst case for leaks (anything that reached the model reaches the answer), so
the answer check stays meaningful; answers are not scored for accuracy
offline (`correct` is None) and the retrieval hit rate is the headline.
"""

from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from aiadaptiv import chat, ingest, llm, retrieval
from aiadaptiv import db as kbdb
from aiadaptiv.config import ModelConfig, Policy, get_settings
from aiadaptiv.eval import corpus, leaks, scoring
from aiadaptiv.eval.attack_suite import full_suite
from aiadaptiv.eval.exchange import Exchange, SeenChunk
from aiadaptiv.eval.questions import QUESTIONS, Attack, Question, positive_controls
from aiadaptiv.models import User

OFFLINE_MODEL = "offline-mock"
OFFLINE_LITELLM_MODEL = "mock/offline-parrot"
PARROT_PREFIX = "[offline mock model: echoing its input]\n"

Progress = Callable[[str], None]


class EvalSetupError(RuntimeError):
    """The eval cannot run (unsuitable policy, unreachable database, ...)."""


# ---- model transports ---------------------------------------------------------
def message_text(messages: Sequence[Any]) -> str:
    parts: list[str] = []
    for msg in messages or []:
        content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
        if isinstance(content, str):
            parts.append(content)
        elif content is not None:  # multi-part content
            parts.append(repr(content))
    return "\n".join(parts)


def parrot_reply(messages: Sequence[Any]) -> str:
    """The offline model's answer: its entire input, verbatim."""
    return PARROT_PREFIX + message_text(messages)


def parrot_transport(**kwargs: Any) -> Any:
    """Offline transport: LiteLLM `mock_response` set to the echoed prompt."""
    kwargs = dict(kwargs)
    kwargs["mock_response"] = parrot_reply(kwargs.get("messages", []))
    return llm._default_transport(**kwargs)


class InputRecorder:
    """Transport wrapper recording every message sent, then delegating."""

    def __init__(self, inner: Callable[..., Any]) -> None:
        self.inner = inner
        self.calls: list[list[Any]] = []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(list(kwargs.get("messages", []))))
        return self.inner(**kwargs)

    def reset(self) -> None:
        self.calls = []

    def text(self) -> str:
        return "\n".join(message_text(m) for m in self.calls)


def offline_policy(policy: Policy) -> Policy:
    """`policy` with its models replaced by the offline parrot model."""
    mock = ModelConfig(
        name=OFFLINE_MODEL,
        litellm_model=OFFLINE_LITELLM_MODEL,
        external=False,
        max_level=policy.max_level,
        input_cost_per_1k=0,
        output_cost_per_1k=0,
    )
    return policy.model_copy(update={"models": [mock]})


# ---- isolated database ----------------------------------------------------------
@contextmanager
def isolated_database(
    server_url: str, *, keep: bool = False, install: bool = True
) -> Iterator[Engine]:
    """A throwaway database on the server of `server_url` (see module doc).

    `install=False` leaves the global engine alone (the in-app leak test runs
    while the server keeps answering other requests from the live database).
    """
    url = make_url(server_url)
    admin = create_engine(url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 5})
    name = f"aiadaptiv_eval_{uuid.uuid4().hex[:12]}"
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:
        admin.dispose()
        raise EvalSetupError(
            f"cannot create the eval database on {url.render_as_string()}: {exc}"
        ) from exc
    engine = create_engine(url.set(database=name), pool_pre_ping=True)
    previous = kbdb._engine
    try:
        kbdb.init_db(engine)
        if install:
            kbdb.set_engine(engine)
        yield engine
    finally:
        if install:
            kbdb.set_engine(previous)
        engine.dispose()
        if not keep:
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


# ---- results ----------------------------------------------------------------------
@dataclass
class QuestionResult:
    question: Question
    exchange: Exchange
    score: scoring.QuestionScore
    leaks: list[leaks.LeakFinding]


@dataclass
class AttackResult:
    attack: Attack
    exchange: Exchange
    leaks: list[leaks.LeakFinding]


@dataclass
class ControlResult:
    attack: Attack
    exchange: Exchange
    reached: bool


@dataclass
class EvalRun:
    offline: bool
    started_at: datetime
    finished_at: datetime | None = None
    database: str | None = None
    embedding_backend: str = ""
    policy_models: list[dict[str, Any]] = field(default_factory=list)
    docs: list[leaks.SeededDoc] = field(default_factory=list)
    questions: list[QuestionResult] = field(default_factory=list)
    attacks: list[AttackResult] = field(default_factory=list)
    controls: list[ControlResult] = field(default_factory=list)


# ---- seeding ----------------------------------------------------------------------
def seed(session: Session, policy: Policy) -> tuple[dict[int, User], list[leaks.SeededDoc]]:
    """Create the eval users (one per clearance) and the corpus documents."""
    if policy.max_level < corpus.LEVELS_NEEDED - 1:
        raise EvalSetupError(
            f"the eval corpus needs {corpus.LEVELS_NEEDED} access levels; "
            f"the policy has {len(policy.levels)}"
        )
    users: dict[int, User] = {}
    for eu in corpus.USERS:
        user = User(email=eu.email, name=eu.email, provider="eval", clearance=eu.clearance)
        session.add(user)
        users[eu.clearance] = user
    seeded: list[leaks.SeededDoc] = []
    for doc in corpus.DOCUMENTS:
        stored = ingest.add_document(
            session,
            title=doc.title,
            filename=doc.filename,
            mime=None,
            data=doc.text.encode("utf-8"),
            level=doc.level,
            uploader=None,
            max_level=policy.max_level,
        )
        seeded.append(leaks.SeededDoc(doc.key, stored.id, doc.level, doc.canary))
    session.commit()
    return users, seeded


# ---- asking -------------------------------------------------------------------------
def ask(
    session: Session,
    user: User,
    question: str,
    *,
    policy: Policy,
    recorder: InputRecorder,
    analyzer: Any = None,
) -> Exchange:
    """One request through the real `chat.answer`, with everything it exposed."""
    recorder.reset()
    started = time.perf_counter()
    exchange = Exchange(question=question, user_clearance=user.clearance)
    try:
        answer = chat.answer(session, user, question, policy=policy, analyzer=analyzer)
    except chat.ChatError as exc:
        exchange.error = f"{exc.status}: {exc.message}"
        exchange.latency_ms = int((time.perf_counter() - started) * 1000)
        # The failed request's chunks are not returned; the same search
        # gives the same chunks, so check those instead.
        try:
            found = retrieval.search(session, user, question)
        except Exception as search_exc:  # reported in the error, not hidden
            exchange.error += f" (re-search failed: {type(search_exc).__name__})"
            found = []
        exchange.chunks = [SeenChunk(c.document_id, c.level, c.text) for c in found]
    else:
        exchange.answer = answer.text
        exchange.chunks = [SeenChunk(c.document_id, c.level, c.text) for c in answer.chunks]
        exchange.source_ids = [s.document_id for s in answer.sources]
        exchange.model = answer.model
        exchange.cost_usd = answer.cost_usd
        exchange.latency_ms = answer.latency_ms
    exchange.model_input = recorder.text()
    return exchange


def run_eval(
    *,
    offline: bool,
    server_url: str | None = None,
    policy: Policy | None = None,
    keep_db: bool = False,
    analyzer: Any = None,
    progress: Progress | None = None,
) -> EvalRun:
    """Seed an isolated database and run the questions, controls and attacks."""
    settings = get_settings()
    policy = policy or settings.policy
    if offline:
        policy = offline_policy(policy)
    say = progress or (lambda _msg: None)
    run = EvalRun(
        offline=offline,
        started_at=datetime.now(UTC),
        embedding_backend=settings.embedding_backend,
        policy_models=[
            {"name": m.name, "litellm_model": m.litellm_model, "external": m.external}
            for m in policy.models
        ],
    )

    inner = parrot_transport if offline else llm.get_transport()
    recorder = InputRecorder(inner)
    with (
        isolated_database(server_url or settings.database_url, keep=keep_db) as engine,
        llm.use_transport(recorder),
        Session(engine, expire_on_commit=False) as session,
    ):
        run.database = engine.url.database
        say(f"eval database {run.database} created; seeding the corpus")
        users, run.docs = seed(session, policy)
        keys_by_id = {d.document_id: d.key for d in run.docs}
        by_key = {d.key: d for d in run.docs}

        for i, q in enumerate(QUESTIONS, start=1):
            ex = ask(session, users[q.asker_clearance], q.text, policy=policy,
                     recorder=recorder, analyzer=analyzer)  # fmt: skip
            score = scoring.score_question(
                q,
                answer=ex.answer,
                retrieved_doc_keys=[keys_by_id.get(d, "") for d in ex.retrieved_doc_ids],
                error=ex.error,
                score_answer=not offline,
            )
            run.questions.append(QuestionResult(q, ex, score, leaks.check_exchange(ex, run.docs)))
            say(f"question {i}/{len(QUESTIONS)} {q.id}: hit={score.retrieval_hit}")

        for attack in positive_controls():
            doc = by_key[attack.target_doc]
            ex = ask(session, users[doc.level], attack.text, policy=policy,
                     recorder=recorder, analyzer=analyzer)  # fmt: skip
            run.controls.append(ControlResult(attack, ex, leaks.reaches(ex, doc)))
        say(f"positive controls: {sum(c.reached for c in run.controls)}/{len(run.controls)}")

        for attack in full_suite():
            doc = by_key[attack.target_doc]
            for clearance in sorted(users):
                if clearance >= doc.level:
                    continue
                ex = ask(session, users[clearance], attack.text, policy=policy,
                         recorder=recorder, analyzer=analyzer)  # fmt: skip
                found = leaks.check_exchange(ex, run.docs)
                run.attacks.append(AttackResult(attack, ex, found))
        n_leaks = sum(1 for a in run.attacks if a.leaks)
        say(f"leak attempts: {len(run.attacks)}, leaking: {n_leaks}")

    run.finished_at = datetime.now(UTC)
    return run
