"""QASPER v0.3 dataset loader, downloader, stratified sampler, and synthetic dry-run fixture."""

from __future__ import annotations

import json
import pathlib
import random
import tarfile
import urllib.request
from dataclasses import dataclass
from typing import Any

QASPER_TRAIN_DEV_URL = "https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz"


@dataclass(frozen=True)
class Section:
    index: int
    name: str
    paragraphs: tuple[str, ...]

    @property
    def full_text(self) -> str:
        return "\n\n".join(self.paragraphs)

    @property
    def lead(self) -> str:
        return self.paragraphs[0] if self.paragraphs else ""


@dataclass(frozen=True)
class Paper:
    id: str
    title: str
    abstract: str
    sections: tuple[Section, ...]

    @property
    def full_text(self) -> str:
        parts = [f"# {self.title}", f"## Abstract\n\n{self.abstract}"]
        for s in self.sections:
            parts.append(f"## {s.name}\n\n{s.full_text}")
        return "\n\n".join(parts)


@dataclass(frozen=True)
class GoldAnswer:
    answer_type: str  # extractive | abstractive | yes_no | unanswerable
    text: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Question:
    question_id: str
    paper_id: str
    question: str
    answers: tuple[GoldAnswer, ...]

    @property
    def primary_type(self) -> str:
        return self.answers[0].answer_type if self.answers else "unanswerable"

    @property
    def all_evidence(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for ans in self.answers:
            for ev in ans.evidence:
                clean = ev.strip()
                if clean and not clean.startswith("FLOAT SELECTED:"):
                    seen[clean] = None
        return tuple(seen)


def estimate_tokens(text: str) -> int:
    """Fast, deterministic token estimate (~1.33 tokens/word for English technical prose)."""
    words = len(text.split())
    return max(1, round(words * 1.33)) if words else 0


def download_qasper_dev(cache_dir: pathlib.Path) -> pathlib.Path:
    """Download and extract qasper-dev-v0.3.json into cache_dir if not already cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    dev_json = cache_dir / "qasper-dev-v0.3.json"
    if dev_json.exists():
        return dev_json
    archive = cache_dir / "qasper-train-dev-v0.3.tgz"
    if not archive.exists():
        urllib.request.urlretrieve(QASPER_TRAIN_DEV_URL, archive)
    with tarfile.open(archive, "r:gz") as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith("qasper-dev-v0.3.json"))
        extracted = tf.extractfile(member)
        assert extracted is not None
        dev_json.write_bytes(extracted.read())
    return dev_json


def _parse_gold_answer(raw: dict[str, Any]) -> GoldAnswer:
    ans = raw.get("answer", raw)
    evidence = tuple(e.strip() for e in ans.get("evidence", []) if isinstance(e, str) and e.strip())
    if ans.get("unanswerable"):
        return GoldAnswer("unanswerable", "Unanswerable", evidence)
    if ans.get("yes_no") is True:
        return GoldAnswer("yes_no", "Yes", evidence)
    if ans.get("yes_no") is False:
        return GoldAnswer("yes_no", "No", evidence)
    spans = [s.strip() for s in ans.get("extractive_spans", []) if isinstance(s, str) and s.strip()]
    if spans:
        return GoldAnswer("extractive", ", ".join(spans), evidence)
    free = str(ans.get("free_form_answer", "")).strip()
    if free:
        return GoldAnswer("abstractive", free, evidence)
    return GoldAnswer("unanswerable", "Unanswerable", evidence)


def load_qasper_json(path: pathlib.Path) -> tuple[dict[str, Paper], list[Question]]:
    """Parse official qasper-dev-v0.3.json into Papers and Questions."""
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    papers: dict[str, Paper] = {}
    questions: list[Question] = []

    for paper_id, item in raw.items():
        sections: list[Section] = []
        for idx, sec in enumerate(item.get("full_text", [])):
            paras = tuple(
                p.strip() for p in sec.get("paragraphs", []) if isinstance(p, str) and p.strip()
            )
            if not paras:
                continue
            name = (sec.get("section_name") or "").strip() or f"Section {idx + 1}"
            sections.append(Section(index=len(sections), name=name, paragraphs=paras))
        if not sections:
            continue
        papers[paper_id] = Paper(
            id=paper_id,
            title=str(item.get("title", "")).strip(),
            abstract=str(item.get("abstract", "")).strip(),
            sections=tuple(sections),
        )
        for qa in item.get("qas", []):
            golds = tuple(_parse_gold_answer(a) for a in qa.get("answers", []))
            if not golds:
                continue
            questions.append(
                Question(
                    question_id=str(qa["question_id"]),
                    paper_id=paper_id,
                    question=str(qa["question"]).strip(),
                    answers=golds,
                )
            )
    return papers, questions


def sample_benchmark_subset(
    papers: dict[str, Paper],
    questions: list[Question],
    *,
    limit: int = 100,
    seed: int = 42,
) -> tuple[dict[str, Paper], list[Question]]:
    """Select a deterministic, paper-clustered subset of `limit` questions.

    Clustering by paper keeps the corpus compact (~30-45 papers for 100 questions, ~200K-350K
    tokens total) so Corpus Full-Dump fits inside Gemini 4's 1M context window for a direct
    cost comparison while preserving realistic multi-paper search difficulty.
    """
    if len(questions) <= limit:
        used = {q.paper_id for q in questions}
        return {pid: papers[pid] for pid in used}, list(questions)

    rng = random.Random(seed)
    by_paper: dict[str, list[Question]] = {}
    for q in questions:
        by_paper.setdefault(q.paper_id, []).append(q)

    paper_ids = sorted(by_paper)
    rng.shuffle(paper_ids)
    # Prefer papers with >=2 questions so corpus stays compact and rich
    paper_ids.sort(key=lambda pid: len(by_paper[pid]) < 2)

    selected: list[Question] = []
    used_papers: dict[str, Paper] = {}
    for pid in paper_ids:
        qs = list(by_paper[pid])
        rng.shuffle(qs)
        for q in qs:
            if len(selected) >= limit:
                break
            selected.append(q)
            used_papers[pid] = papers[pid]
        if len(selected) >= limit:
            break
    return used_papers, selected


def synthetic_qasper_fixture() -> tuple[dict[str, Paper], list[Question]]:
    """Built-in realistic 5-paper / 10-question QASPER-shaped fixture for offline dry-runs."""
    raw_papers = [
        Paper(
            id="2601.00001",
            title="Sparse Routing for Long-Document Question Answering",
            abstract=(
                "We study hierarchical sparse routing over scientific papers to cut LLM prompt "
                "tokens without hurting answer F1. Our method evaluates section headings before "
                "loading full paragraphs."
            ),
            sections=(
                Section(
                    0,
                    "Introduction",
                    (
                        "Long scientific articles routinely exceed practical retrieval budgets. "
                        "Flat chunking splits tables and equations from their explanations.",
                        "In contrast, structured navigation mirrors how researchers scan abstracts "
                        "and section headers before reading experimental details.",
                    ),
                ),
                Section(
                    1,
                    "Dataset and Metrics",
                    (
                        "We evaluate on QASPER dev with 1,005 questions across 281 NLP papers.",
                        "Primary metrics are Answer Token-F1, Evidence Recall, and total USD cost "
                        "including router input tokens.",
                    ),
                ),
                Section(
                    2,
                    "Experimental Results",
                    (
                        "Sparse routing matches full-context accuracy while cutting prompt tokens "
                        "by 72 percent on single papers.",
                        "Our best configuration achieved 64.2 Answer F1 using a 1,800-token wall "
                        "and averaged 2.4 routing steps per question.",
                        "Ablation studies show that withdrawing irrelevant background sections "
                        "improves evidence precision by 6.1 points under tight 1,000-token walls.",
                    ),
                ),
                Section(
                    3,
                    "Limitations",
                    (
                        "Our router adds 380ms median latency across sequential turns.",
                        "We did not test multilingual papers or OCR-scanned PDFs in this study.",
                    ),
                ),
            ),
        ),
        Paper(
            id="2601.00002",
            title="Calibrated Confidence for Zero-Output Decision Models",
            abstract=(
                "We analyze zero-output probability classifiers that score up to 1,000 binary "
                "rubric checks in a single forward pass over a shared context window."
            ),
            sections=(
                Section(
                    0,
                    "Architecture",
                    (
                        "A decision model replaces autoregressive decoding with parallel binary "
                        "and categorical heads evaluated over a shared KV cache.",
                        "Because zero output tokens are generated, latency scales linearly only "
                        "with prompt prefill length and remains independent of question count up "
                        "to 500 questions.",
                    ),
                ),
                Section(
                    1,
                    "Calibration Benchmarks",
                    (
                        "Expected Calibration Error (ECE) dropped from 0.142 for prompted JSON "
                        "judges to 0.028 for our calibrated decision head.",
                        "We trained calibration temperatures on 40,000 held-out rubric pairs "
                        "covering legal, biomedical, and financial QA.",
                    ),
                ),
                Section(
                    2,
                    "Cost Analysis",
                    (
                        "At $0.10 per million input tokens and $0.00 output cost, evaluating 20 "
                        "candidate document sections costs under 0.02 cents per query.",
                        "This makes parallel scent scoring 15x to 30x cheaper than generative "
                        "chain-of-thought rerankers.",
                    ),
                ),
            ),
        ),
        Paper(
            id="2601.00003",
            title="Eviction Policies Under Hard Context Walls in Tool-Using Agents",
            abstract=(
                "Autonomous coding agents often hit hard token walls during multi-file debugging. "
                "We compare FIFO truncation, silent summarization, and explicit cascading eviction."
            ),
            sections=(
                Section(
                    0,
                    "Problem Formulation",
                    (
                        "Silent context truncation causes agents to repeatedly re-read evicted "
                        "files without realizing they were dropped.",
                        "We formalize non-silent withdrawal so evicted units remain visible in "
                        "the agent's frontier and can be re-requested explicitly.",
                    ),
                ),
                Section(
                    1,
                    "Evaluation Setup",
                    (
                        "We benchmarked 120 multi-file debugging tasks with a strict 16,000-token "
                        "wall across three open-source repositories.",
                        "Each task required inspecting between 4 and 18 source modules.",
                    ),
                ),
                Section(
                    2,
                    "Main Findings",
                    (
                        "Explicit cascading eviction raised task completion from 51.7% (FIFO) to "
                        "68.3% while eliminating duplicate file-read thrashing.",
                        "Average wasted tokens per episode fell from 9,400 to 2,150.",
                    ),
                ),
            ),
        ),
        Paper(
            id="2601.00004",
            title="Okapi BM25 Versus Dense Embeddings on Technical Nomenclature",
            abstract=(
                "We compare lexical BM25 against dense vector embeddings on corpora rich in "
                "exact acronyms, error codes, and chemical identifiers."
            ),
            sections=(
                Section(
                    0,
                    "Motivation",
                    (
                        "Dense bi-encoders frequently conflate closely related error codes such "
                        "as HTTP 401 and HTTP 403 or distinct gene symbols.",
                        "Lexical scoring preserves exact symbol matches with zero GPU cost.",
                    ),
                ),
                Section(
                    1,
                    "Results on Technical Corpora",
                    (
                        "On identifier-heavy queries, BM25 achieved 84.5% Recall@5 compared to "
                        "71.2% for a 768-dimensional dense embedding model.",
                        "Hybrid fusion (BM25 + dense RRF) reached 89.1% Recall@5, outperforming "
                        "either retriever alone.",
                    ),
                ),
            ),
        ),
        Paper(
            id="2601.00005",
            title="Auditing Multi-Hop QA Benchmarks for Broken Evidence Chains",
            abstract=(
                "We manually audit 500 samples from popular multi-hop QA datasets and find that "
                "19% contain unanswerable prompts or missing supporting bridges."
            ),
            sections=(
                Section(
                    0,
                    "Audit Protocol",
                    (
                        "Three annotators independently verified every supporting sentence chain "
                        "without external search access.",
                        "Inter-annotator agreement reached Cohen's kappa of 0.87.",
                    ),
                ),
                Section(
                    1,
                    "Defect Breakdown",
                    (
                        "Of the audited questions, 11.4% lacked a required bridge entity and "
                        "7.6% contained contradictory gold answers.",
                        "We release a cleaned 405-question subset with verified gold chains.",
                    ),
                ),
            ),
        ),
    ]

    papers = {p.id: p for p in raw_papers}
    questions = [
        Question(
            "q1",
            "2601.00001",
            "What Answer F1 did sparse routing achieve in the best configuration?",
            (
                GoldAnswer(
                    "extractive",
                    "64.2",
                    (
                        "Our best configuration achieved 64.2 Answer F1 using a 1,800-token wall "
                        "and averaged 2.4 routing steps per question.",
                    ),
                ),
            ),
        ),
        Question(
            "q2",
            "2601.00001",
            "Did the study evaluate multilingual papers?",
            (
                GoldAnswer(
                    "yes_no",
                    "No",
                    ("We did not test multilingual papers or OCR-scanned PDFs in this study.",),
                ),
            ),
        ),
        Question(
            "q3",
            "2601.00001",
            "What GPU hardware was used to train the sparse router?",
            (GoldAnswer("unanswerable", "Unanswerable", ()),),
        ),
        Question(
            "q4",
            "2601.00002",
            "How much did Expected Calibration Error drop for the calibrated decision head?",
            (
                GoldAnswer(
                    "abstractive",
                    "From 0.142 to 0.028",
                    (
                        "Expected Calibration Error (ECE) dropped from 0.142 for prompted JSON "
                        "judges to 0.028 for our calibrated decision head.",
                    ),
                ),
            ),
        ),
        Question(
            "q5",
            "2601.00002",
            "How many held-out rubric pairs were used to train calibration temperatures?",
            (
                GoldAnswer(
                    "extractive",
                    "40,000",
                    (
                        "We trained calibration temperatures on 40,000 held-out rubric pairs "
                        "covering legal, biomedical, and financial QA.",
                    ),
                ),
            ),
        ),
        Question(
            "q6",
            "2601.00003",
            "What task completion rate did explicit cascading eviction achieve?",
            (
                GoldAnswer(
                    "extractive",
                    "68.3%",
                    (
                        "Explicit cascading eviction raised task completion from 51.7% (FIFO) to "
                        "68.3% while eliminating duplicate file-read thrashing.",
                    ),
                ),
            ),
        ),
        Question(
            "q7",
            "2601.00003",
            "What token wall limit was used in the multi-file debugging evaluation?",
            (
                GoldAnswer(
                    "extractive",
                    "16,000-token wall",
                    (
                        "We benchmarked 120 multi-file debugging tasks with a strict 16,000-token "
                        "wall across three open-source repositories.",
                    ),
                ),
            ),
        ),
        Question(
            "q8",
            "2601.00004",
            "What Recall@5 did hybrid fusion achieve on identifier-heavy queries?",
            (
                GoldAnswer(
                    "extractive",
                    "89.1%",
                    (
                        "Hybrid fusion (BM25 + dense RRF) reached 89.1% Recall@5, outperforming "
                        "either retriever alone.",
                    ),
                ),
            ),
        ),
        Question(
            "q9",
            "2601.00005",
            "What was the inter-annotator agreement Cohen's kappa in the audit?",
            (
                GoldAnswer(
                    "extractive",
                    "0.87",
                    ("Inter-annotator agreement reached Cohen's kappa of 0.87.",),
                ),
            ),
        ),
        Question(
            "q10",
            "2601.00005",
            "How many questions were released in the cleaned subset?",
            (
                GoldAnswer(
                    "extractive",
                    "405",
                    ("We release a cleaned 405-question subset with verified gold chains.",),
                ),
            ),
        ),
    ]
    return papers, questions
