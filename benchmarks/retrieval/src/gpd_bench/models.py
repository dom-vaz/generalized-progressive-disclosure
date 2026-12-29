"""Decision, generator, and judge backends (live Gemini 4 / Decision 2 + offline dry-run)."""

from __future__ import annotations

import random
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from progressive_disclosure import AvailableUnit, UnitId

from .dataset import GoldAnswer, estimate_tokens

_RETRY_DELAY_RE = re.compile(r"retry in ([0-9]+(?:\.[0-9]+)?)s", re.IGNORECASE)


def _call_with_retry[T](fn: Callable[[], T], *, max_attempts: int = 7) -> T:
    """Retry transient Gemini API rate-limit (429) and server (500/503/504) errors."""
    for attempt in range(max_attempts):
        try:
            return fn()
        except Exception as exc:
            msg = str(exc)
            code = getattr(exc, "code", None)
            is_transient = code in (429, 500, 503, 504) or any(
                tok in msg
                for tok in (
                    "429",
                    "RESOURCE_EXHAUSTED",
                    "503",
                    "UNAVAILABLE",
                    "500",
                    "504",
                    "DEADLINE_EXCEEDED",
                )
            )
            if not is_transient or attempt == max_attempts - 1:
                raise
            m = _RETRY_DELAY_RE.search(msg)
            base_delay = float(m.group(1)) + 1.0 if m else min(45.0, 3.0 * (2**attempt))
            time.sleep(base_delay + random.uniform(0.2, 1.5))
    raise RuntimeError("Unreachable retry loop exit")


_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "many",
        "much",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)

QA_SYSTEM_RULES = (
    "You are answering a scientific-paper question strictly from the provided context.\n"
    "Rules:\n"
    "- Be concise and factual (1-2 sentences or the exact value/span).\n"
    "- If the question is a Yes/No question, start with 'Yes' or 'No'.\n"
    "- If the provided context does not contain enough information to answer, reply exactly: "
    "Unanswerable"
)


@dataclass(frozen=True)
class ModelPricing:
    model_id: str
    input_per_1m_usd: float
    output_per_1m_usd: float
    cached_input_per_1m_usd: float

    def cost_usd(
        self,
        input_tokens: int,
        output_tokens: int,
        *,
        cached_input_tokens: int = 0,
    ) -> float:
        cached = min(max(0, cached_input_tokens), max(0, input_tokens))
        fresh = max(0, input_tokens - cached)
        return (
            fresh * self.input_per_1m_usd
            + cached * self.cached_input_per_1m_usd
            + output_tokens * self.output_per_1m_usd
        ) / 1_000_000.0


DEFAULT_DECISION_MODEL = "gemini-decision-2"

MODEL_ALIASES: dict[str, str] = {
    "hydrogen": "gemini-4-hydrogen",
    "neon": "gemini-4-neon",
    "carbon": "gemini-4-carbon",
    "decision-1": "gemini-decision-1",
    "decision-2": "gemini-decision-2",
}

PRICING: dict[str, ModelPricing] = {
    "gemini-decision-1": ModelPricing("gemini-decision-1", 0.10, 0.00, 0.10),
    "gemini-decision-2": ModelPricing("gemini-decision-2", 0.10, 0.00, 0.10),
    "gemini-4-hydrogen": ModelPricing("gemini-4-hydrogen", 1.50, 7.50, 0.075),
    "gemini-4-neon": ModelPricing("gemini-4-neon", 3.00, 15.00, 0.15),
    "gemini-4-carbon": ModelPricing("gemini-4-carbon", 4.00, 20.00, 0.20),
}


def resolve_model_id(name: str) -> str:
    return MODEL_ALIASES.get(name.lower(), name)


def pricing_for(model_id: str) -> ModelPricing:
    resolved = resolve_model_id(model_id)
    if resolved not in PRICING:
        raise ValueError(f"Unknown model {model_id!r}; known: {sorted(PRICING)}")
    return PRICING[resolved]


@dataclass(frozen=True)
class DecisionResult:
    sufficient_prob: float
    unit_scores: Mapping[UnitId, float]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float


@dataclass(frozen=True)
class GenerationResult:
    answer: str
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cost_usd: float
    latency_ms: float
    cached_input_tokens: int = 0
    uncached_cost_usd: float = 0.0


