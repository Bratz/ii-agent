"""Approvals audit-trail helpers.

Two best-effort write functions called from the ApprovalTool (request side)
and the office_approval_response endpoint (decision side). Both swallow
SQL errors and log a warning — the agent's threading.Event control flow is
authoritative; this table is observability only.

Read API lives separately (planned: GET /api/offices/{device}/{slug}/approvals).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


def _coerce_uuid(value) -> Optional[uuid.UUID]:
    """Tolerant UUID parse — returns None on anything unusable."""
    if value is None or value == "":
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def record_approval_request(
    *,
    approval_id: str,
    device_id: str,
    office_slug: Optional[str],
    agent_id: Optional[str],
    agent_name: Optional[str],
    session_id: Optional[str],
    action_description: str,
    command: Optional[str],
    risk_level: Optional[str],
    bus_key: Optional[str] = None,
    status: str = "pending",
    decision_source: Optional[str] = None,
    decided_by: Optional[str] = None,
) -> None:
    """INSERT a row when the agent emits an approval request.

    Also used for auto-approval paths (allowlist hit, askFallback=full) —
    in those cases the caller passes the resolved status directly and the
    row is written in a single INSERT (no later UPDATE needed).
    """
    try:
        from src.ii_agent.db.connection import get_session_factory
        from src.ii_agent.db.pg_models import PgApproval

        with get_session_factory()() as session:
            now = datetime.utcnow()
            row = PgApproval(
                approval_id=approval_id,
                device_id=device_id or "unknown",
                office_slug=office_slug,
                agent_id=_coerce_uuid(agent_id),
                agent_name=agent_name,
                session_id=_coerce_uuid(session_id),
                action_description=action_description or "",
                command=command,
                risk_level=risk_level,
                status=status,
                decided_by=decided_by,
                decision_source=decision_source,
                requested_at=now,
                decided_at=now if status != "pending" else None,
                bus_key=bus_key,
            )
            session.add(row)
            session.commit()
    except Exception as exc:  # noqa: BLE001 — observability path must not fail the agent
        logger.warning(
            "record_approval_request: best-effort write failed (approval_id=%s, status=%s): %s",
            approval_id, status, exc,
        )


def record_approval_decision(
    *,
    approval_id: str,
    status: str,
    decided_by: Optional[str],
    decision_source: str = "ui",
) -> None:
    """UPDATE a pending row when the user (or timeout) resolves the approval.

    Idempotent — if the row is already terminal (auto_*), this no-ops.
    """
    try:
        from src.ii_agent.db.connection import get_session_factory
        from src.ii_agent.db.pg_models import PgApproval

        with get_session_factory()() as session:
            row = (
                session.query(PgApproval)
                .filter(PgApproval.approval_id == approval_id)
                .first()
            )
            if row is None:
                # Request-side INSERT failed earlier — record the decision
                # as a standalone row so we don't lose the audit event.
                logger.info(
                    "record_approval_decision: no pending row for %s — writing standalone",
                    approval_id,
                )
                session.add(PgApproval(
                    approval_id=approval_id,
                    device_id="unknown",
                    office_slug=None,
                    action_description="(orphan decision — request row missing)",
                    status=status,
                    decided_by=decided_by,
                    decision_source=decision_source,
                    requested_at=datetime.utcnow(),
                    decided_at=datetime.utcnow(),
                ))
                session.commit()
                return
            if row.status != "pending":
                # Already resolved (e.g. allowlist short-circuit) — leave it.
                return
            row.status = status
            row.decided_by = decided_by
            row.decision_source = decision_source
            row.decided_at = datetime.utcnow()
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "record_approval_decision: best-effort update failed (approval_id=%s, status=%s): %s",
            approval_id, status, exc,
        )
