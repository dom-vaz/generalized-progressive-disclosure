"""Scent engineering & Hydrogen corpus precomputation for the QASPER GPD benchmark.

Combines two complementary scent channels at every node in the hierarchy:
  1. Extractive keyword / entity / TOC scent (deterministic, zero hallucination):
     bubbles high-IDF terms, technical acronyms, datasets, models, and child TOC
     upward from ALL descendant paragraphs so buried facts are never invisible.
  2. Strongly compressed summary scent (precomputed once per paper via
     `gemini-4-hydrogen`, cached on disk in JSON by paper content hash):
     distills the actual claims, methods, datasets, and findings of each paper,
     section/subsection, and paragraph into a compact high-signal navigation cue.
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re
import threading
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

from .dataset import Paper, estimate_tokens
from .models import pricing_for, resolve_model_id

DEFAULT_PRECOMPUTE_MODEL = "gemini-4-hydrogen"

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "have",
        "were",
        "been",
        "are",
        "was",
        "what",
        "which",
        "when",
        "where",
        "does",
        "how",
        "why",
        "who",
        "into",
        "their",
        "there",
        "they",
        "them",
        "than",
        "then",
        "also",
        "some",
        "such",
        "each",
        "more",
        "most",
        "only",
        "other",
        "these",
        "those",
        "used",
        "using",
        "use",
        "paper",
        "section",
        "work",
        "show",
        "shown",
        "shows",
        "results",
        "based",
        "approach",
        "method",
        "methods",
        "between",
        "through",
        "over",
        "under",
        "about",
        "after",
        "before",
        "while",
        "however",
        "although",
        "because",
        "since",
        "both",
        "all",
        "any",
        "can",
        "may",
        "might",
        "could",
        "would",
        "should",
        "will",
        "not",
        "but",
        "its",
        "our",
        "your",
        "one",
        "two",
        "three",
        "first",
        "second",
        "third",
        "many",
        "much",
        "well",
        "very",
        "different",
        "various",
        "given",
        "within",
        "without",
        "across",
        "following",
        "table",
        "figure",
        "bibref",
        "tabref",
        "figref",
        "secref",
        "inlineform",
        "displayform",
        "getting",
        "manage",
        "remain",
        "explore",
        "implement",
        "conventional",
        "test",
        "real",
        "access",
        "bed",
        "pad",
        "gmbh",
        "millions",
        "thousands",
        "hundreds",
        "january",
        "february",
        "march",
        "april",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    }
)

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_/-]{1,}")
_ENTITY_RE = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9-]*[A-Z][A-Za-z0-9-]*|[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}|[A-Z]{2,}[0-9]*)\b"
)
_REF_TOKEN_RE = re.compile(r"\b(?:BIBREF|TABREF|FIGREF|SECREF|INLINEFORM|DISPLAYFORM)\d*\b")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class TreeNodeSpec:
    """Canonical structural node inside a paper's arbitrary-depth hierarchy."""

    node_id: str  # e.g. "paper", "sec:0", "sec:0/1", "para:0:2"
    kind: str  # "paper" | "section" | "paragraph"
    depth: int  # 0 for paper, 1..D for section levels, D+1 for paragraph
    title: str
    breadcrumb: str
    text: str  # full text covered by this node (all descendants for containers)
    child_titles: tuple[str, ...]
    paragraph_count: int


MAX_PARAGRAPH_TOKENS = 350
TARGET_SPLIT_TOKENS = 240


def split_long_paragraph(
    text: str,
    *,
    max_tokens: int = MAX_PARAGRAPH_TOKENS,
    target_tokens: int = TARGET_SPLIT_TOKENS,
) -> list[str]:
    """Split oversized PDF-merged paragraphs (>max_tokens) cleanly on sentence boundaries."""
    if estimate_tokens(text) <= max_tokens:
        return [text]
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s.strip()]
    if len(sentences) <= 1:
        # Fallback: split by words if there are no sentence breaks
        words = text.split()
        step = max(80, int(target_tokens / 1.33))
        return [" ".join(words[i : i + step]) for i in range(0, len(words), step)]
    chunks: list[str] = []
    buf: list[str] = []
    buf_toks = 0
    for sent in sentences:
        st = estimate_tokens(sent)
        if buf and buf_toks + st > target_tokens:
            chunks.append(" ".join(buf))
            buf = [sent]
            buf_toks = st
        else:
            buf.append(sent)
            buf_toks += st
    if buf:
        chunks.append(" ".join(buf))
    return chunks


