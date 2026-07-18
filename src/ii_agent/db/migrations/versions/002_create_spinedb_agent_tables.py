"""Create spinedb schema with agent, skill, agent_session, and agent_message tables.

Revision ID: 002
Revises: 001
Create Date: 2026-03-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Schema is created in env.py before migrations run

    # 1. agent — stores SOUL + model config + tool config
    op.create_table(
        "agent",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "soul_text",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        # Model configuration
        sa.Column("model_name", sa.String(255), nullable=False),
        sa.Column(
            "thinking_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        # Intelligent routing (optional)
        sa.Column("routing_config", postgresql.JSONB(), nullable=True),
        # Tool category toggles
        sa.Column(
            "tool_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        # Banking / MCP configuration
        sa.Column("mcp_config", postgresql.JSONB(), nullable=True),
        # Owner
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        schema="spinedb",
    )
    op.create_index(
        "idx_agent_owner_id", "agent", ["owner_id"], schema="spinedb"
    )

    # 2. skill — instruction playbooks (matches OpenClaw's SKILL.md)
    op.create_table(
        "skill",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("spinedb.agent.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "skill_text",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        schema="spinedb",
    )
    op.create_index(
        "idx_skill_agent_id", "skill", ["agent_id"], schema="spinedb"
    )

    # 3. agent_session — conversation session tied to an agent
    op.create_table(
        "agent_session",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("spinedb.agent.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_id", sa.String(255), nullable=True),
        sa.Column("workspace_dir", sa.String(1024), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        schema="spinedb",
    )
    op.create_index(
        "idx_agent_session_agent_id",
        "agent_session",
        ["agent_id"],
        schema="spinedb",
    )

    # 4. agent_message — individual messages within an agent session
    op.create_table(
        "agent_message",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("spinedb.agent_session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("event_payload", postgresql.JSONB(), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        schema="spinedb",
    )
    op.create_index(
        "idx_agent_msg_session_id",
        "agent_message",
        ["session_id"],
        schema="spinedb",
    )
    op.create_index(
        "idx_agent_msg_session_ts",
        "agent_message",
        ["session_id", "timestamp"],
        schema="spinedb",
    )


def downgrade() -> None:
    op.drop_table("agent_message", schema="spinedb")
    op.drop_table("agent_session", schema="spinedb")
    op.drop_table("skill", schema="spinedb")
    op.drop_table("agent", schema="spinedb")
