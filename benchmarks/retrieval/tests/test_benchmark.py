"""Offline tests for the QASPER retrieval benchmark harness."""

from __future__ import annotations

import json
import pathlib

from gpd_bench.dataset import GoldAnswer, Paper, Question, Section, synthetic_qasper_fixture
from gpd_bench.decontextualize import decontextualize_corpus_questions
from gpd_bench.gpd_host import GpdRetrievalHost, HostConfig
from gpd_bench.models import DEFAULT_DECISION_MODEL, DryRunDecisionBackend, pricing_for
from gpd_bench.qasper_provider import (
    PaperProvider,
    QasperCorpusProvider,
    format_scent_tree_preview,
)
from gpd_bench.runner import (
    DEFAULT_CONCURRENCY,
    DEFAULT_THINKING_LEVEL,
    estimate_remaining_cost,
    main,
    run_benchmark,
)
from gpd_bench.scents import precompute_corpus_scents, split_long_paragraph


def test_dry_run_single_and_corpus_both_models_and_resumable(tmp_path: pathlib.Path) -> None:
    papers, questions = synthetic_qasper_fixture()
    out_jsonl = tmp_path / "dry.jsonl"
    report_md = tmp_path / "REPORT.md"

    records = run_benchmark(
        papers=papers,
        questions=questions,
        modes=["single", "corpus"],
        models=["hydrogen", "neon"],
        dry_run=True,
        wall_single=220,
        wall_corpus=300,
        output_path=out_jsonl,
        report_path=report_md,
        dataset_label="Synthetic fixture",
        scent_cache_path=tmp_path / "scents.json",
        quiet=True,
    )
    # 2 modes * 2 models * 4 arms * 10 questions = 160 records
    assert len(records) == 160
    assert all(r["gpd_replay_ok"] for r in records if r["arm"] == "gpd")
    # Implicit prefix caching hits on calls 2..N for corpus/full (call 1 warms the prefix)
    corpus_full = [r for r in records if r["mode"] == "corpus" and r["arm"] == "full"]
    cached_hits = [r for r in corpus_full if r["cached_input_tokens"] > 0]
    assert len(cached_hits) >= 18
    assert all(r["total_cost_usd"] < r["uncached_total_cost_usd"] for r in cached_hits)
    # GPD sidecar cache must have been written (10 single + 10 corpus = 20 unique episodes)
    sidecar = out_jsonl.with_suffix(".gpd-episodes.jsonl")
    assert sidecar.exists()
    assert len(sidecar.read_text().splitlines()) == 20

    assert report_md.exists() and "Single-Paper Mode" in report_md.read_text()
    assert "Multi-Paper Corpus Mode" in report_md.read_text()
    assert "Corpus Question Decontextualization" in report_md.read_text()

    # Re-running against the same JSONL must resume cleanly and not duplicate rows
    records_again = run_benchmark(
        papers=papers,
        questions=questions,
        modes=["single", "corpus"],
        models=["hydrogen", "neon"],
        dry_run=True,
        wall_single=220,
        wall_corpus=300,
        output_path=out_jsonl,
        report_path=report_md,
        dataset_label="Synthetic fixture",
        scent_cache_path=tmp_path / "scents.json",
        quiet=True,
    )
    assert len(records_again) == 160


def test_max_cost_usd_stops_cleanly_and_report_only_works(tmp_path: pathlib.Path) -> None:
    papers, questions = synthetic_qasper_fixture()
    out_jsonl = tmp_path / "capped.jsonl"
    report_md = tmp_path / "REPORT.md"

    # Tiny cap forces early stop after a handful of calls
    records = run_benchmark(
        papers=papers,
        questions=questions,
        modes=["single"],
        models=["neon"],
        arms=["full", "gpd"],
        dry_run=True,
        wall_single=220,
        wall_corpus=300,
        output_path=out_jsonl,
        report_path=report_md,
        dataset_label="Synthetic fixture",
        max_cost_usd=0.005,
        quiet=True,
    )
    assert 0 < len(records) < 20
    assert report_md.exists()

    # --report-only renders without adding any records
    report2 = tmp_path / "REPORT2.md"
    only_records = run_benchmark(
        papers=papers,
        questions=questions,
        modes=["single"],
        models=["neon"],
        arms=["full", "gpd"],
        dry_run=True,
        wall_single=220,
        wall_corpus=300,
        output_path=out_jsonl,
        report_path=report2,
        dataset_label="Synthetic fixture",
        report_only=True,
        quiet=True,
    )
    assert len(only_records) == len(records)
    assert report2.exists()


