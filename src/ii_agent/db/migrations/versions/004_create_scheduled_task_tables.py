"""Create scheduled_task and scheduled_task_run tables in spinedb schema.

Implements the P1 Scheduled Tasks / Cron system, adapted from
OpenClaw's CronJob data model (src/cron/types.ts) but simplified
for II-Agent's web-only architecture.

Revision ID: 004
Revises: 003
Create Date: 2026-03-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. scheduled_task — cron-like recurring tasks tied to an agent
    op.create_table(
        "scheduled_task",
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
        # Schedule configuration
        sa.Column("cron_expression", sa.String(100), nullable=False),
        sa.Column(
            "timezone",
            sa.String(100),
            nullable=True,
            server_default=sa.text("'UTC'"),
        ),
        # Task payload
        sa.Column("instruction", sa.Text(), nullable=False),
        # Lifecycle
        sa.Column(
            "is_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "delete_after_run",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        # Execution state (denormalized for fast scheduling queries)
        sa.Column("next_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("last_run_status", sa.String(20), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "consecutive_errors",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("running_since", sa.DateTime(), nullable=True),
        # Audit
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
        "idx_sched_task_agent_id",
        "scheduled_task",
        ["agent_id"],
        schema="spinedb",
    )
    op.create_index(
        "idx_sched_task_next_run",
        "scheduled_task",
        ["next_run_at"],
        schema="spinedb",
    )

    # 2. scheduled_task_run — execution history per task
    op.create_table(
        "scheduled_task_run",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("spinedb.scheduled_task.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("agent_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema="spinedb",
    )
    op.create_index(
        "idx_sched_run_task_id",
        "scheduled_task_run",
        ["task_id"],
        schema="spinedb",
    )
    op.create_index(
        "idx_sched_run_started_at",
        "scheduled_task_run",
        ["started_at"],
        schema="spinedb",
    )


def downgrade() -> None:
    op.drop_table("scheduled_task_run", schema="spinedb")
    op.drop_table("scheduled_task", schema="spinedb")
