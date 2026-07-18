"""Upgrade embedding column from vector(384) to vector(1536).

Switches from voyage-3 (384d truncated) to voyage-4-large (1536d native).
All providers now standardise on 1536-dimensional embeddings:
  - Voyage AI: voyage-4-large (1536d native)
  - OpenAI: text-embedding-3-small (1536d via dimensions param)
  - Ollama: nomic-embed-text (768d zero-padded to 1536d)

Existing 384d embeddings are incompatible with the new 1536d schema and
cannot be used for cosine similarity searches.  This migration:
  1. NULLs all existing embedding values (they will be re-embedded on next search)
  2. Drops the old HNSW index (built for 384d vectors)
  3. ALTERs the column type from vector(384) to vector(1536)
  4. Recreates the HNSW index for 1536d vectors

The migration is idempotent — safe to run on databases that are already
at vector(1536) or where pgvector is not installed.

Revision ID: 007
Revises: 006
Create Date: 2026-03-22
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text as sa_text

# revision identifiers, used by Alembic.
revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    # Check if pgvector is available
    try:
        result = conn.execute(
            sa_text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        )
        if not result.scalar():
            # pgvector not installed — nothing to migrate
            return
    except Exception:
        return

    # Check current column type — only migrate if it's vector(384)
    try:
        result = conn.execute(sa_text("""
            SELECT format_type(a.atttypid, a.atttypmod)
            FROM pg_attribute a
            JOIN pg_class c ON a.attrelid = c.oid
            JOIN pg_namespace n ON c.relnamespace = n.oid
            WHERE n.nspname = 'memory'
              AND c.relname = 'episodic_memories'
              AND a.attname = 'embedding'
        """))
        col_type = result.scalar()
        if col_type and '1536' in str(col_type):
            # Already at 1536 — idempotent, skip
            return
    except Exception:
        pass  # proceed with migration attempt

    try:
        # Step 1: Clear old embeddings (384d vectors are invalid for 1536d searches)
        op.execute(
            "UPDATE memory.episodic_memories SET embedding = NULL WHERE embedding IS NOT NULL"
        )

        # Step 2: Drop old HNSW index (if it exists)
        op.execute(
            "DROP INDEX IF EXISTS memory.idx_episodic_embedding_hnsw"
        )

        # Step 3: ALTER column from vector(384) to vector(1536)
        op.execute(
            "ALTER TABLE memory.episodic_memories "
            "ALTER COLUMN embedding TYPE vector(1536)"
        )

        # Step 4: Recreate HNSW index for 1536d vectors
        op.execute(
            "CREATE INDEX idx_episodic_embedding_hnsw ON memory.episodic_memories "
            "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )

        # Log the migration
        import logging
        logging.getLogger(__name__).info(
            "Migrated embedding column from vector(384) to vector(1536). "
            "Old embeddings cleared — they will be re-embedded on next search."
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(
            "Embedding column migration to vector(1536) skipped: %s", e
        )


def downgrade() -> None:
    try:
        op.execute(
            "UPDATE memory.episodic_memories SET embedding = NULL WHERE embedding IS NOT NULL"
        )
        op.execute(
            "DROP INDEX IF EXISTS memory.idx_episodic_embedding_hnsw"
        )
        op.execute(
            "ALTER TABLE memory.episodic_memories "
            "ALTER COLUMN embedding TYPE vector(384)"
        )
        op.execute(
            "CREATE INDEX idx_episodic_embedding_hnsw ON memory.episodic_memories "
            "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
    except Exception:
        pass
