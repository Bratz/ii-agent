"""Create approval_allowlist table for persistent allow-always patterns.

The in-memory ApprovalAllowlist (approval_tool.py) loses its patterns on
every ws_server restart. The agent's prompt was explicit about this
limitation: "DB persistence can be added later via a PgApprovalAllowlist
table" (approval_tool.py:37).

Scope: per-device. Operators on different devices should NOT inherit each
other's allowlists — that would be a quiet privilege-escalation bug. The
existing in-process Set is global, but that's only safe because the
process IS the operator in single-user deployments. Once we persist we
need to scope per device_id to keep the same boundary.

Pattern normalisation matches ApprovalAllowlist._normalize: strip args,
lowercase, cap at 200 chars. The (device_id, pattern) pair is unique.

Revision ID: 009
Revises: 008
Create Date: 2026-05-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "approval_allowlist",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("device_id", sa.String(256), nullable=False),
        # Normalised command prefix (lowercased, args stripped, capped at 200).
        # Matches ApprovalAllowlist._normalize() output exactly.
        sa.Column("pattern", sa.String(200), nullable=False),
        # Original (unnormalised) command — useful for audit display.
        sa.Column("original_command", sa.Text(), nullable=True),
        # Who allowed this — principal subject from the office_approval_response
        # POST handler, or "system" for programmatic adds.
        sa.Column("added_by", sa.String(255), nullable=True),
        # Where the add came from. Vocabulary mirrors approvals.decision_source:
        #   ui              — operator clicked "allow always"
        #   ask_fallback    — programmatic via askFallback policy
        #   migration       — seeded from elsewhere
        sa.Column("source", sa.String(20), nullable=False, server_default=sa.text("'ui'")),
        # Correlation back to the approvals row that triggered the add
        # (when the add came from an approval flow). Nullable for direct adds.
        sa.Column("source_approval_id", sa.String(64), nullable=True),
        sa.Column(
            "added_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        # Soft-delete so revocations stay queryable for audit.
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_by", sa.String(255), nullable=True),
        schema="memory",
    )
    # Hot path: ApprovalAllowlist.matches() loads active patterns for one
    # device. Index (device_id, is_active) makes that an index-only scan.
    op.create_unique_constraint(
        "uq_approval_allowlist_device_pattern",
        "approval_allowlist",
        ["device_id", "pattern"],
        schema="memory",
    )
    op.create_index(
        "idx_approval_allowlist_device_active",
        "approval_allowlist",
        ["device_id", "is_active"],
        schema="memory",
    )


def downgrade() -> None:
    op.drop_index(
        "idx_approval_allowlist_device_active",
        table_name="approval_allowlist",
        schema="memory",
    )
    op.drop_constraint(
        "uq_approval_allowlist_device_pattern",
        "approval_allowlist",
        schema="memory",
        type_="unique",
    )
    op.drop_table("approval_allowlist", schema="memory")
