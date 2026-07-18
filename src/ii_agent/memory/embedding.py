"""Embedding providers — ported from OpenClaw's multi-provider architecture.

OpenClaw supports 6 providers (OpenAI, Gemini, Voyage, Mistral, Ollama, LLaMA).
We implement OpenAI + Ollama as the initial two, matching the providers already
available in ii-agent's LLM client layer.

Interface matches OpenClaw's embedding provider contract:
  embed(text) -> List[float]
  embed_batch(texts) -> List[List[float]]
  dimension -> int
"""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from typing import List, Optional

# Optional dependencies — module-level try/except enables unittest.mock.patch().
# Both packages are in pyproject.toml but we degrade gracefully if missing.
try:
    from openai import OpenAI
except ImportError:
    OpenAI = None  # type: ignore[misc,assignment]

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# Default: matches pg_models.py EMBEDDING_DIM — standardised to 1536d
# (voyage-4-large native, text-embedding-3-small via `dimensions` param)
DEFAULT_EMBEDDING_DIM = 1536

# Safety cap for text input — prevents sending multi-MB payloads to APIs
_MAX_TEXT_CHARS = 32_000


class EmbeddingProvider(ABC):
    """Abstract embedding provider interface.

    Matches OpenClaw's provider contract from src/memory/embedding-providers/.
    All providers must return vectors of the configured dimension.

    Subclass and implement ``embed()``, ``embed_batch()``, and ``dimension``
    to add new providers (e.g., Gemini, Voyage, Mistral).
    """

    @abstractmethod
    def embed(self, text: str) -> List[float]:
        """Embed a single text string into a vector.

        Args:
            text: Input text to embed. Long texts may be truncated.

        Returns:
            A list of floats with length == self.dimension.
        """
        ...

    @abstractmethod
    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple texts into vectors.

        Args:
            texts: List of input texts.

        Returns:
            List of embedding vectors, one per input text.
        """
        ...

    @property
    @abstractmethod
    def dimension(self) -> int:
        """The dimensionality of the embedding vectors returned by this provider."""
        ...


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI embedding provider using text-embedding-3-small.

    Ported from OpenClaw's src/memory/embedding-providers/openai.ts.

    Uses the ``openai`` package (already a dependency: openai>=1.68.2).
    API key sourced from ``OPENAI_API_KEY`` env var (same pattern as
    ``OpenAIDirectClient`` in src/ii_agent/llm/openai.py).

    Default model: ``text-embedding-3-small`` with ``dimensions=1536``
    (the model's native output size) to match ``EMBEDDING_DIM`` in pg_models.py.
    """

    def __init__(
        self,
        model: str = "text-embedding-3-small",
        dimensions: int = DEFAULT_EMBEDDING_DIM,
        api_key: Optional[str] = None,
    ):
        self._model = model
        self._dimensions = dimensions
        self._api_key = api_key or os.getenv("OPENAI_API_KEY")

        if not self._api_key:
            raise ValueError(
                "OpenAI API key required. Set OPENAI_API_KEY env var "
                "or pass api_key= explicitly."
            )

        if OpenAI is None:
            raise ImportError(
                "openai package required for OpenAIEmbeddingProvider. "
                "Install with: pip install openai"
            )

        self._client = OpenAI(api_key=self._api_key)
        logger.debug(
            "OpenAIEmbeddingProvider initialized: model=%s, dim=%d",
            self._model,
            self._dimensions,
        )

    @property
    def dimension(self) -> int:
        return self._dimensions

    def embed(self, text: str) -> List[float]:
        """Embed a single text using OpenAI Embeddings API."""
        text = text[:_MAX_TEXT_CHARS].strip()
        if not text:
            return [0.0] * self._dimensions

        resp = self._client.embeddings.create(
            input=[text],
            model=self._model,
            dimensions=self._dimensions,
        )
        return resp.data[0].embedding

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple texts in a single OpenAI API call."""
        if not texts:
            return []

        # Truncate each text; replace empty strings with a space (API requires non-empty)
        cleaned = [t[:_MAX_TEXT_CHARS].strip() or " " for t in texts]

        resp = self._client.embeddings.create(
            input=cleaned,
            model=self._model,
            dimensions=self._dimensions,
        )
        # OpenAI returns embeddings in the same order as input
        return [item.embedding for item in resp.data]


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Ollama local embedding provider using nomic-embed-text.

    Ported from OpenClaw's src/memory/embedding-providers/ollama.ts.

    Uses Ollama's ``/api/embeddings`` endpoint (NOT ``/api/chat``).
    Default model matches ``OllamaConfig.models[ModelType.EMBEDDING]``
    in src/ii_agent/llm/ollama.py: ``"nomic-embed-text:latest"``.

    Ollama runs locally — no API key needed, no cost.
    """

    def __init__(
        self,
        model: str = "nomic-embed-text:latest",
        dimensions: int = DEFAULT_EMBEDDING_DIM,
        base_url: str = "http://localhost:11434",
    ):
        self._model = model
        self._dimensions = dimensions
        self._base_url = base_url.rstrip("/")

        if httpx is None:
            raise ImportError(
                "httpx package required for OllamaEmbeddingProvider. "
                "Install with: pip install httpx"
            )

        self._client = httpx.Client(timeout=60)
        logger.debug(
            "OllamaEmbeddingProvider initialized: model=%s, dim=%d, url=%s",
            self._model,
            self._dimensions,
            self._base_url,
        )

    @property
    def dimension(self) -> int:
        return self._dimensions

    def embed(self, text: str) -> List[float]:
        """Embed a single text using Ollama's /api/embeddings endpoint."""
        text = text[:_MAX_TEXT_CHARS].strip()
        if not text:
            return [0.0] * self._dimensions

        resp = self._client.post(
            f"{self._base_url}/api/embeddings",
            json={"model": self._model, "prompt": text},
        )
        resp.raise_for_status()
        embedding = resp.json()["embedding"]

        # Truncate or pad to match expected dimension
        # (nomic-embed-text outputs 768 dims; truncate or pad to target)
        if len(embedding) > self._dimensions:
            embedding = embedding[: self._dimensions]
        elif len(embedding) < self._dimensions:
            embedding += [0.0] * (self._dimensions - len(embedding))

        return embedding

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple texts (Ollama has no batch endpoint — sequential calls)."""
        return [self.embed(t) for t in texts]


class VoyageEmbeddingProvider(EmbeddingProvider):
    """Voyage AI embedding provider (OpenClaw pattern).

    Uses Voyage AI's embedding API with retry logic and L2 normalization.
    Default model: voyage-4-large (1536d native output).

    API: POST https://api.voyageai.com/v1/embeddings
    Docs: https://docs.voyageai.com/docs/embeddings
    """

    VOYAGE_BASE_URL = "https://api.voyageai.com/v1"

    def __init__(
        self,
        model: str = "voyage-4-large",
        dimensions: int = DEFAULT_EMBEDDING_DIM,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        max_retries: int = 3,
    ):
        self._model = model
        self._dimensions = dimensions
        self._api_key = api_key or os.getenv("VOYAGE_API_KEY")
        self._base_url = (base_url or self.VOYAGE_BASE_URL).rstrip("/")
        self._max_retries = max_retries

        if not self._api_key:
            raise ValueError(
                "Voyage API key required. Set VOYAGE_API_KEY env var "
                "or pass api_key= explicitly."
            )

        if httpx is None:
            raise ImportError(
                "httpx package required for VoyageEmbeddingProvider. "
                "Install with: pip install httpx"
            )

        self._client = httpx.Client(timeout=60)
        logger.info(
            "Voyage embedding: model=%s, dimensions=%d",
            self._model,
            self._dimensions,
        )

    @property
    def dimension(self) -> int:
        return self._dimensions

    @staticmethod
    def _normalize(vec: List[float]) -> List[float]:
        """L2 normalize a vector (matching OpenClaw's sanitizeAndNormalizeEmbedding)."""
        magnitude = sum(v * v for v in vec) ** 0.5
        if magnitude < 1e-10:
            return vec
        return [v / magnitude for v in vec]

    def _post_with_retry(self, body: dict) -> dict:
        """POST to Voyage API with exponential backoff on transient errors."""
        last_err: Optional[Exception] = None
        for attempt in range(self._max_retries):
            try:
                resp = self._client.post(
                    f"{self._base_url}/embeddings",
                    json=body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {self._api_key}",
                    },
                )
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (429, 500, 502, 503):
                    delay = 0.3 * (2 ** attempt)  # 300ms, 600ms, 1200ms
                    time.sleep(delay)
                    last_err = e
                else:
                    raise
            except httpx.ConnectError as e:
                last_err = e
                break
        raise last_err or RuntimeError("Voyage API call failed")

    def embed(self, text: str) -> List[float]:
        """Embed a single text using Voyage AI's embedding API."""
        text = text[:_MAX_TEXT_CHARS].strip()
        if not text:
            return [0.0] * self._dimensions

        data = self._post_with_retry({
            "model": self._model,
            "input": [text],
            "input_type": "query",
        })
        embedding = data["data"][0]["embedding"]

        # Truncate or pad to target dimensions (voyage-4-large returns 1536d natively)
        if len(embedding) > self._dimensions:
            embedding = embedding[: self._dimensions]
        elif len(embedding) < self._dimensions:
            embedding += [0.0] * (self._dimensions - len(embedding))

        return self._normalize(embedding)

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple texts in a single Voyage AI API call."""
        if not texts:
            return []

        cleaned = [t[:_MAX_TEXT_CHARS].strip() or " " for t in texts]

        data = self._post_with_retry({
            "model": self._model,
            "input": cleaned,
            "input_type": "document",
        })

        result: List[List[float]] = []
        for entry in data["data"]:
            vec = entry["embedding"]
            if len(vec) > self._dimensions:
                vec = vec[: self._dimensions]
            result.append(self._normalize(vec))

        return result


# ── Singleton factory ─────────────────────────────────────────────
# Reusable across ws_server.py, headless_factory.py, and anywhere else.
# The provider is stateless (just an API client) so sharing is safe.

_cached_provider: Optional[EmbeddingProvider] = None
_cached_provider_checked = False


def create_embedding_provider(
    dimensions: int = DEFAULT_EMBEDDING_DIM,
    *,
    use_cache: bool = True,
) -> Optional[EmbeddingProvider]:
    """Create an embedding provider using environment-based priority.

    Priority: OpenAI → Voyage → Ollama (local fallback).
    Returns None if no provider is available.

    When ``use_cache=True`` (default), the same instance is returned on
    subsequent calls — the provider is stateless and thread-safe.
    """
    global _cached_provider, _cached_provider_checked

    if use_cache and _cached_provider_checked:
        return _cached_provider

    provider: Optional[EmbeddingProvider] = None

    # Priority 1: OpenAI (cloud, higher quality)
    _openai_key = os.getenv("OPENAI_API_KEY")
    if _openai_key:
        try:
            provider = OpenAIEmbeddingProvider(
                api_key=_openai_key, dimensions=dimensions,
            )
            logger.info("Embedding provider: OpenAI text-embedding-3-small (%dd)", dimensions)
        except Exception as e:
            logger.warning("OpenAI embedding init failed: %s", e)

    # Priority 2: Voyage AI
    if provider is None:
        _voyage_key = os.getenv("VOYAGE_API_KEY", "")
        if _voyage_key:
            try:
                provider = VoyageEmbeddingProvider(
                    model="voyage-4-large", dimensions=dimensions,
                    api_key=_voyage_key,
                )
                logger.info("Embedding provider: Voyage AI voyage-4-large (%dd)", dimensions)
            except Exception as e:
                logger.warning("Voyage embedding init failed: %s", e)

    # Priority 3: Ollama (local, free)
    if provider is None:
        try:
            _ollama = OllamaEmbeddingProvider(dimensions=dimensions)
            _ollama.embed("test")  # health check
            provider = _ollama
            logger.info("Embedding provider: Ollama nomic-embed-text (%dd)", dimensions)
        except Exception as e:
            logger.info("No embedding provider available (keyword fallback): %s", e)

    if use_cache:
        _cached_provider = provider
        _cached_provider_checked = True

    return provider