def paper_content_hash(paper: Paper) -> str:
    h = hashlib.sha256()
    h.update(paper.id.encode("utf-8"))
    h.update(b"\x00")
    h.update(paper.title.encode("utf-8"))
    h.update(b"\x00")
    h.update(paper.abstract.encode("utf-8"))
    for s in paper.sections:
        h.update(b"\x00")
        h.update(s.name.encode("utf-8"))
        for p in s.paragraphs:
            for piece in split_long_paragraph(p):
                h.update(b"\x01")
                h.update(piece.encode("utf-8"))
    return h.hexdigest()[:16]


def parse_section_path(name: str) -> tuple[str, ...]:
    """Split QASPER `' ::: '` nested section names into a clean path tuple."""
    parts = [p.strip() for p in name.split(" ::: ") if p.strip()]
    return tuple(parts) if parts else ("Untitled",)


@dataclass
class _MutableSecNode:
    path: tuple[str, ...]
    node_id: str
    direct_paragraphs: list[tuple[int, int, str]]  # (sec_idx, para_idx, text)
    children: list[_MutableSecNode]
    child_by_title: dict[str, _MutableSecNode]


def build_paper_tree(paper: Paper) -> tuple[list[_MutableSecNode], int]:
    """Build an arbitrary-depth section tree from QASPER `' ::: '` headings.

    Returns `(top_level_nodes, max_section_depth)`. Never imposes a depth cap.
    """
    top_nodes: list[_MutableSecNode] = []
    top_by_title: dict[str, _MutableSecNode] = {}
    max_depth = 1
    counter = 0

    for sec in paper.sections:
        path = parse_section_path(sec.name)
        max_depth = max(max_depth, len(path))
        curr_list = top_nodes
        curr_map = top_by_title
        node: _MutableSecNode | None = None
        prefix: list[str] = []
        for segment in path:
            prefix.append(segment)
            existing = curr_map.get(segment)
            if existing is None:
                node_id = f"sec:{counter}"
                counter += 1
                existing = _MutableSecNode(
                    path=tuple(prefix),
                    node_id=node_id,
                    direct_paragraphs=[],
                    children=[],
                    child_by_title={},
                )
                curr_list.append(existing)
                curr_map[segment] = existing
            node = existing
            curr_list = existing.children
            curr_map = existing.child_by_title
        assert node is not None
        flat_idx = 0
        for p_text in sec.paragraphs:
            for piece in split_long_paragraph(p_text):
                node.direct_paragraphs.append((sec.index, flat_idx, piece))
                flat_idx += 1

    return top_nodes, max_depth


def collect_tree_nodes(paper: Paper) -> tuple[list[TreeNodeSpec], int]:
    """Enumerate all structural nodes (paper, arbitrary-depth sections, paragraphs)."""
    top_nodes, max_depth = build_paper_tree(paper)
    specs: list[TreeNodeSpec] = []

    def _subtree_texts(node: _MutableSecNode) -> list[str]:
        texts = [p_text for _, _, p_text in node.direct_paragraphs]
        for ch in node.children:
            texts.extend(_subtree_texts(ch))
        return texts

    def _walk(node: _MutableSecNode) -> None:
        all_paras = _subtree_texts(node)
        breadcrumb = " > ".join(node.path)
        child_titles = tuple(ch.path[-1] for ch in node.children)
        specs.append(
            TreeNodeSpec(
                node_id=node.node_id,
                kind="section",
                depth=len(node.path),
                title=node.path[-1],
                breadcrumb=breadcrumb,
                text="\n\n".join(all_paras),
                child_titles=child_titles,
                paragraph_count=len(all_paras),
            )
        )
        is_single_leaf = len(node.children) == 0 and len(node.direct_paragraphs) == 1
        if not is_single_leaf:
            for sec_idx, p_idx, p_text in node.direct_paragraphs:
                specs.append(
                    TreeNodeSpec(
                        node_id=f"para:{sec_idx}:{p_idx}",
                        kind="paragraph",
                        depth=len(node.path) + 1,
                        title=f"{node.path[-1]} ¶{p_idx + 1}",
                        breadcrumb=f"{breadcrumb} ¶{p_idx + 1}",
                        text=p_text,
                        child_titles=(),
                        paragraph_count=1,
                    )
                )
        for ch in node.children:
            _walk(ch)

    total_paras = sum(len(s.paragraphs) for s in paper.sections)
    specs.append(
        TreeNodeSpec(
            node_id="paper",
            kind="paper",
            depth=0,
            title=paper.title,
            breadcrumb=paper.title,
            text=paper.full_text,
            child_titles=tuple(n.path[-1] for n in top_nodes),
            paragraph_count=total_paras,
        )
    )
    for top in top_nodes:
        _walk(top)
    return specs, max_depth


