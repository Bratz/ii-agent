"""Pydantic models for the BaNCS Payments mock.

ISO 20022-flavoured JSON subset. NOT a full pain.001/pacs.008 schema --
just enough fields for end-to-end agent flows on FedNow-like rails.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional, List, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


# ---- State machine ---------------------------------------------------------

class PaymentState(str, Enum):
    RECEIVED = "RECEIVED"
    VALIDATED = "VALIDATED"
    SCREENED = "SCREENED"
    AUTHORIZED = "AUTHORIZED"
    DISPATCHED = "DISPATCHED"
    SETTLED = "SETTLED"
    REPAIR = "REPAIR"
    HELD = "HELD"               # screening hit
    CUTOFF_MISSED = "CUTOFF_MISSED"
    REJECTED = "REJECTED"


# Linear happy path; branches handled by inject endpoint.
HAPPY_PATH: List[PaymentState] = [
    PaymentState.RECEIVED,
    PaymentState.VALIDATED,
    PaymentState.SCREENED,
    PaymentState.AUTHORIZED,
    PaymentState.DISPATCHED,
    PaymentState.SETTLED,
]


class InjectCondition(str, Enum):
    REPAIR = "repair"
    SCREENING_HIT = "screening_hit"
    ACK_FAIL = "ack_fail"
    CUTOFF_MISS = "cutoff_miss"


# ---- Party / account sub-objects ------------------------------------------

class PartyIdentification(BaseModel):
    name: str
    bic: Optional[str] = None
    account: str
    account_type: Literal["IBAN", "BBAN", "OTHER"] = "IBAN"


# ---- Payment payload (pain.001-shaped subset) ------------------------------

class PaymentInstruction(BaseModel):
    end_to_end_id: str = Field(default_factory=lambda: f"E2E-{uuid4().hex[:12].upper()}")
    instruction_id: str = Field(default_factory=lambda: f"INSTR-{uuid4().hex[:10].upper()}")
    amount: float
    currency: str = "USD"
    requested_execution_date: str  # YYYY-MM-DD
    debtor: PartyIdentification
    creditor: PartyIdentification
    remittance_info: Optional[str] = None
    rail: Literal["FEDNOW", "SEPA_SCT", "SWIFT", "RTP"] = "FEDNOW"
    charge_bearer: Literal["DEBT", "CRED", "SHAR", "SLEV"] = "SLEV"


class PaymentSubmission(BaseModel):
    """Inbound: pain.001-shaped customer credit transfer initiation."""
    message_id: str = Field(default_factory=lambda: f"MSG-{uuid4().hex[:10].upper()}")
    creation_datetime: datetime = Field(default_factory=datetime.utcnow)
    initiating_party: str
    instruction: PaymentInstruction
    idempotency_key: Optional[str] = None


# ---- Records returned by the API ------------------------------------------

class StateTransition(BaseModel):
    state: PaymentState
    at: datetime
    reason: Optional[str] = None


class PaymentRecord(BaseModel):
    payment_id: str
    state: PaymentState
    submission: PaymentSubmission
    history: List[StateTransition]
    repair_reason: Optional[str] = None
    screening_reason: Optional[str] = None


class PaymentSubmitResponse(BaseModel):
    payment_id: str
    state: PaymentState
    received_at: datetime


class PaymentStatusResponse(BaseModel):
    payment_id: str
    state: PaymentState
    history: List[StateTransition]


class RepairSubmission(BaseModel):
    """Inbound: a fix to a payment sitting in REPAIR state."""
    field_path: str        # e.g. "instruction.creditor.account"
    new_value: str
    reason: str


class WebhookRegistration(BaseModel):
    url: str
    events: List[PaymentState] = []   # empty = all transitions


# ---- Error envelope (matches MCP isError handling on caller side) ---------

class ErrorResponse(BaseModel):
    error: bool = True
    code: str
    message: str
    detail: Optional[dict] = None
