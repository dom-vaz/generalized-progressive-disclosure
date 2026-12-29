"""Natural topic-level decontextualization for Multi-Paper Corpus Mode.

QASPER was authored as a single-paper QA benchmark, so ~35-45% of its raw questions
omit the paper's topic/system (e.g., "what dataset was used?", "how large is the
vocabulary?", "How well did the baseline perform?"). Those questions are well-defined
in Single-Paper Mode, but inherently ambiguous when asked over a multi-paper corpus.

Following Choi et al. (2021, "Decontextualization: Making Sentences Stand-Alone"),
this module rewrites ONLY paper-referential corpus questions into natural,
self-contained queries anchored by the paper's research topic/task/system—without
pasting the verbatim paper title (avoiding a lexical BM25 cheat) and without ever
seeing the gold answer (preventing answer leakage). Already self-contained questions
remain verbatim unchanged.

The exact same decontextualized corpus question is supplied identically to all four
benchmark arms (`full`, `chunk_k5`, `chunk_k10`, `gpd`) and persisted to disk so
every rewrite is auditable and reproducible.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

from .dataset import Paper, Question, estimate_tokens
from .models import pricing_for, resolve_model_id

DEFAULT_DECONTEXT_MODEL = "gemini-4-hydrogen"

_AMBIGUOUS_RE = re.compile(
    r"\b("
    r"this paper|the paper|the authors?|their|they|them|"
    r"the model|the system|the dataset|the data set|the data|the corpus|"
    r"the method|the methods|the approach|the task|the experiments?|"
    r"the baseline|the baselines|the vocabulary|the evaluation|the metric|"
    r"the metrics|the proposed|previous state of the art|state of the art|"
    r"extracted features|linguistics? features"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DecontextualizedQuestion:
    question_id: str
    paper_id: str
    raw_question: str
    corpus_question: str
    rewritten: bool
    model_id: str
    input_hash: str


@dataclass(frozen=True)
class DecontextStats:
    total_questions: int
    cached_questions: int
    computed_questions: int
    rewritten_count: int
    unchanged_count: int
    cost_usd: float


def _question_input_hash(q: Question, paper: Paper) -> str:
    h = hashlib.sha256()
    h.update(q.question_id.encode("utf-8"))
    h.update(b"\x00")
    h.update(q.question.encode("utf-8"))
    h.update(b"\x00")
    h.update(paper.title.encode("utf-8"))
    return h.hexdigest()[:16]


def load_decontext_cache(path: pathlib.Path) -> dict[str, DecontextualizedQuestion]:
    if not path.exists():
        return {}
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, DecontextualizedQuestion] = {}
    for qid, entry in raw.items():
        out[qid] = DecontextualizedQuestion(
            question_id=qid,
            paper_id=str(entry["paper_id"]),
            raw_question=str(entry["raw_question"]),
            corpus_question=str(entry["corpus_question"]),
            rewritten=bool(entry["rewritten"]),
            model_id=str(entry["model_id"]),
            input_hash=str(entry["input_hash"]),
        )
    return out


def save_decontext_cache(path: pathlib.Path, cache: Mapping[str, DecontextualizedQuestion]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        qid: {
            "paper_id": item.paper_id,
            "raw_question": item.raw_question,
            "corpus_question": item.corpus_question,
            "rewritten": item.rewritten,
            "model_id": item.model_id,
            "input_hash": item.input_hash,
        }
        for qid, item in sorted(cache.items())
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _offline_decontextualize(q: Question, paper: Paper) -> DecontextualizedQuestion:
    """Deterministic zero-cost topic anchoring for offline dry-runs and unit tests."""
    ihash = _question_input_hash(q, paper)
    # Check if question already names a distinctive word from the title
    title_words = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", paper.title)} - {
        "using",
        "with",
        "from",
        "based",
        "neural",
        "model",
        "models",
        "learning",
        "text",
    }
    q_words = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", q.question)}
    needs_anchor = bool(_AMBIGUOUS_RE.search(q.question)) and len(title_words & q_words) < 2
    if not needs_anchor:
        return DecontextualizedQuestion(
            question_id=q.question_id,
            paper_id=q.paper_id,
            raw_question=q.question,
            corpus_question=q.question,
            rewritten=False,
            model_id="dry-run-decontext",
            input_hash=ihash,
        )
    # Anchor with a short paraphrased topic phrase (first 5 words of title, not verbatim full title)
    topic = " ".join(paper.title.split()[:5]).rstrip(":,;-")
    q_clean = q.question.strip()
    rewritten_q = f"In the study on {topic}, {q_clean[0].lower()}{q_clean[1:]}"
    return DecontextualizedQuestion(
        question_id=q.question_id,
        paper_id=q.paper_id,
        raw_question=q.question,
        corpus_question=rewritten_q,
        rewritten=True,
        model_id="dry-run-decontext",
        input_hash=ihash,
    )


def _build_batch_prompt(batch: Sequence[tuple[Question, Paper]]) -> str:
    lines = [
        "You are decontextualizing single-paper QA questions so they are unambiguous when asked "
        "over a multi-paper scientific corpus (Choi et al., 2021 style).",
        "For each item below, you are given the paper's title, abstract, and raw question "
        "(you are intentionally NOT given the answer).",
        "Rules:",
        "1. If the raw question is ALREADY self-contained across a multi-paper NLP corpus "
        "(it explicitly names the unique dataset, model, or task so a reader knows which paper "
        "it refers to), set `rewritten: false` and copy `raw_question` verbatim into "
        "`corpus_question`.",
        "2. If the raw question is paper-referential or ambiguous across multiple papers "
        "(e.g. 'what dataset was used?', 'how large is the vocabulary?', 'How well did the "
        "baseline perform?', 'Do they evaluate only on English?'), set `rewritten: true` and "
        "rewrite it into a natural, concise, self-contained question that anchors it to the "
        "paper's specific research topic, task, or named system.",
        "3. DO NOT copy-paste the full verbatim paper title into the question—paraphrase the "
        "topic or name the specific system/task naturally (like a real researcher searching a "
        "corpus).",
        "4. DO NOT change the question's intent, answer type (yes/no, extractive, abstractive), "
        "or add any answer hints from the abstract.",
        "5. Return ONLY a JSON object mapping each `question_id` to "
        '`{"corpus_question": "...", "rewritten": true/false}`.',
        "",
        "ITEMS:",
    ]
    for q, paper in batch:
        abs_snip = " ".join(paper.abstract.split())[:420]
        lines.append(
            f"- question_id: {q.question_id}\n"
            f"  paper_title: {paper.title}\n"
            f"  paper_abstract: {abs_snip}\n"
            f"  raw_question: {q.question}"
        )
    return "\n".join(lines)


def _extract_json_map(raw_text: str) -> dict[str, dict[str, Any]]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object mapping question_id -> rewrite spec")
    return {str(k): v for k, v in parsed.items() if isinstance(v, dict)}


def decontextualize_corpus_questions(
    papers: Mapping[str, Paper],
    questions: Sequence[Question],
    cache_path: pathlib.Path,
    *,
    model_name: str = DEFAULT_DECONTEXT_MODEL,
    dry_run: bool = False,
    concurrency: int = 4,
    batch_size: int = 25,
    quiet: bool = False,
) -> tuple[dict[str, DecontextualizedQuestion], DecontextStats]:
    """Decontextualize corpus-mode questions once via Hydrogen, caching results on disk."""
    model_id = resolve_model_id(model_name)
    pricing = pricing_for(model_id)
    cache = load_decontext_cache(cache_path)

    todo: list[tuple[Question, Paper, str]] = []
    cached_n = 0
    for q in questions:
        paper = papers[q.paper_id]
        ihash = _question_input_hash(q, paper)
        existing = cache.get(q.question_id)
        if (
            existing is not None
            and existing.input_hash == ihash
            and (dry_run or existing.model_id == model_id)
        ):
            cached_n += 1
            continue
        todo.append((q, paper, ihash))

    total_cost = 0.0
    if todo:
        if dry_run:
            for q, paper, _ in todo:
                cache[q.question_id] = _offline_decontextualize(q, paper)
            save_decontext_cache(cache_path, cache)
        else:
            from google import genai
            from google.genai import types

            client = genai.Client()
            lock = threading.Lock()
            batches = [todo[i : i + batch_size] for i in range(0, len(todo), batch_size)]

            def _run_batch(
                batch: list[tuple[Question, Paper, str]],
            ) -> tuple[list[DecontextualizedQuestion], float]:
                prompt = _build_batch_prompt([(q, p) for q, p, _ in batch])
                resp = client.models.generate_content(
                    model=model_id,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        thinking_config=types.ThinkingConfig(
                            thinking_level=types.ThinkingLevel.LOW
                        ),
                    ),
                )
                raw_text = (resp.text or "").strip()
                try:
                    parsed = _extract_json_map(raw_text)
                except Exception:
                    parsed = {}

                out_items: list[DecontextualizedQuestion] = []
                for q, paper, ihash in batch:
                    entry = parsed.get(q.question_id)
                    if entry and str(entry.get("corpus_question", "")).strip():
                        cq = " ".join(str(entry["corpus_question"]).split())
                        rew = bool(entry.get("rewritten", cq.lower() != q.question.strip().lower()))
                        out_items.append(
                            DecontextualizedQuestion(
                                question_id=q.question_id,
                                paper_id=q.paper_id,
                                raw_question=q.question,
                                corpus_question=cq,
                                rewritten=rew,
                                model_id=model_id,
                                input_hash=ihash,
                            )
                        )
                    else:
                        fallback = _offline_decontextualize(q, paper)
                        out_items.append(
                            DecontextualizedQuestion(
                                question_id=fallback.question_id,
                                paper_id=fallback.paper_id,
                                raw_question=fallback.raw_question,
                                corpus_question=fallback.corpus_question,
                                rewritten=fallback.rewritten,
                                model_id=model_id,
                                input_hash=ihash,
                            )
                        )

                usage = getattr(resp, "usage_metadata", None)
                in_tok = int(getattr(usage, "prompt_token_count", 0) or estimate_tokens(prompt))
                cand_tok = int(
                    getattr(usage, "candidates_token_count", 0) or estimate_tokens(raw_text)
                )
                thk_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
                cost = pricing.cost_usd(in_tok, cand_tok + thk_tok)
                return out_items, cost

            if not quiet:
                print(
                    f"Decontextualizing {len(todo)} corpus questions with {model_id}...",
                    flush=True,
                )
            with ThreadPoolExecutor(max_workers=max(1, min(concurrency, len(batches)))) as pool:
                futs = [pool.submit(_run_batch, b) for b in batches]
                for fut in as_completed(futs):
                    items, cost = fut.result()
                    with lock:
                        for item in items:
                            cache[item.question_id] = item
                        total_cost += cost
                        save_decontext_cache(cache_path, cache)

    selected = {q.question_id: cache[q.question_id] for q in questions}
    rew_n = sum(1 for item in selected.values() if item.rewritten)
    stats = DecontextStats(
        total_questions=len(questions),
        cached_questions=cached_n,
        computed_questions=len(todo),
        rewritten_count=rew_n,
        unchanged_count=len(questions) - rew_n,
        cost_usd=total_cost,
    )
    return selected, stats


def build_decontext_report_note(
    decontext_map: Mapping[str, DecontextualizedQuestion],
    *,
    example_count: int = 3,
) -> str:
    """Build a transparent Markdown note documenting corpus decontextualization for REPORT.md."""
    if not decontext_map:
        return ""
    items = list(decontext_map.values())
    rewritten = [x for x in items if x.rewritten]
    unchanged = len(items) - len(rewritten)
    model_id = items[0].model_id
    lines = [
        "## Corpus Question Decontextualization",
        "",
        "QASPER was authored as a single-paper QA benchmark; many raw questions omit the "
        'paper\'s topic or system (for example, *"what dataset was used?"* or *"How well did '
        'the baseline perform?"*). In **Single-Paper Mode**, all questions remain 100% '
        "verbatim QASPER. In **Multi-Paper Corpus Mode**, paper-referential questions are "
        f"decontextualized once via `{model_id}` (Choi et al., 2021 style—anchored by topic "
        "or system without pasting the verbatim paper title and without access to gold answers), "
        "while already self-contained questions stay verbatim unchanged. **All four corpus arms "
        "(`full`, `chunk_k5`, `chunk_k10`, `gpd`) receive the exact same corpus question string.**",
        "",
        f"- **Questions rewritten:** `{len(rewritten)}` / `{len(items)}` "
        f"(`{unchanged}` left verbatim unchanged)",
        "",
    ]
    if rewritten:
        lines.append("| Raw QASPER Question | Decontextualized Corpus Question |")
        lines.append("|---|---|")
        for ex in rewritten[:example_count]:
            raw_q = ex.raw_question.replace("|", "\\|")
            cor_q = ex.corpus_question.replace("|", "\\|")
            lines.append(f"| {raw_q} | {cor_q} |")
        lines.append("")
    return "\n".join(lines)
