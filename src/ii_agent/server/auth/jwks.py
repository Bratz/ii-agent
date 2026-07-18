"""BFF P2.a — JWKS resolver for internal-JWT verification.

Fetches the BFF's public signing keys via JWKS, caches by `kid`, refreshes
on TTL or on a kid miss (in case of rotation). Pluggable; isolated from
the rest of the auth flow so the resolver swap (e.g. to mTLS-pinned keys)
touches no other code (spec §5.1, D3).

Thread-safe (FastAPI may concurrently verify many requests). Defensive:
network failure raises ``AuthError`` from the caller's perspective.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

from .principal import AuthError

logger = logging.getLogger(__name__)

_DEFAULT_TTL_SECONDS = 600    # 10 min — JWKS cache lifetime
_DEFAULT_HTTP_TIMEOUT = 3.0   # per JWKS fetch


class JwksResolver:
    """Lazy, TTL-cached JWKS resolver. One instance per JWKS URL."""

    def __init__(
        self,
        jwks_url: str,
        ttl_seconds: int = _DEFAULT_TTL_SECONDS,
        http_timeout: float = _DEFAULT_HTTP_TIMEOUT,
    ) -> None:
        if not jwks_url:
            raise ValueError("jwks_url is required")
        self._url = jwks_url
        self._ttl = ttl_seconds
        self._http_timeout = http_timeout
        self._cache: Dict[str, Any] = {}   # kid -> key obj (PyJWT-ready)
        self._fetched_at: float = 0.0
        self._lock = threading.Lock()

    def get_key(self, kid: str) -> Any:
        """Return the PyJWT-compatible key for ``kid``. Refresh on miss
        or TTL expiry. Raises ``AuthError`` if unknown after refresh.
        """
        if not kid:
            raise AuthError("internal token missing kid")
        # Fast path: cache hit + TTL valid.
        if kid in self._cache and (time.time() - self._fetched_at) < self._ttl:
            return self._cache[kid]
        # Refresh (lock-serialised; multiple threads coalesce).
        with self._lock:
            if kid in self._cache and (time.time() - self._fetched_at) < self._ttl:
                return self._cache[kid]   # another thread won the race
            self._refresh_locked()
        if kid not in self._cache:
            raise AuthError(f"unknown kid: {kid}")
        return self._cache[kid]

    def _refresh_locked(self) -> None:
        """One network call; replace cache atomically. Raises AuthError
        on network/parse failure (caller surfaces it to the dependency).
        """
        try:
            req = urllib.request.Request(self._url, headers={"accept": "application/json"})
            with urllib.request.urlopen(req, timeout=self._http_timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            logger.warning("JWKS fetch failed (%s): %s", self._url, exc)
            raise AuthError(f"JWKS fetch failed: {exc}") from exc

        keys = (doc or {}).get("keys") or []
        new_cache: Dict[str, Any] = {}
        # Late import keeps the module load-safe in environments without
        # PyJWT (P1 legacy fallback paths never call into here).
        try:
            from jwt.algorithms import RSAAlgorithm  # type: ignore
        except Exception as exc:   # pragma: no cover
            raise AuthError(
                "JWKS verification requires PyJWT; "
                "pip install pyjwt[crypto]"
            ) from exc

        for jwk in keys:
            kid = jwk.get("kid")
            if not kid:
                continue
            try:
                # RSAAlgorithm.from_jwk wants a JSON string.
                key_obj = RSAAlgorithm.from_jwk(json.dumps(jwk))
                new_cache[kid] = key_obj
            except Exception as exc:
                logger.warning("skipping malformed JWK (kid=%s): %s", kid, exc)
                continue

        self._cache = new_cache
        self._fetched_at = time.time()
        logger.info(
            "JWKS refreshed: %d keys (kids=%s) from %s",
            len(new_cache), sorted(new_cache.keys()), self._url,
        )


# ── Module-level singleton, lazy-bound to INTERNAL_JWT_JWKS_URL ───────

_RESOLVER: Optional[JwksResolver] = None
_RESOLVER_LOCK = threading.Lock()


def get_resolver() -> Optional[JwksResolver]:
    """Return the configured resolver, or ``None`` if no JWKS URL is set
    (P1 stub mode — preserves back-compat). Cheap and thread-safe.
    """
    global _RESOLVER
    if _RESOLVER is not None:
        return _RESOLVER
    url = os.getenv("INTERNAL_JWT_JWKS_URL", "").strip()
    if not url:
        return None
    with _RESOLVER_LOCK:
        if _RESOLVER is None:
            ttl = int(os.getenv("INTERNAL_JWT_JWKS_TTL", str(_DEFAULT_TTL_SECONDS)))
            _RESOLVER = JwksResolver(url, ttl_seconds=ttl)
            logger.info("JWKS resolver initialised: url=%s ttl=%ds", url, ttl)
    return _RESOLVER
