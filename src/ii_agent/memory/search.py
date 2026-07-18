"""Memory search manager — inspired by OpenClaw's MemorySearchManager.

Uses PostgreSQL + pgvector for vector search and PostgreSQL tsvector/tsquery
for full-text search, then merges results using the hybrid search algorithm
ported from OpenClaw.

This replaces OpenClaw's SQLite + sqlite-vec + FTS5 with PostgreSQL equivalents.
"""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple, TYPE_CHECKING

from sqlalchemy import text as sa_text, func, cast, String
from sqlalchemy.orm import Session

from .hybrid import merge_hybrid_results, build_fts_query
from .mmr import MMRConfig, DEFAULT_MMR_CONFIG
from .temporal_decay import TemporalDecayConfig, DEFAULT_TEMPORAL_DECAY_CONFIG
from .query_expansion import extract_keywords

if TYPE_CHECKING:
    from sqlalchemy.orm import Session as SASession

logger = logging.getLogger(__name__)


class MemorySearchResult:
    """A single memory search result.

    Matches OpenClaw's ``MemorySearchResult`` interface.
    """

    def __init__(
        self,
        path: str,
        start_line: int,
        end_line: int,
        score: float,
        snippet: str,
        source: str = "memory",
        citation: Optional[str] = None,
        timestamp: Optional[datetime] = None,
    ):
        self.path = path
        self.start_line = start_line
        self.end_line = end_line
        self.score = score
        self.snippet = snippet
        self.source = source
        self.citation = citation
        self.timestamp = timestamp

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "score": self.score,
            "snippet": self.snippet,
            "source": self.source,
        }
        if self.citation:
            d["citation"] = self.citation
        if self.timestamp:
            d["timestamp"] = self.timestamp.isoformat()
        return d


