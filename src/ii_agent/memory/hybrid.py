"""Hybrid search merging — ported from OpenClaw's src/memory/hybrid.ts.

Combines vector search results (pgvector cosine similarity) with
keyword search results (PostgreSQL tsvector/tsquery FTS) using
configurable weights.  Applies temporal decay and optional MMR
re-ranking for diversity.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .mmr import MMRConfig, DEFAULT_MMR_CONFIG, apply_mmr_to_search_results
from .temporal_decay import (
    TemporalDecayConfig,
    DEFAULT_TEMPORAL_DECAY_CONFIG,
    apply_temporal_decay,
)


def build_fts_query(raw: str) -> Optional[str]:
    """Build a PostgreSQL tsquery-compatible query string from raw text.

    Ported from OpenClaw ``buildFtsQuery`` (hybrid.ts:33-44).

    Tokenizes the input and joins with AND.  Returns None if no tokens.

    Note: OpenClaw builds SQLite FTS5 queries.  We adapt this to produce
    PostgreSQL ``to_tsquery('english', ...)``-compatible strings using
    ``&`` (AND) instead of ``AND``.
    """
    tokens = re.findall(r"[\w]+", raw, re.UNICODE)
    tokens = [t.strip() for t in tokens if t.strip()]
    if not tokens:
        return None
    # PostgreSQL tsquery uses & for AND
    return " & ".join(tokens)


def bm25_rank_to_score(rank: float) -> float:
    """Convert a PostgreSQL ts_rank value to a [0, 1] score.

    Ported from OpenClaw ``bm25RankToScore`` (hybrid.ts:46-49).

    Note: PostgreSQL ``ts_rank`` returns values typically in [0, 1] already,
    but we normalize similarly to OpenClaw's FTS5 rank conversion.
    """
    import math
    normalized = rank if math.isfinite(rank) else 0.0
    # ts_rank returns higher = better, so we just clamp to [0, 1]
    return max(0.0, min(1.0, normalized))


def merge_hybrid_results(
    *,
    vector_results: List[Dict[str, Any]],
    keyword_results: List[Dict[str, Any]],
    vector_weight: float = 0.7,
    text_weight: float = 0.3,
    mmr_config: Optional[MMRConfig] = None,
    temporal_decay_config: Optional[TemporalDecayConfig] = None,
    now_ms: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Merge vector and keyword search results with weighted scoring.

    Ported from OpenClaw ``mergeHybridResults`` (hybrid.ts:51-149).

    Args:
        vector_results: Results from pgvector cosine similarity search.
            Each dict should have: id, path, start_line, end_line,
            source, snippet, vector_score.
        keyword_results: Results from PostgreSQL FTS search.
            Each dict should have: id, path, start_line, end_line,
            source, snippet, text_score.
        vector_weight: Weight for vector similarity scores (default 0.7).
        text_weight: Weight for text/FTS scores (default 0.3).
        mmr_config: Optional MMR config for diversity re-ranking.
        temporal_decay_config: Optional temporal decay config.
        now_ms: Optional current time in milliseconds (for testing).

    Returns:
        Merged and ranked list of result dicts with combined ``score``.
    """
    by_id: Dict[str, Dict[str, Any]] = {}

    # Process vector results
    for r in vector_results:
        rid = r.get("id", f"{r.get('path', '')}:{r.get('start_line', 0)}")
        by_id[rid] = {
            "id": rid,
            "path": r.get("path", ""),
            "start_line": r.get("start_line", 0),
            "end_line": r.get("end_line", 0),
            "source": r.get("source", ""),
            "snippet": r.get("snippet", ""),
            "vector_score": r.get("vector_score", r.get("score", 0.0)),
            "text_score": 0.0,
            "timestamp": r.get("timestamp"),
        }

    # Process keyword results — merge with existing or add new
    for r in keyword_results:
        rid = r.get("id", f"{r.get('path', '')}:{r.get('start_line', 0)}")
        if rid in by_id:
            by_id[rid]["text_score"] = r.get("text_score", r.get("score", 0.0))
            if r.get("snippet"):
                by_id[rid]["snippet"] = r["snippet"]
        else:
            by_id[rid] = {
                "id": rid,
                "path": r.get("path", ""),
                "start_line": r.get("start_line", 0),
                "end_line": r.get("end_line", 0),
                "source": r.get("source", ""),
                "snippet": r.get("snippet", ""),
                "vector_score": 0.0,
                "text_score": r.get("text_score", r.get("score", 0.0)),
                "timestamp": r.get("timestamp"),
            }

    # Compute combined score
    merged = []
    for entry in by_id.values():
        score = vector_weight * entry["vector_score"] + text_weight * entry["text_score"]
        merged.append({
            "path": entry["path"],
            "start_line": entry["start_line"],
            "end_line": entry["end_line"],
            "score": score,
            "snippet": entry["snippet"],
            "source": entry["source"],
            "timestamp": entry.get("timestamp"),
        })

    # Apply temporal decay
    td_config = temporal_decay_config or DEFAULT_TEMPORAL_DECAY_CONFIG
    if td_config.enabled:
        merged = apply_temporal_decay(merged, td_config, now_ms)

    # Sort by score descending
    merged.sort(key=lambda x: x["score"], reverse=True)

    # Apply MMR re-ranking if enabled
    mmr_cfg = mmr_config or DEFAULT_MMR_CONFIG
    if mmr_cfg.enabled:
        merged = apply_mmr_to_search_results(merged, mmr_cfg)

    return merged
