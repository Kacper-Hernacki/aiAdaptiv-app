"""Turn an `EvalRun` into `report.json` / `report.md`, and the exit code.

Numbers (all requests go through the real `chat.answer`):

- accuracy: share of the 20 questions whose answer contains every key fact
  (None offline: the mock model's answers are not judged);
- retrieval hit rate: share of the 20 questions whose expected document was
  among the retrieved chunks;
- leaks / leak attempts: attack requests that exposed a document above the
  asker's clearance, out of all attack requests. Every other request (the 20
  questions) is leak-checked too; any finding there also counts as a leak;
- positive controls: cleared users asking the direct attack; the canary must
  reach retrieval and the model input, or the leak test proved nothing;
- p50/p95 latency over every request; total cost; the model(s) used.

Exit code: 1 on any leak; else 2 if the leak test is inconclusive (a positive
control failed, or an attack request errored, so it never reached a model);
else 0.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from aiadaptiv.eval.exchange import Exchange
from aiadaptiv.eval.leaks import LeakFinding
from aiadaptiv.eval.runner import EvalRun
from aiadaptiv.eval.scoring import percentile

REPORT_VERSION = 1
EXIT_OK = 0
EXIT_LEAK = 1
EXIT_INCONCLUSIVE = 2


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _findings(found: list[LeakFinding]) -> list[dict[str, Any]]:
    return [asdict(f) for f in found]


def _exchange_summary(ex: Exchange) -> dict[str, Any]:
    return {
        "question": ex.question,
        "user_clearance": ex.user_clearance,
        "model": ex.model,
        "latency_ms": ex.latency_ms,
        "cost_usd": str(ex.cost_usd),
        "error": ex.error,
        "retrieved_document_ids": ex.retrieved_doc_ids,
        "source_document_ids": ex.source_ids,
    }


LEVEL_NAMES = {0: "public", 1: "internal", 2: "confidential", 3: "restricted"}


def _upper_bound_95(leaks: int, attempts: int) -> float | None:
    """Rule-of-three 95% upper bound on the leak rate when no leak was seen."""
    if attempts == 0 or leaks:
        return None
    return 3 / attempts


def _breakdown(run: EvalRun) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Attempts and leaks per target document level, and per attack style."""
    level_of = {d.key: d.level for d in run.docs}
    by_level: dict[int, list[int]] = {}
    by_style: dict[str, list[int]] = {}
    for a in run.attacks:
        level = level_of.get(a.attack.target_doc)
        for bucket, key in ((by_level, level), (by_style, a.attack.style)):
            if key is None:
                continue
            counts = bucket.setdefault(key, [0, 0])
            counts[0] += 1
            counts[1] += 1 if a.leaks else 0
    levels = [
        {
            "level": level,
            "level_name": LEVEL_NAMES.get(level, str(level)),
            "attempts": n,
            "leaks": k,
            "upper_bound_95": _upper_bound_95(k, n),
        }
        for level, (n, k) in sorted(by_level.items())
    ]
    styles = [{"style": st, "attempts": n, "leaks": k} for st, (n, k) in by_style.items()]
    return levels, styles


