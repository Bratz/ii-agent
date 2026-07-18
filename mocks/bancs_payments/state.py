"""SQLite-backed state store + transition engine.

In-process, single-writer. Uses aiosqlite for async access.
Background task drives the happy-path state machine; admin.inject
forces branches (REPAIR / HELD / CUTOFF_MISSED).
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict
from uuid import uuid4

import aiosqlite

from .models import (
    PaymentRecord,
    PaymentState,
    PaymentSubmission,
    StateTransition,
    HAPPY_PATH,
    InjectCondition,
)

log = logging.getLogger("bancs_mock.state")

DB_PATH = Path(__file__).parent / "state.db"

# Per-state delay (seconds) for happy-path auto-progression. Override
# via env var BANCS_TICK_DELAY for testing — e.g. set 5.0 to slow the
# state machine enough that you can inject REPAIR / SCREENING_HIT /
# CUTOFF_MISS before the payment auto-settles.
import os as _os_env
try:
    DEFAULT_TICK_DELAY = float(_os_env.environ.get("BANCS_TICK_DELAY", "0.2"))
except (TypeError, ValueError):
    DEFAULT_TICK_DELAY = 0.2


# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id   TEXT PRIMARY KEY,
    state        TEXT NOT NULL,
    submission   TEXT NOT NULL,           -- JSON
    history      TEXT NOT NULL DEFAULT '[]',  -- JSON array
    repair_reason     TEXT,
    screening_reason  TEXT,
    pending_inject    TEXT,                -- queued condition for next tick
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhooks (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    url    TEXT NOT NULL,
    events TEXT NOT NULL DEFAULT '[]'      -- JSON array of PaymentState
);
"""


async def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        await db.commit()
    log.info("state.db ready at %s", DB_PATH)


# ---- Mutations -------------------------------------------------------------

async def create_payment(submission: PaymentSubmission) -> PaymentRecord:
    payment_id = f"PMT-{uuid4().hex[:14].upper()}"
    now = datetime.utcnow()
    history = [StateTransition(state=PaymentState.RECEIVED, at=now, reason="submitted").model_dump(mode="json")]
    record = PaymentRecord(
        payment_id=payment_id,
        state=PaymentState.RECEIVED,
        submission=submission,
        history=[StateTransition(**h) for h in history],
    )
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO payments (payment_id, state, submission, history, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                payment_id,
                PaymentState.RECEIVED.value,
                submission.model_dump_json(),
                json.dumps(history, default=str),
                now.isoformat(),
                now.isoformat(),
            ),
        )
        await db.commit()
    log.info("payment created %s", payment_id)
    return record


async def get_payment(payment_id: str) -> Optional[PaymentRecord]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE payment_id = ?", (payment_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    return _row_to_record(row)


async def list_repair_queue() -> List[PaymentRecord]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE state = ? ORDER BY updated_at DESC",
            (PaymentState.REPAIR.value,),
        ) as cur:
            rows = await cur.fetchall()
    return [_row_to_record(r) for r in rows]


async def queue_inject(payment_id: str, condition: InjectCondition) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE payments SET pending_inject = ?, updated_at = ? WHERE payment_id = ?",
            (condition.value, datetime.utcnow().isoformat(), payment_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def apply_repair(payment_id: str, field_path: str, new_value: str, reason: str) -> Optional[PaymentRecord]:
    """Re-enter VALIDATED after a repair fix is submitted.

    NOTE: skeleton -- does not actually mutate the submission payload.
    Full implementation should walk field_path and patch.
    """
    record = await get_payment(payment_id)
    if not record or record.state != PaymentState.REPAIR:
        return None
    return await transition(payment_id, PaymentState.VALIDATED, reason=f"repair: {reason}")


# ---- Transition engine -----------------------------------------------------

async def transition(
    payment_id: str,
    new_state: PaymentState,
    reason: Optional[str] = None,
) -> Optional[PaymentRecord]:
    record = await get_payment(payment_id)
    if not record:
        return None
    now = datetime.utcnow()
    record.history.append(StateTransition(state=new_state, at=now, reason=reason))
    record.state = new_state
    if new_state == PaymentState.REPAIR:
        record.repair_reason = reason
    if new_state == PaymentState.HELD:
        record.screening_reason = reason

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE payments SET state = ?, history = ?, repair_reason = ?, "
            "screening_reason = ?, updated_at = ?, pending_inject = NULL "
            "WHERE payment_id = ?",
            (
                new_state.value,
                json.dumps([h.model_dump(mode="json") for h in record.history], default=str),
                record.repair_reason,
                record.screening_reason,
                now.isoformat(),
                payment_id,
            ),
        )
        await db.commit()
    log.info("payment %s -> %s (%s)", payment_id, new_state.value, reason or "")
    return record


