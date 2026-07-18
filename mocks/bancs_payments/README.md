# Mock TCS BaNCS Payments

Lightweight FastAPI emulator for the BaNCS Payments REST surface. ISO
20022-flavoured JSON, deterministic state machine, programmable failures,
webhook emission. Designed for the Payment Processing Center MVP.

## Run

```bash
# from ii-agent root
pip install fastapi uvicorn aiosqlite httpx pydantic
uvicorn mocks.bancs_payments.app:app --port 9100 --reload
```

OpenAPI: <http://localhost:9100/docs>

State DB: `mocks/bancs_payments/state.db` (gitignored, delete to reset).

## State machine

```
RECEIVED -> VALIDATED -> SCREENED -> AUTHORIZED -> DISPATCHED -> SETTLED
                |             |            |
             REPAIR          HELD     CUTOFF_MISSED
                |
            (after fix) -> re-enter VALIDATED
```

Auto-progression every ~200ms (configurable in `state.DEFAULT_TICK_DELAY`).

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET  | `/health` | liveness |
| POST | `/payments` | submit pain.001-shaped payment |
| GET  | `/payments/{id}` | full record |
| GET  | `/payments/{id}/status` | state + history |
| POST | `/payments/{id}/repair` | submit a fix while in REPAIR |
| GET  | `/repair-queue` | list payments in REPAIR |
| POST | `/admin/inject/{id}/{condition}` | force `repair\|screening_hit\|ack_fail\|cutoff_miss` |
| POST | `/admin/webhooks` | register a callback URL |
| GET  | `/admin/webhooks` | list registered hooks |
| POST | `/admin/reset` | wipe DB |

## Sample flow

```bash
# 1) Submit
curl -s -X POST http://localhost:9100/payments \
  -H 'Content-Type: application/json' \
  -d '{
    "initiating_party": "ACME Corp",
    "instruction": {
      "amount": 1500.00,
      "currency": "USD",
      "requested_execution_date": "2026-04-29",
      "debtor": {"name":"ACME Corp","account":"US12345678901234","account_type":"OTHER"},
      "creditor": {"name":"Beta LLC","account":"US98765432101234","account_type":"OTHER"},
      "rail": "FEDNOW"
    }
  }'

# 2) Track
curl -s http://localhost:9100/payments/PMT-XXXX/status

# 3) Force a repair
curl -s -X POST http://localhost:9100/admin/inject/PMT-XXXX/repair

# 4) Submit repair fix
curl -s -X POST http://localhost:9100/payments/PMT-XXXX/repair \
  -H 'Content-Type: application/json' \
  -d '{"field_path":"instruction.creditor.account","new_value":"US98765432109999","reason":"corrected typo"}'
```

## Webhooks

Register a URL once; every state transition POSTs:

```json
{
  "event": "payment.state_changed",
  "payment_id": "PMT-...",
  "state": "VALIDATED",
  "history": [...last 3 transitions...]
}
```

```bash
curl -s -X POST http://localhost:9100/admin/webhooks \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://localhost:9001/api/internal/bancs/webhook","events":[]}'
```

Empty `events` = subscribe to all transitions.

## Out of scope (intentional)

- No real ISO 20022 XML
- No real sanctions / AML logic (`screening_hit` is just a state)
- No real GL postings (would be a follow-on `ledger_event` log)
- Single rail (FedNow); add SEPA/SWIFT later if MVP holds

## Wiring into ii-agent

Set `BANCS_PAYMENTS_BASE_URL=http://localhost:9100` in the MCP server
config; the existing `invoke_api_endpoint` tool flows through
`mcp_client_wrapper.execute_tool`, which already does MCP-spec `isError`
detection on responses.
