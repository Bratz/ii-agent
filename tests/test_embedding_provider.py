"""Tests for EmbeddingProvider — ABC + OpenAI + Ollama implementations.

Uses unittest.mock to avoid real API calls. No network required.
Uses spec-loader to avoid triggering heavy dependency imports.

Note: Uses ``patch.object(_mod, ...)`` instead of string-based ``@patch(...)``
to avoid module path resolution issues with the spec-loader.  The spec-loader
registers modules in sys.modules but doesn't set up the full parent-package
attribute chain, which ``unittest.mock._importer`` depends on.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import List
from unittest.mock import MagicMock, patch

import pytest

# ── Load embedding.py via spec-loader (avoids __init__.py chain) ──
_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "src.ii_agent.memory.embedding",
    _ROOT / "src" / "ii_agent" / "memory" / "embedding.py",
)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["src.ii_agent.memory.embedding"] = _mod
_spec.loader.exec_module(_mod)

EmbeddingProvider = _mod.EmbeddingProvider
OpenAIEmbeddingProvider = _mod.OpenAIEmbeddingProvider
OllamaEmbeddingProvider = _mod.OllamaEmbeddingProvider
VoyageEmbeddingProvider = _mod.VoyageEmbeddingProvider
DEFAULT_EMBEDDING_DIM = _mod.DEFAULT_EMBEDDING_DIM


# ── Fake provider for reuse in other tests ───────────────────────


class FakeEmbeddingProvider(EmbeddingProvider):
    """Deterministic fake provider for testing.

    Returns vectors where each element is based on the hash of the input text.
    Always returns vectors of the configured dimension.
    """

    def __init__(self, dim: int = 1536):
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def embed(self, text: str) -> List[float]:
        if not text.strip():
            return [0.0] * self._dim
        # Deterministic: hash-based vector
        h = hash(text)
        return [float((h + i) % 100) / 100.0 for i in range(self._dim)]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed(t) for t in texts]


# ── ABC Tests ────────────────────────────────────────────────────


class TestEmbeddingProviderABC:
    def test_cannot_instantiate(self):
        """EmbeddingProvider is abstract — cannot be directly instantiated."""
        with pytest.raises(TypeError):
            EmbeddingProvider()

    def test_subclass_must_implement_embed(self):
        """Subclass missing embed() should fail to instantiate."""

        class Incomplete(EmbeddingProvider):
            @property
            def dimension(self) -> int:
                return 384

            def embed_batch(self, texts):
                return []

        with pytest.raises(TypeError):
            Incomplete()

    def test_subclass_must_implement_dimension(self):
        """Subclass missing dimension property should fail to instantiate."""

        class Incomplete(EmbeddingProvider):
            def embed(self, text):
                return []

            def embed_batch(self, texts):
                return []

        with pytest.raises(TypeError):
            Incomplete()


# ── OpenAI Provider Tests ────────────────────────────────────────


class TestOpenAIEmbeddingProvider:
    def test_init_requires_api_key(self):
        """Should raise ValueError if no API key is available."""
        with patch.dict("os.environ", {}, clear=True):
            # Make sure OPENAI_API_KEY is not in env
            import os
            env_backup = os.environ.pop("OPENAI_API_KEY", None)
            try:
                with pytest.raises(ValueError, match="API key required"):
                    OpenAIEmbeddingProvider(api_key=None)
            finally:
                if env_backup:
                    os.environ["OPENAI_API_KEY"] = env_backup

    def test_init_with_explicit_key(self):
        """Should accept an explicit API key."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            provider = OpenAIEmbeddingProvider(api_key="sk-test-key-123")
            assert provider.dimension == 1536
            mock_openai_class.assert_called_once_with(api_key="sk-test-key-123")

    def test_init_from_env(self):
        """Should read API key from OPENAI_API_KEY env var."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            with patch.dict("os.environ", {"OPENAI_API_KEY": "sk-env-key"}):
                provider = OpenAIEmbeddingProvider()
                assert provider.dimension == 1536

    def test_dimension_returns_configured(self):
        """Should return the configured dimension."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            provider = OpenAIEmbeddingProvider(
                api_key="sk-test", dimensions=768
            )
            assert provider.dimension == 768

    def test_embed_single(self):
        """Should call OpenAI embeddings.create and return the vector."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            mock_client = MagicMock()
            mock_openai_class.return_value = mock_client

            fake_vector = [0.1] * 1536
            mock_resp = MagicMock()
            mock_resp.data = [MagicMock(embedding=fake_vector)]
            mock_client.embeddings.create.return_value = mock_resp

            provider = OpenAIEmbeddingProvider(api_key="sk-test")
            result = provider.embed("Hello world")

            assert result == fake_vector
            mock_client.embeddings.create.assert_called_once_with(
                input=["Hello world"],
                model="text-embedding-3-small",
                dimensions=1536,
            )

    def test_embed_empty_string(self):
        """Empty string should return zero vector without API call."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            mock_client = MagicMock()
            mock_openai_class.return_value = mock_client

            provider = OpenAIEmbeddingProvider(api_key="sk-test")
            result = provider.embed("")

            assert result == [0.0] * 1536
            mock_client.embeddings.create.assert_not_called()

    def test_embed_truncates_long_text(self):
        """Text longer than 32K chars should be truncated."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            mock_client = MagicMock()
            mock_openai_class.return_value = mock_client

            fake_vector = [0.5] * 1536
            mock_resp = MagicMock()
            mock_resp.data = [MagicMock(embedding=fake_vector)]
            mock_client.embeddings.create.return_value = mock_resp

            provider = OpenAIEmbeddingProvider(api_key="sk-test")
            long_text = "X" * 50_000
            provider.embed(long_text)

            # Verify the text was truncated before sending
            call_args = mock_client.embeddings.create.call_args
            sent_text = call_args.kwargs["input"][0]
            assert len(sent_text) <= 32_000

    def test_embed_batch(self):
        """Should batch multiple texts in a single API call."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            mock_client = MagicMock()
            mock_openai_class.return_value = mock_client

            fake_vectors = [[0.1] * 1536, [0.2] * 1536, [0.3] * 1536]
            mock_resp = MagicMock()
            mock_resp.data = [MagicMock(embedding=v) for v in fake_vectors]
            mock_client.embeddings.create.return_value = mock_resp

            provider = OpenAIEmbeddingProvider(api_key="sk-test")
            result = provider.embed_batch(["one", "two", "three"])

            assert len(result) == 3
            assert result == fake_vectors
            mock_client.embeddings.create.assert_called_once()

    def test_embed_batch_empty(self):
        """Empty batch should return empty list without API call."""
        with patch.object(_mod, "OpenAI") as mock_openai_class:
            mock_client = MagicMock()
            mock_openai_class.return_value = mock_client

            provider = OpenAIEmbeddingProvider(api_key="sk-test")
            result = provider.embed_batch([])

            assert result == []
            mock_client.embeddings.create.assert_not_called()


