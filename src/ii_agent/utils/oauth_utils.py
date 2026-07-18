import os
import json
import httpx
import jwt
import asyncio
import logging
from pathlib import Path
from typing import Optional, Dict, Any, Callable
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

# Transient HTTP status codes worth retrying
_RETRYABLE_STATUS = {502, 503, 504}
_MAX_RETRIES = 3
_RETRY_BACKOFF_BASE = 1.5  # seconds — 1.5, 3, 6


class OAuthTokenManager:
    """Manages OAuth tokens for II-Agent with resilient refresh."""

    def __init__(
        self,
        token_endpoint: str,
        client_id: str,
        client_secret: Optional[str] = None,
        refresh_token: Optional[str] = None,
        token_cache_path: Optional[Path] = None,
        on_reauth_needed: Optional[Callable[[], None]] = None,
    ):
        self.token_endpoint = token_endpoint
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self._access_token = None
        self._token_expires = None
        self._token_cache_path = token_cache_path
        self._on_reauth_needed = on_reauth_needed

        # Load cached refresh token (may be newer than .env)
        self._load_cached_token()

    # ── Public API ──────────────────────────────────────────────

    async def get_valid_token(self) -> Optional[str]:
        """Get a valid access token, refreshing if necessary."""
        # Check if we have a valid, non-expired token
        if self._access_token and self._token_expires:
            if datetime.now() < (self._token_expires - timedelta(seconds=30)):
                return self._access_token

        # Try refresh_token grant first
        if self.refresh_token:
            token = await self._try_refresh()
            if token:
                return token

        # Fallback: client_credentials grant (service-account, no user session)
        if self.client_secret:
            token = await self._try_client_credentials()
            if token:
                return token

        # All grant types exhausted — notify frontend
        logger.error("All token grant methods exhausted. User must re-authenticate.")
        if self._on_reauth_needed:
            try:
                self._on_reauth_needed()
            except Exception:
                pass
        return None

    async def refresh_access_token(self):
        """Refresh the access token using refresh token (with retries)."""
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
        }
        if self.client_secret:
            data["client_secret"] = self.client_secret

        token_data = await self._token_request(data)

        self._access_token = token_data["access_token"]
        expires_in = token_data.get("expires_in", 3600)
        self._token_expires = datetime.now() + timedelta(seconds=expires_in)

        # Rotate refresh token if Keycloak issued a new one
        if "refresh_token" in token_data and token_data["refresh_token"] != self.refresh_token:
            self.refresh_token = token_data["refresh_token"]
            self._persist_cached_token()
            logger.info("Refresh token rotated and persisted")

        logger.info("Access token refreshed, expires at %s", self._token_expires)

    # ── Private helpers ─────────────────────────────────────────

    async def _try_refresh(self) -> Optional[str]:
        """Attempt refresh_token grant with retry. Returns token or None."""
        try:
            await self.refresh_access_token()
            return self._access_token
        except Exception as e:
            err = str(e).lower()
            if "invalid_grant" in err:
                logger.error("Refresh token expired (invalid_grant). Falling back...")
                self.refresh_token = None  # Don't retry a dead refresh token
            else:
                logger.error("Refresh failed: %s", e)
            return None

    async def _try_client_credentials(self) -> Optional[str]:
        """Attempt client_credentials grant (service account fallback)."""
        logger.info("Attempting client_credentials grant as fallback...")
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        try:
            token_data = await self._token_request(data)
            self._access_token = token_data["access_token"]
            expires_in = token_data.get("expires_in", 3600)
            self._token_expires = datetime.now() + timedelta(seconds=expires_in)
            logger.info("client_credentials token obtained, expires at %s", self._token_expires)
            return self._access_token
        except Exception as e:
            logger.error("client_credentials grant failed: %s", e)
            return None

    async def _token_request(self, data: dict) -> dict:
        """POST to token endpoint with exponential-backoff retry for transient errors."""
        last_exc = None
        for attempt in range(_MAX_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    response = await client.post(self.token_endpoint, data=data)
                    response.raise_for_status()
                    return response.json()
            except httpx.HTTPStatusError as e:
                status = e.response.status_code if e.response else 0
                error_detail = e.response.text if e.response else "No details"
                if status in _RETRYABLE_STATUS and attempt < _MAX_RETRIES - 1:
                    wait = _RETRY_BACKOFF_BASE * (2 ** attempt)
                    logger.warning(
                        "Token request got %d, retrying in %.1fs (attempt %d/%d)",
                        status, wait, attempt + 1, _MAX_RETRIES,
                    )
                    await asyncio.sleep(wait)
                    last_exc = e
                    continue
                raise Exception(f"Failed to refresh token: {status} - {error_detail}")
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout) as e:
                if attempt < _MAX_RETRIES - 1:
                    wait = _RETRY_BACKOFF_BASE * (2 ** attempt)
                    logger.warning(
                        "Token request connection error, retrying in %.1fs (attempt %d/%d): %s",
                        wait, attempt + 1, _MAX_RETRIES, e,
                    )
                    await asyncio.sleep(wait)
                    last_exc = e
                    continue
                raise Exception(f"Token endpoint unreachable after {_MAX_RETRIES} attempts: {e}")
        raise last_exc or Exception("Token request failed after retries")

    # ── Token cache (persist rotated refresh tokens across restarts) ──

    def _load_cached_token(self):
        """Load cached refresh token from disk if newer than the one from .env."""
        if not self._token_cache_path:
            return
        try:
            if self._token_cache_path.exists():
                cache = json.loads(self._token_cache_path.read_text(encoding="utf-8"))
                cached_rt = cache.get("refresh_token")
                if cached_rt and cached_rt != self.refresh_token:
                    logger.info("Loaded newer refresh token from cache: %s", self._token_cache_path)
                    self.refresh_token = cached_rt
        except Exception as e:
            logger.warning("Failed to load token cache: %s", e)

    def _persist_cached_token(self):
        """Write the current refresh token to a cache file for restart resilience."""
        if not self._token_cache_path:
            return
        try:
            self._token_cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache = {
                "refresh_token": self.refresh_token,
                "updated_at": datetime.now().isoformat(),
            }
            self._token_cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
            logger.debug("Refresh token persisted to %s", self._token_cache_path)
        except Exception as e:
            logger.warning("Failed to persist token cache: %s", e)

    # ── Factory ─────────────────────────────────────────────────

    @staticmethod
    def from_env(
        on_reauth_needed: Optional[Callable[[], None]] = None,
    ) -> Optional['OAuthTokenManager']:
        """Create token manager from environment variables."""
        if os.getenv("ENABLE_OAUTH", "false").lower() != "true":
            return None

        keycloak_url = os.getenv("KEYCLOAK_URL", "http://localhost:8080")
        realm = os.getenv("KEYCLOAK_REALM", "banking-mcp")
        token_endpoint = f"{keycloak_url}/realms/{realm}/protocol/openid-connect/token"

        refresh_token = os.getenv("OAUTH_REFRESH_TOKEN")
        if not refresh_token:
            logger.warning("OAUTH_REFRESH_TOKEN not found in environment")

        # Token cache file lives alongside .env
        cache_path = Path(os.getenv("TOKEN_CACHE_PATH", ".oauth_token_cache.json"))

        return OAuthTokenManager(
            token_endpoint=token_endpoint,
            client_id=os.getenv("OAUTH_CLIENT_ID", "banking-mcp-client-template"),
            client_secret=os.getenv("OAUTH_CLIENT_SECRET"),
            refresh_token=refresh_token,
            token_cache_path=cache_path,
            on_reauth_needed=on_reauth_needed,
        )