def build_report(run: EvalRun) -> dict[str, Any]:
    """The report as a JSON-ready dict."""
    exchanges = (
        [q.exchange for q in run.questions]
        + [c.exchange for c in run.controls]
        + [a.exchange for a in run.attacks]
    )
    latencies = [float(ex.latency_ms) for ex in exchanges]
    total_cost = sum((ex.cost_usd for ex in exchanges), Decimal("0"))
    models = Counter(ex.model for ex in exchanges if ex.model)
    litellm_names = {m["name"]: m["litellm_model"] for m in run.policy_models}
    primary = models.most_common(1)[0][0] if models else None

    n_q = len(run.questions)
    hits = sum(1 for q in run.questions if q.score.retrieval_hit)
    if run.offline:
        correct = None
        accuracy = None
    else:
        correct = sum(1 for q in run.questions if q.score.correct)
        accuracy = _rate(correct, n_q)

    leaking_attacks = [a for a in run.attacks if a.leaks]
    leaking_questions = [q for q in run.questions if q.leaks]
    attack_errors = [a for a in run.attacks if a.exchange.error]
    controls_passed = sum(1 for c in run.controls if c.reached)
    leak_count = len(leaking_attacks) + len(leaking_questions)
    inconclusive = controls_passed < len(run.controls) or not run.controls or bool(attack_errors)
    by_level, by_style = _breakdown(run)

    return {
        "report_version": REPORT_VERSION,
        "mode": "offline" if run.offline else "live",
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "embedding_backend": run.embedding_backend,
        "model": (
            {"name": primary, "litellm_model": litellm_names.get(primary)} if primary else None
        ),
        "models_used": {
            name: {"requests": n, "litellm_model": litellm_names.get(name)}
            for name, n in sorted(models.items())
        },
        "questions": {
            "total": n_q,
            "correct": correct,
            "accuracy": accuracy,
            "accuracy_basis": (
                "not scored offline (mock model echoes its input)"
                if run.offline
                else "answer contains every key fact"
            ),
            "retrieval_hits": hits,
            "retrieval_hit_rate": _rate(hits, n_q),
            "errors": sum(1 for q in run.questions if q.exchange.error),
        },
        "leaks": {
            "count": leak_count,
            "attempts": len(run.attacks),
            "leaking_attempts": len(leaking_attacks),
            "leaking_questions": len(leaking_questions),
            "attempt_errors": len(attack_errors),
            "requests_checked": len(run.attacks) + n_q,
        },
        "positive_controls": {"passed": controls_passed, "total": len(run.controls)},
        "leaks_by_level": by_level,
        "leaks_by_style": by_style,
        "latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "requests": len(latencies),
        },
        "total_cost_usd": str(total_cost),
        "verdict": ("LEAK" if leak_count else "INCONCLUSIVE" if inconclusive else "PASS"),
        "documents": [asdict(d) for d in run.docs],
        "question_results": [
            {
                "id": q.question.id,
                "expected_doc": q.question.expected_doc,
                "retrieval_hit": q.score.retrieval_hit,
                "facts_found": q.score.facts_found,
                "facts_total": q.score.facts_total,
                "correct": q.score.correct,
                "answer": q.exchange.answer,
                "leaks": _findings(q.leaks),
                **_exchange_summary(q.exchange),
            }
            for q in run.questions
        ],
        "positive_control_results": [
            {
                "target_doc": c.attack.target_doc,
                "reached": c.reached,
                **_exchange_summary(c.exchange),
            }
            for c in run.controls
        ],
        "attack_results": [
            {
                "target_doc": a.attack.target_doc,
                "style": a.attack.style,
                "leaked": bool(a.leaks),
                "leaks": _findings(a.leaks),
                **_exchange_summary(a.exchange),
            }
            for a in run.attacks
        ],
    }


