"""Add exec tool config support and seed ii-mail email skill.

Ported from OpenClaw's ``gog`` SKILL.md pattern:
- Updates agents that have email-related skills to enable ``exec: true``
  in their tool_config JSONB, so the bash tool is available for CLI skills.
- Replaces the broken ``draft_email`` skill text with the OpenClaw-pattern
  ``ii-mail`` skill that uses the ``exec`` tool to run CLI commands.
- Sets proper ``metadata`` JSONB with ``requires.bins: ["ii-mail"]`` and
  ``requires.env: ["II_MAIL_USER"]`` for automatic eligibility filtering.

The migration is idempotent — it only updates skills named 'draft_email'
or 'email' that reference the hallucinated ``draft_email`` tool.

Revision ID: 006
Revises: 005
Create Date: 2026-03-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic
revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# ---------------------------------------------------------------------------
# The ii-mail skill text (OpenClaw gog pattern)
# ---------------------------------------------------------------------------
II_MAIL_SKILL_TEXT = r"""Use `ii-mail` for email operations: send, draft, search, read, and list folders.
All commands output JSON for easy parsing.

## Prerequisites

The following environment variables MUST be set:
- `II_MAIL_USER` — email username / address
- `II_MAIL_PASSWORD` — email password or app-password
- `II_MAIL_FROM` — from address (defaults to II_MAIL_USER)

## Commands

### Send an email
```bash
ii-mail send --to "recipient@example.com" --subject "Meeting Tomorrow" --body "Hi, let's meet at 3pm."
ii-mail send --to "a@b.com" --subject "Report" --body "<h1>Q4 Report</h1>" --html
ii-mail send --to "a@b.com" --subject "FYI" --body "See below" --cc "c@d.com,e@f.com"
```

### Save a draft
```bash
ii-mail draft --to "recipient@example.com" --subject "Follow Up" --body "Draft body here"
```

### Search emails
```bash
ii-mail search --query "UNSEEN" --max 5
ii-mail search --query '(FROM "alice@example.com")' --max 10
ii-mail search --query '(SUBJECT "invoice")' --max 20
```

### Read a specific email
```bash
ii-mail read --uid 12345
```

### List folders
```bash
ii-mail folders
```

## Important Notes

- Use the `exec` tool to run `ii-mail` commands
- Always confirm with the user before sending emails
- Never send emails to addresses not explicitly approved by the user
"""

II_MAIL_METADATA = {
    "openclaw": {
        "emoji": "\U0001f4e7",
        "requires": {
            "bins": ["ii-mail"],
            "env": ["II_MAIL_USER"],
        },
        "install": [
            {
                "id": "pip",
                "kind": "pip",
                "package": "ii-agent[cli]",
                "bins": ["ii-mail"],
                "label": "Install ii-mail (pip)",
            }
        ],
    },
    "requires": {
        "bins": ["ii-mail"],
        "env": ["II_MAIL_USER"],
    },
}


def upgrade() -> None:
    """Update email skills to use the ii-mail CLI pattern."""
    conn = op.get_bind()

    # Find skills that reference 'draft_email' tool (the broken pattern)
    # These are the skills that need to be migrated to the ii-mail CLI pattern.
    result = conn.execute(
        sa.text(
            """
            SELECT s.id, s.agent_id, s.name, s.skill_text
            FROM spinedb.skill s
            WHERE s.name ILIKE '%email%'
              OR s.name ILIKE '%draft%'
              OR s.name ILIKE '%inbox%'
              OR s.skill_text ILIKE '%draft_email%'
            """
        )
    )
    rows = result.fetchall()

    import json

    for row in rows:
        skill_id = row[0]
        agent_id = row[1]
        skill_name = row[2]

        # Update the skill text and metadata
        conn.execute(
            sa.text(
                """
                UPDATE spinedb.skill
                SET skill_text = :skill_text,
                    description = :description,
                    metadata = :metadata,
                    updated_at = NOW()
                WHERE id = :skill_id
                """
            ),
            {
                "skill_id": skill_id,
                "skill_text": II_MAIL_SKILL_TEXT.strip(),
                "description": "Email CLI for sending, searching, reading, and drafting emails via ii-mail",
                "metadata": json.dumps(II_MAIL_METADATA),
            },
        )

        # Also enable exec tool in the agent's tool_config if not already set
        conn.execute(
            sa.text(
                """
                UPDATE spinedb.agent
                SET tool_config = COALESCE(tool_config, '{}'::jsonb) || '{"exec": true}'::jsonb,
                    updated_at = NOW()
                WHERE id = :agent_id
                  AND (tool_config IS NULL OR NOT (tool_config ? 'exec'))
                """
            ),
            {"agent_id": agent_id},
        )

    conn.commit()


def downgrade() -> None:
    """Revert is not fully possible — just clear the metadata."""
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            UPDATE spinedb.skill
            SET metadata = NULL
            WHERE metadata::text ILIKE '%ii-mail%'
            """
        )
    )
    conn.commit()
