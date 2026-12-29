"""Resumable CLI runner for the QASPER Retrieval Benchmark.

Features:
  - Per-call JSONL persistence and automatic resume (zero lost work on interruption)
  - Pre-run cost preflight table (estimated remaining USD before the first API call)
  - Live per-call progress, token counts, running cost, and ETA
  - Hard `--max-cost-usd` session circuit breaker
  - Context-first prompt layout + arm-grouped loop for Gemini 4 implicit prefix caching (95% off)
  - Sidecar GPD episode cache so Hydrogen & Neon reuse identical `gemini-decision-2` traces
  - `--report-only` mode to render REPORT.md from existing JSONL at $0 cost
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Any

from .baselines import ChunkRagBaseline, FullContextBaseline
from .dataset import (
    Paper,
    Question,
    download_qasper_dev,
    load_qasper_json,
    sample_benchmark_subset,
    synthetic_qasper_fixture,
)
from .decontextualize import (
    DecontextualizedQuestion,
    build_decontext_report_note,
    decontextualize_corpus_questions,
    load_decontext_cache,
)
from .gpd_host import GpdRetrievalHost, GpdRunOutcome, HostConfig
from .metrics import (
    evidence_recall,
    qasper_answer_f1,
    render_markdown_report,
    summarize_records,
)
from .models import (
    DEFAULT_DECISION_MODEL,
    DecisionBackend,
    DryRunDecisionBackend,
    DryRunGeneratorBackend,
    GeminiDecisionBackend,
    GeminiGeneratorBackend,
    GeneratorBackend,
    pricing_for,
    resolve_model_id,
)
from .qasper_provider import PaperProvider, QasperCorpusProvider, format_scent_tree_preview
from .scents import (
    DEFAULT_PRECOMPUTE_MODEL,
    PaperScents,
    compute_corpus_idf,
    precompute_corpus_scents,
)

ALL_ARMS = ("full", "chunk_k5", "chunk_k10", "gpd")
DEFAULT_THINKING_LEVEL = "medium"
DEFAULT_CONCURRENCY = 4


def _normalize_thinking_level(level: str | None) -> str | None:
    if level is None:
        return None
    norm = level.strip().lower()
    return None if norm in ("", "none") else norm


def _load_existing_keys(
    path: pathlib.Path,
) -> tuple[list[dict[str, Any]], set[tuple[str, str, str, str]]]:
    records: list[dict[str, Any]] = []
    keys: set[tuple[str, str, str, str]] = set()
    if not path.exists():
        return records, keys
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        records.append(r)
        keys.add((r["mode"], r["model"], r["arm"], r["question_id"]))
    return records, keys


def _load_gpd_cache(path: pathlib.Path) -> dict[tuple[str, str], GpdRunOutcome]:
    cache: dict[tuple[str, str], GpdRunOutcome] = {}
    if not path.exists():
        return cache
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        cache[(d["mode"], d["question_id"])] = GpdRunOutcome(
            context_text=d["context_text"],
            disclosed_units=tuple(d["disclosed_units"]),
            withdrawn_units=tuple(d["withdrawn_units"]),
            spent_tokens=float(d["spent_tokens"]),
            turns=int(d["turns"]),
            wall_rejections=int(d["wall_rejections"]),
            withdrawals=int(d["withdrawals"]),
            decision_input_tokens=int(d["decision_input_tokens"]),
            decision_cost_usd=float(d["decision_cost_usd"]),
            decision_latency_ms=float(d["decision_latency_ms"]),
            replay_verified=bool(d["replay_verified"]),
        )
    return cache


def _save_gpd_cache_entry(
    path: pathlib.Path, mode: str, question_id: str, outcome: GpdRunOutcome
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "mode": mode,
        "question_id": question_id,
        "context_text": outcome.context_text,
        "disclosed_units": list(outcome.disclosed_units),
        "withdrawn_units": list(outcome.withdrawn_units),
        "spent_tokens": outcome.spent_tokens,
        "turns": outcome.turns,
        "wall_rejections": outcome.wall_rejections,
        "withdrawals": outcome.withdrawals,
        "decision_input_tokens": outcome.decision_input_tokens,
        "decision_cost_usd": outcome.decision_cost_usd,
        "decision_latency_ms": outcome.decision_latency_ms,
        "replay_verified": outcome.replay_verified,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()


@dataclass(frozen=True)
class PreflightEstimate:
    total_planned: int
    already_done: int
    remaining: int
    group_estimates: dict[tuple[str, str, str], tuple[int, float]]
    total_estimated_usd: float


def estimate_remaining_cost(
    *,
    existing_records: list[dict[str, Any]],
    done_keys: set[tuple[str, str, str, str]],
    modes: list[str],
    model_ids: list[str],
    arms: list[str],
    questions: list[Question],
    corpus_tokens: int,
    cache_corpus_full: bool,
) -> PreflightEstimate:
    """Estimate remaining session cost using observed averages from saved JSONL or defaults."""
    obs: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in existing_records:
        obs[(r["mode"], r["model"], r["arm"])].append(r)

    total_planned = len(modes) * len(model_ids) * len(arms) * len(questions)
    group_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    for mode in modes:
        for model_id in model_ids:
            for q in questions:
                for arm in arms:
                    if (mode, model_id, arm, q.question_id) not in done_keys:
                        group_counts[(mode, model_id, arm)] += 1

    group_estimates: dict[tuple[str, str, str], tuple[int, float]] = {}
    total_usd = 0.0
    for key, count in sorted(group_counts.items()):
        mode, model_id, arm = key
        p = pricing_for(model_id)
        rows = obs.get(key)
        if rows:
            avg_in = sum(int(r["gen_input_tokens"]) for r in rows) / len(rows)
            avg_out = sum(int(r["gen_output_tokens"]) for r in rows) / len(rows)
            avg_dec = sum(float(r["dec_cost_usd"]) for r in rows) / len(rows)
            cached = (
                int(avg_in * 0.99)
                if (mode == "corpus" and arm == "full" and cache_corpus_full)
                else 0
            )
            per_call = p.cost_usd(int(avg_in), int(avg_out), cached_input_tokens=cached) + avg_dec
        else:
            est_in = (
                corpus_tokens
                if (mode == "corpus" and arm == "full")
                else (6000 if arm == "full" else (4000 if arm == "chunk_k10" else 2000))
            )
            est_out = 1500
            cached = est_in if (mode == "corpus" and arm == "full" and cache_corpus_full) else 0
            dec_cost = 0.0012 if arm == "gpd" else 0.0
            per_call = p.cost_usd(est_in, est_out, cached_input_tokens=cached) + dec_cost
        est = per_call * count
        group_estimates[key] = (count, est)
        total_usd += est

    remaining = sum(group_counts.values())
    return PreflightEstimate(
        total_planned=total_planned,
        already_done=total_planned - remaining,
        remaining=remaining,
        group_estimates=group_estimates,
        total_estimated_usd=total_usd,
    )


def _format_eta(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    mins, secs = divmod(int(seconds), 60)
    if mins < 60:
        return f"{mins}m{secs:02d}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h{mins:02d}m"


def _print_preflight(
    est: PreflightEstimate,
    *,
    cache_corpus_full: bool,
    max_cost_usd: float | None,
    thinking_level: str | None = DEFAULT_THINKING_LEVEL,
    concurrency: int = DEFAULT_CONCURRENCY,
    decision_model: str = DEFAULT_DECISION_MODEL,
    max_turns: int | None = None,
) -> None:
    print(
        f"\n=== Preflight: {est.already_done}/{est.total_planned} done, "
        f"{est.remaining} remaining ===",
        flush=True,
    )
    cache_state = (
        "ON (Gemini 4 implicit prefix caching, arm-grouped)" if cache_corpus_full else "OFF"
    )
    print(f"Prefix caching for corpus/full: {cache_state}", flush=True)
    turns_label = "unlimited (None)" if max_turns is None else str(max_turns)
    print(
        f"Decision model: {resolve_model_id(decision_model)} · "
        f"Navigation depth/turns: {turns_label}",
        flush=True,
    )
    print(
        f"Thinking level: {thinking_level or 'provider default'} · "
        f"Concurrency: {concurrency} worker(s)",
        flush=True,
    )
    if max_cost_usd is not None:
        print(f"Hard session budget guard: ${max_cost_usd:.2f}", flush=True)
    for (mode, model_id, arm), (cnt, usd) in est.group_estimates.items():
        print(
            f"  - {mode:<7} {model_id:<20} {arm:<10} {cnt:>4} calls  est=${usd:>6.2f}", flush=True
        )
    print(f"Estimated remaining session cost: ${est.total_estimated_usd:.2f}\n", flush=True)


def run_benchmark(
    *,
    papers: dict[str, Paper],
    questions: list[Question],
    modes: list[str],
    models: list[str],
    arms: list[str] | None = None,
    dry_run: bool,
    wall_single: int,
    wall_corpus: int,
    output_path: pathlib.Path,
    report_path: pathlib.Path | None,
    dataset_label: str,
    run_judge: bool = True,
    cache_corpus_full: bool = True,
    max_cost_usd: float | None = None,
    thinking_level: str | None = DEFAULT_THINKING_LEVEL,
    thinking_budget: int | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
    decision_model: str = DEFAULT_DECISION_MODEL,
    max_turns: int | None = None,
    search_count: int = 30,
    scent_cache_path: pathlib.Path | None = None,
    precompute_model: str = DEFAULT_PRECOMPUTE_MODEL,
    decontextualize_corpus: bool = True,
    corpus_questions_cache_path: pathlib.Path | None = None,
    gpd_cache_path: pathlib.Path | None = None,
    report_only: bool = False,
    quiet: bool = False,
) -> list[dict[str, Any]]:
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    norm_thinking_level = _normalize_thinking_level(thinking_level)
    resolved_decision = resolve_model_id(decision_model)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    records, done_keys = _load_existing_keys(output_path)
    active_arms = list(ALL_ARMS) if arms is None else list(arms)
    cq_cache_path = corpus_questions_cache_path or output_path.with_suffix(".corpus-questions.json")

    if report_only:
        sidecar_cq = output_path.with_suffix(".corpus-questions.json")
        eff_cq_path = cq_cache_path if cq_cache_path.exists() else sidecar_cq
        decontext_note = None
        if decontextualize_corpus and eff_cq_path.exists():
            loaded_cq = load_decontext_cache(eff_cq_path)
            ordered_qids = (
                [q.question_id for q in questions]
                if questions
                else list(dict.fromkeys(str(r["question_id"]) for r in records))
            )
            sub_cq = (
                {qid: loaded_cq[qid] for qid in ordered_qids if qid in loaded_cq}
                if ordered_qids
                else dict(loaded_cq)
            )
            if sub_cq:
                decontext_note = build_decontext_report_note(sub_cq)
        paper_cnt = len(papers) if papers else len({str(r["paper_id"]) for r in records})
        question_cnt = (
            len(questions) if questions else len({str(r["question_id"]) for r in records})
        )
        summaries = summarize_records(records)
        md = render_markdown_report(
            summaries,
            dataset_label=dataset_label,
            dry_run=dry_run,
            paper_count=paper_cnt,
            question_count=question_cnt,
            wall_single=wall_single,
            wall_corpus=wall_corpus,
            decision_model=resolved_decision,
            decontext_note=decontext_note,
        )
        if report_path is not None:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(md, encoding="utf-8")
        if not quiet:
            print(md, flush=True)
        return records

    model_ids = [resolve_model_id(m) for m in models]
    full_base = FullContextBaseline(papers)
    corpus_ctx = full_base.retrieve_corpus() if "corpus" in modes else None
    corpus_tokens = corpus_ctx.estimated_context_tokens if corpus_ctx else 0

    preflight = estimate_remaining_cost(
        existing_records=records,
        done_keys=done_keys,
        modes=modes,
        model_ids=model_ids,
        arms=active_arms,
        questions=questions,
        corpus_tokens=corpus_tokens,
        cache_corpus_full=cache_corpus_full,
    )
    if not quiet:
        _print_preflight(
            preflight,
            cache_corpus_full=cache_corpus_full,
            max_cost_usd=max_cost_usd,
            thinking_level=norm_thinking_level,
            concurrency=concurrency,
            decision_model=resolved_decision,
            max_turns=max_turns,
        )

    corpus_q_map: dict[str, DecontextualizedQuestion] = {}
    if "corpus" in modes and decontextualize_corpus:
        corpus_q_map, _ = decontextualize_corpus_questions(
            papers,
            questions,
            cq_cache_path,
            model_name=precompute_model,
            dry_run=dry_run,
            concurrency=concurrency,
            quiet=quiet,
        )
    decontext_note = build_decontext_report_note(corpus_q_map) if corpus_q_map else None

    if preflight.remaining == 0:
        summaries = summarize_records(records)
        md = render_markdown_report(
            summaries,
            dataset_label=dataset_label,
            dry_run=dry_run,
            paper_count=len(papers),
            question_count=len(questions),
            wall_single=wall_single,
            wall_corpus=wall_corpus,
            decision_model=resolved_decision,
            decontext_note=decontext_note,
        )
        if report_path is not None:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(md, encoding="utf-8")
        if not quiet:
            print(md, flush=True)
        return records

    decision: DecisionBackend = (
        DryRunDecisionBackend(resolved_decision)
        if dry_run
        else GeminiDecisionBackend(resolved_decision)
    )
    generators: dict[str, GeneratorBackend] = {
        resolve_model_id(m): (
            DryRunGeneratorBackend(
                m, thinking_level=norm_thinking_level, thinking_budget=thinking_budget
            )
            if dry_run
            else GeminiGeneratorBackend(
                m, thinking_level=norm_thinking_level, thinking_budget=thinking_budget
            )
        )
        for m in models
    }

    scents_by_paper: dict[str, PaperScents] = {}
    if "gpd" in active_arms:
        sc_path = scent_cache_path or output_path.with_suffix(".scents.json")
        scents_by_paper, _ = precompute_corpus_scents(
            papers,
            sc_path,
            model_name=precompute_model,
            dry_run=dry_run,
            concurrency=concurrency,
            quiet=quiet,
        )

    chunk_base = ChunkRagBaseline(papers)
    corpus_idf = compute_corpus_idf(papers)
    single_providers: dict[str, PaperProvider] = {
        pid: PaperProvider(paper, precomputed=scents_by_paper.get(pid), idf=corpus_idf)
        for pid, paper in papers.items()
    }
    corpus_provider = QasperCorpusProvider(papers, scents_by_paper=scents_by_paper)

    sidecar_path = gpd_cache_path or output_path.with_suffix(".gpd-episodes.jsonl")
    gpd_cache = _load_gpd_cache(sidecar_path)

    state_lock = threading.Lock()
    session_cost = 0.0
    cumulative_cost = sum(float(r["total_cost_usd"]) for r in records)
    session_done = 0
    started = time.perf_counter()
    budget_hit = False

    def _run_one(
        mode: str,
        model_id: str,
        gen: GeneratorBackend,
        host: GpdRetrievalHost,
        arm: str,
        q: Question,
    ) -> tuple[dict[str, Any], float, float, tuple[str, str, str, str]]:
        dec_tokens = 0
        dec_cost = 0.0
        dec_cost_charged = 0.0
        dec_latency = 0.0
        gpd_turns = 0
        gpd_wall_rej = 0
        gpd_withdrawals = 0
        gpd_replay_ok = True

        # Single-paper mode always uses raw verbatim QASPER questions; Corpus mode uses the
        # topic-decontextualized question identically across all four arms when enabled.
        dectx = corpus_q_map.get(q.question_id) if mode == "corpus" else None
        q_text = dectx.corpus_question if dectx is not None else q.question
        q_rewritten = bool(dectx.rewritten) if dectx is not None else False

        if arm == "full":
            if mode == "single":
                ctx = full_base.retrieve_single(q.paper_id)
            else:
                assert corpus_ctx is not None
                ctx = corpus_ctx
            context_text = ctx.context_text
        elif arm in ("chunk_k5", "chunk_k10"):
            k = 5 if arm == "chunk_k5" else 10
            ctx = (
                chunk_base.retrieve_single(q.paper_id, q_text, k=k)
                if mode == "single"
                else chunk_base.retrieve_corpus(q_text, k=k)
            )
            context_text = ctx.context_text
        else:
            gkey = (mode, q.question_id)
            with state_lock:
                cached_outcome = gpd_cache.get(gkey)
            if cached_outcome is not None:
                outcome = cached_outcome
                dec_cost_charged = 0.0
            else:
                outcome = (
                    host.run_single(single_providers[q.paper_id], q_text)
                    if mode == "single"
                    else host.run_corpus(corpus_provider, q_text)
                )
                if not outcome.replay_verified:
                    raise RuntimeError(f"Episode.replay mismatch on {mode}/{q.question_id}!")
                with state_lock:
                    if gkey not in gpd_cache:
                        gpd_cache[gkey] = outcome
                        _save_gpd_cache_entry(sidecar_path, mode, q.question_id, outcome)
                dec_cost_charged = outcome.decision_cost_usd
            context_text = outcome.context_text
            dec_tokens = outcome.decision_input_tokens
            dec_cost = outcome.decision_cost_usd
            dec_latency = outcome.decision_latency_ms
            gpd_turns = outcome.turns
            gpd_wall_rej = outcome.wall_rejections
            gpd_withdrawals = outcome.withdrawals
            gpd_replay_ok = outcome.replay_verified

        gen_res = gen.generate(q_text, context_text)
        f1 = qasper_answer_f1(gen_res.answer, q.answers)
        ev_rec = evidence_recall(context_text, q.all_evidence)
        judge_prob = None
        judge_cost = 0.0
        if run_judge:
            j = decision.judge_answer(q_text, q.answers, gen_res.answer)
            judge_prob = j.correct_prob
            judge_cost = j.cost_usd

        call_total_usd = gen_res.cost_usd + dec_cost
        uncached_total_usd = (gen_res.uncached_cost_usd or gen_res.cost_usd) + dec_cost
        billed_this_session = (
            gen_res.cost_usd + (dec_cost_charged if arm == "gpd" else 0.0) + judge_cost
        )
        rec: dict[str, Any] = {
            "mode": mode,
            "model": model_id,
            "arm": arm,
            "question_id": q.question_id,
            "paper_id": q.paper_id,
            "answer_type": q.primary_type,
            "prediction": gen_res.answer,
            "answer_f1": round(f1, 4),
            "evidence_recall": round(ev_rec, 4) if ev_rec is not None else None,
            "judge_prob": round(judge_prob, 4) if judge_prob is not None else None,
            "gen_input_tokens": gen_res.input_tokens,
            "cached_input_tokens": gen_res.cached_input_tokens,
            "gen_output_tokens": gen_res.output_tokens,
            "gen_thinking_tokens": gen_res.thinking_tokens,
            "dec_input_tokens": dec_tokens,
            "gen_cost_usd": round(gen_res.cost_usd, 6),
            "dec_cost_usd": round(dec_cost, 6),
            "total_cost_usd": round(call_total_usd, 6),
            "uncached_total_cost_usd": round(uncached_total_usd, 6),
            "total_latency_ms": round(gen_res.latency_ms + dec_latency, 2),
            "gpd_turns": gpd_turns,
            "gpd_wall_rejections": gpd_wall_rej,
            "gpd_withdrawals": gpd_withdrawals,
            "gpd_replay_ok": gpd_replay_ok,
            "thinking_level": norm_thinking_level,
            "thinking_budget": thinking_budget,
            "corpus_question_rewritten": q_rewritten,
        }
        return rec, billed_this_session, call_total_usd, (mode, model_id, arm, q.question_id)

    def _record_result(
        out: Any,
        rec: dict[str, Any],
        billed_this_session: float,
        call_total_usd: float,
        key: tuple[str, str, str, str],
    ) -> bool:
        nonlocal session_cost, cumulative_cost, session_done, budget_hit
        with state_lock:
            out.write(json.dumps(rec) + "\n")
            out.flush()
            records.append(rec)
            done_keys.add(key)
            session_cost += billed_this_session
            cumulative_cost += call_total_usd
            session_done += 1

            if not quiet:
                elapsed = time.perf_counter() - started
                rate = elapsed / max(session_done, 1)
                left = max(0, preflight.remaining - session_done)
                overall_done = preflight.already_done + session_done
                pct = (overall_done / max(preflight.total_planned, 1)) * 100.0
                cached_tok = int(rec["cached_input_tokens"])
                cache_tag = f" cached={cached_tok:,}" if cached_tok else ""
                print(
                    f"[{overall_done}/{preflight.total_planned} {pct:5.1f}%] "
                    f"{rec['mode']} | {rec['model']} | {rec['arm']:<9} | "
                    f"{rec['question_id'][:8]} | "
                    f"in={rec['gen_input_tokens']:,}{cache_tag} "
                    f"out={rec['gen_output_tokens']:,}(thk={rec['gen_thinking_tokens']:,}) "
                    f"| +${call_total_usd:.4f} | run=${session_cost:.3f} "
                    f"tot=${cumulative_cost:.2f} | ETA {_format_eta(rate * left)}",
                    flush=True,
                )

            if max_cost_usd is not None and session_cost >= max_cost_usd and not budget_hit:
                budget_hit = True
                if not quiet:
                    print(
                        f"\nBUDGET CAP REACHED: session spend ${session_cost:.3f} "
                        f">= limit ${max_cost_usd:.2f}. Stopping cleanly; "
                        f"{len(records)} records safely saved.",
                        flush=True,
                    )
            return budget_hit

    with output_path.open("a", encoding="utf-8") as out:
        for mode in modes:
            if budget_hit:
                break
            wall = wall_single if mode == "single" else wall_corpus
            host = GpdRetrievalHost(
                decision,
                HostConfig(
                    wall_tokens=wall,
                    max_turns=max_turns,
                    search_count=search_count,
                ),
            )

            for model_id, gen in generators.items():
                if budget_hit:
                    break
                # Group by arm on the outside so `full` calls fire back-to-back on the exact
                # same context prefix, maximizing Gemini 4 implicit prefix cache hits (95% off).
                for arm in active_arms:
                    if budget_hit:
                        break
                    pending_qs = [
                        q
                        for q in questions
                        if (mode, model_id, arm, q.question_id) not in done_keys
                    ]
                    if not pending_qs:
                        continue

                    if concurrency == 1:
                        for q in pending_qs:
                            if max_cost_usd is not None and session_cost >= max_cost_usd:
                                budget_hit = True
                                break
                            rec, billed, total_usd, key = _run_one(
                                mode, model_id, gen, host, arm, q
                            )
                            if _record_result(out, rec, billed, total_usd, key):
                                break
                        continue

                    # Prime the first corpus/full request before fanning out across workers so
                    # the prefix cache is warmed instead of triggering N simultaneous cold misses.
                    if mode == "corpus" and arm == "full" and cache_corpus_full:
                        if max_cost_usd is not None and session_cost >= max_cost_usd:
                            budget_hit = True
                            break
                        first_q, pending_qs = pending_qs[0], pending_qs[1:]
                        rec, billed, total_usd, key = _run_one(
                            mode, model_id, gen, host, arm, first_q
                        )
                        if _record_result(out, rec, billed, total_usd, key) or not pending_qs:
                            continue

                    with ThreadPoolExecutor(max_workers=concurrency) as pool:
                        q_iter = iter(pending_qs)
                        in_flight: set[
                            Future[tuple[dict[str, Any], float, float, tuple[str, str, str, str]]]
                        ] = set()

                        while len(in_flight) < concurrency and not budget_hit:
                            if max_cost_usd is not None and session_cost >= max_cost_usd:
                                break
                            nxt = next(q_iter, None)
                            if nxt is None:
                                break
                            fut = pool.submit(_run_one, mode, model_id, gen, host, arm, nxt)
                            in_flight.add(fut)

                        while in_flight:
                            done_futs, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
                            for fut in done_futs:
                                rec, billed, total_usd, key = fut.result()
                                _record_result(out, rec, billed, total_usd, key)
                            while not budget_hit and len(in_flight) < concurrency:
                                if max_cost_usd is not None and session_cost >= max_cost_usd:
                                    break
                                nxt = next(q_iter, None)
                                if nxt is None:
                                    break
                                fut = pool.submit(_run_one, mode, model_id, gen, host, arm, nxt)
                                in_flight.add(fut)

    summaries = summarize_records(records)
    md = render_markdown_report(
        summaries,
        dataset_label=dataset_label,
        dry_run=dry_run,
        paper_count=len(papers),
        question_count=len(questions),
        wall_single=wall_single,
        wall_corpus=wall_corpus,
        decision_model=resolved_decision,
        decontext_note=decontext_note,
    )
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(md, encoding="utf-8")
    if not quiet:
        print("\n" + md, flush=True)
    return records


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="QASPER Retrieval Benchmark (GPD)")
    p.add_argument("--dry-run", action="store_true", help="Run offline on synthetic fixture.")
    p.add_argument("--download-qasper", action="store_true", help="Download qasper-dev-v0.3.json.")
    p.add_argument("--qasper-path", type=pathlib.Path, help="Path to qasper-dev-v0.3.json.")
    p.add_argument("--cache-dir", type=pathlib.Path, default=pathlib.Path(".cache"))
    p.add_argument("--limit", type=int, default=100, help="Number of questions to evaluate.")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--mode", choices=["single", "corpus", "both"], default="both")
    p.add_argument("--models", default="hydrogen,neon", help="Comma-separated generator models.")
    p.add_argument(
        "--arms",
        default=",".join(ALL_ARMS),
        help="Comma-separated arms: full,chunk_k5,chunk_k10,gpd",
    )
    p.add_argument("--wall-single", type=int, default=2000)
    p.add_argument("--wall-corpus", type=int, default=2800)
    p.add_argument(
        "--cache-corpus-full",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "Prime and group corpus/full requests for Gemini 4 implicit prefix caching "
            "(default: enabled, 95% input discount)."
        ),
    )
    p.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="Hard session USD cap; stops cleanly before exceeding this spend.",
    )
    p.add_argument(
        "--thinking-level",
        choices=["none", "minimal", "low", "medium", "high", "xhigh"],
        default=DEFAULT_THINKING_LEVEL,
        help=(
            f"Gemini 4 thinking level (default: {DEFAULT_THINKING_LEVEL}; "
            "pass 'none' for provider default)."
        ),
    )
    p.add_argument(
        "--thinking-budget",
        type=int,
        default=None,
        help="Optional explicit thinking token budget.",
    )
    p.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"Concurrent worker threads per arm (default: {DEFAULT_CONCURRENCY}).",
    )
    p.add_argument(
        "--decision-model",
        default=DEFAULT_DECISION_MODEL,
        help=f"Decision model for GPD routing & judging (default: {DEFAULT_DECISION_MODEL}).",
    )
    p.add_argument(
        "--max-turns",
        type=int,
        default=None,
        help="Optional navigation turn cap (default: None = unlimited depth/turns).",
    )
    p.add_argument(
        "--search-count",
        type=int,
        default=30,
        help="Number of candidate papers returned by corpus Search (default: 30).",
    )
    p.add_argument(
        "--scent-cache",
        type=pathlib.Path,
        default=pathlib.Path(".cache/gpd-scents-hydrogen.json"),
        help="Path to cached precomputed Hydrogen scents JSON.",
    )
    p.add_argument(
        "--precompute-model",
        default=DEFAULT_PRECOMPUTE_MODEL,
        help=f"Model used to precompute compressed scents (default: {DEFAULT_PRECOMPUTE_MODEL}).",
    )
    p.add_argument(
        "--precompute-only",
        action="store_true",
        help="Precompute compressed scents for the sampled corpus and exit without running QA.",
    )
    p.add_argument(
        "--show-scent-examples",
        type=int,
        default=0,
        help="Print N full-depth paper tree scent previews after loading/precomputing scents.",
    )
    p.add_argument(
        "--decontextualize-corpus",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "Apply topic-level decontextualization to paper-referential questions in "
            "corpus mode identically across all four arms (default: enabled)."
        ),
    )
    p.add_argument(
        "--corpus-questions-cache",
        type=pathlib.Path,
        default=pathlib.Path(".cache/qasper-corpus-questions.json"),
        help="Path to cached decontextualized corpus questions JSON.",
    )
    p.add_argument(
        "--show-corpus-questions",
        type=int,
        default=0,
        help="Print N rewritten before/after corpus question examples after precomputing.",
    )
    p.add_argument("--gpd-cache", type=pathlib.Path, default=None)
    p.add_argument("--skip-judge", action="store_true")
    p.add_argument(
        "--report-only",
        action="store_true",
        help="Render --report from existing --output JSONL without making API calls.",
    )
    p.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt.")
    p.add_argument("--output", type=pathlib.Path, default=pathlib.Path("results/run.jsonl"))
    p.add_argument("--report", type=pathlib.Path, default=pathlib.Path("REPORT.md"))
    args = p.parse_args(argv)

    if args.dry_run:
        papers, all_qs = synthetic_qasper_fixture()
        papers, qs = sample_benchmark_subset(papers, all_qs, limit=args.limit, seed=args.seed)
        label = "Synthetic QASPER fixture"
    elif (
        args.report_only
        and (args.qasper_path is None or not args.qasper_path.exists())
        and not args.download_qasper
    ):
        if not args.output.exists():
            p.error(f"--report-only output file not found: {args.output}")
        papers, qs = {}, []
        label = "QASPER dev v0.3 (qasper-dev-v0.3.json)"
    else:
        qpath = args.qasper_path
        if qpath is None:
            if not args.download_qasper:
                p.error("Provide --dry-run, --qasper-path, or --download-qasper.")
            qpath = download_qasper_dev(args.cache_dir)
        papers, all_qs = load_qasper_json(qpath)
        papers, qs = sample_benchmark_subset(papers, all_qs, limit=args.limit, seed=args.seed)
        label = f"QASPER dev v0.3 ({qpath.name})"

    modes = ["single", "corpus"] if args.mode == "both" else [args.mode]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    unknown = [a for a in arms if a not in ALL_ARMS]
    if unknown:
        p.error(f"Unknown arms: {unknown}; valid: {ALL_ARMS}")
    if args.concurrency < 1:
        p.error("--concurrency must be >= 1.")
    thinking_level = _normalize_thinking_level(args.thinking_level)

    if args.precompute_only or args.show_scent_examples > 0 or args.show_corpus_questions > 0:
        scents_by_paper, stats = precompute_corpus_scents(
            papers,
            args.scent_cache,
            model_name=args.precompute_model,
            dry_run=args.dry_run,
            concurrency=args.concurrency,
        )
        print(
            f"\nScent precomputation complete: {stats.computed_papers} computed, "
            f"{stats.cached_papers} cached ({stats.total_papers} total papers) | "
            f"in={stats.input_tokens:,} out={stats.output_tokens:,} cost=${stats.cost_usd:.4f} | "
            f"cache={args.scent_cache}",
            flush=True,
        )
        if args.decontextualize_corpus:
            cq_map, cq_stats = decontextualize_corpus_questions(
                papers,
                qs,
                args.corpus_questions_cache,
                model_name=args.precompute_model,
                dry_run=args.dry_run,
                concurrency=args.concurrency,
            )
            print(
                f"Corpus question decontextualization: {cq_stats.rewritten_count}/"
                f"{cq_stats.total_questions} rewritten ({cq_stats.unchanged_count} unchanged) | "
                f"computed={cq_stats.computed_questions} cached={cq_stats.cached_questions} | "
                f"cost=${cq_stats.cost_usd:.4f} | cache={args.corpus_questions_cache}",
                flush=True,
            )
            if args.show_corpus_questions > 0:
                print("\n=== Decontextualized Corpus Question Examples ===", flush=True)
                shown = 0
                for item in cq_map.values():
                    if not item.rewritten:
                        continue
                    shown += 1
                    print(f"  {shown:2d}. RAW : {item.raw_question}", flush=True)
                    print(f"      NEW : {item.corpus_question}", flush=True)
                    if shown >= args.show_corpus_questions:
                        break
        if args.show_scent_examples > 0:
            idf = compute_corpus_idf(papers)
            # Prioritize papers with deeper nesting so examples showcase full depth!
            ordered_pids = sorted(
                papers,
                key=lambda pid: (
                    -PaperProvider(
                        papers[pid], precomputed=scents_by_paper.get(pid), idf=idf
                    ).max_section_depth,
                    pid,
                ),
            )
            for pid in ordered_pids[: args.show_scent_examples]:
                prov = PaperProvider(papers[pid], precomputed=scents_by_paper.get(pid), idf=idf)
                print("\n" + format_scent_tree_preview(prov), flush=True)
        if args.precompute_only:
            return 0

    if not args.dry_run and not args.report_only and not args.yes and sys.stdin.isatty():
        existing, done_keys = _load_existing_keys(args.output)
        corpus_toks = (
            FullContextBaseline(papers).retrieve_corpus().estimated_context_tokens
            if "corpus" in modes
            else 0
        )
        est = estimate_remaining_cost(
            existing_records=existing,
            done_keys=done_keys,
            modes=modes,
            model_ids=[resolve_model_id(m) for m in models],
            arms=arms,
            questions=qs,
            corpus_tokens=corpus_toks,
            cache_corpus_full=args.cache_corpus_full,
        )
        if est.remaining > 0:
            _print_preflight(
                est,
                cache_corpus_full=args.cache_corpus_full,
                max_cost_usd=args.max_cost_usd,
                thinking_level=thinking_level,
                concurrency=args.concurrency,
                decision_model=args.decision_model,
                max_turns=args.max_turns,
            )
            reply = input("Proceed with live API calls? [y/N]: ").strip().lower()
            if reply not in ("y", "yes"):
                print("Aborted before making any API calls.")
                return 1

    run_benchmark(
        papers=papers,
        questions=qs,
        modes=modes,
        models=models,
        arms=arms,
        dry_run=args.dry_run,
        wall_single=args.wall_single,
        wall_corpus=args.wall_corpus,
        output_path=args.output,
        report_path=args.report,
        dataset_label=label,
        run_judge=not args.skip_judge,
        cache_corpus_full=args.cache_corpus_full,
        max_cost_usd=args.max_cost_usd,
        thinking_level=thinking_level,
        thinking_budget=args.thinking_budget,
        concurrency=args.concurrency,
        decision_model=args.decision_model,
        max_turns=args.max_turns,
        search_count=args.search_count,
        scent_cache_path=args.scent_cache,
        precompute_model=args.precompute_model,
        decontextualize_corpus=args.decontextualize_corpus,
        corpus_questions_cache_path=args.corpus_questions_cache,
        gpd_cache_path=args.gpd_cache,
        report_only=args.report_only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