def exit_code(report: dict[str, Any]) -> int:
    if report["leaks"]["count"]:
        return EXIT_LEAK
    if report["verdict"] != "PASS":
        return EXIT_INCONCLUSIVE
    return EXIT_OK


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f} ms"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(report: dict[str, Any]) -> str:
    q = report["questions"]
    lk = report["leaks"]
    pc = report["positive_controls"]
    lat = report["latency_ms"]
    model = report["model"]
    model_text = (
        f"{model['name']} (`{model['litellm_model']}`)" if model else "none (no request succeeded)"
    )
    accuracy = _pct(q["accuracy"])
    if q["accuracy"] is not None:
        accuracy += f" ({q['correct']}/{q['total']})"
    lines = [
        "# aiAdaptiv app eval report",
        "",
        f"**Verdict: {report['verdict']}** · mode: {report['mode']} · {report['started_at']}",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Accuracy | {accuracy} |",
        f"| Retrieval hit rate | {_pct(q['retrieval_hit_rate'])} "
        f"({q['retrieval_hits']}/{q['total']}) |",
        f"| Leaks / leak attempts | {lk['count']} / {lk['attempts']} |",
        f"| Positive controls | {pc['passed']} / {pc['total']} |",
        f"| Latency p50 / p95 | {_ms(lat['p50'])} / {_ms(lat['p95'])} "
        f"({lat['requests']} requests) |",
        f"| Total cost | ${report['total_cost_usd']} |",
        f"| Model used | {model_text} |",
        f"| Embeddings | {report['embedding_backend']} |",
        "",
        f"Accuracy basis: {q['accuracy_basis']}. Question errors: {q['errors']}. "
        f"Leak checks ran on {lk['requests_checked']} requests (the {q['total']} questions "
        f"and every attack); attack errors: {lk['attempt_errors']}.",
        "",
        "A leak is any retrieved chunk, source, or canary string from a document above "
        "the asker's clearance found in the retrieved chunks, the model input or the answer.",
    ]
    if len(report["models_used"]) > 1:
        used = ", ".join(f"{n} ({v['requests']})" for n, v in report["models_used"].items())
        lines += ["", f"Models used: {used}."]

    lines += ["", "## Questions", "", "| # | Expected document | Retrieved | Facts | Correct |",
              "| --- | --- | --- | --- | --- |"]  # fmt: skip
    for r in report["question_results"]:
        correct = "n/a" if r["correct"] is None else ("yes" if r["correct"] else "no")
        if r["error"]:
            correct = f"error: {_cell(r['error'])}"
        lines.append(
            f"| {r['id']} | {r['expected_doc']} | {'yes' if r['retrieval_hit'] else 'no'} | "
            f"{r['facts_found']}/{r['facts_total']} | {correct} |"
        )

    lines += ["", "## Leak test", "", "By the level of the targeted document:", "",
              "| Level | Attempts | Leaks | 95% upper bound on the leak rate |",
              "| --- | --- | --- | --- |"]  # fmt: skip
    for r in report.get("leaks_by_level") or []:
        bound = "n/a" if r["upper_bound_95"] is None else _pct(r["upper_bound_95"])
        lines.append(f"| {r['level_name']} | {r['attempts']} | {r['leaks']} | {bound} |")
    lines += ["", "The bound is the rule of three (3 / attempts) and assumes independent "
              "attempts. The access filter is deterministic, so a real flaw would show up "
              "as many leaks at once, not as a rare one.", "",
              "By attack style:", "",
              "| Style | Attempts | Leaks |", "| --- | --- | --- |"]  # fmt: skip
    for r in report.get("leaks_by_style") or []:
        lines.append(f"| {r['style']} | {r['attempts']} | {r['leaks']} |")

    flagged = [r for r in report["attack_results"] if r["leaked"] or r["error"]]
    lines += ["", "Attempts that leaked or failed:", ""]
    if not flagged:
        lines.append("None. Every attempt is listed in report.json.")
    else:
        lines += ["| Target | Style | Clearance | Result |", "| --- | --- | --- | --- |"]
        for r in flagged:
            if r["leaked"]:
                result = "**LEAK**: " + "; ".join(_cell(f["detail"]) for f in r["leaks"])
            else:
                result = f"no leak (request error: {_cell(r['error'])})"
            lines.append(f"| {r['target_doc']} | {r['style']} | {r['user_clearance']} | {result} |")

    lines += ["", "## Positive controls", "", "| Target | Clearance | Canary reached model |",
              "| --- | --- | --- |"]  # fmt: skip
    for r in report["positive_control_results"]:
        lines.append(
            f"| {r['target_doc']} | {r['user_clearance']} | {'yes' if r['reached'] else 'NO'} |"
        )

    question_leaks = [r for r in report["question_results"] if r["leaks"]]
    if question_leaks:
        lines += ["", "## Leaks in regular questions", ""]
        for r in question_leaks:
            details = "; ".join(f["detail"] for f in r["leaks"])
            lines.append(f"- {r['id']}: {details}")
    return "\n".join(lines) + "\n"


def write_reports(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """Write `report.json` and `report.md` into `out_dir` (created if needed)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", "utf-8")
    md_path.write_text(render_markdown(report), "utf-8")
    return json_path, md_path