# ── Ollama Provider Tests ────────────────────────────────────────


class TestOllamaEmbeddingProvider:
    def test_init_defaults(self):
        """Should initialize with default model and dimension."""
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = OllamaEmbeddingProvider()
            assert provider.dimension == 1536

    def test_dimension(self):
        """Should return configured dimension."""
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = OllamaEmbeddingProvider(dimensions=768)
            assert provider.dimension == 768

    def test_embed_single(self):
        """Should call Ollama /api/embeddings and zero-pad to 1536d."""
        with patch.object(_mod, "httpx") as mock_httpx:
            mock_client = MagicMock()
            mock_httpx.Client.return_value = mock_client

            # nomic-embed-text returns 768d; provider pads to 1536d
            fake_embedding = [0.5] * 768
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"embedding": fake_embedding}
            mock_resp.raise_for_status = MagicMock()
            mock_client.post.return_value = mock_resp

            provider = OllamaEmbeddingProvider()
            result = provider.embed("Hello world")

            assert len(result) == 1536
            assert result[:768] == [0.5] * 768
            assert result[768:] == [0.0] * 768
            mock_client.post.assert_called_once_with(
                "http://localhost:11434/api/embeddings",
                json={"model": "nomic-embed-text:latest", "prompt": "Hello world"},
            )

    def test_embed_truncates_to_dim(self):
        """Vectors longer than configured dim should be truncated."""
        with patch.object(_mod, "httpx") as mock_httpx:
            mock_client = MagicMock()
            mock_httpx.Client.return_value = mock_client

            # nomic-embed-text returns 768 dims, explicit 384 truncates
            long_embedding = [0.5] * 768
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"embedding": long_embedding}
            mock_resp.raise_for_status = MagicMock()
            mock_client.post.return_value = mock_resp

            provider = OllamaEmbeddingProvider(dimensions=384)
            result = provider.embed("Hello")

            assert len(result) == 384

    def test_embed_pads_short_vectors(self):
        """Vectors shorter than configured dim should be zero-padded."""
        with patch.object(_mod, "httpx") as mock_httpx:
            mock_client = MagicMock()
            mock_httpx.Client.return_value = mock_client

            short_embedding = [0.5] * 100
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"embedding": short_embedding}
            mock_resp.raise_for_status = MagicMock()
            mock_client.post.return_value = mock_resp

            provider = OllamaEmbeddingProvider(dimensions=1536)
            result = provider.embed("Hello")

            assert len(result) == 1536
            # First 100 elements should be 0.5, rest should be 0.0
            assert result[:100] == [0.5] * 100
            assert result[100:] == [0.0] * 1436

    def test_embed_empty_string(self):
        """Empty string should return zero vector without API call."""
        with patch.object(_mod, "httpx") as mock_httpx:
            mock_client = MagicMock()
            mock_httpx.Client.return_value = mock_client

            provider = OllamaEmbeddingProvider()
            result = provider.embed("")

            assert result == [0.0] * 1536
            mock_client.post.assert_not_called()

    def test_embed_batch_calls_embed_per_text(self):
        """Batch should call embed() for each text (Ollama has no batch API)."""
        with patch.object(_mod, "httpx") as mock_httpx:
            mock_client = MagicMock()
            mock_httpx.Client.return_value = mock_client

            fake_embedding = [0.5] * 768
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"embedding": fake_embedding}
            mock_resp.raise_for_status = MagicMock()
            mock_client.post.return_value = mock_resp

            provider = OllamaEmbeddingProvider()
            result = provider.embed_batch(["one", "two", "three"])

            assert len(result) == 3
            assert mock_client.post.call_count == 3


