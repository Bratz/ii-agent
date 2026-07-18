"""Add context-mode bootstrap columns and workspace state tracking.

Adds three new bootstrap file columns to ``spinedb.agent`` (ported from
OpenClaw's workspace.ts DEFAULT_*_FILENAME constants):
- heartbeat_md  — HEARTBEAT.md periodic check instructions
- agents_md     — AGENTS.md available agents reference
- tools_md      — TOOLS.md tool usage guidance

Adds ``workspace_state`` JSONB column to ``spinedb.agent_session`` for
tracking onboarding, heartbeat, and cron state (ported from OpenClaw's
.openclaw/workspace-state.json).

All columns are nullable with no defaults, so existing rows are unaffected.

Revision ID: 005
Revises: 004
Create Date: 2026-03-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. New bootstrap file columns on spinedb.agent
    op.add_column(
        "agent",
        sa.Column("heartbeat_md", sa.Text(), nullable=True),
        schema="spinedb",
    )
    op.add_column(
        "agent",
        sa.Column("agents_md", sa.Text(), nullable=True),
        schema="spinedb",
    )
    op.add_column(
        "agent",
        sa.Column("tools_md", sa.Text(), nullable=True),
        schema="spinedb",
    )

    # 2. Workspace state tracking on spinedb.agent_session
    op.add_column(
        "agent_session",
        sa.Column("workspace_state", postgresql.JSONB(), nullable=True),
        schema="spinedb",
    )


def downgrade() -> None:
    op.drop_column("agent_session", "workspace_state", schema="spinedb")
    op.drop_column("agent", "tools_md", schema="spinedb")
    op.drop_column("agent", "agents_md", schema="spinedb")
    op.drop_column("agent", "heartbeat_md", schema="spinedb")
