"""Focused automated tests for SarvaAI Vision API and service."""

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
from httpx import AsyncClient
import jwt
import pytest

from app.api.vision import get_vision_provider
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import (
    _expensive_limiter,
    _global_limiter,
    reset_rate_limit_state,
)
from app.services.vision.service import (
    GeminiVisionProvider,
    VisionRequestError,
    VisionTimeoutError,
)

TEST_JWT_SECRET = "vision-test-secret-key-at-least-32-bytes!!"
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
)
VALID_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
VALID_WEBP_BYTES = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x00\x00\x00\x00"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "gemini_api_key": "",
        "ai_vision_model": "gemini-3.5-flash-lite",
        "max_upload_size_mb": 10,
        "database_url": "postgresql+asyncpg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
        "database_sync_url": "postgresql+psycopg://test_user:Synthetic-Prod-Pass-1!@db.sarvaai.example:5432/sarvaai",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token(sub: str | None = None) -> str:
    return jwt.encode(
        {
            "sub": sub or str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.fixture(autouse=True)
def _cleanup():
    reset_rate_limit_state()
    _global_limiter.reset()
    _expensive_limiter.reset()
    yield
    app.dependency_overrides.clear()
    reset_rate_limit_state()
    _global_limiter.reset()
    _expensive_limiter.reset()


async def test_vision_status_redacts_missing_env_vars_in_production(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(environment="development")
    dev_resp = await async_client.get("/api/v1/vision/status")
    assert dev_resp.status_code == 200
    dev_data = dev_resp.json()
    assert dev_data["configured"] is False
    assert dev_data["missing_env_vars"] == ["GEMINI_API_KEY"]
    assert "describe" in dev_data["supported_modes"]

    app.dependency_overrides[get_settings] = lambda: _settings(
        environment="production",
        rate_limit_fail_closed_in_production=False,
    )
    prod_resp = await async_client.get("/api/v1/vision/status")
    assert prod_resp.status_code == 200
    prod_data = prod_resp.json()
    assert prod_data["configured"] is False
    assert prod_data["missing_env_vars"] == []


async def test_vision_analyze_requires_auth(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    resp = await async_client.post(
        "/api/v1/vision/analyze",
        files={"file": ("sample.png", VALID_PNG_BYTES, "image/png")},
        data={"mode": "describe", "language_preference": "both"},
    )
    assert resp.status_code == 401


async def test_vision_analyze_rejects_invalid_mime_extension_spoofing_and_empty(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    # Unsupported extension (.svg)
    svg_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("vector.svg", b"<svg></svg>", "image/svg+xml")},
    )
    assert svg_resp.status_code == 422

    # Valid extension, invalid MIME
    mime_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("photo.png", VALID_PNG_BYTES, "text/plain")},
    )
    assert mime_resp.status_code == 422

    # Spoofed magic bytes (text payload claiming to be PNG)
    spoof_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("fake.png", b"not actually a png", "image/png")},
    )
    assert spoof_resp.status_code == 422

    # Format mismatch (PNG magic bytes uploaded as .jpg)
    mismatch_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("fake.jpg", VALID_PNG_BYTES, "image/jpeg")},
    )
    assert mismatch_resp.status_code == 422

    # Empty file
    empty_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert empty_resp.status_code == 422

    # Invalid mode and language
    mode_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("ok.png", VALID_PNG_BYTES, "image/png")},
        data={"mode": "invalid_mode"},
    )
    assert mode_resp.status_code == 422

    lang_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("ok.png", VALID_PNG_BYTES, "image/png")},
        data={"language_preference": "fr"},
    )
    assert lang_resp.status_code == 422


async def test_vision_analyze_rejects_oversized_upload(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(max_upload_size_mb=1)
    headers = {"Authorization": f"Bearer {_token()}"}
    oversized = VALID_PNG_BYTES + (b"\x00" * (1024 * 1024 + 10))
    resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("big.png", oversized, "image/png")},
    )
    assert resp.status_code == 413


async def test_vision_analyze_sanitized_503_when_unconfigured(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    headers = {"Authorization": f"Bearer {_token()}"}
    resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("sample.png", VALID_PNG_BYTES, "image/png")},
    )
    assert resp.status_code == 503
    msg = resp.json()["error"]["message"]
    assert "backend/.env" not in msg
    assert "GEMINI_API_KEY" not in msg
    assert msg == "Vision service is not configured on the server."