class MemorySearchManager:
    """Hybrid memory search using PostgreSQL pgvector + FTS.

    Inspired by OpenClaw's ``MemorySearchManager`` interface but adapted
    for PostgreSQL instead of SQLite.

    Provides:
    - Vector search via pgvector cosine similarity
    - Keyword search via PostgreSQL tsvector/tsquery
    - Hybrid merge with configurable weights
    - MMR diversity re-ranking
    - Temporal decay scoring
    """

    def __init__(
        self,
        session_factory,
        *,
        vector_weight: float = 0.7,
        text_weight: float = 0.3,
        mmr_config: Optional[MMRConfig] = None,
        temporal_decay_config: Optional[TemporalDecayConfig] = None,
        embedding_dim: int = 1536,
        memory_dir: Optional[Path] = None,
        embedding_provider: Optional[Any] = None,
        office_memory_dir: Optional[Path] = None,
    ):
        self._session_factory = session_factory
        self._vector_weight = vector_weight
        self._text_weight = text_weight
        self._mmr_config = mmr_config or DEFAULT_MMR_CONFIG
        self._td_config = temporal_decay_config or DEFAULT_TEMPORAL_DECAY_CONFIG
        self._embedding_dim = embedding_dim

        # Embedding provider for real vector search (P3 — ported from OpenClaw)
        # When None, _search_vector() falls back to keyword matching.
        self._embedding_provider = embedding_provider

        # Optional filesystem-based daily memory search (OpenClaw memory/*.md)
        self._file_search = None
        if memory_dir is not None:
            from .file_search import MemoryFileSearch
            self._file_search = MemoryFileSearch(memory_dir)

        # Office-level shared memory search — all agents in the same office
        # share this directory. Results are tagged with source="office_memory".
        self._office_file_search = None
        if office_memory_dir is not None:
            from .file_search import MemoryFileSearch
            self._office_file_search = MemoryFileSearch(office_memory_dir)
            logger.info("Office memory search enabled → %s", office_memory_dir)

    @contextmanager
    def _get_db(self) -> Generator[Session, None, None]:
        """Yield a DB session that auto-closes (read-only, no commit needed)."""
        session = self._session_factory()
        try:
            yield session
        finally:
            session.close()

    def search(
        self,
        query: str,
        *,
        session_id: Optional[uuid.UUID] = None,
        max_results: int = 10,
        min_score: float = 0.0,
        include_scratchpad: bool = True,
        include_episodes: bool = True,
        include_messages: bool = True,
    ) -> List[MemorySearchResult]:
        """Search memory using hybrid vector + FTS approach.

        Inspired by OpenClaw's ``MemorySearchManager.search()``.

        Args:
            query: Search query string.
            session_id: Optional session ID to scope the search.
            max_results: Maximum number of results.
            min_score: Minimum score threshold.
            include_scratchpad: Search scratchpad text.
            include_episodes: Search episodic memories (pgvector).
            include_messages: Search conversation messages (FTS).

        Returns:
            List of MemorySearchResult ordered by score descending.
        """
        vector_results: List[Dict[str, Any]] = []
        keyword_results: List[Dict[str, Any]] = []

        with self._get_db() as db:
            # 1. Vector search on episodic memories (pgvector)
            if include_episodes:
                vector_results = self._search_vector(
                    db, query, session_id, max_results * 2
                )

            # 2. FTS keyword search on messages + scratchpad
            if include_messages or include_scratchpad:
                keyword_results = self._search_fts(
                    db,
                    query,
                    session_id,
                    max_results * 2,
                    include_scratchpad=include_scratchpad,
                    include_messages=include_messages,
                )

        # 3. Merge results using hybrid algorithm
        merged = merge_hybrid_results(
            vector_results=vector_results,
            keyword_results=keyword_results,
            vector_weight=self._vector_weight,
            text_weight=self._text_weight,
            mmr_config=self._mmr_config,
            temporal_decay_config=self._td_config,
        )

        # 4. Filter and limit
        results = []
        for item in merged[:max_results]:
            if item.get("score", 0) < min_score:
                continue
            results.append(
                MemorySearchResult(
                    path=item.get("path", ""),
                    start_line=item.get("start_line", 0),
                    end_line=item.get("end_line", 0),
                    score=item.get("score", 0.0),
                    snippet=item.get("snippet", ""),
                    source=item.get("source", "memory"),
                    timestamp=item.get("timestamp"),
                )
            )

        return results

    def _search_vector(
        self,
        db: Session,
        query: str,
        session_id: Optional[uuid.UUID],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Search episodic memories using pgvector cosine similarity.

        Two code paths (P3 — ported from OpenClaw's multi-provider architecture):
        1. With embedding_provider: embed query → pgvector cosine distance search
        2. Without provider: keyword matching fallback (backward-compatible)
        """
        try:
            from src.ii_agent.db.pg_models import PgEpisodicMemory, PGVECTOR_AVAILABLE

            # ── Path 1: Real vector search (embedding provider + pgvector) ──
            if self._embedding_provider is not None and PGVECTOR_AVAILABLE:
                try:
                    query_embedding = self._embedding_provider.embed(query)
                except Exception as e:
                    logger.warning(
                        "Failed to embed query, falling back to keywords: %s", e
                    )
                    return self._search_vector_keyword_fallback(
                        db, query, session_id, limit
                    )

                # pgvector cosine distance — matches MemoryManager.search_similar_episodes()
                distance_expr = PgEpisodicMemory.embedding.cosine_distance(
                    query_embedding
                )
                stmt = db.query(
                    PgEpisodicMemory,
                    (1 - distance_expr).label("similarity"),
                ).filter(PgEpisodicMemory.embedding.isnot(None))

                if session_id:
                    stmt = stmt.filter(
                        PgEpisodicMemory.session_id == session_id
                    )

                stmt = stmt.order_by(distance_expr).limit(limit)

                results = []
                for row, similarity in stmt.all():
                    results.append(
                        {
                            "id": str(row.id),
                            "path": "episodic_memory",
                            "start_line": 0,
                            "end_line": 0,
                            "source": "memory",
                            "snippet": (row.content or "")[:500],
                            "vector_score": max(float(similarity), 0.0),
                            "timestamp": row.timestamp,
                        }
                    )
                return results

            # ── Path 2: Keyword fallback (no provider, backward-compatible) ──
            return self._search_vector_keyword_fallback(
                db, query, session_id, limit
            )

        except Exception as e:
            logger.warning("Vector search failed: %s", e)
            return []

    def _search_vector_keyword_fallback(
        self,
        db: Session,
        query: str,
        session_id: Optional[uuid.UUID],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Keyword-based fallback when no embedding provider is available.

        Scores episodic memories by keyword overlap with the query.
        This is the original behavior before P3 (backward-compatible).
        """
        try:
            from src.ii_agent.db.pg_models import PgEpisodicMemory

            q = db.query(PgEpisodicMemory)

            if session_id:
                q = q.filter(PgEpisodicMemory.session_id == session_id)

            results = []
            rows = (
                q.order_by(PgEpisodicMemory.timestamp.desc()).limit(limit).all()
            )
            for row in rows:
                content = row.content or ""
                content_lower = content.lower()
                keywords = extract_keywords(query)

                # Score based on keyword overlap
                score = 0.0
                for kw in keywords:
                    if kw.lower() in content_lower:
                        score += 1.0 / max(len(keywords), 1)

                if score > 0:
                    results.append(
                        {
                            "id": str(row.id),
                            "path": "episodic_memory",
                            "start_line": 0,
                            "end_line": 0,
                            "source": "memory",
                            "snippet": content[:500],
                            "vector_score": min(score, 1.0),
                            "timestamp": row.timestamp,
                        }
                    )

            return results
        except Exception as e:
            logger.warning("Keyword fallback search failed: %s", e)
            return []

    def _search_fts(
        self,
        db: Session,
        query: str,
        session_id: Optional[uuid.UUID],
        limit: int,
        *,
        include_scratchpad: bool = True,
        include_messages: bool = True,
    ) -> List[Dict[str, Any]]:
        """Search using PostgreSQL full-text search (tsvector/tsquery).

        Uses ``to_tsvector('english', content)`` and
        ``to_tsquery('english', query)`` with ``ts_rank``.
        """
        results: List[Dict[str, Any]] = []

        try:
            tsquery = build_fts_query(query)
            if not tsquery:
                return results

            # Search conversation messages using FTS
            if include_messages and session_id:
                msg_results = self._fts_messages(db, tsquery, session_id, limit)
                results.extend(msg_results)

            # Search scratchpad using FTS
            if include_scratchpad and session_id:
                sp_results = self._fts_scratchpad(db, tsquery, session_id)
                results.extend(sp_results)

        except Exception as e:
            logger.warning("FTS search failed: %s", e)

        # Search daily memory files (filesystem — OpenClaw memory/*.md)
        if self._file_search:
            try:
                file_results = self._file_search.search(query, max_results=limit)
                results.extend(file_results)
            except Exception as e:
                logger.warning("Daily memory file search failed: %s", e)

        # Search office shared memory files (all agents' shared knowledge)
        if self._office_file_search:
            try:
                office_results = self._office_file_search.search(query, max_results=limit)
                for r in office_results:
                    r["source"] = "office_memory"
                    # Prefix path so MemoryGetTool can route reads correctly
                    if not r.get("path", "").startswith("office_memory/"):
                        r["path"] = f"office_memory/{r.get('path', '')}"
                results.extend(office_results)
            except Exception as e:
                logger.warning("Office memory file search failed: %s", e)

        return results

    def _fts_messages(
        self,
        db: Session,
        tsquery: str,
        session_id: uuid.UUID,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """FTS search on conversation messages."""
        try:
            sql = sa_text("""
                SELECT
                    id,
                    role,
                    content,
                    timestamp,
                    ts_rank(to_tsvector('english', COALESCE(content, '')),
                            to_tsquery('english', :query)) AS rank
                FROM memory.conversation_messages
                WHERE session_id = :session_id
                  AND to_tsvector('english', COALESCE(content, ''))
                      @@ to_tsquery('english', :query)
                ORDER BY rank DESC
                LIMIT :limit
            """)

            rows = db.execute(
                sql,
                {"query": tsquery, "session_id": str(session_id), "limit": limit},
            ).fetchall()

            results = []
            for row in rows:
                results.append({
                    "id": str(row.id),
                    "path": f"conversation/{row.role}",
                    "start_line": 0,
                    "end_line": 0,
                    "source": "session",
                    "snippet": (row.content or "")[:500],
                    "text_score": float(row.rank),
                    "timestamp": row.timestamp,
                })
            return results

        except Exception as e:
            logger.warning("FTS message search failed: %s", e)
            return []

    def _fts_scratchpad(
        self,
        db: Session,
        tsquery: str,
        session_id: uuid.UUID,
    ) -> List[Dict[str, Any]]:
        """FTS search on the scratchpad/working state."""
        try:
            sql = sa_text("""
                SELECT
                    id,
                    scratchpad,
                    updated_at,
                    ts_rank(to_tsvector('english', COALESCE(scratchpad, '')),
                            to_tsquery('english', :query)) AS rank
                FROM memory.working_session_state
                WHERE session_id = :session_id
                  AND scratchpad IS NOT NULL
                  AND scratchpad != ''
                  AND to_tsvector('english', COALESCE(scratchpad, ''))
                      @@ to_tsquery('english', :query)
            """)

            rows = db.execute(
                sql,
                {"query": tsquery, "session_id": str(session_id)},
            ).fetchall()

            results = []
            for row in rows:
                scratchpad = row.scratchpad or ""
                # Split scratchpad into chunks for more granular results
                lines = scratchpad.split("\n")
                chunk_size = 10
                for i in range(0, len(lines), chunk_size):
                    chunk = "\n".join(lines[i : i + chunk_size])
                    if not chunk.strip():
                        continue

                    # Check if this chunk matches
                    query_words = tsquery.replace(" & ", " ").split()
                    chunk_lower = chunk.lower()
                    match_count = sum(1 for w in query_words if w.lower() in chunk_lower)

                    if match_count > 0:
                        results.append({
                            "id": f"scratchpad:{row.id}:{i}",
                            "path": "MEMORY.md",
                            "start_line": i + 1,
                            "end_line": min(i + chunk_size, len(lines)),
                            "source": "memory",
                            "snippet": chunk[:500],
                            "text_score": match_count / max(len(query_words), 1),
                            "timestamp": row.updated_at,
                        })

            return results

        except Exception as e:
            logger.warning("FTS scratchpad search failed: %s", e)
            return []

    def read_file(
        self,
        rel_path: str,
        *,
        session_id: Optional[uuid.UUID] = None,
        from_line: Optional[int] = None,
        lines: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read memory content by path.

        Inspired by OpenClaw's ``MemorySearchManager.readFile()``.

        For our PostgreSQL-backed system, "paths" map to:
        - "MEMORY.md" / "scratchpad" -> working session state scratchpad
        - "conversation/*" -> conversation messages
        - "episodic_memory" -> episodic memories
        """
        # Office shared memory files (office_memory/*.md)
        if rel_path.startswith("office_memory/") and self._office_file_search:
            filename = rel_path[len("office_memory/"):]
            content = self._office_file_search.read_file(filename)
            if content is not None:
                text = content
                if from_line is not None:
                    all_lines = text.split("\n")
                    start = max(0, from_line - 1)
                    end = start + (lines or len(all_lines))
                    text = "\n".join(all_lines[start:end])
                return {"path": rel_path, "text": text}
            return {"path": rel_path, "text": "", "error": f"File not found: {filename}"}

        # Daily memory files (filesystem — OpenClaw memory/*.md pattern)
        if rel_path.startswith("memory/") and self._file_search:
            filename = rel_path[7:]  # strip "memory/"
            content = self._file_search.read_file(filename)
            if content is not None:
                text = content
                if from_line is not None:
                    all_lines = text.split("\n")
                    start = max(0, from_line - 1)
                    end = start + (lines or len(all_lines))
                    text = "\n".join(all_lines[start:end])
                return {"path": rel_path, "text": text}
            return {"path": rel_path, "text": "", "error": f"File not found: {filename}"}

        with self._get_db() as db:
            if rel_path in ("MEMORY.md", "scratchpad"):
                return self._read_scratchpad(db, session_id, from_line, lines)
            elif rel_path.startswith("conversation/"):
                return self._read_messages(db, session_id, from_line, lines)
            else:
                return {"path": rel_path, "text": "", "error": f"Unknown path: {rel_path}"}

    def _read_scratchpad(
        self,
        db: Session,
        session_id: Optional[uuid.UUID],
        from_line: Optional[int],
        line_count: Optional[int],
    ) -> Dict[str, Any]:
        """Read scratchpad content with optional line range."""
        try:
            from src.ii_agent.db.pg_models import PgWorkingSessionState

            q = db.query(PgWorkingSessionState)
            if session_id:
                q = q.filter(PgWorkingSessionState.session_id == session_id)

            state = q.first()
            if not state or not state.scratchpad:
                return {"path": "MEMORY.md", "text": ""}

            text = state.scratchpad
            all_lines = text.split("\n")

            if from_line is not None:
                start = max(0, from_line - 1)
                end = start + (line_count or len(all_lines))
                all_lines = all_lines[start:end]

            return {"path": "MEMORY.md", "text": "\n".join(all_lines)}

        except Exception as e:
            return {"path": "MEMORY.md", "text": "", "error": str(e)}

    def _read_messages(
        self,
        db: Session,
        session_id: Optional[uuid.UUID],
        from_line: Optional[int],
        line_count: Optional[int],
    ) -> Dict[str, Any]:
        """Read conversation messages."""
        try:
            from src.ii_agent.db.pg_models import PgConversationMessage

            q = db.query(PgConversationMessage)
            if session_id:
                q = q.filter(PgConversationMessage.session_id == session_id)
            q = q.order_by(PgConversationMessage.timestamp.asc())

            if from_line is not None:
                q = q.offset(max(0, from_line - 1))
            if line_count is not None:
                q = q.limit(line_count)

            messages = q.all()
            text_parts = []
            for msg in messages:
                text_parts.append(f"[{msg.role}]: {msg.content or ''}")

            return {"path": "conversation", "text": "\n".join(text_parts)}

        except Exception as e:
            return {"path": "conversation", "text": "", "error": str(e)}
