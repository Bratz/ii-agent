"""Maximal Marginal Relevance (MMR) re-ranking algorithm.

Ported from OpenClaw's src/memory/mmr.ts (215 lines).

MMR balances relevance with diversity by iteratively selecting results
that maximize:  lambda * relevance - (1-lambda) * max_similarity_to_selected

Reference: Carbonell & Goldstein, "The Use of MMR, Diversity-Based
Reranking" (1998).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, TypeVar


@dataclass
class MMRConfig:
    """Configuration for MMR re-ranking.

    Ported from OpenClaw ``MMRConfig`` (mmr.ts:16-21).
    """

    enabled: bool = False
    lambda_: float = 0.7  # 0 = max diversity, 1 = max relevance


DEFAULT_MMR_CONFIG = MMRConfig(enabled=False, lambda_=0.7)


# ---------------------------------------------------------------------------
# Tokenization + Jaccard similarity — ported from mmr.ts:32-68
# ---------------------------------------------------------------------------

def tokenize(text: str) -> Set[str]:
    """Tokenize text for Jaccard similarity computation.

    Ported from OpenClaw ``tokenize`` (mmr.ts:32-35).
    """
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    return set(tokens)


def jaccard_similarity(set_a: Set[str], set_b: Set[str]) -> float:
    """Compute Jaccard similarity between two token sets.

    Ported from OpenClaw ``jaccardSimilarity`` (mmr.ts:41-61).
    Returns a value in [0, 1] where 1 means identical.
    """
    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0

    intersection_size = len(set_a & set_b)
    union_size = len(set_a | set_b)
    return intersection_size / union_size if union_size > 0 else 0.0


def text_similarity(content_a: str, content_b: str) -> float:
    """Compute text similarity using Jaccard on tokens.

    Ported from OpenClaw ``textSimilarity`` (mmr.ts:66-68).
    """
    return jaccard_similarity(tokenize(content_a), tokenize(content_b))


# ---------------------------------------------------------------------------
# MMR core algorithm — ported from mmr.ts:96-183
# ---------------------------------------------------------------------------

@dataclass
class MMRItem:
    """An item to be ranked by MMR."""

    id: str
    score: float
    content: str


def compute_mmr_score(relevance: float, max_similarity: float, lambda_: float) -> float:
    """Compute MMR score for a candidate item.

    Ported from OpenClaw ``computeMMRScore`` (mmr.ts:100-102).
    MMR = lambda * relevance - (1 - lambda) * max_similarity_to_selected
    """
    return lambda_ * relevance - (1 - lambda_) * max_similarity


T = TypeVar("T")


def mmr_rerank(
    items: List[MMRItem],
    config: Optional[MMRConfig] = None,
) -> List[MMRItem]:
    """Re-rank items using Maximal Marginal Relevance (MMR).

    Ported from OpenClaw ``mmrRerank`` (mmr.ts:116-183).

    The algorithm iteratively selects items that balance relevance
    with diversity:
    1. Start with the highest-scoring item
    2. For each remaining slot, select the item that maximizes MMR
    3. MMR = lambda * relevance - (1-lambda) * max_similarity
    """
    if config is None:
        config = DEFAULT_MMR_CONFIG

    if not config.enabled or len(items) <= 1:
        return list(items)

    lambda_ = max(0.0, min(1.0, config.lambda_))

    # lambda=1 means no diversity penalty → just sort by relevance
    if lambda_ == 1.0:
        return sorted(items, key=lambda i: i.score, reverse=True)

    # Pre-tokenize all items for efficiency
    token_cache: Dict[str, Set[str]] = {}
    for item in items:
        token_cache[item.id] = tokenize(item.content)

    # Normalize scores to [0, 1]
    scores = [i.score for i in items]
    max_score = max(scores)
    min_score = min(scores)
    score_range = max_score - min_score

    def normalize_score(score: float) -> float:
        if score_range == 0:
            return 1.0
        return (score - min_score) / score_range

    selected: List[MMRItem] = []
    remaining = set(range(len(items)))

    while remaining:
        best_idx: Optional[int] = None
        best_mmr_score = -math.inf

        for idx in remaining:
            candidate = items[idx]
            normalized_relevance = normalize_score(candidate.score)

            # Compute max similarity to already-selected items
            max_sim = 0.0
            candidate_tokens = token_cache.get(candidate.id, set())
            for sel in selected:
                sel_tokens = token_cache.get(sel.id, set())
                sim = jaccard_similarity(candidate_tokens, sel_tokens)
                if sim > max_sim:
                    max_sim = sim

            mmr_score = compute_mmr_score(normalized_relevance, max_sim, lambda_)

            # Use original score as tiebreaker
            if mmr_score > best_mmr_score or (
                mmr_score == best_mmr_score
                and candidate.score > (items[best_idx].score if best_idx is not None else -math.inf)
            ):
                best_mmr_score = mmr_score
                best_idx = idx

        if best_idx is not None:
            selected.append(items[best_idx])
            remaining.discard(best_idx)
        else:
            break

    return selected


def apply_mmr_to_search_results(
    results: List[Dict],
    config: Optional[MMRConfig] = None,
) -> List[Dict]:
    """Apply MMR re-ranking to search results with path/snippet/score keys.

    Ported from OpenClaw ``applyMMRToHybridResults`` (mmr.ts:189-214).
    """
    if not results:
        return results

    if config is None:
        config = DEFAULT_MMR_CONFIG

    # Create MMR items
    item_map: Dict[str, Dict] = {}
    mmr_items: List[MMRItem] = []
    for i, r in enumerate(results):
        item_id = f"{r.get('path', '')}:{r.get('start_line', 0)}:{i}"
        item_map[item_id] = r
        mmr_items.append(
            MMRItem(
                id=item_id,
                score=r.get("score", 0.0),
                content=r.get("snippet", ""),
            )
        )

    reranked = mmr_rerank(mmr_items, config)
    return [item_map[item.id] for item in reranked]
