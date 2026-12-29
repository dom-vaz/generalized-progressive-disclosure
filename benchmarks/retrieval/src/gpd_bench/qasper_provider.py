"""Full-depth GPD Material Providers, Selector, and Payload Sources for QASPER papers and corpora.

Runs on the completely unchanged `progressive-disclosure` core.

Hierarchy (dynamic, no artificial max depth):
  - Single-paper: paper -> section_l1 -> ... -> section_lD -> paragraph
  - Corpus:       corpus -> paper -> section_l1 -> ... -> section_lD -> paragraph

Every node carries a dual-channel scent combining:
  1. Strongly compressed factual summary (precomputed via `gemini-4-hydrogen` or offline fallback)
  2. Extractive TOC / child headings + salient entities, acronyms, and high-IDF terms
     bubbled up across ALL descendant paragraphs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Extension,
    Material,
    SearchResult,
    Strata,
    Unit,
    UnitId,
)
from progressive_disclosure_retrieval import BM25

from .dataset import Paper, estimate_tokens
from .scents import (
    PaperScents,
    TreeNodeSpec,
    _MutableSecNode,
    _offline_compressed_summary,
    build_paper_tree,
    compute_corpus_idf,
    extract_key_terms,
    format_scent,
)

TOKEN_BUDGET = BudgetDeclaration("tokens", "tokens", "wall")
CORPUS_ROOT = "corpus"


def paper_strata_for_depth(max_section_depth: int, *, include_corpus: bool = False) -> Strata:
    """Build a dynamic GPD Strata chain matching the exact nesting depth present (no cap)."""
    levels = [f"section_l{d}" for d in range(1, max(1, max_section_depth) + 1)]
    if include_corpus:
        return Strata.chain("corpus", "paper", *levels, "paragraph")
    return Strata.chain("paper", *levels, "paragraph")


class PaperProvider:
    """Arbitrary-depth Material Provider and Payload Source for a single QASPER paper.

    Parses `' ::: '` headings into all available section/subsection levels down to
    individual `paragraph` leaf units, with zero artificial depth limit.
    """

    def __init__(
        self,
        paper: Paper,
        namespace: str = "",
        *,
        precomputed: PaperScents | None = None,
        idf: Mapping[str, float] | None = None,
        strata: Strata | None = None,
    ) -> None:
        self.paper = paper
        self._ns = f"{namespace}:" if namespace else ""
        self._precomputed = precomputed
        self._idf = idf
        self._units: dict[UnitId, Unit] = {}
        self._children: dict[UnitId, list[Unit]] = {}
        self._leaf_units: set[UnitId] = set()
        self.max_section_depth: int = 1
        self._build_graph()
        self.strata: Strata = strata or paper_strata_for_depth(self.max_section_depth)

    @property
    def root_id(self) -> UnitId:
        return f"{self._ns}paper"

    def build(self) -> Material:
        return Material(self.strata, (TOKEN_BUDGET,), (self._units[self.root_id],))

    def root_unit(self) -> Unit:
        return self._units[self.root_id]

    def extend(self, unit: Unit) -> Extension:
        kids = self._children.get(unit.id, [])
        return Extension(tuple(kids), tuple((k.id, unit.id) for k in kids))

    def payload(self, unit: UnitId) -> str:
        raw = self._units[unit].payload
        return str(raw) if raw is not None else ""

    def is_leaf(self, unit: UnitId) -> bool:
        return unit in self._leaf_units

    def all_covers(self, unit: UnitId) -> list[UnitId]:
        return [k.id for k in self._children.get(unit, [])]

    def unit(self, unit_id: UnitId) -> Unit:
        return self._units[unit_id]

    def _summary_for(self, raw_node_id: str, fallback_spec: TreeNodeSpec) -> str:
        if self._precomputed is not None:
            s = self._precomputed.summaries.get(raw_node_id)
            if s:
                return s
        return _offline_compressed_summary(fallback_spec)

    def _build_graph(self) -> None:
        top_nodes, max_depth = build_paper_tree(self.paper)
        self.max_section_depth = max_depth

        def _subtree_texts(node: _MutableSecNode) -> list[str]:
            texts = [p_text for _, _, p_text in node.direct_paragraphs]
            for ch in node.children:
                texts.extend(_subtree_texts(ch))
            return texts

        def _build_section(node: _MutableSecNode) -> Unit:
            depth = len(node.path)
            stratum = f"section_l{depth}"
            breadcrumb = " > ".join(node.path)
            all_paras = _subtree_texts(node)
            subtree_text = "\n\n".join(all_paras)
            child_titles = tuple(ch.path[-1] for ch in node.children)

            spec = TreeNodeSpec(
                node_id=node.node_id,
                kind="section",
                depth=depth,
                title=node.path[-1],
                breadcrumb=breadcrumb,
                text=subtree_text,
                child_titles=child_titles,
                paragraph_count=len(all_paras),
            )
            summary = self._summary_for(node.node_id, spec)
            terms = extract_key_terms(subtree_text, self._idf, top_n=10)
            scent = format_scent(
                kind="section",
                header=f"[{self.paper.title} > {breadcrumb}]",
                summary=summary,
                key_terms=terms,
                toc=child_titles,
                paragraph_count=len(all_paras),
            )

            uid = f"{self._ns}{node.node_id}"
            is_single_leaf = len(node.children) == 0 and len(node.direct_paragraphs) == 1
            if is_single_leaf:
                _, _, only_para = node.direct_paragraphs[0]
                sec_payload = f"## {breadcrumb}\n\n{only_para}"
                unit = Unit(
                    id=uid,
                    stratum=stratum,
                    scent=scent,
                    cost={"tokens": Cost(estimate_tokens(sec_payload))},
                    covers="complete",
                    payload=sec_payload,
                )
                self._units[uid] = unit
                self._children[uid] = []
                self._leaf_units.add(uid)
                return unit

            # Multi-child section container: pure navigational heading (summary stays strictly
            # in the scent so the decision model always drills down to verbatim leaf paragraphs).
            container_payload = f"## {breadcrumb}"
            child_units: list[Unit] = []

            for sec_idx, p_idx, p_text in node.direct_paragraphs:
                raw_pid = f"para:{sec_idx}:{p_idx}"
                p_uid = f"{self._ns}{raw_pid}"
                p_spec = TreeNodeSpec(
                    node_id=raw_pid,
                    kind="paragraph",
                    depth=depth + 1,
                    title=f"{node.path[-1]} ¶{p_idx + 1}",
                    breadcrumb=f"{breadcrumb} ¶{p_idx + 1}",
                    text=p_text,
                    child_titles=(),
                    paragraph_count=1,
                )
                p_summary = self._summary_for(raw_pid, p_spec)
                p_terms = extract_key_terms(p_text, self._idf, top_n=8)
                p_scent = format_scent(
                    kind="paragraph",
                    header=f"[{breadcrumb} ¶{p_idx + 1}]",
                    summary=p_summary,
                    key_terms=p_terms,
                )
                p_payload = f"### {breadcrumb} (¶{p_idx + 1})\n\n{p_text}"
                p_unit = Unit(
                    id=p_uid,
                    stratum="paragraph",
                    scent=p_scent,
                    cost={"tokens": Cost(estimate_tokens(p_payload))},
                    covers="complete",
                    payload=p_payload,
                )
                self._units[p_uid] = p_unit
                self._children[p_uid] = []
                self._leaf_units.add(p_uid)
                child_units.append(p_unit)

            for ch in node.children:
                child_units.append(_build_section(ch))

            unit = Unit(
                id=uid,
                stratum=stratum,
                scent=scent,
                cost={"tokens": Cost(estimate_tokens(container_payload))},
                covers="pending" if child_units else "complete",
                payload=container_payload,
            )
            self._units[uid] = unit
            self._children[uid] = child_units
            return unit

        top_units = [_build_section(node) for node in top_nodes]
        top_titles = tuple(node.path[-1] for node in top_nodes)
        total_paras = sum(len(s.paragraphs) for s in self.paper.sections)

        paper_spec = TreeNodeSpec(
            node_id="paper",
            kind="paper",
            depth=0,
            title=self.paper.title,
            breadcrumb=self.paper.title,
            text=self.paper.full_text,
            child_titles=top_titles,
            paragraph_count=total_paras,
        )
        paper_summary = self._summary_for("paper", paper_spec)
        paper_terms = extract_key_terms(self.paper.full_text, self._idf, top_n=14)
        paper_scent = format_scent(
            kind="paper",
            header=f"[Paper] {self.paper.title}",
            summary=paper_summary,
            key_terms=paper_terms,
            toc=top_titles,
            paragraph_count=total_paras,
        )
        root_payload = f"# {self.paper.title}\n\n## Abstract\n\n{self.paper.abstract}"
        root_unit = Unit(
            id=self.root_id,
            stratum="paper",
            scent=paper_scent,
            cost={"tokens": Cost(estimate_tokens(root_payload))},
            covers="pending" if top_units else "complete",
            payload=root_payload,
        )
        self._units[self.root_id] = root_unit
        self._children[self.root_id] = top_units


class QasperCorpusProvider:
    """Full-depth Material Provider, Section-Max BM25 Selector, and Payload Source for a corpus.

    Hierarchy (dynamic, no max depth):
      corpus (cost 0, unbounded) -> paper -> section_l1 -> ... -> section_lD -> paragraph
    """

    def __init__(
        self,
        papers: Mapping[str, Paper],
        *,
        scents_by_paper: Mapping[str, PaperScents] | None = None,
    ) -> None:
        self.papers = dict(papers)
        self._idf = compute_corpus_idf(self.papers)
        scent_map = scents_by_paper or {}

        # Compute true max nesting depth across the entire corpus (no hardcoded cap)
        max_depth = 1
        for paper in self.papers.values():
            _, d = build_paper_tree(paper)
            max_depth = max(max_depth, d)
        self.max_section_depth = max_depth
        self.strata = paper_strata_for_depth(max_depth, include_corpus=True)

        self._providers: dict[str, PaperProvider] = {
            pid: PaperProvider(
                paper,
                namespace=pid,
                precomputed=scent_map.get(pid),
                idf=self._idf,
            )
            for pid, paper in self.papers.items()
        }

        # Section-level + scent-enriched BM25 index: ranks papers by their best-matching section
        # or scent summary, eliminating the long-document length penalty of whole-paper BM25.
        sec_docs: dict[str, str] = {}
        self._doc_to_pid: dict[str, str] = {}
        for pid, paper in self.papers.items():
            prov = self._providers[pid]
            sec_docs[f"{pid}:root"] = f"{paper.title}\n{paper.abstract}\n{prov.root_unit().scent}"
            self._doc_to_pid[f"{pid}:root"] = pid
            for sec in paper.sections:
                key = f"{pid}:s{sec.index}"
                sec_docs[key] = f"{paper.title}\n{sec.name}\n{sec.full_text}"
                self._doc_to_pid[key] = pid
        self._index = BM25(sec_docs)

    def build(self) -> Material:
        root = Unit(
            id=CORPUS_ROOT,
            stratum="corpus",
            scent=f"QASPER corpus ({len(self.papers)} papers). Search to discover candidates.",
            cost={"tokens": Cost(0)},
            covers="unbounded",
            payload="",
        )
        return Material(self.strata, (TOKEN_BUDGET,), (root,))

    def search(self, target: Unit, query: object, count: int) -> SearchResult:
        # Rank papers by max matching section/scent BM25 score; pad remaining papers if count > hits
        best_score: dict[str, float] = {}
        for doc_key, score in self._index.rank(str(query)):
            pid = self._doc_to_pid[doc_key]
            if pid not in best_score:
                best_score[pid] = score
        ordered: list[tuple[str, float]] = list(best_score.items())
        for pid in sorted(self.papers):
            if pid not in best_score:
                ordered.append((pid, 0.0))

        hits = tuple(
            replace(
                root := self._providers[pid].root_unit(),
                scent=f"(BM25 rank {rank}/{len(ordered)}, score {score:.2f}) {root.scent}",
            )
            for rank, (pid, score) in enumerate(ordered[:count], 1)
        )
        return SearchResult(hits, tuple((h.id, target.id) for h in hits))

    def extend(self, unit: Unit) -> Extension:
        pid = unit.id.split(":", 1)[0]
        return self._providers[pid].extend(unit)

    def payload(self, unit: UnitId) -> str:
        if unit == CORPUS_ROOT:
            return ""
        pid = unit.id.split(":", 1)[0] if isinstance(unit, Unit) else unit.split(":", 1)[0]
        return self._providers[pid].payload(unit)

    def is_leaf(self, unit: UnitId) -> bool:
        if unit == CORPUS_ROOT:
            return False
        pid = unit.split(":", 1)[0]
        return self._providers[pid].is_leaf(unit)

    def provider_for(self, paper_id: str) -> PaperProvider:
        return self._providers[paper_id]


def format_scent_tree_preview(
    provider: PaperProvider,
    *,
    max_children_per_level: int = 4,
) -> str:
    """Render a readable full-depth tree preview showing units, strata, costs, and scents."""
    lines: list[str] = [
        f"=== Paper: {provider.paper.id} — {provider.paper.title} "
        f"(max section depth: {provider.max_section_depth}, strata: {provider.strata.ids}) ==="
    ]

    def _render(uid: UnitId, indent: int) -> None:
        u = provider.unit(uid)
        prefix = "  " * indent
        cost = u.cost["tokens"].estimate
        lines.append(f"{prefix}- [{u.id}] stratum={u.stratum} cost={cost:.0f}tok covers={u.covers}")
        lines.append(f"{prefix}  scent: {u.scent}")
        kids = provider.all_covers(uid)
        for child_id in kids[:max_children_per_level]:
            _render(child_id, indent + 1)
        if len(kids) > max_children_per_level:
            lines.append(f"{prefix}  ... ({len(kids) - max_children_per_level} more siblings)")

    _render(provider.root_id, 0)
    return "\n".join(lines)
