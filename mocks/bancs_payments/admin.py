"""Admin endpoints for the BaNCS Payments mock.

Reset, inject failures, register webhooks. NOT part of the simulated
BaNCS API surface -- these are test-fixture controls.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from .models import (
    InjectCondition,
    WebhookRegistration,
    ErrorResponse,
)
from . import state as state_store

log = logging.getLogger("bancs_mock.admin")

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/inject/{payment_id}/{condition}")
async def inject(payment_id: str, condition: InjectCondition):
    if not await state_store.queue_inject(payment_id, condition):
        raise HTTPException(404, ErrorResponse(code="NOT_FOUND", message=f"payment {payment_id} not found").model_dump())
    return {"ok": True, "payment_id": payment_id, "queued": condition.value}


@router.post("/webhooks", status_code=status.HTTP_201_CREATED)
async def register_webhook(reg: WebhookRegistration):
    hook_id = await state_store.register_webhook(reg.url, reg.events)
    return {"id": hook_id, "url": reg.url, "events": [e.value for e in reg.events]}


@router.get("/webhooks")
async def list_webhooks():
    return await state_store.list_webhooks()


@router.post("/reset")
async def reset():
    await state_store.reset_db()
    return {"ok": True, "message": "db reset"}


# ---- Test fixture: mint a payment directly into REPAIR --------------------
# Race-free way to get a stuck payment for the repair-flow smoke test.
# Without this, you have to submit + inject + hope the inject lands before
# auto-progression carries the payment past REPAIR-eligible states.
@router.post("/seed-repair")
async def seed_repair(
    creditor_account: str = "INVALID-ACCT",
    creditor_name: str = "Acme Corp",
    debtor_account: str = "99887766",
    amount: float = 500.0,
    currency: str = "USD",
    rail: str = "FEDNOW",
    reason: str = "missing/invalid creditor account (seeded)",
):
    """Mint a payment and immediately set it to REPAIR. Returns the
    payment_id so a test can grab it without race timing.
    """
    from .models import (
        PaymentSubmission, PaymentInstruction, PartyIdentification,
        PaymentState,
    )
    from datetime import date
    import uuid

    submission = PaymentSubmission(
        initiating_party="Test Fixture",
        idempotency_key=uuid.uuid4().hex[:16],
        instruction=PaymentInstruction(
            amount=amount,
            currency=currency,
            requested_execution_date=date.today().isoformat(),
            debtor=PartyIdentification(
                name="Account Holder", account=debtor_account, account_type="OTHER",
            ),
            creditor=PartyIdentification(
                name=creditor_name, account=creditor_account, account_type="OTHER",
            ),
            rail=rail,
            charge_bearer="SLEV",
        ),
    )
    record = await state_store.create_payment(submission)
    # Force directly to REPAIR, bypassing the ticker.
    updated = await state_store.transition(
        record.payment_id, PaymentState.REPAIR, reason=reason,
    )
    if updated is None:
        raise HTTPException(500, ErrorResponse(
            code="SEED_FAILED",
            message="created payment but failed to transition to REPAIR",
        ).model_dump())
    log.info("seeded REPAIR payment %s", record.payment_id)
    return {
        "ok": True,
        "payment_id": record.payment_id,
        "state": "REPAIR",
        "repair_reason": reason,
    }