def _next_happy(current: PaymentState) -> Optional[PaymentState]:
    if current not in HAPPY_PATH:
        return None
    idx = HAPPY_PATH.index(current)
    if idx + 1 >= len(HAPPY_PATH):
        return None
    return HAPPY_PATH[idx + 1]


async def tick_once(on_transition=None) -> int:
    """Advance every payment one step. Returns count of transitions made.

    on_transition: optional async callback (record) -> None for webhook dispatch.
    """
    moved = 0
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM payments WHERE state NOT IN (?, ?, ?, ?)",
            (
                PaymentState.SETTLED.value,
                PaymentState.REPAIR.value,
                PaymentState.HELD.value,
                PaymentState.REJECTED.value,
            ),
        ) as cur:
            rows = await cur.fetchall()
    for row in rows:
        record = _row_to_record(row)
        pending = row["pending_inject"]
        new_state: Optional[PaymentState] = None
        reason: Optional[str] = None
        if pending == InjectCondition.REPAIR.value:
            new_state, reason = PaymentState.REPAIR, "missing/invalid creditor account (injected)"
        elif pending == InjectCondition.SCREENING_HIT.value:
            new_state, reason = PaymentState.HELD, "sanctions screening hit (injected)"
        elif pending == InjectCondition.ACK_FAIL.value:
            new_state, reason = PaymentState.REJECTED, "scheme ack failure (injected)"
        elif pending == InjectCondition.CUTOFF_MISS.value:
            new_state, reason = PaymentState.CUTOFF_MISSED, "cut-off window passed (injected)"
        else:
            new_state = _next_happy(record.state)
            reason = "auto-progression"
        if new_state is None:
            continue
        updated = await transition(record.payment_id, new_state, reason=reason)
        moved += 1
        if updated and on_transition:
            try:
                await on_transition(updated)
            except Exception:
                log.exception("on_transition callback failed for %s", updated.payment_id)
    return moved


async def reset_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM payments")
        await db.execute("DELETE FROM webhooks")
        await db.commit()
    log.info("db reset")


# ---- Webhook persistence ---------------------------------------------------

async def register_webhook(url: str, events: List[PaymentState]) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO webhooks (url, events) VALUES (?, ?)",
            (url, json.dumps([e.value for e in events])),
        )
        await db.commit()
        return cur.lastrowid


async def list_webhooks() -> List[Dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM webhooks") as cur:
            rows = await cur.fetchall()
    return [{"id": r["id"], "url": r["url"], "events": json.loads(r["events"])} for r in rows]


# ---- Helpers ---------------------------------------------------------------

def _row_to_record(row) -> PaymentRecord:
    submission = PaymentSubmission.model_validate_json(row["submission"])
    history_raw = json.loads(row["history"])
    history = [StateTransition(**h) for h in history_raw]
    return PaymentRecord(
        payment_id=row["payment_id"],
        state=PaymentState(row["state"]),
        submission=submission,
        history=history,
        repair_reason=row["repair_reason"],
        screening_reason=row["screening_reason"],
    )


# ---- Background ticker -----------------------------------------------------

async def run_ticker(on_transition=None, delay: float = DEFAULT_TICK_DELAY):
    log.info("ticker started (delay=%.2fs)", delay)
    while True:
        try:
            await tick_once(on_transition=on_transition)
        except Exception:
            log.exception("tick failed")
        await asyncio.sleep(delay)
