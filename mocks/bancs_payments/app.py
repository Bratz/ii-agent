"""FastAPI app: mock TCS BaNCS Payments.

Routes mirror a slim FedNow-flavoured ISO 20022 surface. Stateful via
SQLite; auto-progresses payments through the happy path; admin endpoints
inject failures.

Run:
    uvicorn mocks.bancs_payments.app:app --port 9100 --reload
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from .models import (
    PaymentSubmission,
    PaymentSubmitResponse,
    PaymentRecord,
    PaymentStatusResponse,
    RepairSubmission,
    ErrorResponse,
)
from . import state as state_store
from .webhooks import fire_for_record
from .admin import router as admin_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("bancs_mock.app")


# ---- Lifespan: init DB, spin ticker ---------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    await state_store.init_db()
    ticker_task = asyncio.create_task(
        state_store.run_ticker(on_transition=fire_for_record)
    )
    log.info("mock BaNCS Payments started")
    try:
        yield
    finally:
        ticker_task.cancel()
        try:
            await ticker_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="Mock TCS BaNCS Payments",
    description="Lightweight emulator for the BaNCS Payments REST surface (FedNow-flavoured).",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(admin_router)


# ---- Health ---------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "service": "bancs-payments-mock", "version": app.version}


# ---- Payment endpoints ----------------------------------------------------

@app.post("/payments", response_model=PaymentSubmitResponse, status_code=201)
async def submit_payment(submission: PaymentSubmission):
    record = await state_store.create_payment(submission)
    return PaymentSubmitResponse(
        payment_id=record.payment_id,
        state=record.state,
        received_at=record.history[0].at,
    )


# Debug: show exactly what FastAPI received when validation fails. Helps
# diagnose body-shape mismatches between agent/wrapper/MCP.
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def _log_422(request, exc: RequestValidationError):
    body = b""
    try:
        body = await request.body()
    except Exception:
        pass
    log.warning(
        "422 on %s %s: errors=%s body_preview=%s",
        request.method, request.url.path,
        exc.errors()[:5],
        body[:500].decode(errors="replace"),
    )
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "body_preview": body[:500].decode(errors="replace")},
    )


@app.get("/payments/{payment_id}", response_model=PaymentRecord)
async def get_payment(payment_id: str):
    record = await state_store.get_payment(payment_id)
    if not record:
        raise HTTPException(
            404,
            ErrorResponse(code="NOT_FOUND", message=f"payment {payment_id} not found").model_dump(),
        )
    return record


@app.get("/payments/{payment_id}/status", response_model=PaymentStatusResponse)
async def get_status(payment_id: str):
    record = await state_store.get_payment(payment_id)
    if not record:
        raise HTTPException(
            404,
            ErrorResponse(code="NOT_FOUND", message=f"payment {payment_id} not found").model_dump(),
        )
    return PaymentStatusResponse(
        payment_id=record.payment_id,
        state=record.state,
        history=record.history,
    )


@app.post("/payments/{payment_id}/repair", response_model=PaymentRecord)
async def submit_repair(payment_id: str, repair: RepairSubmission):
    updated = await state_store.apply_repair(
        payment_id, repair.field_path, repair.new_value, repair.reason
    )
    if not updated:
        raise HTTPException(
            409,
            ErrorResponse(
                code="NOT_REPAIRABLE",
                message=f"payment {payment_id} not found or not in REPAIR state",
            ).model_dump(),
        )
    return updated


@app.get("/repair-queue")
async def repair_queue():
    items = await state_store.list_repair_queue()
    return {"count": len(items), "items": items}