# ------------------------------------------------------------------ Extractive Keywords & Entities


def _clean_for_extraction(text: str) -> str:
    return _REF_TOKEN_RE.sub(" ", text)


def compute_corpus_idf(papers: Mapping[str, Paper]) -> dict[str, float]:
    """Compute document-frequency IDF weights across all sections in the corpus."""
    df: Counter[str] = Counter()
    total_docs = 0
    for paper in papers.values():
        for sec in paper.sections:
            total_docs += 1
            seen = {
                t.lower()
                for t in _TOKEN_RE.findall(_clean_for_extraction(sec.full_text))
                if len(t) > 2 and t.lower() not in _STOPWORDS
            }
            df.update(seen)
    n = max(total_docs, 1)
    return {term: math.log((n + 1.0) / (count + 1.0)) + 1.0 for term, count in df.items()}


def extract_key_terms(
    text: str,
    idf: Mapping[str, float] | None = None,
    *,
    top_n: int = 10,
) -> tuple[str, ...]:
    """Extract salient domain entities, acronyms, datasets, models, and high-IDF keywords."""
    cleaned = _clean_for_extraction(text)
    if not cleaned.strip():
        return ()

    # 1. Entities & acronyms (e.g., NER, semi-CRF, CoVoST, Named Entity Recognition)
    entity_counts: Counter[str] = Counter()
    for match in _ENTITY_RE.findall(cleaned):
        cand = match.strip()
        if len(cand) < 2 or cand.lower() in _STOPWORDS:
            continue
        if cand.isdigit():
            continue
        entity_counts[cand] += 1

    # 2. High-IDF content terms
    raw_tokens = _TOKEN_RE.findall(cleaned)
    tf: Counter[str] = Counter()
    canon: dict[str, str] = {}
    for tok in raw_tokens:
        low = tok.lower()
        if len(low) <= 2 or low in _STOPWORDS or low.isdigit():
            continue
        tf[low] += 1
        # Prefer cased form (e.g., biLSTM, CoVoST) over plain lowercase
        if low not in canon or (tok != low and canon[low] == low):
            canon[low] = tok

    scored: dict[str, tuple[float, str]] = {}
    for ent, cnt in entity_counts.items():
        key = ent.lower()
        # Boost multi-word entities & acronyms
        bonus = 2.2 if (" " in ent or any(c.isupper() for c in ent[1:])) else 1.5
        weight = (1.0 + math.log(cnt)) * bonus * (idf.get(key, 2.5) if idf else 2.0)
        scored[key] = (weight, ent)

    for low, cnt in tf.items():
        if low in scored:
            continue
        # Skip single words already represented inside a selected multi-word entity
        weight = (1.0 + math.log(cnt)) * (idf.get(low, 2.5) if idf else 1.5)
        scored[low] = (weight, canon[low])

    ranked = sorted(scored.values(), key=lambda pair: (-pair[0], pair[1].lower()))
    chosen: list[str] = []
    chosen_lower: list[str] = []
    for _, term in ranked:
        low = term.lower()
        if any(low == prev or (len(low) > 3 and low in prev) for prev in chosen_lower):
            continue
        chosen.append(term)
        chosen_lower.append(low)
        if len(chosen) >= top_n:
            break
    return tuple(chosen)


def _offline_compressed_summary(spec: TreeNodeSpec) -> str:
    """Deterministic zero-cost compressed summary used only for offline dry-runs."""
    cleaned = " ".join(_clean_for_extraction(spec.text).split())
    if not cleaned:
        return spec.title
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if len(s.strip()) > 20]
    if not sentences:
        return cleaned[:160]
    if spec.kind == "paragraph":
        first = sentences[0]
        return first if len(first) <= 160 else first[:157].rstrip() + "…"
    # Pick first sentence + last substantive sentence (captures setup + finding)
    picks = [sentences[0]]
    if len(sentences) > 2:
        picks.append(sentences[-1])
    joined = " ".join(picks)
    limit = 240 if spec.kind == "paper" else 200
    return joined if len(joined) <= limit else joined[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------- Hydrogen Precomputation & Cache


@dataclass(frozen=True)
class PaperScents:
    paper_id: str
    content_hash: str
    model_id: str
    summaries: dict[str, str]  # node_id -> strongly compressed summary


@dataclass(frozen=True)
class PrecomputeStats:
    total_papers: int
    cached_papers: int
    computed_papers: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


def load_scent_cache(path: pathlib.Path) -> dict[str, PaperScents]:
    if not path.exists():
        return {}
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, PaperScents] = {}
    for pid, entry in raw.items():
        out[pid] = PaperScents(
            paper_id=pid,
            content_hash=str(entry["content_hash"]),
            model_id=str(entry["model_id"]),
            summaries={str(k): str(v) for k, v in entry["summaries"].items()},
        )
    return out