def test_preflight_estimate_reflects_context_caching() -> None:
    _papers, questions = synthetic_qasper_fixture()
    uncached = estimate_remaining_cost(
        existing_records=[],
        done_keys=set(),
        modes=["corpus"],
        model_ids=["gemini-4-neon"],
        arms=["full"],
        questions=questions,
        corpus_tokens=130_000,
        cache_corpus_full=False,
    )
    cached = estimate_remaining_cost(
        existing_records=[],
        done_keys=set(),
        modes=["corpus"],
        model_ids=["gemini-4-neon"],
        arms=["full"],
        questions=questions,
        corpus_tokens=130_000,
        cache_corpus_full=True,
    )
    assert uncached.remaining == 10 and cached.remaining == 10
    assert cached.total_estimated_usd < uncached.total_estimated_usd * 0.5


def test_tight_wall_triggers_rejection_and_explicit_withdrawal() -> None:
    papers, questions = synthetic_qasper_fixture()
    corpus = QasperCorpusProvider(papers)
    host = GpdRetrievalHost(
        DryRunDecisionBackend(),
        HostConfig(wall_tokens=120, max_turns=4, top_per_turn=2, sufficiency_threshold=0.99),
    )
    outcome = host.run_corpus(corpus, questions[0].question)
    assert outcome.replay_verified
    assert outcome.spent_tokens <= 120.0
    assert outcome.wall_rejections >= 1


def test_pricing_matches_december_2026_rates() -> None:
    assert DEFAULT_DECISION_MODEL == "gemini-decision-2"
    dec1 = pricing_for("gemini-decision-1")
    dec2 = pricing_for("gemini-decision-2")
    hyd = pricing_for("hydrogen")
    neo = pricing_for("neon")
    assert dec1.input_per_1m_usd == 0.10 and dec1.output_per_1m_usd == 0.00
    assert dec2.input_per_1m_usd == 0.10 and dec2.output_per_1m_usd == 0.00
    assert (
        hyd.input_per_1m_usd == 1.50
        and hyd.output_per_1m_usd == 7.50
        and hyd.cached_input_per_1m_usd == 0.075
    )
    assert (
        neo.input_per_1m_usd == 3.00
        and neo.output_per_1m_usd == 15.00
        and neo.cached_input_per_1m_usd == 0.15
    )


def test_single_paper_provider_respects_cost_and_replay() -> None:
    papers, questions = synthetic_qasper_fixture()
    prov = PaperProvider(papers[questions[0].paper_id])
    assert HostConfig().max_turns is None
    host = GpdRetrievalHost(DryRunDecisionBackend(), HostConfig(wall_tokens=200))
    outcome = host.run_single(prov, questions[0].question)
    assert outcome.replay_verified
    assert outcome.spent_tokens <= 200.0
    assert outcome.turns >= 1


def test_arbitrary_depth_hierarchy_and_bubbled_extractive_scents(tmp_path: pathlib.Path) -> None:
    deep_paper = Paper(
        id="deep-001",
        title="Biomedical IE Primer",
        abstract="An overview of biomedical NLP tasks.",
        sections=(
            Section(
                index=0,
                name="Methods ::: NER ::: Clinical Systems ::: Semi-CRF Models",
                paragraphs=(
                    "Early systems used hand-crafted rules for protein tagging.",
                    "Modern systems extract treatments from discharge summaries and progress notes "
                    "using a semi-CRF decoder on electronic health records.",
                ),
            ),
            Section(
                index=1,
                name="Conclusion",
                paragraphs=("Biomedical IE remains an active area of research.",),
            ),
        ),
    )
    scents, stats = precompute_corpus_scents(
        {"deep-001": deep_paper},
        tmp_path / "deep-scents.json",
        dry_run=True,
        quiet=True,
    )
    assert stats.computed_papers == 1
    prov = PaperProvider(deep_paper, precomputed=scents["deep-001"])
    assert prov.max_section_depth == 4
    assert prov.strata.ids == (
        "paper",
        "section_l1",
        "section_l2",
        "section_l3",
        "section_l4",
        "paragraph",
    )
    # Buried term from paragraph 2 at depth 4 must bubble all the way up to section_l1 & paper!
    root_scent = prov.root_unit().scent.lower()
    assert "toc:" in root_scent
    assert "methods" in root_scent
    assert "semi-crf" in root_scent or "discharge" in root_scent
    preview = format_scent_tree_preview(prov)
    assert "stratum=section_l4" in preview
    assert "stratum=paragraph" in preview


