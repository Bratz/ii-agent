"""Temporal decay scoring — ported from OpenClaw's src/memory/temporal-decay.ts.

Applies exponential decay to search result scores based on document age,
favoring recent content.  Uses a configurable half-life (default 30 days).

Formula: decayed_score = score * exp(-lambda * age_in_days)
where lambda = ln(2) / half_life_days
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional


@dataclass
class TemporalDecayConfig:
    """Configuration for temporal decay scoring.

    Ported from OpenClaw ``TemporalDecayConfig`` (temporal-decay.ts:4-7).
    """

    enabled: bool = False
    half_life_days: float = 30.0


DEFAULT_TEMPORAL_DECAY_CONFIG = TemporalDecayConfig(enabled=False, half_life_days=30.0)

DAY_MS = 24 * 60 * 60 * 1000  # milliseconds in a day


def to_decay_lambda(half_life_days: float) -> float:
    """Convert half-life in days to exponential decay lambda.

    Ported from OpenClaw ``toDecayLambda`` (temporal-decay.ts:17-22).
    """
    if not math.isfinite(half_life_days) or half_life_days <= 0:
        return 0.0
    return math.log(2) / half_life_days


def calculate_temporal_decay_multiplier(
    age_in_days: float,
    half_life_days: float,
) -> float:
    """Calculate the decay multiplier for a given age.

    Ported from OpenClaw ``calculateTemporalDecayMultiplier``
    (temporal-decay.ts:24-34).
    """
    lambda_ = to_decay_lambda(half_life_days)
    clamped_age = max(0.0, age_in_days)
    if lambda_ <= 0 or not math.isfinite(clamped_age):
        return 1.0
    return math.exp(-lambda_ * clamped_age)


def apply_temporal_decay_to_score(
    score: float,
    age_in_days: float,
    half_life_days: float,
) -> float:
    """Apply temporal decay to a single score.

    Ported from OpenClaw ``applyTemporalDecayToScore``
    (temporal-decay.ts:36-42).
    """
    return score * calculate_temporal_decay_multiplier(age_in_days, half_life_days)


def _age_in_days_from_timestamp(timestamp: datetime, now_ms: float) -> float:
    """Calculate age in days from a timestamp.

    Ported from OpenClaw ``ageInDaysFromTimestamp`` (temporal-decay.ts:116-119).
    """
    ts_ms = timestamp.timestamp() * 1000
    age_ms = max(0.0, now_ms - ts_ms)
    return age_ms / DAY_MS


def apply_temporal_decay(
    results: List[Dict],
    config: Optional[TemporalDecayConfig] = None,
    now_ms: Optional[float] = None,
) -> List[Dict]:
    """Apply temporal decay to a list of search results.

    Ported from OpenClaw ``applyTemporalDecayToHybridResults``
    (temporal-decay.ts:121-167).

    Each result dict should have:
    - ``score`` (float): The relevance score
    - ``timestamp`` (datetime, optional): When the content was created/modified
    - ``source`` (str, optional): Content source type

    Results without timestamps are returned unchanged.
    """
    if config is None:
        config = DEFAULT_TEMPORAL_DECAY_CONFIG

    if not config.enabled:
        return list(results)

    if now_ms is None:
        now_ms = time.time() * 1000

    decayed = []
    for entry in results:
        ts = entry.get("timestamp")
        if ts is None:
            decayed.append(entry)
            continue

        if isinstance(ts, datetime):
            age = _age_in_days_from_timestamp(ts, now_ms)
        elif isinstance(ts, (int, float)):
            age = max(0.0, now_ms - ts) / DAY_MS
        else:
            decayed.append(entry)
            continue

        new_score = apply_temporal_decay_to_score(
            score=entry.get("score", 0.0),
            age_in_days=age,
            half_life_days=config.half_life_days,
        )
        decayed.append({**entry, "score": new_score})

    return decayed
