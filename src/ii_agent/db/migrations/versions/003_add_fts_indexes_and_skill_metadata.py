"""Add PostgreSQL FTS GIN indexes and skill metadata/invocation_policy columns.

Ported from OpenClaw's memory system (hybrid.ts, mmr.ts) and skill eligibility
system (types.ts, config.ts).

1. Adds GIN indexes on memory.conversation_messages.content and
   memory.working_session_state.scratchpad for efficient full-text search
   using tsvector/tsquery (replaces OpenClaw's SQLite FTS5).

2. Adds metadata (JSONB) and invocation_policy (JSONB) columns to
   spinedb.skill for OpenClaw-compatible skill eligibility checks
   (ported from OpenClawSkillMetadata and SkillInvocationPolicy in types.ts).

Revision ID: 003
Revises: 002
Create Date: 2026-03-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ===================================================================
    # 1. FTS GIN indexes on memory schema tables
    #    Enables efficient PostgreSQL full-text search via
    #    to_tsvector('english', content) @@ to_tsquery('english', query)
    #    Used by MemorySearchManager._search_fts() (ported from OpenClaw
    #    hybrid.ts buildFtsQuery/mergeHybridResults)
    # ===================================================================

    # GIN index on conversation_messages.content for FTS
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_conv_msg_content_fts "
        "ON memory.conversation_messages "
        "USING gin(to_tsvector('english', COALESCE(content, '')))"
    )

    # GIN index on working_session_state.scratchpad for FTS
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_wss_scratchpad_fts "
        "ON memory.working_session_state "
        "USING gin(to_tsvector('english', COALESCE(scratchpad, '')))"
    )

    # GIN index on episodic_memories.content for FTS fallback
    # (used when pgvector embeddings are not available)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_episodic_content_fts "
        "ON memory.episodic_memories "
        "USING gin(to_tsvector('english', COALESCE(content, '')))"
    )

    # ===================================================================
    # 2. Skill metadata and invocation_policy columns
    #    Ported from OpenClaw types.ts:
    #    - OpenClawSkillMetadata → metadata JSONB
    #    - SkillInvocationPolicy → invocation_policy JSONB
    # ===================================================================

    # Add metadata column (OpenClaw-compatible skill metadata)
    # Stores: always, skillKey, primaryEnv, os, requires, install
    op.add_column(
        "skill",
        sa.Column("metadata", postgresql.JSONB(), nullable=True),
        schema="spinedb",
    )

    # Add invocation_policy column (OpenClaw-compatible invocation control)
    # Stores: userInvocable, disableModelInvocation
    op.add_column(
        "skill",
        sa.Column("invocation_policy", postgresql.JSONB(), nullable=True),
        schema="spinedb",
    )


def downgrade() -> None:
    # Remove skill columns
    op.drop_column("skill", "invocation_policy", schema="spinedb")
    op.drop_column("skill", "metadata", schema="spinedb")

    # Remove FTS GIN indexes
    op.execute("DROP INDEX IF EXISTS memory.idx_episodic_content_fts")
    op.execute("DROP INDEX IF EXISTS memory.idx_wss_scratchpad_fts")
    op.execute("DROP INDEX IF EXISTS memory.idx_conv_msg_content_fts")
