"""GPD Retrieval Host driven by `gemini-decision-2` (or DryRunDecisionBackend).

Runs strictly on top of the unchanged `progressive-disclosure` core, exercising:
  - Frontier scent evaluation via single-pass Decisions API calls
  - Full arbitrary-depth lazy extension (`covers="pending"`, zero max depth)
  - Corpus-wide `Search` (`covers="unbounded"`)
  - Unlimited navigation depth by default (`max_turns=None`): termination is governed
    naturally by sufficiency, Frontier exhaustion, or hard token `wall` + `Withdraw`
  - Exact `Episode.replay` verification on every single episode
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from progressive_disclosure import (
    AvailableUnit,
    Close,
    DemandRejected,
    Disclose,
    Episode,
    Search,
    UnitId,
    Withdraw,
)

from .models import DecisionBackend
from .qasper_provider import CORPUS_ROOT, PaperProvider, QasperCorpusProvider

_WORD_RE = re.compile(r"[a-z0-9]{3,}")


@dataclass(frozen=True)
class HostConfig:
    wall_tokens: int = 2000
    max_turns: int | None = None  # None = no artificial depth/turn limit
    search_count: int = 30
    sufficiency_threshold: float = 0.90
    continue_if_frontier_above: float = 0.50
    relevance_threshold: float = 0.15
    top_per_turn: int = 3
    max_frontier_eval: int = 45


@dataclass(frozen=True)
class GpdRunOutcome:
    context_text: str
    disclosed_units: tuple[UnitId, ...]
    withdrawn_units: tuple[UnitId, ...]
    spent_tokens: float
    turns: int
    wall_rejections: int
    withdrawals: int
    decision_input_tokens: int
    decision_cost_usd: float
    decision_latency_ms: float
    replay_verified: bool


class GpdRetrievalHost:
    """Host loop connecting a DecisionBackend to a GPD Episode."""

    def __init__(self, decision: DecisionBackend, config: HostConfig | None = None) -> None:
        self.decision = decision
        self.config = config or HostConfig()

    def run_single(self, provider: PaperProvider, question: str) -> GpdRunOutcome:
        first_material = provider.build()
        limits = {"tokens": float(self.config.wall_tokens)}
        ep = Episode.open(first_material, limits, provider=provider)
        return self._drive(
            ep,
            first_material,
            limits,
            provider.payload,
            provider.is_leaf,
            question,
            is_corpus=False,
        )

    def run_corpus(self, corpus: QasperCorpusProvider, question: str) -> GpdRunOutcome:
        first_material = corpus.build()
        limits = {"tokens": float(self.config.wall_tokens)}
        ep = Episode.open(first_material, limits, provider=corpus, selector=corpus)
        # Step 1: zero-cost Search puts candidate papers into the Frontier
        ep.apply(Search(CORPUS_ROOT, question, count=self.config.search_count))
        return self._drive(
            ep,
            first_material,
            limits,
            corpus.payload,
            corpus.is_leaf,
            question,
            is_corpus=True,
        )

    def _drive(
        self,
        ep: Episode,
        first_material: object,
        limits: dict[str, float],
        payload_fn: Callable[[UnitId], str],
        is_leaf_fn: Callable[[UnitId], bool],
        question: str,
        *,
        is_corpus: bool,
    ) -> GpdRunOutcome:
        unit_scores: dict[UnitId, float] = {}
        decision_tokens = 0
        decision_cost = 0.0
        decision_latency_ms = 0.0
        wall_rejections = 0
        withdrawals = 0
        turns = 0

        while ep.status == "open":
            if self.config.max_turns is not None and turns >= self.config.max_turns:
                break
            # Exclude already-withdrawn units so unlimited turns can never oscillate
            avail = tuple(u for u in ep.frontier().available if u.id not in ep.state.withdrawn)
            if not avail:
                break

            # Prevent sibling-paragraph floods (e.g. a 73-paragraph section) from crowding out
            # navigational containers or inflating decision input tokens.
            eval_avail = self._select_eval_frontier(avail, question, unit_scores)

            disclosed_text = self._assemble_context(ep, payload_fn)
            dec = self.decision.evaluate_frontier(question, disclosed_text, eval_avail)
            turns += 1
            decision_tokens += dec.input_tokens
            decision_cost += dec.cost_usd
            decision_latency_ms += dec.latency_ms
            unit_scores.update(dec.unit_scores)

            # Stop early only once leaf evidence is disclosed AND no high-scoring Frontier unit
            # still promises missing evidence (prevents quitting right after opening a key section).
            has_leaf = any(is_leaf_fn(uid) for uid in ep.state.disclosed)
            best_avail = max((dec.unit_scores.get(u.id, 0.0) for u in eval_avail), default=0.0)
            if (
                has_leaf
                and dec.sufficient_prob >= self.config.sufficiency_threshold
                and best_avail < self.config.continue_if_frontier_above
            ):
                break
            if (
                not is_corpus
                and dec.sufficient_prob >= 0.94
                and best_avail < self.config.continue_if_frontier_above
            ):
                break

            # Rank Frontier candidates by relevance probability (tie-break by lower token cost)
            ranked = sorted(
                eval_avail,
                key=lambda u: (-dec.unit_scores.get(u.id, 0.0), u.cost["tokens"].estimate),
            )
            picks = [
                u
                for u in ranked
                if dec.unit_scores.get(u.id, 0.0) >= self.config.relevance_threshold
            ][: self.config.top_per_turn]
            if not picks:
                # Never abort with zero leaf evidence on early turns if a plausible lead exists
                if (turns == 1 or (not has_leaf and turns <= 3)) and ranked:
                    picks = [ranked[0]]
                else:
                    break

            made_progress = False
            for pick in picks:
                if ep.status != "open":
                    break
                ok, rej, wdr = self._disclose_with_eviction(ep, pick, unit_scores)
                wall_rejections += rej
                withdrawals += wdr
                made_progress = made_progress or ok
            if not made_progress:
                break

        if ep.status == "open":
            ep.apply(Close())

        rebuilt = Episode.replay(first_material, limits, ep.events)  # type: ignore[arg-type]
        replay_ok = rebuilt.state == ep.state and rebuilt.demands == ep.demands

        final_context = self._assemble_context(ep, payload_fn)
        return GpdRunOutcome(
            context_text=final_context,
            disclosed_units=ep.state.disclosed,
            withdrawn_units=tuple(sorted(ep.state.withdrawn)),
            spent_tokens=ep.frontier().budgets["tokens"].spent,
            turns=turns,
            wall_rejections=wall_rejections,
            withdrawals=withdrawals,
            decision_input_tokens=decision_tokens,
            decision_cost_usd=decision_cost,
            decision_latency_ms=decision_latency_ms,
            replay_verified=replay_ok,
        )

    def _disclose_with_eviction(
        self,
        ep: Episode,
        pick: AvailableUnit,
        scores: dict[UnitId, float],
    ) -> tuple[bool, int, int]:
        """Try to disclose `pick`; on a wall rejection, evict lower-value disclosed units."""
        wall_rejections = 0
        withdrawals = 0
        pick_score = scores.get(pick.id, 0.0)

        events = ep.apply(Disclose((pick.id,)))
        if not any(isinstance(e, DemandRejected) for e in events):
            return True, wall_rejections, withdrawals
        if not any(isinstance(e, DemandRejected) and e.reason == "wall" for e in events):
            return False, wall_rejections, withdrawals

        wall_rejections += 1
        # Evict lowest-scored non-root disclosed units that are not ancestors of `pick`
        roots = {ep.state.disclosed[0]} if ep.state.disclosed else set()
        for _ in range(3):
            candidates = [
                uid
                for uid in ep.state.disclosed
                if uid not in roots
                and not ep.refines(pick.id, uid)
                and scores.get(uid, 0.0) < pick_score
            ]
            if not candidates:
                break
            candidates.sort(key=lambda uid: scores.get(uid, 0.0))
            victim = candidates[0]
            w_events = ep.apply(Withdraw((victim,)))
            if any(isinstance(e, DemandRejected) for e in w_events):
                break
            withdrawals += 1
            retry = ep.apply(Disclose((pick.id,)))
            if not any(isinstance(e, DemandRejected) for e in retry):
                return True, wall_rejections, withdrawals
            if any(isinstance(e, DemandRejected) and e.reason == "wall" for e in retry):
                wall_rejections += 1
            else:
                break
        return False, wall_rejections, withdrawals

    def _select_eval_frontier(
        self,
        avail: tuple[AvailableUnit, ...],
        question: str,
        prev_scores: dict[UnitId, float],
    ) -> tuple[AvailableUnit, ...]:
        """Keep all structural containers visible; rank excess leaf paragraphs by query overlap."""
        cap = self.config.max_frontier_eval
        if len(avail) <= cap:
            return avail
        containers = [u for u in avail if u.stratum != "paragraph"]
        paragraphs = [u for u in avail if u.stratum == "paragraph"]
        q_terms = set(_WORD_RE.findall(question.lower()))

        def _para_rank(u: AvailableUnit) -> tuple[float, float]:
            s_terms = set(_WORD_RE.findall(str(u.scent).lower()))
            overlap = len(q_terms & s_terms) / max(len(q_terms), 1)
            return (prev_scores.get(u.id, 0.0) + overlap, -u.cost["tokens"].estimate)

        if len(containers) >= cap:
            containers.sort(key=_para_rank, reverse=True)
            return tuple(containers[:cap])
        slots = cap - len(containers)
        paragraphs.sort(key=_para_rank, reverse=True)
        return tuple(containers + paragraphs[:slots])

    @staticmethod
    def _assemble_context(ep: Episode, payload_fn: Callable[[UnitId], str]) -> str:
        parts: list[str] = []
        for uid in ep.state.disclosed:
            text = str(payload_fn(uid)).strip()
            if text:
                parts.append(text)
        return "\n\n".join(parts)
