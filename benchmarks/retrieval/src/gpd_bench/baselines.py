"""Retrieval baselines: Full-Context Dump and Top-k Chunk RAG (BM25)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from progressive_disclosure_retrieval import BM25

from .dataset import Paper, estimate_tokens


@dataclass(frozen=True)
class RetrievedContext:
    arm: str
    context_text: str
    estimated_context_tokens: int
    chunks_or_units: int


def chunk_text(text: str, *, chunk_words: int = 300, overlap_words: int = 40) -> list[str]:
    """Split text into fixed-size overlapping chunks (~400 tokens each with ~50-token overlap)."""
    words = text.split()
    if not words:
        return []
    step = max(1, chunk_words - overlap_words)
    chunks: list[str] = []
    for start in range(0, len(words), step):
        piece = words[start : start + chunk_words]
        if not piece:
            break
        chunks.append(" ".join(piece))
        if start + chunk_words >= len(words):
            break
    return chunks


class FullContextBaseline:
    """Dumps the entire paper (single mode) or entire corpus (corpus mode) into the prompt."""

    def __init__(self, papers: Mapping[str, Paper], *, max_tokens: int = 900_000) -> None:
        self.papers = dict(papers)
        self.max_tokens = max_tokens

    def retrieve_single(self, paper_id: str) -> RetrievedContext:
        text = self.papers[paper_id].full_text
        return RetrievedContext(
            arm="full",
            context_text=text,
            estimated_context_tokens=estimate_tokens(text),
            chunks_or_units=1,
        )

    def retrieve_corpus(self) -> RetrievedContext:
        parts: list[str] = []
        used = 0
        count = 0
        for pid in sorted(self.papers):
            block = self.papers[pid].full_text
            toks = estimate_tokens(block)
            if used + toks > self.max_tokens and parts:
                break
            parts.append(block)
            used += toks
            count += 1
        text = "\n\n---\n\n".join(parts)
        return RetrievedContext(
            arm="full",
            context_text=text,
            estimated_context_tokens=estimate_tokens(text),
            chunks_or_units=count,
        )


class ChunkRagBaseline:
    """Classic flat-chunking BM25 RAG baseline (400-token chunks, top-k retrieval)."""

    def __init__(
        self,
        papers: Mapping[str, Paper],
        *,
        chunk_words: int = 300,
        overlap_words: int = 40,
    ) -> None:
        self.papers = dict(papers)
        self._single_chunks: dict[str, dict[str, str]] = {}
        self._single_bm25: dict[str, BM25] = {}
        corpus_chunks: dict[str, str] = {}

        for pid, paper in papers.items():
            raw_chunks = chunk_text(
                paper.full_text, chunk_words=chunk_words, overlap_words=overlap_words
            )
            labeled = {
                f"{pid}#c{i}": f"[{paper.title} | chunk {i + 1}]\n{c}"
                for i, c in enumerate(raw_chunks)
            }
            self._single_chunks[pid] = labeled
            self._single_bm25[pid] = BM25(labeled)
            corpus_chunks.update(labeled)

        self._corpus_chunks = corpus_chunks
        self._corpus_bm25 = BM25(corpus_chunks)

    def retrieve_single(self, paper_id: str, query: str, *, k: int = 5) -> RetrievedContext:
        ranked = self._single_bm25[paper_id].rank(query)[:k]
        keys = list(self._single_chunks[paper_id])[:k] if not ranked else [cid for cid, _ in ranked]
        text = "\n\n---\n\n".join(self._single_chunks[paper_id][cid] for cid in keys)
        return RetrievedContext(
            arm=f"chunk_k{k}",
            context_text=text,
            estimated_context_tokens=estimate_tokens(text),
            chunks_or_units=len(keys),
        )

    def retrieve_corpus(self, query: str, *, k: int = 5) -> RetrievedContext:
        ranked = self._corpus_bm25.rank(query)[:k]
        keys = [cid for cid, _ in ranked]
        text = "\n\n---\n\n".join(self._corpus_chunks[cid] for cid in keys)
        return RetrievedContext(
            arm=f"chunk_k{k}",
            context_text=text,
            estimated_context_tokens=estimate_tokens(text),
            chunks_or_units=len(keys),
        )
