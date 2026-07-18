"""Verified Principal — the single identity abstraction (BFF/auth spec §4, C9).

Replaces the spoofable client-supplied ``device_id`` (ws_server.py:394) as
the tenant key. A ``Principal`` is *derived server-side* from a verified
internal JWT minted by the BFF, or — during migration phases P1..P3 — from
the ``legacy_operator`` fallback so the existing operator UI keeps working
unchanged (AUTH_LEGACY_FALLBACK=true).

Design constraints honoured here:
  * Import-safe with **no hard dependency on PyJWT**. The module loads even
    if PyJWT is absent; ``verify_internal_jwt`` raises a clear ``AuthError``
    only when a real token is actually presented. The legacy fallback path
    needs no JWT at all.
  * No imports from the ws_server hot path → adding this file changes no
    runtime behaviour until it is explicitly wired (C1/C2/C4).
  * Token transport: Authorization: Bearer for REST; WS subprotocol or the
    ``Sec-WebSocket-Protocol`` header for /ws — **never** the query string
    (query strings leak into access logs).

Cross-refs: tasks/bff-auth-boundary-spec.md §4, §5 (C1/C2/C4/C9),
§7 (CUSTOMER_DENYLIST), §14 (memory scoping rides on ``Principal.id``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Literal, Optional

# ── Constants ────────────────────────────────────────────────────────────

INTERNAL_JWT_AUD = "ii-agent-internal"

# Tools a customer-channel agent must never reach (spec §7, gate at
# bridge.py:63 / C8). Kills the prompt-injection -> shell path.
CUSTOMER_DENYLIST: FrozenSet[str] = frozenset(
    {"bash", "spawn_subagent", "manage_subagents", "cron"}
)

# Scope catalogue (spec §1; open item §12.3 — finalise exact strings).
SCOPE_CONVERSE = "converse"
SCOPE_READ_SELF = "read:accounts:self"
SCOPE_WRITE_TXN_SELF = "write:txn:self"

# Operator gets a broad scope set during migration; customers are narrow.
_OPERATOR_SCOPES: FrozenSet[str] = frozenset({"operator:*"})

PrincipalKind = Literal["customer", "operator"]


def _legacy_fallback_enabled() -> bool:
    """P1..P3 only. Default ON during migration; flip OFF at P4 (spec §9)."""
    return os.getenv("AUTH_LEGACY_FALLBACK", "true").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


# ── Errors ───────────────────────────────────────────────────────────────


class AuthError(Exception):
    """Raised when a credential is missing, malformed, or fails validation.

    REST callers should map this to HTTP 401; the /ws gate should
    ``await websocket.close(code=1008)`` (policy violation) — see C1.
    """


# ── Principal ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Principal:
    """Server-derived identity. ``id`` is THE tenant key everywhere.

    Replaces every current use of a client-supplied ``device_id`` as a
    trust/tenant value. ``session_jti`` binds the principal to one session
    and is the seed for the per-principal session re-key (C5) and the
    per-customer memory scope (§14).
    """

    id: str
    kind: PrincipalKind
    channel: str  # "mobile" | "web-operator"
    scopes: FrozenSet[str]
    session_jti: str

    @property
    def is_customer(self) -> bool:
        return self.kind == "customer"

    @property
    def is_operator(self) -> bool:
        return self.kind == "operator"

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes or "operator:*" in self.scopes

    def may_call_tool(self, tool_name: str) -> bool:
        """Authz check for the bridge dispatcher gate (C8 / bridge.py:63)."""
        if self.is_customer and tool_name in CUSTOMER_DENYLIST:
            return False
        return True

    def session_seed(self, office_slug: str, agent_id: str) -> str:
        """Per-principal session key seed (C5).

        ``office_chat.py`` currently does
        ``sha256(f"{office_slug}:{agent_id}")`` — a constant shared by ALL
        callers. C5 replaces that with ``sha256(self.session_seed(...))``
        so each principal gets an isolated transcript AND the
        session-scoped pgvector memory tables become per-customer for free
        (spec §14.1). Operator ``id == old device_id`` keeps the hash
        stable, so operator transcripts/memories are not orphaned (AT6/AT13).
        """
        return f"{self.id}:{office_slug}:{agent_id}"


# ── Internal JWT verification ────────────────────────────────────────────


def verify_internal_jwt(token: str) -> Dict[str, Any]:
    """Verify the BFF-minted internal token. Raises ``AuthError`` on failure.

    Validates signature, ``aud == INTERNAL_JWT_AUD``, and ``exp``. The
    signing-key resolver is intentionally pluggable (open item §12.2:
    rotating asymmetric ``kid`` vs mTLS-pinned symmetric). Until the BFF
    exists (P2), this is only exercised by tests.
    """
    if not token:
        raise AuthError("empty internal token")
    try:
        import jwt  # PyJWT — optional dependency, imported lazily
        from jwt import InvalidTokenError
    except Exception as exc:  # pragma: no cover - env without PyJWT
        raise AuthError(
            "internal-token verification requires PyJWT (pip install pyjwt); "
            "not needed for the legacy-operator fallback path"
        ) from exc

    key = _resolve_signing_key(token)
    algorithms = os.getenv("INTERNAL_JWT_ALGS", "RS256,HS256").split(",")
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[a.strip() for a in algorithms if a.strip()],
            audience=INTERNAL_JWT_AUD,
            options={"require": ["exp", "sub", "jti"]},
        )
    except InvalidTokenError as exc:
        raise AuthError(f"invalid internal token: {exc}") from exc
    return claims


def _resolve_signing_key(token: str):
    """Resolve the verification key for ``token``.

    P2.a — if ``INTERNAL_JWT_JWKS_URL`` is set, parse the unverified
    header for ``kid`` and look up the public key via the JWKS
    resolver (kid-aware, TTL-cached). Otherwise fall back to the P1
    env-stub (``INTERNAL_JWT_KEY``) so existing dev/test paths keep
    working until the BFF JWKS is reachable.

    Kept isolated: swapping the resolver (e.g. to mTLS-pinned keys, or
    a different JWKS source) is a one-function change.
    """
    # P2.a JWKS path
    try:
        from .jwks import get_resolver
        resolver = get_resolver()
    except Exception:                  # pragma: no cover
        resolver = None
    if resolver is not None:
        try:
            import jwt  # PyJWT — same lazy import as verify_internal_jwt
        except Exception as exc:       # pragma: no cover
            raise AuthError(
                "internal-token verification requires PyJWT; "
                "pip install pyjwt[crypto]"
            ) from exc
        try:
            header = jwt.get_unverified_header(token)
        except Exception as exc:
            raise AuthError(f"internal token header parse failed: {exc}") from exc
        kid = header.get("kid")
        if not kid:
            raise AuthError("internal token missing kid")
        return resolver.get_key(kid)
    # P1 back-compat fallback
    return os.getenv("INTERNAL_JWT_KEY", "")


def _principal_from_claims(claims: Dict[str, Any]) -> Principal:
    kind = claims.get("principal", "customer")
    if kind not in ("customer", "operator"):
        raise AuthError(f"unknown principal kind: {kind!r}")
    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise AuthError("internal token missing sub")
    scopes = frozenset(str(s) for s in (claims.get("scopes") or []))
    return Principal(
        id=sub,
        kind=kind,  # type: ignore[arg-type]
        channel=str(claims.get("channel") or "mobile"),
        scopes=scopes,
        session_jti=str(claims.get("jti") or ""),
    )


# ── Legacy fallback (migration phases P1..P3) ────────────────────────────


def legacy_operator(device_id: Optional[str]) -> Principal:
    """Synthesize an operator Principal from the legacy client device_id.

    Keeps the existing Next.js operator UI working unchanged while the
    customer channel is built (spec §9 P1). ``id == device_id`` so the
    C5 session hash is identical to today's for operators (no orphaned
    transcripts/memories — AT6/AT13). Removed at P4.
    """
    did = (device_id or "").strip()
    return Principal(
        id=did,
        kind="operator",
        channel="web-operator",
        scopes=_OPERATOR_SCOPES,
        session_jti="legacy",
    )


# ── Credential extraction ────────────────────────────────────────────────


def _bearer_from_headers(headers: Any) -> Optional[str]:
    try:
        raw = headers.get("authorization") or headers.get("Authorization")
    except Exception:
        return None
    if not raw:
        return None
    parts = str(raw).split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


# ── Entry points: REST dependency + WS gate ──────────────────────────────


async def require_principal(request: Any) -> Principal:
    """FastAPI dependency (C4). Returns a verified Principal or raises.

    P1 behaviour: if no bearer token AND the legacy fallback is enabled,
    return a ``legacy_operator`` principal derived from the ``X-Device-Id``
    header (a non-authoritative hint during migration only). This makes the
    dependency *additive* in P1 — it never breaks the operator UI. The
    actual tenant key continues to flow through existing body params until
    C4 wiring lands; this dependency is the seam, not yet the enforcer.

    Caller maps ``AuthError`` -> HTTP 401.
    """
    token = _bearer_from_headers(getattr(request, "headers", {}))
    if token:
        return _principal_from_claims(verify_internal_jwt(token))
    if _legacy_fallback_enabled():
        try:
            dev = request.headers.get("x-device-id") or request.headers.get(
                "X-Device-Id"
            )
        except Exception:
            dev = None
        return legacy_operator(dev)
    raise AuthError("missing internal token and legacy fallback disabled")


def _ws_token(websocket: Any) -> Optional[str]:
    """Extract the internal token from a WS handshake (NOT the query string).

    Order: Authorization header (native clients / BFF) -> the
    ``Sec-WebSocket-Protocol`` value ``bearer.<token>`` convention.
    """
    tok = _bearer_from_headers(getattr(websocket, "headers", {}))
    if tok:
        return tok
    try:
        proto = websocket.headers.get("sec-websocket-protocol")
    except Exception:
        proto = None
    if proto:
        for part in str(proto).split(","):
            part = part.strip()
            if part.startswith("bearer."):
                return part[len("bearer.") :].strip() or None
    return None


def principal_from_ws(websocket: Any) -> Principal:
    """WS gate (C1). Resolve BEFORE ``websocket.accept()``.

    On failure the caller should ``await websocket.close(code=1008)``.
    P1: legacy fallback yields an operator principal so /ws keeps working.
    """
    token = _ws_token(websocket)
    if token:
        return _principal_from_claims(verify_internal_jwt(token))
    if _legacy_fallback_enabled():
        dev = None
        try:
            dev = websocket.headers.get("x-device-id")
        except Exception:
            dev = None
        return legacy_operator(dev)
    raise AuthError("missing internal token and legacy fallback disabled")


if __name__ == "__main__":  # tiny self-check (no test framework dependency)
    p = legacy_operator("dev-123")
    assert p.kind == "operator" and p.id == "dev-123"
    assert p.session_seed("compliance-team", "agentA") == (
        "dev-123:compliance-team:agentA"
    )
    assert p.may_call_tool("bash") is True  # operator may
    c = Principal("cust-9", "customer", "mobile", frozenset({SCOPE_CONVERSE}), "j1")
    assert c.may_call_tool("bash") is False  # customer denied (C8)
    assert c.has_scope(SCOPE_CONVERSE) and not c.has_scope(SCOPE_WRITE_TXN_SELF)
    print("principal.py self-check OK")
