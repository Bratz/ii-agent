"""Auth boundary package — see tasks/bff-auth-boundary-spec.md (gap #1).

Phase P1 scaffold. Self-contained: nothing in the hot path imports this
yet, so adding the package is a zero-runtime-impact change. Wiring into
ws_server.py / office_chat.py is gated behind AUTH_LEGACY_FALLBACK and
delivered as reviewed diffs (C1/C2/C4), not applied implicitly.
"""

from .principal import (
    AuthError,
    CUSTOMER_DENYLIST,
    INTERNAL_JWT_AUD,
    Principal,
    legacy_operator,
    principal_from_ws,
    require_principal,
    verify_internal_jwt,
)

__all__ = [
    "AuthError",
    "CUSTOMER_DENYLIST",
    "INTERNAL_JWT_AUD",
    "Principal",
    "legacy_operator",
    "principal_from_ws",
    "require_principal",
    "verify_internal_jwt",
]