@dataclass(frozen=True)
class JudgeResult:
    correct_prob: float
    input_tokens: int
    cost_usd: float


class DecisionBackend(Protocol):
    model_id: str

    def evaluate_frontier(
        self,
        question: str,
        disclosed_context: str,
        available: Sequence[AvailableUnit],
    ) -> DecisionResult: ...

    def judge_answer(
        self,
        question: str,
        gold_answers: Sequence[GoldAnswer],
        prediction: str,
    ) -> JudgeResult: ...


class GeneratorBackend(Protocol):
    model_id: str
    pricing: ModelPricing

    def generate(self, question: str, context: str) -> GenerationResult: ...


def _qa_prompt(question: str, context: str) -> str:
    """Put the shared context BEFORE the question so Gemini 4 implicit prefix caching hits."""
    return f"{QA_SYSTEM_RULES}\n\nContext:\n{context}\n\nQuestion: {question}\n\nAnswer:"


def _decision_context(
    question: str,
    disclosed_context: str,
    available: Sequence[AvailableUnit],
) -> tuple[str, dict[str, UnitId]]:
    key_to_uid: dict[str, UnitId] = {}
    lines = [
        f"QUESTION:\n{question}\n",
        "CURRENTLY DISCLOSED MATERIAL:\n"
        + (disclosed_context.strip() if disclosed_context.strip() else "(none yet)"),
        "\nAVAILABLE FRONTIER UNITS (not yet disclosed):",
    ]
    for i, u in enumerate(available):
        key = f"u{i}"
        key_to_uid[key] = u.id
        cost = u.cost["tokens"].estimate
        lines.append(f"- [{key}] stratum={u.stratum} cost={cost:.0f} tokens | scent: {u.scent}")
    return "\n".join(lines), key_to_uid


# --------------------------------------------------------------------------- Live Gemini Backends


