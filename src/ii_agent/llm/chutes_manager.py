"""
ChutesManager — live hot-chute discovery and model lifecycle management.

On startup it queries the Chutes public catalogue, identifies chutes that
currently have active (hot) instances, ranks them by reasoning capability
and model size, and exposes the ordered model list + chute_id map to both
the LLM client (for inference routing) and the warmup/keep-alive loop.

Falls back gracefully to the static ModelRegistry if the API is unreachable.
"""

import asyncio
import logging
import os
import re
from typing import Optional

import httpx

# User-deployed "Affine" personal chutes have a long random hash suffix like
# "-5EX7K9QGchgVd...". Skip them so they don't pollute the hot-model list.
_AFFINE_HASH_RE = re.compile(r"-5[A-Za-z0-9]{28,}")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Scoring matrix — keywords that identify "reasoning extra-large" models.
# Each entry is (keyword, score). Matched case-insensitively against the
# full model name/slug returned by the Chutes API.
# ---------------------------------------------------------------------------
_REASONING_XL_SCORES: list[tuple[str, int]] = [
    # Tier 1 — explicit reasoning / thinking, very large
    ("DeepSeek-R1-0528",        100),
    ("DeepSeek-R1",              90),   # NOTE: also matches Distill variants — see _is_distill()
    ("Qwen3.5-397B",             95),   # 397B MoE — larger than Qwen3-235B
    ("Qwen3-235B",               88),
    ("R1T2-Chimera",             87),   # tngtech hybrid reasoning chimera
    ("Thinking-2507",            85),   # Qwen3-235B-A22B-Thinking suffix
    ("Kimi-K2",                  80),
    ("QwQ",                      75),
    # Tier 2 — extra-large general models (671B MoE, 405B, etc.)
    ("DeepSeek-V3.2",            72),   # newest V3 generation
    ("DeepSeek-V3-0324",         70),
    ("DeepSeek-V3.1",            67),
    ("DeepSeek-V3",              65),
    ("Hermes-4-405B",            63),   # NousResearch 405B
    ("GLM-5",                    62),   # ZhipuAI GLM-5 series
    ("Llama-4-Maverick",         62),
    ("Llama-4-Scout",            58),
    ("GLM-4.7",                  57),
    ("Qwen3-Next",               55),   # upcoming Qwen3 generation
    ("Qwen3-72B",                50),
    ("MiniMax-M2",               48),
    ("Qwen3-32B",                40),
]

# Minimum instance count to be considered "hot" (used when API lacks `hot` field)
_MIN_INSTANCES = 1

# Models containing these substrings are distilled/compressed variants.
# They are deprioritised by halving their raw score.
_DISTILL_MARKERS = ("-distill-", "-distill_", "distill-llama", "distill-qwen")


def _is_distill(name: str) -> bool:
    nl = name.lower()
    return any(m in nl for m in _DISTILL_MARKERS)