def save_scent_cache(path: pathlib.Path, cache: Mapping[str, PaperScents]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        pid: {
            "content_hash": ps.content_hash,
            "model_id": ps.model_id,
            "summaries": ps.summaries,
        }
        for pid, ps in sorted(cache.items())
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _build_hydrogen_prompt(paper: Paper, nodes: list[TreeNodeSpec]) -> str:
    """Build a single structured prompt asking Hydrogen for compressed scents across one paper."""
    lines = [
        "You are building ultra-compressed information-foraging navigation scents for a scientific "
        "paper hierarchy.",
        "For EVERY node ID listed below, write a strongly compressed factual summary capturing "
        "the concrete methods, datasets, models, domain tasks, experimental findings, numbers, "
        "and specific concepts contained anywhere inside that node (including all child paragraphs "
        "or subsections).",
        "Rules:",
        "- NEVER write vague meta-prose like 'This section discusses results' or 'Describes the "
        "method'. State the actual concrete facts/entities instead.",
        "- Length limits: `paper` <= 35 words; `section` nodes <= 25 words; `paragraph` nodes "
        "<= 18 words.",
        "- Return ONLY a valid JSON object mapping each exact `node_id` string to its compressed "
        "summary string.",
        "",
        f"PAPER TITLE: {paper.title}",
        f"ABSTRACT: {paper.abstract}",
        "",
        "NODES TO SUMMARIZE:",
    ]
    for spec in nodes:
        if spec.kind == "paper":
            toc = "; ".join(spec.child_titles)
            lines.append(f"- [{spec.node_id}] (paper, top sections: {toc})")
        elif spec.kind == "section":
            cov = (
                f"subsections: {'; '.join(spec.child_titles)}"
                if spec.child_titles
                else f"{spec.paragraph_count} paras"
            )
            # Provide full text of leaf/small sections; for huge parent sections give capped view
            # since all individual paragraphs are also listed right below in the same prompt!
            if spec.child_titles or len(spec.text) > 1200:
                lines.append(
                    f"- [{spec.node_id}] (section '{spec.breadcrumb}', {cov}) "
                    "[summarize ALL descendant paragraphs/subsections listed under this section]"
                )
            else:
                lines.append(
                    f"- [{spec.node_id}] (section '{spec.breadcrumb}', {cov}): "
                    f"{_clean_for_extraction(spec.text)}"
                )
        else:
            lines.append(
                f"- [{spec.node_id}] (paragraph under '{spec.breadcrumb}'): "
                f"{_clean_for_extraction(spec.text)}"
            )
    return "\n".join(lines)


def _extract_json_dict(raw_text: str) -> dict[str, str]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object mapping node_id -> summary")
    return {str(k): " ".join(str(v).split()) for k, v in parsed.items() if str(v).strip()}


def precompute_corpus_scents(
    papers: Mapping[str, Paper],
    cache_path: pathlib.Path,
    *,
    model_name: str = DEFAULT_PRECOMPUTE_MODEL,
    dry_run: bool = False,
    concurrency: int = 4,
    thinking_level: str = "low",
    quiet: bool = False,
) -> tuple[dict[str, PaperScents], PrecomputeStats]:
    """Precompute compressed Hydrogen scents for every paper in `papers`, reusing cached entries."""
    model_id = resolve_model_id(model_name)
    pricing = pricing_for(model_id)
    cache = load_scent_cache(cache_path)

    todo: list[tuple[str, Paper, str, list[TreeNodeSpec]]] = []
    cached_count = 0
    for pid, paper in sorted(papers.items()):
        chash = paper_content_hash(paper)
        existing = cache.get(pid)
        if (
            existing is not None
            and existing.content_hash == chash
            and (dry_run or existing.model_id == model_id)
        ):
            cached_count += 1
            continue
        specs, _ = collect_tree_nodes(paper)
        todo.append((pid, paper, chash, specs))

    if not todo:
        return cache, PrecomputeStats(
            total_papers=len(papers),
            cached_papers=cached_count,
            computed_papers=0,
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        )

    if dry_run:
        for pid, _paper, chash, specs in todo:
            summaries = {spec.node_id: _offline_compressed_summary(spec) for spec in specs}
            cache[pid] = PaperScents(
                paper_id=pid,
                content_hash=chash,
                model_id="dry-run-extractive",
                summaries=summaries,
            )
        save_scent_cache(cache_path, cache)
        return cache, PrecomputeStats(
            total_papers=len(papers),
            cached_papers=cached_count,
            computed_papers=len(todo),
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        )

    from google import genai
    from google.genai import types

    client = genai.Client()
    lock = threading.Lock()
    total_in = 0
    total_out = 0
    total_cost = 0.0
    done_n = 0

    def _summarize_paper(
        item: tuple[str, Paper, str, list[TreeNodeSpec]],
    ) -> tuple[PaperScents, int, int, float]:
        pid, paper, chash, specs = item
        prompt = _build_hydrogen_prompt(paper, specs)
        cfg_kwargs: dict[str, Any] = {
            "temperature": 0.0,
            "response_mime_type": "application/json",
        }
        norm_level = thinking_level.strip().lower()
        if norm_level and norm_level != "none":
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=getattr(types.ThinkingLevel, norm_level.upper())
            )
        resp = client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        raw_text = (resp.text or "").strip()
        try:
            summaries = _extract_json_dict(raw_text)
        except Exception:
            summaries = {}
        # Fill any missing node IDs deterministically so every node always has a summary
        for spec in specs:
            if not summaries.get(spec.node_id):
                summaries[spec.node_id] = _offline_compressed_summary(spec)

        usage = getattr(resp, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or estimate_tokens(prompt))
        cand_tok = int(getattr(usage, "candidates_token_count", 0) or estimate_tokens(raw_text))
        thk_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
        out_tok = cand_tok + thk_tok
        cost = pricing.cost_usd(in_tok, out_tok)
        return (
            PaperScents(
                paper_id=pid,
                content_hash=chash,
                model_id=model_id,
                summaries=summaries,
            ),
            in_tok,
            out_tok,
            cost,
        )

    if not quiet:
        print(
            f"Precomputing compressed scents for {len(todo)}/{len(papers)} papers "
            f"using {model_id} (concurrency={concurrency}, thinking={thinking_level})...",
            flush=True,
        )

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futs = [pool.submit(_summarize_paper, item) for item in todo]
        for fut in as_completed(futs):
            ps, in_tok, out_tok, cost = fut.result()
            with lock:
                cache[ps.paper_id] = ps
                total_in += in_tok
                total_out += out_tok
                total_cost += cost
                done_n += 1
                save_scent_cache(cache_path, cache)
                if not quiet:
                    print(
                        f"  [scents {done_n}/{len(todo)}] {ps.paper_id} "
                        f"({len(ps.summaries)} nodes) | in={in_tok:,} out={out_tok:,} "
                        f"| +${cost:.4f} (tot=${total_cost:.3f})",
                        flush=True,
                    )

    return cache, PrecomputeStats(
        total_papers=len(papers),
        cached_papers=cached_count,
        computed_papers=len(todo),
        input_tokens=total_in,
        output_tokens=total_out,
        cost_usd=total_cost,
    )


def format_scent(
    *,
    kind: str,
    header: str,
    summary: str,
    key_terms: tuple[str, ...],
    toc: tuple[str, ...] = (),
    paragraph_count: int = 0,
) -> str:
    """Format a compact, high-signal scent combining compressed summary + TOC + key terms."""
    parts = [header]
    if summary:
        parts.append(f"Summary: {summary}")
    if kind == "paper" and toc:
        parts.append(f"TOC: {' | '.join(toc)}")
    elif kind == "section":
        if toc:
            parts.append(f"Subsections: {' | '.join(toc)} ({paragraph_count} paras total)")
        elif paragraph_count > 0:
            parts.append(f"Covers: {paragraph_count} para{'s' if paragraph_count != 1 else ''}")
    if key_terms:
        parts.append(f"Key terms: {', '.join(key_terms)}")
    return " || ".join(parts)
