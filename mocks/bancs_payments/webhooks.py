"""Async webhook dispatcher for state transitions.

Fires registered URLs whenever a payment transitions state. Best-effort:
errors are logged, never raised back to the ticker.
"""
from __future__ import annotations

import logging
from typing import List

import httpx

from .models import PaymentRecord, PaymentState
from . import state as state_store

log = logging.getLogger("bancs_mock.webhooks")

_TIMEOUT_S = 3.0


async def fire_for_record(record: PaymentRecord) -> None:
    """Called by the ticker on every transition."""
    try:
        hooks = await state_store.list_webhooks()
    except Exception:
        log.exception("failed to list webhooks")
        return
    if not hooks:
        return

    payload = {
        "event": "payment.state_changed",
        "payment_id": record.payment_id,
        "state": record.state.value,
        "history": [h.model_dump(mode="json") for h in record.history[-3:]],
        "repair_reason": record.repair_reason,
        "screening_reason": record.screening_reason,
    }

    async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
        for hook in hooks:
            events: List[str] = hook.get("events") or []
            if events and record.state.value not in events:
                continue
            try:
                resp = await client.post(hook["url"], json=payload)
                log.info("webhook -> %s [%s]", hook["url"], resp.status_code)
            except Exception as exc:
                log.warning("webhook %s failed: %s", hook["url"], exc)
