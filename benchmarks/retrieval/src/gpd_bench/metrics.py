"""Evaluation metrics (QASPER Answer F1, Evidence Recall, cost) and Markdown report rendering."""

from __future__ import annotations

import re
import string
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .dataset import GoldAnswer

_ARTICLES = re.compile(r"\b(a|an|the)\b")
_WHITESPACE = re.compile(r"\s+")
_PUNCT_TABLE = str.maketrans("", "", string.punctuation)


def normalize_answer(text: str) -> str:
    """Standard SQuAD / QASPER answer normalization."""
    s = text.lower().translate(_PUNCT_TABLE)
    s = _ARTICLES.sub(" ", s)
    return _WHITESPACE.sub(" ", s).strip()


def token_f1(prediction: str, gold: str) -> float:
    pred_toks = normalize_answer(prediction).split()
    gold_toks = normalize_answer(gold).split()
    if not pred_toks and not gold_toks:
        return 1.0
    if not pred_toks or not gold_toks:
        return 0.0
    common = Counter(pred_toks) & Counter(gold_toks)
    num_same = sum(common.values())
    if num_same == 0:
        return 0.0
    prec = num_same / len(pred_toks)
    rec = num_same / len(gold_toks)
    return 2 * prec * rec / (prec + rec)


def qasper_answer_f1(prediction: str, gold_answers: Sequence[GoldAnswer]) -> float:
    """Maximum Token-F1 across all gold annotators, with exact unanswerable / yes-no handling."""
    best = 0.0
    norm_pred = normalize_answer(prediction)
    for g in gold_answers:
        if g.answer_type == "unanswerable":
            score = 1.0 if "unanswerable" in norm_pred else 0.0
        elif g.answer_type == "yes_no":
            first = norm_pred.split()[0] if norm_pred else ""
            score = 1.0 if first == normalize_answer(g.text) else token_f1(prediction, g.text)
        else:
            score = token_f1(prediction, g.text)
        best = max(best, score)
    return best


def evidence_recall(context: str, gold_evidence: Sequence[str]) -> float | None:
    """Fraction of gold evidence paragraphs present in the retrieved context.

    Returns None for questions without textual gold evidence (e.g., unanswerable questions).
    """
    if not gold_evidence:
        return None
    norm_ctx = normalize_answer(context)
    ctx_words = set(norm_ctx.split())
    hits = 0
    for ev in gold_evidence:
        norm_ev = normalize_answer(ev)
        if not norm_ev:
            continue
        if norm_ev in norm_ctx:
            hits += 1
            continue
        ev_words = norm_ev.split()
        if ev_words and (sum(1 for w in ev_words if w in ctx_words) / len(ev_words)) >= 0.80:
            hits += 1
    return hits / len(gold_evidence)


@dataclass(frozen=True)
class GroupSummary:
    mode: str
    model: str
    arm: str
    n: int
    mean_f1: float
    mean_ev_recall: float | None
    mean_judge: float | None
    mean_gen_input_tokens: float
    mean_cached_input_tokens: float
    mean_gen_output_tokens: float
    mean_thinking_tokens: float
    mean_dec_input_tokens: float
    total_cost_usd: float
    cost_per_100_usd: float
    uncached_cost_per_100_usd: float
    mean_latency_ms: float
    mean_turns: float
    total_wall_rejections: int
    total_withdrawals: int
    all_replays_ok: bool


def summarize_records(records: Sequence[dict[str, Any]]) -> list[GroupSummary]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in records:
        key = (str(r["mode"]), str(r["model"]), str(r["arm"]))
        groups.setdefault(key, []).append(r)

    arm_order = {"full": 0, "chunk_k5": 1, "chunk_k10": 2, "gpd": 3}
    mode_order = {"single": 0, "corpus": 1}

    summaries: list[GroupSummary] = []
    for (mode, model, arm), rows in sorted(
        groups.items(),
        key=lambda kv: (mode_order.get(kv[0][0], 9), kv[0][1], arm_order.get(kv[0][2], 9)),
    ):
        n = len(rows)
        ev_vals = [
            float(r["evidence_recall"]) for r in rows if r.get("evidence_recall") is not None
        ]
        j_vals = [float(r["judge_prob"]) for r in rows if r.get("judge_prob") is not None]
        total_cost = sum(float(r["total_cost_usd"]) for r in rows)
        total_uncached = sum(
            float(r.get("uncached_total_cost_usd", r["total_cost_usd"])) for r in rows
        )
        summaries.append(
            GroupSummary(
                mode=mode,
                model=model,
                arm=arm,
                n=n,
                mean_f1=sum(float(r["answer_f1"]) for r in rows) / n,
                mean_ev_recall=(sum(ev_vals) / len(ev_vals)) if ev_vals else None,
                mean_judge=(sum(j_vals) / len(j_vals)) if j_vals else None,
                mean_gen_input_tokens=sum(int(r["gen_input_tokens"]) for r in rows) / n,
                mean_cached_input_tokens=sum(int(r.get("cached_input_tokens", 0)) for r in rows)
                / n,
                mean_gen_output_tokens=sum(int(r["gen_output_tokens"]) for r in rows) / n,
                mean_thinking_tokens=sum(int(r.get("gen_thinking_tokens", 0)) for r in rows) / n,
                mean_dec_input_tokens=sum(int(r["dec_input_tokens"]) for r in rows) / n,
                total_cost_usd=total_cost,
                cost_per_100_usd=(total_cost / n) * 100.0,
                uncached_cost_per_100_usd=(total_uncached / n) * 100.0,
                mean_latency_ms=sum(float(r["total_latency_ms"]) for r in rows) / n,
                mean_turns=sum(int(r.get("gpd_turns", 0)) for r in rows) / n,
                total_wall_rejections=sum(int(r.get("gpd_wall_rejections", 0)) for r in rows),
                total_withdrawals=sum(int(r.get("gpd_withdrawals", 0)) for r in rows),
                all_replays_ok=all(bool(r.get("gpd_replay_ok", True)) for r in rows),
            )
        )
    return summaries


