"""Create memory schema with all 7 tables.

Revision ID: 001
Revises: None
Create Date: 2026-03-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Schema and extensions are created in env.py before migrations run

    # 1. sessions
    op.create_table(
        "sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_dir", sa.String(1024), nullable=True),
        sa.Column("device_id", sa.String(256), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("last_active_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("expires_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW() + INTERVAL '24 hours'")),
        sa.Column("is_expired", sa.Boolean(), nullable=False, server_default=sa.text("FALSE")),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        schema="memory",
    )
    op.create_index("idx_sessions_device_id", "sessions", ["device_id"], schema="memory")
    op.create_index("idx_sessions_expired", "sessions", ["is_expired"], schema="memory")

    # 2. events
    op.create_table(
        "events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory.sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("event_payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        schema="memory",
    )
    op.create_index("idx_events_session_id", "events", ["session_id"], schema="memory")
    op.create_index("idx_events_event_type", "events", ["event_type"], schema="memory")
    op.create_index("idx_events_timestamp", "events", ["timestamp"], schema="memory")

    # 3. conversation_messages
    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory.sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        schema="memory",
    )
    op.create_index("idx_conv_msg_session_ts", "conversation_messages", ["session_id", "timestamp"], schema="memory")

    # 4. episodic_memories
    op.create_table(
        "episodic_memories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory.sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("embedding", sa.Text(), nullable=True),  # Will be altered to vector type below
        schema="memory",
    )
    op.create_index("idx_episodic_session_id", "episodic_memories", ["session_id"], schema="memory")

    # Try to set embedding column to vector type and add HNSW index
    try:
        op.execute("ALTER TABLE memory.episodic_memories ALTER COLUMN embedding TYPE vector(384) USING embedding::vector(384)")
        op.execute(
            "CREATE INDEX idx_episodic_embedding_hnsw ON memory.episodic_memories "
            "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
        )
    except Exception:
        pass  # pgvector not available — embedding stays as TEXT

    # 5. working_session_state
    op.create_table(
        "working_session_state",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory.sessions.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("state_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("scratchpad", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        schema="memory",
    )

    # 6. long_term_memory
    op.create_table(
        "long_term_memory",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("device_id", sa.String(256), nullable=False),
        sa.Column("key", sa.String(512), nullable=False),
        sa.Column("value", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        sa.UniqueConstraint("device_id", "key", name="uq_ltm_device_key"),
        schema="memory",
    )
    op.create_index("idx_ltm_device_id", "long_term_memory", ["device_id"], schema="memory")

    # 7. context_summaries
    op.create_table(
        "context_summaries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("memory.sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("event_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.text("NOW()")),
        schema="memory",
    )
    op.create_index("idx_ctx_summary_session_ts", "context_summaries", ["session_id", "timestamp"], schema="memory")


def downgrade() -> None:
    op.drop_table("context_summaries", schema="memory")
    op.drop_table("long_term_memory", schema="memory")
    op.drop_table("working_session_state", schema="memory")
    op.drop_table("episodic_memories", schema="memory")
    op.drop_table("conversation_messages", schema="memory")
    op.drop_table("events", schema="memory")
    op.drop_table("sessions", schema="memory")