class GeminiDecisionBackend:
    """Live Google Decisions API backend powered by `gemini-decision-2` (or `gemini-decision-1`)."""

    def __init__(self, model_id: str = DEFAULT_DECISION_MODEL) -> None:
        from google import genai  # lazy import so dry-run works without google-genai

        self.model_id = resolve_model_id(model_id)
        self.pricing = pricing_for(self.model_id)
        self._client = genai.Client(http_options={"api_version": "v1beta"})

    def evaluate_frontier(
        self,
        question: str,
        disclosed_context: str,
        available: Sequence[AvailableUnit],
    ) -> DecisionResult:
        shared_input, key_to_uid = _decision_context(question, disclosed_context, available)
        questions: dict[str, dict[str, Any]] = {
            "sufficient": {
                "type": "noul",
                "instructions": (
                    "Does the CURRENTLY DISCLOSED MATERIAL already contain sufficient direct, "
                    "concrete evidence (not just a high-level summary or outline) to accurately "
                    "answer the QUESTION?"
                ),
            }
        }
        for key in key_to_uid:
            questions[key] = {
                "type": "noul",
                "instructions": (
                    f"Is available Frontier unit [{key}] (or the deeper subsections/paragraphs "
                    "revealed by opening it, based on its summary, TOC, and key terms) likely to "
                    "contain important evidence needed to answer the QUESTION that is not yet in "
                    "the disclosed material?"
                ),
            }

        t0 = time.perf_counter()
        result = _call_with_retry(
            lambda: self._client.decisions.create(
                model=self.model_id,
                input=shared_input,
                questions=questions,
            )
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0

        answers = result.answers
        sufficient_prob = float(answers["sufficient"].noul)
        scores = {uid: float(answers[key].noul) for key, uid in key_to_uid.items()}
        usage = getattr(result, "usage", None)
        input_tokens = int(getattr(usage, "total_input_tokens", 0) or estimate_tokens(shared_input))
        cost = self.pricing.cost_usd(input_tokens, 0)
        return DecisionResult(
            sufficient_prob=sufficient_prob,
            unit_scores=scores,
            input_tokens=input_tokens,
            output_tokens=0,
            cost_usd=cost,
            latency_ms=latency_ms,
        )

    def judge_answer(
        self,
        question: str,
        gold_answers: Sequence[GoldAnswer],
        prediction: str,
    ) -> JudgeResult:
        refs = "\n".join(f"- ({g.answer_type}) {g.text}" for g in gold_answers)
        shared_input = (
            f"QUESTION:\n{question}\n\n"
            f"GOLD REFERENCE ANSWERS (any one is acceptable):\n{refs}\n\n"
            f"CANDIDATE ANSWER:\n{prediction}\n"
        )
        result = _call_with_retry(
            lambda: self._client.decisions.create(
                model=self.model_id,
                input=shared_input,
                questions={
                    "correct": {
                        "type": "noul",
                        "instructions": (
                            "Is the CANDIDATE ANSWER factually consistent with and equivalent in "
                            "meaning to at least one GOLD REFERENCE ANSWER?"
                        ),
                    }
                },
            )
        )
        prob = float(result.answers["correct"].noul)
        usage = getattr(result, "usage", None)
        input_tokens = int(getattr(usage, "total_input_tokens", 0) or estimate_tokens(shared_input))
        return JudgeResult(
            correct_prob=prob,
            input_tokens=input_tokens,
            cost_usd=self.pricing.cost_usd(input_tokens, 0),
        )


class GeminiGeneratorBackend:
    """Live Gemini 4 answer generator with optional Context Caching and thinking controls."""

    def __init__(
        self,
        model_name: str,
        *,
        temperature: float = 0.0,
        thinking_level: str | None = None,
        thinking_budget: int | None = None,
    ) -> None:
        from google import genai
        from google.genai import types

        self.model_id = resolve_model_id(model_name)
        self.pricing = pricing_for(self.model_id)
        self._client = genai.Client()
        self._types = types
        self._temperature = temperature
        norm_level = (thinking_level or "").strip().lower()
        self._thinking_level = None if norm_level in ("", "none") else norm_level.upper()
        self._thinking_budget = thinking_budget

    def _thinking_config(self) -> Any:
        kwargs: dict[str, Any] = {}
        if self._thinking_level is not None:
            kwargs["thinking_level"] = getattr(self._types.ThinkingLevel, self._thinking_level)
        if self._thinking_budget is not None:
            kwargs["thinking_budget"] = self._thinking_budget
        return self._types.ThinkingConfig(**kwargs) if kwargs else None

    def generate(self, question: str, context: str) -> GenerationResult:
        prompt = _qa_prompt(question, context)
        cfg_kwargs: dict[str, Any] = {"temperature": self._temperature}
        tcfg = self._thinking_config()
        if tcfg is not None:
            cfg_kwargs["thinking_config"] = tcfg

        t0 = time.perf_counter()
        resp = _call_with_retry(
            lambda: self._client.models.generate_content(
                model=self.model_id,
                contents=prompt,
                config=self._types.GenerateContentConfig(**cfg_kwargs),
            )
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        text = (resp.text or "").strip()

        usage = getattr(resp, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or estimate_tokens(prompt))
        cached_tokens = int(getattr(usage, "cached_content_token_count", 0) or 0)
        cand_tokens = int(getattr(usage, "candidates_token_count", 0) or estimate_tokens(text))
        think_tokens = int(getattr(usage, "thoughts_token_count", 0) or 0)
        total_out = cand_tokens + think_tokens
        cost = self.pricing.cost_usd(input_tokens, total_out, cached_input_tokens=cached_tokens)
        uncached_cost = self.pricing.cost_usd(input_tokens, total_out, cached_input_tokens=0)
        return GenerationResult(
            answer=text,
            input_tokens=input_tokens,
            output_tokens=total_out,
            thinking_tokens=think_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
            cached_input_tokens=cached_tokens,
            uncached_cost_usd=uncached_cost,
        )


# ------------------------------------------------------------------------ Offline Dry-Run Backends


def _keywords(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOPWORDS}


class DryRunDecisionBackend:
    """Deterministic zero-cost lexical decision backend for offline dry-runs and CI tests."""

    def __init__(self, model_id: str = DEFAULT_DECISION_MODEL) -> None:
        self.model_id = resolve_model_id(model_id)
        self.pricing = pricing_for(self.model_id)
        self.evaluate_calls = 0
        self._lock = threading.Lock()

    def evaluate_frontier(
        self,
        question: str,
        disclosed_context: str,
        available: Sequence[AvailableUnit],
    ) -> DecisionResult:
        with self._lock:
            self.evaluate_calls += 1
        shared_input, _ = _decision_context(question, disclosed_context, available)
        q_kw = _keywords(question)
        d_kw = _keywords(disclosed_context)
        overlap = len(q_kw & d_kw) / max(len(q_kw), 1)
        # Disclosed text looks "sufficient" once leaf paragraphs/sections cover >=65% of query terms
        has_detail = "### " in disclosed_context or len(disclosed_context.split("## ")) > 2
        sufficient_prob = min(0.95, 0.25 + 0.7 * overlap) if has_detail else min(0.55, overlap)

        scores: dict[UnitId, float] = {}
        for u in available:
            s_kw = _keywords(str(u.scent))
            hit = len(q_kw & s_kw) / max(len(q_kw), 1)
            bonus = 0.12 if u.stratum == "paragraph" else 0.0
            scores[u.id] = min(0.98, max(0.05, 0.15 + 0.8 * hit + bonus))

        input_tokens = estimate_tokens(shared_input)
        return DecisionResult(
            sufficient_prob=sufficient_prob,
            unit_scores=scores,
            input_tokens=input_tokens,
            output_tokens=0,
            cost_usd=self.pricing.cost_usd(input_tokens, 0),
            latency_ms=0.2,
        )

    def judge_answer(
        self,
        question: str,
        gold_answers: Sequence[GoldAnswer],
        prediction: str,
    ) -> JudgeResult:
        p_kw = _keywords(prediction)
        best = 0.0
        for g in gold_answers:
            if g.answer_type == "unanswerable" and "unanswerable" in prediction.lower():
                best = 1.0
                break
            g_kw = _keywords(g.text)
            if g_kw:
                best = max(best, len(p_kw & g_kw) / len(g_kw))
        toks = estimate_tokens(question + prediction)
        return JudgeResult(
            correct_prob=min(0.99, max(0.01, best)),
            input_tokens=toks,
            cost_usd=self.pricing.cost_usd(toks, 0),
        )


class DryRunGeneratorBackend:
    """Deterministic zero-cost extractive generator for offline dry-runs and projected pricing."""

    def __init__(
        self,
        model_name: str,
        *,
        thinking_level: str | None = None,
        thinking_budget: int | None = None,
    ) -> None:
        self.model_id = resolve_model_id(model_name)
        self.pricing = pricing_for(self.model_id)
        norm_level = (thinking_level or "").strip().lower()
        self._thinking_level = None if norm_level in ("", "none") else norm_level
        self._thinking_budget = thinking_budget
        self._seen_prefixes: set[str] = set()
        self._lock = threading.Lock()

    def generate(self, question: str, context: str) -> GenerationResult:
        prompt = _qa_prompt(question, context)
        q_kw = _keywords(question)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", context) if s.strip()]
        best_sent, best_score = "", 0.0
        for sent in sentences:
            if sent.startswith("#"):
                continue
            s_kw = _keywords(sent)
            if not s_kw:
                continue
            score = len(q_kw & s_kw) / max(len(q_kw), 1)
            if score > best_score:
                best_sent, best_score = sent, score

        if best_score < 0.35:
            answer = "Unanswerable"
        elif question.lower().startswith(("did ", "does ", "is ", "are ", "was ", "were ")):
            neg = any(w in best_sent.lower() for w in ("not ", "never ", "no "))
            answer = f"{'No' if neg else 'Yes'}. {best_sent}"
        else:
            answer = best_sent

        input_tokens = estimate_tokens(prompt)
        ctx_tokens = estimate_tokens(context)
        # Simulate Gemini 4 implicit prefix caching when the exact same context repeats
        with self._lock:
            if context in self._seen_prefixes and ctx_tokens >= 200:
                cached_tokens = ctx_tokens
            else:
                cached_tokens = 0
                self._seen_prefixes.add(context)
        think_tokens = 120 if self._thinking_budget is None else min(120, self._thinking_budget)
        output_tokens = max(estimate_tokens(answer) + think_tokens, 30 + think_tokens)
        cost = self.pricing.cost_usd(input_tokens, output_tokens, cached_input_tokens=cached_tokens)
        uncached_cost = self.pricing.cost_usd(input_tokens, output_tokens, cached_input_tokens=0)
        return GenerationResult(
            answer=answer,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            thinking_tokens=think_tokens,
            cost_usd=cost,
            latency_ms=0.5,
            cached_input_tokens=cached_tokens,
            uncached_cost_usd=uncached_cost,
        )