def render_markdown_report(
    summaries: Sequence[GroupSummary],
    *,
    dataset_label: str,
    dry_run: bool,
    paper_count: int,
    question_count: int,
    wall_single: int,
    wall_corpus: int,
    decision_model: str = "gemini-decision-2",
    decontext_note: str | None = None,
) -> str:
    mode_tag = "DRY RUN (Synthetic Fixture — Zero API Calls)" if dry_run else "LIVE QASPER RUN"
    total_recorded = sum(s.total_cost_usd for s in summaries)
    lines = [
        f"# QASPER Retrieval Benchmark Report — {mode_tag}",
        "",
        f"- **Dataset:** {dataset_label} ({paper_count} papers, {question_count} questions)",
        f"- **Decision model:** `{decision_model}` ($0.10 / 1M input, $0.00 output)",
        (
            "- **Generators:** `gemini-4-hydrogen` ($1.50 / $7.50, cached $0.075) · "
            "`gemini-4-neon` ($3.00 / $15.00, cached $0.15)"
        ),
        f"- **GPD token walls:** single = `{wall_single}` · corpus = `{wall_corpus}` tokens",
        (
            f"- **Cost accounting:** Total USD includes 100% of `{decision_model}` routing "
            "tokens + generator input (with cached rate when cached) + output/thinking tokens. "
            f"**Total billed across recorded rows:** `${total_recorded:.3f}`."
        ),
        "",
    ]

    for mode, title in (
        ("single", "Single-Paper Mode"),
        ("corpus", "Multi-Paper Corpus Mode"),
    ):
        mode_rows = [s for s in summaries if s.mode == mode]
        if not mode_rows:
            continue
        has_cached = any(s.mean_cached_input_tokens > 0 for s in mode_rows)
        lines.append(f"## {title}")
        lines.append("")
        if has_cached:
            lines.append(
                "| Generator | Arm | N | Answer F1 | Ev Recall | Judge | "
                "Avg Gen In | Avg Cached | Avg Think | Avg Dec In | "
                "Billed / 100 Qs | Uncached / 100 Qs | Avg Latency (ms) |"
            )
            lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        else:
            lines.append(
                "| Generator | Arm | N | Answer F1 | Ev Recall | Judge | "
                "Avg Gen In | Avg Think | Avg Dec In | Cost / 100 Qs | Avg Latency (ms) |"
            )
            lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for s in mode_rows:
            ev = f"{s.mean_ev_recall:.3f}" if s.mean_ev_recall is not None else "—"
            jg = f"{s.mean_judge:.3f}" if s.mean_judge is not None else "—"
            if has_cached:
                lines.append(
                    f"| `{s.model}` | `{s.arm}` | {s.n} | {s.mean_f1:.3f} | {ev} | {jg} | "
                    f"{s.mean_gen_input_tokens:,.0f} | {s.mean_cached_input_tokens:,.0f} | "
                    f"{s.mean_thinking_tokens:,.0f} | {s.mean_dec_input_tokens:,.0f} | "
                    f"${s.cost_per_100_usd:.3f} | ${s.uncached_cost_per_100_usd:.3f} | "
                    f"{s.mean_latency_ms:,.1f} |"
                )
            else:
                lines.append(
                    f"| `{s.model}` | `{s.arm}` | {s.n} | {s.mean_f1:.3f} | {ev} | {jg} | "
                    f"{s.mean_gen_input_tokens:,.0f} | {s.mean_thinking_tokens:,.0f} | "
                    f"{s.mean_dec_input_tokens:,.0f} | ${s.cost_per_100_usd:.3f} | "
                    f"{s.mean_latency_ms:,.1f} |"
                )
        lines.append("")

    gpd_rows = [s for s in summaries if s.arm == "gpd"]
    if gpd_rows:
        lines.append("## GPD Engine Diagnostics")
        lines.append("")
        lines.append(
            "| Mode | Generator | Avg Turns | Wall Rejections | Withdrawals | Replay Verified |"
        )
        lines.append("|---|---|---:|---:|---:|---|")
        for s in gpd_rows:
            replay = "✅ 100%" if s.all_replays_ok else "❌ FAILED"
            lines.append(
                f"| `{s.mode}` | `{s.model}` | {s.mean_turns:.2f} | "
                f"{s.total_wall_rejections} | {s.total_withdrawals} | {replay} |"
            )
        lines.append("")

    if decontext_note:
        lines.append(decontext_note.rstrip())
        lines.append("")

    return "\n".join(lines)
