"""Memory search system — ported from OpenClaw's src/memory/.

Provides hybrid search (vector + FTS), MMR diversity re-ranking,
temporal decay scoring, and query expansion for PostgreSQL + pgvector.
"""

from .mmr import mmr_rerank, DEFAULT_MMR_CONFIG, MMRConfig
from .temporal_decay import (
    apply_temporal_decay,
    DEFAULT_TEMPORAL_DECAY_CONFIG,
    TemporalDecayConfig,
)
from .hybrid import merge_hybrid_results, build_fts_query
from .query_expansion import extract_keywords, expand_query_for_fts
from . import embedding  # Explicit submodule import — ensures attribute binding for mock.patch
from .embedding import EmbeddingProvider, OpenAIEmbeddingProvider, OllamaEmbeddingProvider, VoyageEmbeddingProvider

# MemorySearchManager is imported lazily since it depends on SQLAlchemy/psycopg2.
# Use: from src.ii_agent.memory.search import MemorySearchManager


def __getattr__(name: str):
    """Lazy import for MemorySearchManager (requires SQLAlchemy)."""
    if name == "MemorySearchManager":
        from .search import MemorySearchManager
        return MemorySearchManager
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "mmr_rerank",
    "DEFAULT_MMR_CONFIG",
    "MMRConfig",
    "apply_temporal_decay",
    "DEFAULT_TEMPORAL_DECAY_CONFIG",
    "TemporalDecayConfig",
    "merge_hybrid_results",
    "build_fts_query",
    "extract_keywords",
    "expand_query_for_fts",
    "MemorySearchManager",
    "EmbeddingProvider",
    "OpenAIEmbeddingProvider",
    "OllamaEmbeddingProvider",
    "VoyageEmbeddingProvider",
]