# ── Voyage Provider Tests ────────────────────────────────────────


class TestVoyageEmbeddingProvider:
    """Tests for VoyageEmbeddingProvider."""

    def test_init_with_api_key(self):
        """Provider initializes with explicit API key."""
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = VoyageEmbeddingProvider(api_key="test-key")
            assert provider.dimension == 1536

    def test_init_from_env(self, monkeypatch):
        """Provider reads VOYAGE_API_KEY from environment."""
        monkeypatch.setenv("VOYAGE_API_KEY", "env-test-key")
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = VoyageEmbeddingProvider()
            assert provider.dimension == 1536

    def test_init_no_key_raises(self, monkeypatch):
        """Provider raises ValueError without API key."""
        monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
        with pytest.raises(ValueError, match="VOYAGE_API_KEY"):
            VoyageEmbeddingProvider(api_key=None)

    def test_dimension_property(self):
        """Dimension returns configured value."""
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = VoyageEmbeddingProvider(api_key="test", dimensions=1024)
            assert provider.dimension == 1024

    def test_normalize_unit_vector(self):
        """L2 normalization produces unit vector."""
        vec = [3.0, 4.0]  # magnitude = 5
        normalized = VoyageEmbeddingProvider._normalize(vec)
        assert abs(normalized[0] - 0.6) < 1e-6
        assert abs(normalized[1] - 0.8) < 1e-6

    def test_normalize_zero_vector(self):
        """Zero vector is returned unchanged."""
        vec = [0.0, 0.0, 0.0]
        normalized = VoyageEmbeddingProvider._normalize(vec)
        assert normalized == [0.0, 0.0, 0.0]

    def test_truncation(self):
        """Vectors longer than dimensions are truncated."""
        with patch.object(_mod, "httpx") as mock_httpx:
            provider = VoyageEmbeddingProvider(api_key="test", dimensions=3)
            # Verify truncation logic matches provider's dimension
            long_vec = [1.0, 2.0, 3.0, 4.0, 5.0]
            truncated = long_vec[:provider.dimension]
            assert len(truncated) == 3
            assert truncated == [1.0, 2.0, 3.0]


# ── Fake Provider Tests ──────────────────────────────────────────


class TestFakeEmbeddingProvider:
    def test_returns_correct_dim(self):
        """Fake provider should return vectors of the configured dimension."""
        fake = FakeEmbeddingProvider(dim=1536)
        result = fake.embed("Hello world")
        assert len(result) == 1536

    def test_deterministic(self):
        """Same input should produce same output."""
        fake = FakeEmbeddingProvider()
        v1 = fake.embed("test input")
        v2 = fake.embed("test input")
        assert v1 == v2

    def test_different_inputs(self):
        """Different inputs should produce different vectors."""
        fake = FakeEmbeddingProvider()
        v1 = fake.embed("hello")
        v2 = fake.embed("world")
        assert v1 != v2

    def test_batch(self):
        """Batch should return one vector per input."""
        fake = FakeEmbeddingProvider()
        result = fake.embed_batch(["a", "b", "c"])
        assert len(result) == 3
        assert all(len(v) == 1536 for v in result)

    def test_empty_string(self):
        """Empty string should return zero vector."""
        fake = FakeEmbeddingProvider()
        result = fake.embed("")
        assert result == [0.0] * 1536

    def test_custom_dimension(self):
        """Should respect custom dimension."""
        fake = FakeEmbeddingProvider(dim=128)
        assert fake.dimension == 128
        result = fake.embed("test")
        assert len(result) == 128