class ChutesManager:
    """
    Discovers live hot chutes at startup and provides ordered model lists
    and chute_ids for use throughout the application.
    """

    CHUTES_API_BASE = "https://api.chutes.ai"

    def __init__(self, api_key: str):
        self._api_key = api_key
        self._headers = {"Authorization": f"Bearer {api_key}"}
        # slug → chute_id  (populated after discover())
        self._chute_id_map: dict[str, str] = {}
        # Ordered list of hot model slugs — best reasoning XL model first
        self._hot_models: list[str] = []
        self._keep_alive_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    async def discover(self) -> list[str]:
        """
        Query the Chutes API for public chutes that currently have active
        instances.  Filter and rank by reasoning / extra-large capability.

        Returns the ordered list of hot model slugs (primary first).
        Falls back to static registry if the API call fails.
        """
        try:
            raw_chutes = await self._fetch_public_chutes()
        except Exception as exc:
            logger.warning(f"[ChutesManager] API discovery failed: {exc} — falling back to static registry")
            return self._fallback_to_static_registry()

        candidates: list[dict] = []
        for chute in raw_chutes:
            chute_id = chute.get("chute_id") or chute.get("id") or ""
            # name can appear under different keys depending on API version
            name: str = (
                chute.get("name")
                or chute.get("slug")
                or chute.get("username", "")
            )

            # Skip user-deployed Affine personal chutes (random hash suffix)
            if _AFFINE_HASH_RE.search(name):
                continue

            # ---------- hotness check ----------
            # Prefer the API's own `hot` boolean field; fall back to instance count
            is_hot: bool = chute.get("hot") is True
            if not is_hot:
                instances = chute.get("instances") or chute.get("instance_count") or []
                if isinstance(instances, list):
                    instance_count = len(instances)
                elif isinstance(instances, int):
                    instance_count = instances
                else:
                    instance_count = 0
                is_hot = instance_count >= _MIN_INSTANCES
            else:
                instances = chute.get("instances") or []
                instance_count = len(instances) if isinstance(instances, list) else (
                    instances if isinstance(instances, int) else 1
                )

            if not is_hot:
                continue  # cold — skip

            # ---------- reasoning / size score ----------
            score = self._score_model(name)
            if score == 0:
                continue  # not a reasoning XL candidate

            candidates.append({
                "chute_id": chute_id,
                "name": name,
                "score": score,
                "instances": instance_count,
            })
            logger.debug(
                f"[ChutesManager] Hot candidate: {name!r} "
                f"(id={chute_id}, instances={instance_count}, score={score})"
            )

        # Sort by score descending, break ties by instance count (more = warmer)
        candidates.sort(key=lambda c: (c["score"], c["instances"]), reverse=True)

        self._hot_models = []
        self._chute_id_map = {}
        for c in candidates:
            self._hot_models.append(c["name"])
            if c["chute_id"]:
                self._chute_id_map[c["name"]] = c["chute_id"]

        if self._hot_models:
            logger.info(
                f"[ChutesManager] Discovered {len(self._hot_models)} hot reasoning-XL chutes: "
                f"{self._hot_models}"
            )
        else:
            logger.warning(
                "[ChutesManager] No hot reasoning-XL chutes found — falling back to static registry"
            )
            return self._fallback_to_static_registry()

        return self._hot_models

    async def _fetch_public_chutes(self) -> list[dict]:
        """Fetch all public chutes from the Chutes API (paginated)."""
        all_chutes: list[dict] = []
        params = {"include_public": "true", "limit": 200, "offset": 0}

        async with httpx.AsyncClient(timeout=20.0) as client:
            while True:
                resp = await client.get(
                    f"{self.CHUTES_API_BASE}/chutes/",
                    headers=self._headers,
                    params=params,
                )
                if resp.status_code != 200:
                    logger.warning(
                        f"[ChutesManager] GET /chutes returned {resp.status_code}: "
                        f"{resp.text[:200]}"
                    )
                    break

                data = resp.json()
                # API may return a list or a paginated object
                if isinstance(data, list):
                    all_chutes.extend(data)
                    break  # no pagination in list mode
                else:
                    items = data.get("items") or data.get("chutes") or data.get("results") or []
                    all_chutes.extend(items)
                    # Stop if we got fewer than the page size
                    if len(items) < params["limit"]:
                        break
                    params["offset"] += params["limit"]

        logger.info(f"[ChutesManager] Fetched {len(all_chutes)} public chutes from API")
        return all_chutes

    @staticmethod
    def _score_model(name: str) -> int:
        """Return the highest matching score from the scoring matrix, or 0.
        Distilled/compressed variants have their score halved."""
        name_lower = name.lower()
        for keyword, score in _REASONING_XL_SCORES:
            if keyword.lower() in name_lower:
                return score // 2 if _is_distill(name) else score
        return 0

    def _fallback_to_static_registry(self) -> list[str]:
        """Return reasoning models from the static ModelRegistry as fallback."""
        try:
            from src.ii_agent.llm.model_registry import ChutesModelRegistry, ModelCapability
            reasoning_models = [
                info.model_id
                for info in ChutesModelRegistry.AVAILABLE_MODELS.values()
                if ModelCapability.REASONING in info.capabilities
            ]
            # Also add large models without the reasoning tag but with high usage
            large_models = [
                info.model_id
                for info in ChutesModelRegistry.AVAILABLE_MODELS.values()
                if info.pricing_per_m and info.pricing_per_m >= 0.27
                and info.model_id not in reasoning_models
            ]
            fallback = reasoning_models + large_models
            if fallback:
                self._hot_models = fallback
                logger.info(f"[ChutesManager] Static fallback: {fallback}")
            return fallback
        except Exception as exc:
            logger.error(f"[ChutesManager] Static registry fallback failed: {exc}")
            return []

    # ------------------------------------------------------------------
    # Public accessors (used by ChutesOpenAIClient + main.py)
    # ------------------------------------------------------------------

    def get_primary_model(self) -> Optional[str]:
        """Best available hot reasoning-XL model slug."""
        return self._hot_models[0] if self._hot_models else None

    def get_fallback_models(self) -> list[str]:
        """All hot models except the primary, in ranked order."""
        return list(self._hot_models[1:])

    def get_all_models(self) -> list[str]:
        """Ordered list of all discovered hot models (primary first)."""
        return list(self._hot_models)

    def get_chute_id(self, model_slug: str) -> Optional[str]:
        """
        Returns the resolved chute_id UUID for a model slug, or None if unknown.
        The UUID can be passed directly to the Chutes API for faster routing.
        """
        return self._chute_id_map.get(model_slug)

    def resolve(self, model_slug: str) -> str:
        """
        Returns the chute_id for a slug if known, otherwise returns the slug
        unchanged. Safe to call even if discovery hasn't run yet.
        """
        return self._chute_id_map.get(model_slug, model_slug)

    # ------------------------------------------------------------------
    # Warmup & keep-alive
    # ------------------------------------------------------------------

    async def warmup(self, model_slug: str) -> None:
        """Trigger a warmup ping for a model by slug or resolved chute_id."""
        chute_ref = self.resolve(model_slug)
        url = f"{self.CHUTES_API_BASE}/chutes/warmup/{chute_ref}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(url, headers=self._headers)
            logger.info(f"[ChutesManager] Warmup {model_slug!r}: HTTP {r.status_code}")
        except Exception as exc:
            logger.warning(f"[ChutesManager] Warmup non-fatal ({model_slug!r}): {exc}")

    async def warmup_all(self) -> None:
        """Warm up all discovered hot models concurrently."""
        if not self._hot_models:
            return
        await asyncio.gather(
            *(self.warmup(m) for m in self._hot_models),
            return_exceptions=True,
        )

    async def start_keep_alive(self, interval_seconds: int = 480) -> asyncio.Task:
        """
        Start a background loop that re-pings all hot models every
        *interval_seconds* (default 8 min) to prevent cold-start.
        """
        async def _loop() -> None:
            while True:
                await asyncio.sleep(interval_seconds)
                await self.warmup_all()

        self._keep_alive_task = asyncio.create_task(_loop())
        logger.info(
            f"[ChutesManager] Keep-alive started "
            f"({len(self._hot_models)} models, interval={interval_seconds}s)"
        )
        return self._keep_alive_task

    def cancel_keep_alive(self) -> None:
        if self._keep_alive_task and not self._keep_alive_task.done():
            self._keep_alive_task.cancel()


# ---------------------------------------------------------------------------
# Module-level singleton — shared by main.py, ws_server.py, and anywhere else
# ---------------------------------------------------------------------------
_manager_instance: Optional[ChutesManager] = None


def get_chutes_manager() -> Optional[ChutesManager]:
    """Return the global ChutesManager singleton (None if not initialised yet)."""
    return _manager_instance


async def initialise_chutes_manager(api_key: str) -> ChutesManager:
    """
    Create (or return existing) singleton and run discovery.
    Models are already hot by definition (filtered by hot=True); Chutes manages
    instance scaling from demand so no warmup or keep-alive is needed.
    Call once during application startup.
    """
    global _manager_instance
    if _manager_instance is not None:
        return _manager_instance

    mgr = ChutesManager(api_key=api_key)
    await mgr.discover()
    _manager_instance = mgr
    return mgr
