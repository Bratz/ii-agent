"""Create approvals audit table in memory schema.

Captures every request_approval invocation and its outcome — banking-grade
audit trail for sensitive actions. Previously the decision lived only in
in-memory state (RunEventBus._approval_results dict), the agent's free-text
reply, and the office log.md (if the agent bothered to write it).

Captures the full lifecycle:
  - request    (status='pending', requested_at=NOW(), agent + office context)
  - resolution (status=approved|denied|timed_out|auto_allowlist|auto_full,
                decided_at, decided_by, decision_source)

Write path is best-effort — DB failures MUST NOT break the agent's runtime
path. The threading.Event resolution and the LLM continuation are still the
canonical control flow; this table is observability only.

Revision ID: 008
Revises: 007
Create Date: 2026-05-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "approvals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        # The uuid the ApprovalTool generates; used to correlate the
        # request emit with the response POST. Unique because the tool
        # never reuses it.
        sa.Column("approval_id", sa.String(64), nullable=False, unique=True),
        # Routing context — denormalised so audit queries don't need joins
        sa.Column("device_id", sa.String(256), nullable=False),
        sa.Column("office_slug", sa.String(255), nullable=True),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("agent_name", sa.String(255), nullable=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True),
        # Request payload — what the agent asked permission for
        sa.Column("action_description", sa.Text(), nullable=False),
        sa.Column("command", sa.Text(), nullable=True),
        sa.Column("risk_level", sa.String(20), nullable=True),
        # Decision
        # Status values:
        #   pending          — request emitted, waiting for human
        #   approved         — allow-once
        #   approved_always  — allow-always (also adds to ApprovalAllowlist)
        #   denied           — explicit deny
        #   timed_out        — APPROVAL_TIMEOUT_SECONDS elapsed
        #   auto_allowlist   — short-circuited by global allowlist
        #   auto_full        — short-circuited by askFallback=full
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("decided_by", sa.String(255), nullable=True),
        # Decision source: ui / allowlist / ask_fallback / timeout
        sa.Column("decision_source", sa.String(20), nullable=True),
        # Timing
        sa.Column(
            "requested_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        # Bus correlation — useful for debugging dropped-event scenarios
        sa.Column("bus_key", sa.String(512), nullable=True),
        schema="memory",
    )
    # Audit queries: "show me all approvals for this office, newest first"
    op.create_index(
        "idx_approvals_device_office_requested",
        "approvals",
        ["device_id", "office_slug", sa.text("requested_at DESC")],
        schema="memory",
    )
    # "Show me pending approvals" — operator console badge
    op.create_index(
        "idx_approvals_status",
        "approvals",
        ["status"],
        schema="memory",
    )


def downgrade() -> None:
    op.drop_index("idx_approvals_status", table_name="approvals", schema="memory")
    op.drop_index(
        "idx_approvals_device_office_requested",
        table_name="approvals",
        schema="memory",
    )
    op.drop_table("approvals", schema="memory")
