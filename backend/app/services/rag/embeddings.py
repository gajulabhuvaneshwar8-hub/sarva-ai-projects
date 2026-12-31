"""Configurable multilingual embedding provider locked to schema Vector(768) dimensions."""

from abc import ABC, abstractmethod
import asyncio
import logging
import math
import re
from typing import Literal

import httpx

from app.config import Settings
from app.models.entities import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_BATCH_SIZE = 32
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class EmbeddingError(Exception):
    """Base exception for embedding generation failures."""


class EmbeddingNotConfiguredError(EmbeddingError):
    """Raised when embedding API credentials or compatible dimensions are missing."""


class EmbeddingTimeoutError(EmbeddingError):
    """Raised when embedding provider requests time out."""


class EmbeddingRequestError(EmbeddingError):
    """Raised when embedding provider returns an error or wrong dimensions."""


def l2_normalize(vector: list[float]) -> list[float]:
    """L2-normalize an embedding vector so cosine distance matches dot product."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return vector
    return [v / norm for v in vector]


def _validate_vector_dimension(vector: list[float], expected_dim: int, model_name: str) -> list[float]:
    if len(vector) != expected_dim:
        raise EmbeddingRequestError(
            f"Embedding model '{model_name}' returned {len(vector)} dimensions, "
            f"expected {expected_dim} (must match database Vector({expected_dim}) schema)."
        )
    if not all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in vector):
        raise EmbeddingRequestError("Embedding provider returned non-finite numeric values.")
    return l2_normalize([float(v) for v in vector])


def _normalize_gemini_embedding_model(raw: str) -> str:
    candidate = (raw or "").strip()
    if candidate.startswith("models/"):
        candidate = candidate[len("models/") :]
    model_id = candidate or DEFAULT_GEMINI_EMBEDDING_MODEL
    if not _MODEL_ID_RE.match(model_id):
        raise EmbeddingNotConfiguredError(
            "Invalid AI_EMBEDDING_MODEL format. Expected a model ID such as 'gemini-embedding-001'."
        )
    return model_id


class EmbeddingProvider(ABC):
    provider_name: str
    model_name: str
    dimensions: int

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when API key and dimensions are valid."""

    @abstractmethod
    async def embed_texts(
        self,
        texts: list[str],
        *,
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        """Generate normalized embeddings matching self.dimensions."""


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini REST API embedding adapter (`batchEmbedContents` / `embedContent`).

    Defaults to `gemini-embedding-001` at 768 dimensions with L2 normalization.
    Automatically omits `taskType` when configured with `gemini-embedding-2`.
    """

    provider_name = "gemini"
    _BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_EMBEDDING_MODEL,
        dimensions: int = EMBEDDING_DIMENSIONS,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
    ) -> None:
        if dimensions != EMBEDDING_DIMENSIONS:
            raise EmbeddingNotConfiguredError(
                f"Configured AI_EMBEDDING_DIMENSIONS={dimensions} does not match database "
                f"schema Vector({EMBEDDING_DIMENSIONS}). Refusing to mix embedding dimensions."
            )
        self._api_key = api_key.strip()
        self.model_name = _normalize_gemini_embedding_model(model)
        self.dimensions = dimensions
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self._api_key) and self.dimensions == EMBEDDING_DIMENSIONS

    def _supports_task_type(self) -> bool:
        # Per Gemini API docs: gemini-embedding-001 supports taskType; gemini-embedding-2 does not.
        return not self.model_name.startswith("gemini-embedding-2")

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    async def _post_json(self, url: str, payload: dict) -> dict:
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise EmbeddingTimeoutError("Gemini embedding request timed out.") from exc
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise EmbeddingRequestError("Unable to reach Gemini embedding API.") from exc

            if response.status_code in _RETRYABLE_STATUS and attempt < self._max_retries:
                await asyncio.sleep(0.5 * (2**attempt))
                continue

            if response.status_code in {401, 403}:
                logger.warning("Gemini embedding auth failed HTTP %s", response.status_code)
                raise EmbeddingRequestError(
                    f"Gemini embedding authentication failed (HTTP {response.status_code}; check GEMINI_API_KEY)."
                )
            if response.status_code == 404:
                raise EmbeddingRequestError(
                    f"Gemini embedding model '{self.model_name}' not found (HTTP 404; check AI_EMBEDDING_MODEL)."
                )
            if response.status_code >= 400:
                logger.warning("Gemini embedding returned HTTP %s", response.status_code)
                raise EmbeddingRequestError(
                    f"Gemini embedding API rejected request (HTTP {response.status_code})."
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise EmbeddingRequestError("Gemini embedding API returned invalid JSON.") from exc
            if not isinstance(data, dict):
                raise EmbeddingRequestError("Gemini embedding API returned invalid payload.")
            return data

        raise EmbeddingRequestError("Gemini embedding request failed after retries.") from last_exc

    async def embed_texts(
        self,
        texts: list[str],
        *,
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        if not self.is_configured():
            raise EmbeddingNotConfiguredError(
                "GEMINI_API_KEY is not configured in backend/.env for document embeddings."
            )
        if not texts:
            return []

        gemini_task = "RETRIEVAL_DOCUMENT" if task_type == "document" else "RETRIEVAL_QUERY"
        results: list[list[float]] = []

        for start in range(0, len(texts), _BATCH_SIZE):
            batch = texts[start : start + _BATCH_SIZE]
            if len(batch) == 1:
                body: dict = {
                    "model": f"models/{self.model_name}",
                    "content": {"parts": [{"text": batch[0]}]},
                    "outputDimensionality": self.dimensions,
                }
                if self._supports_task_type():
                    body["taskType"] = gemini_task
                data = await self._post_json(
                    f"{self._BASE_URL}/{self.model_name}:embedContent", body
                )
                values = (data.get("embedding") or {}).get("values")
                if not isinstance(values, list):
                    raise EmbeddingRequestError("Gemini embedding response missing vector values.")
                results.append(_validate_vector_dimension(values, self.dimensions, self.model_name))
            else:
                reqs = []
                for text in batch:
                    item: dict = {
                        "model": f"models/{self.model_name}",
                        "content": {"parts": [{"text": text}]},
                        "outputDimensionality": self.dimensions,
                    }
                    if self._supports_task_type():
                        item["taskType"] = gemini_task
                    reqs.append(item)
                data = await self._post_json(
                    f"{self._BASE_URL}/{self.model_name}:batchEmbedContents",
                    {"requests": reqs},
                )
                embeddings = data.get("embeddings")
                if not isinstance(embeddings, list) or len(embeddings) != len(batch):
                    raise EmbeddingRequestError(
                        "Gemini batch embedding response count did not match input chunks."
                    )
                for entry in embeddings:
                    values = entry.get("values") if isinstance(entry, dict) else None
                    if not isinstance(values, list):
                        raise EmbeddingRequestError("Gemini batch embedding missing vector values.")
                    results.append(
                        _validate_vector_dimension(values, self.dimensions, self.model_name)
                    )

        return results


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI REST API embedding adapter (`text-embedding-3-small` at 768 dims)."""

    provider_name = "openai"
    _ENDPOINT = "https://api.openai.com/v1/embeddings"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_OPENAI_EMBEDDING_MODEL,
        dimensions: int = EMBEDDING_DIMENSIONS,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
    ) -> None:
        if dimensions != EMBEDDING_DIMENSIONS:
            raise EmbeddingNotConfiguredError(
                f"Configured AI_EMBEDDING_DIMENSIONS={dimensions} does not match database "
                f"schema Vector({EMBEDDING_DIMENSIONS}). Refusing to mix embedding dimensions."
            )
        self._api_key = api_key.strip()
        self.model_name = (model or "").strip() or DEFAULT_OPENAI_EMBEDDING_MODEL
        self.dimensions = dimensions
        self._timeout = timeout_seconds
        self._max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self._api_key) and self.dimensions == EMBEDDING_DIMENSIONS

    async def embed_texts(
        self,
        texts: list[str],
        *,
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        if not self.is_configured():
            raise EmbeddingNotConfiguredError(
                "OPENAI_API_KEY is not configured in backend/.env for document embeddings."
            )
        if not texts:
            return []

        results: list[list[float]] = []
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = texts[start : start + _BATCH_SIZE]
            payload = {
                "model": self.model_name,
                "input": batch,
                "dimensions": self.dimensions,
            }
            last_exc: Exception | None = None
            data: dict | None = None
            for attempt in range(self._max_retries + 1):
                try:
                    async with httpx.AsyncClient(timeout=self._timeout) as client:
                        response = await client.post(self._ENDPOINT, json=payload, headers=headers)
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if attempt < self._max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise EmbeddingTimeoutError("OpenAI embedding request timed out.") from exc
                except httpx.RequestError as exc:
                    last_exc = exc
                    if attempt < self._max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise EmbeddingRequestError("Unable to reach OpenAI embedding API.") from exc

                if response.status_code in _RETRYABLE_STATUS and attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                if response.status_code >= 400:
                    raise EmbeddingRequestError(
                        f"OpenAI embedding API rejected request (HTTP {response.status_code})."
                    )
                data = response.json()
                break

            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise EmbeddingRequestError("OpenAI embedding response invalid.") from last_exc
            ordered = sorted(data["data"], key=lambda item: item.get("index", 0))
            if len(ordered) != len(batch):
                raise EmbeddingRequestError("OpenAI embedding count mismatch.")
            for item in ordered:
                vec = item.get("embedding")
                if not isinstance(vec, list):
                    raise EmbeddingRequestError("OpenAI embedding missing vector values.")
                results.append(_validate_vector_dimension(vec, self.dimensions, self.model_name))

        return results


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Construct the embedding provider matching AI_PROVIDER and locked to Vector(768)."""
    active = settings.ai_provider.strip().lower()
    dims = settings.ai_embedding_dimensions
    if active == "gemini":
        return GeminiEmbeddingProvider(
            api_key=settings.gemini_api_key.get_secret_value(),
            model=settings.ai_embedding_model or DEFAULT_GEMINI_EMBEDDING_MODEL,
            dimensions=dims,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
    if active == "openai":
        return OpenAIEmbeddingProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.ai_embedding_model or DEFAULT_OPENAI_EMBEDDING_MODEL,
            dimensions=dims,
            timeout_seconds=settings.ai_request_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
    raise EmbeddingNotConfiguredError(
        f"Embedding adapter for AI_PROVIDER='{settings.ai_provider}' is not implemented. "
        "Use AI_PROVIDER=gemini or AI_PROVIDER=openai."
    )


def get_embedding_status(settings: Settings) -> dict:
    """Return non-sensitive embedding configuration readiness."""
    active = settings.ai_provider.strip().lower()
    dims = settings.ai_embedding_dimensions
    dims_valid = dims == EMBEDDING_DIMENSIONS
    missing: list[str] = []
    if not dims_valid:
        missing.append(f"AI_EMBEDDING_DIMENSIONS (must be {EMBEDDING_DIMENSIONS})")

    if active == "gemini":
        model = (settings.ai_embedding_model or DEFAULT_GEMINI_EMBEDDING_MODEL).strip()
        key_ok = bool(settings.gemini_api_key.get_secret_value().strip())
        if not key_ok:
            missing.append("GEMINI_API_KEY")
        return {
            "configured": key_ok and dims_valid,
            "provider": "gemini",
            "model": model,
            "dimensions": dims,
            "missing_env_vars": missing,
        }
    if active == "openai":
        model = (settings.ai_embedding_model or DEFAULT_OPENAI_EMBEDDING_MODEL).strip()
        key_ok = bool(settings.openai_api_key.get_secret_value().strip())
        if not key_ok:
            missing.append("OPENAI_API_KEY")
        return {
            "configured": key_ok and dims_valid,
            "provider": "openai",
            "model": model,
            "dimensions": dims,
            "missing_env_vars": missing,
        }
    missing.append("AI_PROVIDER (use 'gemini' or 'openai')")
    return {
        "configured": False,
        "provider": active,
        "model": settings.ai_embedding_model or "",
        "dimensions": dims,
        "missing_env_vars": missing,
    }
