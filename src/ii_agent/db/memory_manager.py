"""Unified persistence manager for all memory types.

Provides CRUD operations for sessions, events, conversation messages,
episodic memories (pgvector), working state, long-term memory, and
context summaries.  All data lives in the ``memory`` schema of PostgreSQL.
"""

from __future__ import annotations

import json
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Sequence

from sqlalchemy import and_, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DBSession

from .connection import get_engine, get_session_factory, ensure_schema_and_extensions
from .pg_models import (
    PGVECTOR_AVAILABLE,
    Base,
    PgConversationMessage,
    PgContextSummary,
    PgEpisodicMemory,
    PgEvent,
    PgLongTermMemory,
    PgSession,
    PgWorkingSessionState,
)

logger = logging.getLogger(__name__)


class MemoryManager:
    """Unified persistence manager backed by PostgreSQL + pgvector."""

    def __init__(self, session_ttl_hours: int = 24):
        self._engine = get_engine()
        self._session_factory = get_session_factory()
        self._session_ttl_hours = session_ttl_hours

        # Ensure schema + extensions exist, then create tables
        ensure_schema_and_extensions(self._engine)
        Base.metadata.create_all(self._engine)
        self._migrate_embedding_column_to_1536()
        logger.info("MemoryManager initialised — all tables ensured")

    # ------------------------------------------------------------------
    # DB session helper
    # ------------------------------------------------------------------
    @contextmanager
    def get_db(self) -> Generator[DBSession, None, None]:
        """Yield a DB session that auto-commits or rolls back."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Startup migration: vector(384) -> vector(1536)
    # ------------------------------------------------------------------
    def _migrate_embedding_column_to_1536(self) -> None:
        """Idempotent migration: upgrade embedding column from vector(384) to vector(1536).

        Old 384d embeddings are incompatible and are cleared (set to NULL).
        They will be re-embedded on the next similarity search.
        """
        try:
            with self._engine.begin() as conn:
                # Check if pgvector is available
                result = conn.execute(
                    text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                )
                if not result.scalar():
                    return  # pgvector not installed, nothing to do

                # Check current column type
                result = conn.execute(text("""
                    SELECT format_type(a.atttypid, a.atttypmod)
                    FROM pg_attribute a
                    JOIN pg_class c ON a.attrelid = c.oid
                    JOIN pg_namespace n ON c.relnamespace = n.oid
                    WHERE n.nspname = 'memory'
                      AND c.relname = 'episodic_memories'
                      AND a.attname = 'embedding'
                """))
                col_type = result.scalar()
                if col_type is None:
                    return  # column doesn't exist yet
                if '1536' in str(col_type):
                    return  # already at 1536d

                # Clear old embeddings (384d incompatible with 1536d)
                conn.execute(text(
                    "UPDATE memory.episodic_memories SET embedding = NULL "
                    "WHERE embedding IS NOT NULL"
                ))
                # Drop old HNSW index
                conn.execute(text(
                    "DROP INDEX IF EXISTS memory.idx_episodic_embedding_hnsw"
                ))
                # ALTER column to vector(1536)
                conn.execute(text(
                    "ALTER TABLE memory.episodic_memories "
                    "ALTER COLUMN embedding TYPE vector(1536)"
                ))
                # Recreate HNSW index for 1536d
                conn.execute(text(
                    "CREATE INDEX idx_episodic_embedding_hnsw "
                    "ON memory.episodic_memories "
                    "USING hnsw (embedding vector_cosine_ops) "
                    "WITH (m = 16, ef_construction = 64)"
                ))
                logger.info(
                    "Migrated embedding column from vector(384) to vector(1536). "
                    "Old embeddings cleared."
                )
        except Exception as e:
            logger.warning("Embedding column migration skipped: %s", e)

    # ==================================================================
    # 1. SESSION LIFECYCLE
    # ==================================================================
    def create_session(
        self,
        session_uuid: uuid.UUID,
        workspace_path: Optional[Path] = None,
        device_id: Optional[str] = None,
    ) -> uuid.UUID:
        """Create or update a session row and return its UUID.

        Uses INSERT ... ON CONFLICT DO UPDATE (upsert) so that
        reconnecting with the same session_uuid does not raise
        UniqueViolation.
        """
        now = datetime.utcnow()
        expires = now + timedelta(hours=self._session_ttl_hours)
        with self.get_db() as db:
            stmt = pg_insert(PgSession).values(
                id=session_uuid,
                workspace_dir=str(workspace_path) if workspace_path else None,
                device_id=device_id,
                expires_at=expires,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "workspace_dir": stmt.excluded.workspace_dir,
                    "device_id": stmt.excluded.device_id,
                    "expires_at": stmt.excluded.expires_at,
                    "last_active_at": now,
                    "is_expired": False,
                },
            )
            db.execute(stmt)
        return session_uuid

    def get_session(self, session_id: uuid.UUID) -> Optional[PgSession]:
        with self.get_db() as db:
            return db.get(PgSession, session_id)

    def get_session_by_workspace(self, workspace_dir: str) -> Optional[PgSession]:
        with self.get_db() as db:
            return db.execute(
                select(PgSession).where(PgSession.workspace_dir == workspace_dir)
            ).scalar_one_or_none()

    def get_session_by_device_id(self, device_id: str) -> Optional[PgSession]:
        with self.get_db() as db:
            return db.execute(
                select(PgSession).where(PgSession.device_id == device_id)
            ).scalar_one_or_none()

    def touch_session(self, session_id: uuid.UUID) -> None:
        """Update ``last_active_at`` and push ``expires_at`` forward."""
        now = datetime.utcnow()
        new_expires = now + timedelta(hours=self._session_ttl_hours)
        with self.get_db() as db:
            db.execute(
                update(PgSession)
                .where(PgSession.id == session_id)
                .values(last_active_at=now, expires_at=new_expires)
            )

    def expire_stale_sessions(self) -> int:
        """Mark sessions past their ``expires_at`` as expired.  Returns count."""
        now = datetime.utcnow()
        with self.get_db() as db:
            result = db.execute(
                update(PgSession)
                .where(and_(PgSession.expires_at < now, PgSession.is_expired == False))
                .values(is_expired=True)
            )
            return result.rowcount

    def cleanup_expired_sessions(self) -> int:
        """Delete expired sessions (cascades to child tables). Returns count."""
        with self.get_db() as db:
            result = db.execute(
                delete(PgSession).where(PgSession.is_expired == True)
            )
            return result.rowcount

    # ==================================================================
    # 2. EVENTS
    # ==================================================================
    def save_event(
        self,
        session_id: uuid.UUID,
        event_type: str,
        event_payload: Dict[str, Any],
    ) -> uuid.UUID:
        """Persist an event and return its UUID."""
        with self.get_db() as db:
            row = PgEvent(
                session_id=session_id,
                event_type=event_type,
                event_payload=event_payload,
            )
            db.add(row)
            db.flush()
            return row.id

    def get_session_events(self, session_id: uuid.UUID) -> List[PgEvent]:
        with self.get_db() as db:
            return list(
                db.execute(
                    select(PgEvent)
                    .where(PgEvent.session_id == session_id)
                    .order_by(PgEvent.timestamp)
                ).scalars().all()
            )

    def delete_session_events(self, session_id: uuid.UUID) -> None:
        with self.get_db() as db:
            db.execute(delete(PgEvent).where(PgEvent.session_id == session_id))

    def delete_events_from_last_to_user_message(
        self, session_id: uuid.UUID, user_event_type: str = "user_message"
    ) -> None:
        """Delete events from most-recent backwards to the last user message (inclusive)."""
        with self.get_db() as db:
            last_user = db.execute(
                select(PgEvent)
                .where(
                    and_(
                        PgEvent.session_id == session_id,
                        PgEvent.event_type == user_event_type,
                    )
                )
                .order_by(PgEvent.timestamp.desc())
                .limit(1)
            ).scalar_one_or_none()

            if last_user:
                db.execute(
                    delete(PgEvent).where(
                        and_(
                            PgEvent.session_id == session_id,
                            PgEvent.timestamp >= last_user.timestamp,
                        )
                    )
                )
            else:
                db.execute(delete(PgEvent).where(PgEvent.session_id == session_id))

    # ==================================================================
    # 3. CONVERSATION MESSAGES
    # ==================================================================
    def add_message(
        self,
        session_id: uuid.UUID,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> uuid.UUID:
        with self.get_db() as db:
            row = PgConversationMessage(
                session_id=session_id,
                role=role,
                content=content,
                metadata_json=metadata or {},
            )
            db.add(row)
            db.flush()
            return row.id

    def get_messages(
        self, session_id: uuid.UUID, limit: Optional[int] = None
    ) -> List[PgConversationMessage]:
        with self.get_db() as db:
            stmt = (
                select(PgConversationMessage)
                .where(PgConversationMessage.session_id == session_id)
                .order_by(PgConversationMessage.timestamp)
            )
            if limit:
                stmt = stmt.limit(limit)
            return list(db.execute(stmt).scalars().all())

    def get_recent_messages(
        self, session_id: uuid.UUID, count: int = 10
    ) -> List[PgConversationMessage]:
        """Return the *count* most recent messages, ordered oldest→newest."""
        with self.get_db() as db:
            subq = (
                select(PgConversationMessage)
                .where(PgConversationMessage.session_id == session_id)
                .order_by(PgConversationMessage.timestamp.desc())
                .limit(count)
                .subquery()
            )
            return list(
                db.execute(
                    select(PgConversationMessage)
                    .from_statement(
                        select(subq).order_by(subq.c.timestamp)
                    )
                ).scalars().all()
            )

    def clear_messages(self, session_id: uuid.UUID) -> None:
        with self.get_db() as db:
            db.execute(
                delete(PgConversationMessage).where(
                    PgConversationMessage.session_id == session_id
                )
            )

    # ==================================================================
    # 4. WORKING SESSION STATE + SCRATCHPAD
    # ==================================================================
    def get_working_state(self, session_id: uuid.UUID) -> Dict[str, Any]:
        with self.get_db() as db:
            row = db.execute(
                select(PgWorkingSessionState).where(
                    PgWorkingSessionState.session_id == session_id
                )
            ).scalar_one_or_none()
            return dict(row.state_json) if row and row.state_json else {}

    def update_working_state(self, session_id: uuid.UUID, state: Dict[str, Any]) -> None:
        """Merge *state* into the existing working state (JSONB || operator)."""
        with self.get_db() as db:
            existing = db.execute(
                select(PgWorkingSessionState).where(
                    PgWorkingSessionState.session_id == session_id
                )
            ).scalar_one_or_none()

            if existing:
                merged = dict(existing.state_json) if existing.state_json else {}
                merged.update(state)
                existing.state_json = merged
                existing.updated_at = datetime.utcnow()
            else:
                db.add(
                    PgWorkingSessionState(
                        session_id=session_id,
                        state_json=state,
                    )
                )

    def get_scratchpad(self, session_id: uuid.UUID) -> str:
        with self.get_db() as db:
            row = db.execute(
                select(PgWorkingSessionState).where(
                    PgWorkingSessionState.session_id == session_id
                )
            ).scalar_one_or_none()
            return row.scratchpad if row else ""

    def set_scratchpad(self, session_id: uuid.UUID, text: str) -> None:
        with self.get_db() as db:
            existing = db.execute(
                select(PgWorkingSessionState).where(
                    PgWorkingSessionState.session_id == session_id
                )
            ).scalar_one_or_none()

            if existing:
                existing.scratchpad = text
                existing.updated_at = datetime.utcnow()
            else:
                db.add(
                    PgWorkingSessionState(
                        session_id=session_id,
                        scratchpad=text,
                    )
                )

    # ==================================================================
    # 5. EPISODIC MEMORY + pgvector
    # ==================================================================
    def add_episode(
        self,
        session_id: uuid.UUID,
        content: str,
        embedding: Optional[List[float]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> uuid.UUID:
        with self.get_db() as db:
            row = PgEpisodicMemory(
                session_id=session_id,
                content=content,
                metadata_json=metadata or {},
            )
            if embedding is not None:
                if PGVECTOR_AVAILABLE:
                    row.embedding = embedding
                else:
                    row.embedding = json.dumps(embedding)
            db.add(row)
            db.flush()
            return row.id

    def search_similar_episodes(
        self,
        embedding: List[float],
        session_id: Optional[uuid.UUID] = None,
        limit: int = 5,
        threshold: float = 0.0,
    ) -> List[Dict[str, Any]]:
        """Cosine-similarity search using pgvector ``<=>`` operator.

        Falls back to returning an empty list when pgvector is unavailable.
        """
        if not PGVECTOR_AVAILABLE:
            logger.warning("pgvector not available — similarity search skipped")
            return []

        with self.get_db() as db:
            distance_expr = PgEpisodicMemory.embedding.cosine_distance(embedding)
            stmt = (
                select(
                    PgEpisodicMemory,
                    (1 - distance_expr).label("similarity"),
                )
                .where(PgEpisodicMemory.embedding.isnot(None))
            )
            if session_id is not None:
                stmt = stmt.where(PgEpisodicMemory.session_id == session_id)
            if threshold > 0:
                stmt = stmt.where((1 - distance_expr) >= threshold)
            stmt = stmt.order_by(distance_expr).limit(limit)

            results = []
            for row, similarity in db.execute(stmt):
                results.append(
                    {
                        "id": str(row.id),
                        "content": row.content,
                        "similarity": float(similarity),
                        "metadata": row.metadata_json,
                        "timestamp": row.timestamp.isoformat() if row.timestamp else None,
                    }
                )
            return results

    # ==================================================================
    # 6. LONG-TERM MEMORY (cross-session, keyed by device_id)
    # ==================================================================
    def store_long_term(self, device_id: str, key: str, value: Any) -> None:
        """Upsert a long-term memory entry."""
        with self.get_db() as db:
            stmt = pg_insert(PgLongTermMemory).values(
                device_id=device_id,
                key=key,
                value=value if isinstance(value, dict) else {"value": value},
                updated_at=datetime.utcnow(),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_ltm_device_key",
                set_={
                    "value": stmt.excluded.value,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            db.execute(stmt)

    def retrieve_long_term(self, device_id: str, key: str) -> Optional[Any]:
        with self.get_db() as db:
            row = db.execute(
                select(PgLongTermMemory).where(
                    and_(
                        PgLongTermMemory.device_id == device_id,
                        PgLongTermMemory.key == key,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            val = row.value
            return val.get("value", val) if isinstance(val, dict) and "value" in val else val

    def retrieve_all_long_term(self, device_id: str) -> Dict[str, Any]:
        with self.get_db() as db:
            rows = db.execute(
                select(PgLongTermMemory).where(PgLongTermMemory.device_id == device_id)
            ).scalars().all()
            result = {}
            for r in rows:
                val = r.value
                result[r.key] = val.get("value", val) if isinstance(val, dict) and "value" in val else val
            return result

    # ==================================================================
    # 7. CONTEXT SUMMARIES
    # ==================================================================
    def save_summary(
        self,
        session_id: uuid.UUID,
        summary_text: str,
        event_count: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> uuid.UUID:
        with self.get_db() as db:
            row = PgContextSummary(
                session_id=session_id,
                summary_text=summary_text,
                event_count=event_count,
                metadata_json=metadata or {},
            )
            db.add(row)
            db.flush()
            return row.id

    def get_latest_summary(self, session_id: uuid.UUID) -> Optional[str]:
        with self.get_db() as db:
            row = db.execute(
                select(PgContextSummary)
                .where(PgContextSummary.session_id == session_id)
                .order_by(PgContextSummary.timestamp.desc())
                .limit(1)
            ).scalar_one_or_none()
            return row.summary_text if row else None

    # ==================================================================
    # 8. DEVICE SESSION LISTING (for sidebar UI)
    # ==================================================================
    def get_sessions_for_device(self, device_id: str) -> List[Dict[str, Any]]:
        """Return all sessions for a device_id with their first user message.

        Used by the sidebar to list conversation history.
        Events are searched first (agent-loop events), then conversation messages.
        """
        with self.get_db() as db:
            sessions = db.execute(
                select(PgSession)
                .where(PgSession.device_id == device_id)
                .order_by(PgSession.created_at.desc())
            ).scalars().all()

            result = []
            for s in sessions:
                first_text = ""

                # Try PgEvent (agent saves events via DatabaseManager.save_event)
                first_event = db.execute(
                    select(PgEvent)
                    .where(
                        and_(
                            PgEvent.session_id == s.id,
                            PgEvent.event_type == "user_message",
                        )
                    )
                    .order_by(PgEvent.timestamp)
                    .limit(1)
                ).scalar_one_or_none()

                if first_event and first_event.event_payload:
                    payload = first_event.event_payload  # already a dict (JSONB)
                    if isinstance(payload, dict):
                        content = payload.get("content", {})
                        if isinstance(content, dict):
                            first_text = content.get("text", "")
                        elif isinstance(content, str):
                            first_text = content

                # Fall back to PgConversationMessage if no event found
                if not first_text:
                    first_msg = db.execute(
                        select(PgConversationMessage)
                        .where(
                            and_(
                                PgConversationMessage.session_id == s.id,
                                PgConversationMessage.role == "user",
                            )
                        )
                        .order_by(PgConversationMessage.timestamp)
                        .limit(1)
                    ).scalar_one_or_none()
                    if first_msg:
                        first_text = first_msg.content

                result.append(
                    {
                        "id": str(s.id),
                        "workspace_dir": s.workspace_dir,
                        "created_at": s.created_at.isoformat() if s.created_at else None,
                        "device_id": s.device_id,
                        "first_message": first_text,
                    }
                )

            return result

    # ==================================================================
    # Facade: get_conversation()
    # ==================================================================
    def get_conversation(self, session_id: uuid.UUID):
        """Return a ``Conversation`` facade for the given session.

        Import here to avoid circular imports.
        """
        from .conversation import Conversation

        return Conversation(session_id=session_id, memory_manager=self)