async def test_vision_analyze_mocked_gemini_bilingual_isolation_and_path_traversal(
    async_client: AsyncClient,
) -> None:
    captured: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert "key=" not in str(request.url)
        assert request.headers.get("x-goog-api-key") == "synth-gemini-key"
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "SECTION 1: SIMPLE ENGLISH\n"
                                        "This is a clear diagram of a binary tree.\n\n"
                                        "SECTION 2: SIMPLE TELUGU\n"
                                        "ఇది బైనరీ ట్రీ యొక్క స్పష్టమైన చిత్రం.\n\n"
                                        "SECTION 3: ADDITIONAL INFORMATION\n"
                                        "Root node is at depth 0."
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"totalTokenCount": 42},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
        provider = GeminiVisionProvider(
            api_key="synth-gemini-key",
            model="gemini-3.5-flash-lite",
            timeout_seconds=10.0,
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-gemini-key")
        app.dependency_overrides[get_vision_provider] = lambda: provider
        headers = {"Authorization": f"Bearer {_token()}"}

        # Both mode with path-traversal filename safely sanitized
        both_resp = await async_client.post(
            "/api/v1/vision/analyze",
            headers=headers,
            files={"file": ("../../secret/diagram.webp", VALID_WEBP_BYTES, "image/webp")},
            data={"mode": "study_notes", "language_preference": "both", "prompt": "Explain this."},
        )
        assert both_resp.status_code == 200
        both = both_resp.json()
        assert both["mime_type"] == "image/webp"
        assert both["tokens_used"] == 42
        assert "binary tree" in both["sections"]["english"]
        assert "బైనరీ ట్రీ" in both["sections"]["telugu"]
        assert "depth 0" in both["sections"]["additional"]

        # Verify inlineData payload sent to Gemini
        inline = captured[0]["contents"][0]["parts"][1]["inlineData"]
        assert inline["mimeType"] == "image/webp"

        # English-only mode must not leak Telugu section
        en_resp = await async_client.post(
            "/api/v1/vision/analyze",
            headers=headers,
            files={"file": ("scan.jpg", VALID_JPEG_BYTES, "image/jpeg")},
            data={"mode": "ocr", "language_preference": "en"},
        )
        assert en_resp.status_code == 200
        assert en_resp.json()["sections"]["english"] is not None
        assert en_resp.json()["sections"]["telugu"] is None

        # Telugu-only mode must not leak English section
        te_resp = await async_client.post(
            "/api/v1/vision/analyze",
            headers=headers,
            files={"file": ("scan.png", VALID_PNG_BYTES, "image/png")},
            data={"mode": "describe", "language_preference": "te"},
        )
        assert te_resp.status_code == 200
        assert te_resp.json()["sections"]["telugu"] is not None
        assert te_resp.json()["sections"]["english"] is None


async def test_vision_analyze_maps_timeout_and_provider_error(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    class _TimeoutProvider(GeminiVisionProvider):
        async def generate_from_image(self, **kwargs):
            raise VisionTimeoutError("Vision analysis request timed out.")

    app.dependency_overrides[get_vision_provider] = lambda: _TimeoutProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    timeout_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("sample.png", VALID_PNG_BYTES, "image/png")},
    )
    assert timeout_resp.status_code == 504

    class _ErrorProvider(GeminiVisionProvider):
        async def generate_from_image(self, **kwargs):
            raise VisionRequestError("Vision provider authentication failed (HTTP 401).")

    app.dependency_overrides[get_vision_provider] = lambda: _ErrorProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    err_resp = await async_client.post(
        "/api/v1/vision/analyze",
        headers=headers,
        files={"file": ("sample.png", VALID_PNG_BYTES, "image/png")},
    )
    assert err_resp.status_code == 502
    assert "backend/.env" not in err_resp.json()["error"]["message"]


async def test_vision_analyze_enforces_expensive_user_rate_limit(
    async_client: AsyncClient,
) -> None:
    def _ok_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "SECTION 1: SIMPLE ENGLISH\nOk."}]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as mock_client:
        provider = GeminiVisionProvider(
            api_key="synth-key",
            model="gemini-3.5-flash-lite",
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(
            gemini_api_key="synth-key",
            expensive_rate_limit_per_minute=1,
        )
        app.dependency_overrides[get_vision_provider] = lambda: provider
        token = _token("11111111-1111-1111-1111-111111111111")
        headers = {"Authorization": f"Bearer {token}"}

        r1 = await async_client.post(
            "/api/v1/vision/analyze",
            headers=headers,
            files={"file": ("a.png", VALID_PNG_BYTES, "image/png")},
        )
        r2 = await async_client.post(
            "/api/v1/vision/analyze",
            headers=headers,
            files={"file": ("b.png", VALID_PNG_BYTES, "image/png")},
        )
        assert r1.status_code == 200
        assert r2.status_code == 429
        assert "retry-after" in r2.headers
