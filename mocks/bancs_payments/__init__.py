"""Mock TCS BaNCS Payments backend.

Lightweight FastAPI emulator for the BaNCS Payments REST surface.
ISO 20022-flavoured JSON, deterministic state machine, programmable failures.

Run:
    uvicorn mocks.bancs_payments.app:app --port 9100 --reload
"""

__version__ = "0.1.0"