def test_defaults_thinking_medium_and_concurrency_four(tmp_path: pathlib.Path) -> None:
    assert DEFAULT_THINKING_LEVEL == "medium"
    assert DEFAULT_CONCURRENCY == 4

    scent_cache = tmp_path / "scents.json"
    rc_pre = main(
        [
            "--dry-run",
            "--scent-cache",
            str(scent_cache),
            "--precompute-only",
            "--show-scent-examples",
            "1",
        ]
    )
    assert rc_pre == 0
    assert scent_cache.exists()

    out_default = tmp_path / "default.jsonl"
    rc = main(
        [
            "--dry-run",
            "--mode",
            "single",
            "--models",
            "hydrogen",
            "--arms",
            "full,gpd",
            "--scent-cache",
            str(scent_cache),
            "--output",
            str(out_default),
            "--report",
            str(tmp_path / "default.md"),
        ]
    )
    assert rc == 0
    rows = [json.loads(line) for line in out_default.read_text().splitlines() if line.strip()]
    assert len(rows) == 20
    assert len({(r["arm"], r["question_id"]) for r in rows}) == 20
    assert all(r["thinking_level"] == "medium" for r in rows)

    out_none = tmp_path / "none.jsonl"
    rc2 = main(
        [
            "--dry-run",
            "--mode",
            "single",
            "--models",
            "hydrogen",
            "--arms",
            "full",
            "--thinking-level",
            "none",
            "--concurrency",
            "1",
            "--output",
            str(out_none),
            "--report",
            str(tmp_path / "none.md"),
        ]
    )
    assert rc2 == 0
    rows2 = [json.loads(line) for line in out_none.read_text().splitlines() if line.strip()]
    assert len(rows2) == 10
    assert all(r["thinking_level"] is None for r in rows2)


def test_corpus_decontextualization_scopes_ambiguous_questions_only(
    tmp_path: pathlib.Path,
) -> None:
    paper = Paper(
        id="p1",
        title="CoVoST: A Diverse Multilingual Speech-To-Text Translation Corpus",
        abstract="We introduce CoVoST for multilingual speech translation.",
        sections=(Section(index=0, name="Intro", paragraphs=("CoVoST covers 11 languages.",)),),
    )
    q_ambig = Question(
        question_id="q1",
        paper_id="p1",
        question="What dataset was used in this paper?",
        answers=(GoldAnswer("extractive", "Common Voice", ()),),
    )
    q_clear = Question(
        question_id="q2",
        paper_id="p1",
        question="Is Arabic one of the 11 languages in CoVoST multilingual translation?",
        answers=(GoldAnswer("yes_no", "No", ()),),
    )
    cq_map, stats = decontextualize_corpus_questions(
        {"p1": paper},
        [q_ambig, q_clear],
        tmp_path / "cq.json",
        dry_run=True,
        quiet=True,
    )
    assert stats.rewritten_count == 1
    assert stats.unchanged_count == 1
    assert cq_map["q1"].rewritten is True
    assert "covost" in cq_map["q1"].corpus_question.lower()
    assert cq_map["q2"].rewritten is False
    assert cq_map["q2"].corpus_question == q_clear.question


def test_split_long_paragraph_and_frontier_sibling_hygiene() -> None:
    short = "A concise paragraph about neural networks."
    assert split_long_paragraph(short) == [short]

    long_blob = " ".join(
        f"Sentence number {i} discusses biomedical semi-CRF tagging and evaluation metrics."
        for i in range(45)
    )
    parts = split_long_paragraph(long_blob)
    assert len(parts) >= 2
    assert all(len(p.split()) < len(long_blob.split()) for p in parts)

    # Frontier cap keeps all section containers visible even under a 70-paragraph sibling flood
    paras = tuple(f"Paragraph {i} discusses general annotation details." for i in range(70))
    paper = Paper(
        id="flood",
        title="Web Discourse Argumentation",
        abstract="Study of web argumentation across registers.",
        sections=(
            Section(index=0, name="Annotation Study", paragraphs=paras),
            Section(
                index=1,
                name="Topics and Registers",
                paragraphs=("Different registers pose severe cross-domain challenges.",),
            ),
        ),
    )
    prov = PaperProvider(paper)
    host = GpdRetrievalHost(
        DryRunDecisionBackend(),
        HostConfig(wall_tokens=1500, max_frontier_eval=20),
    )
    outcome = host.run_single(prov, "What challenges do different registers pose?")
    assert outcome.replay_verified
    assert "cross-domain challenges" in outcome.context_text


def test_cli_report_only_runs_standalone_without_qasper_cache(tmp_path: pathlib.Path) -> None:
    papers, questions = synthetic_qasper_fixture()
    out_jsonl = tmp_path / "saved.jsonl"
    run_benchmark(
        papers=papers,
        questions=questions,
        modes=["single", "corpus"],
        models=["hydrogen"],
        arms=["full", "gpd"],
        dry_run=True,
        wall_single=220,
        wall_corpus=300,
        output_path=out_jsonl,
        report_path=None,
        dataset_label="Synthetic fixture",
        corpus_questions_cache_path=out_jsonl.with_suffix(".corpus-questions.json"),
        quiet=True,
    )
    out_report = tmp_path / "REPRODUCED.md"
    rc = main(
        [
            "--output",
            str(out_jsonl),
            "--report",
            str(out_report),
            "--corpus-questions-cache",
            str(tmp_path / "nonexistent-cache.json"),
            "--report-only",
        ]
    )
    assert rc == 0
    rendered = out_report.read_text()
    assert "Single-Paper Mode" in rendered
    assert "Multi-Paper Corpus Mode" in rendered
    assert "Corpus Question Decontextualization" in rendered
