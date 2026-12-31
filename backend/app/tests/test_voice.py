"""Focused automated tests for SarvaAI Voice API and service."""

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import httpx
from httpx import AsyncClient
import jwt
import pytest

from app.api.voice import get_voice_provider
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import (
    _expensive_limiter,
    _global_limiter,
    reset_rate_limit_state,
)
from app.services.voice.service import (
    GeminiVoiceProvider,
    VoiceRequestError,
    VoiceTimeoutError,
)

TEST_JWT_SECRET = "voice-test-secret-key-at-least-32-bytes!!"
VALID_WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
VALID_MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00\xff\xfb\x90\x00"
VALID_WEBM_BYTES = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01"
VALID_OGG_BYTES = b"OggS\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00"
VALID_M4A_BYTES = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00"


def _settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "gemini_api_key": "",
        "ai_model": "gemini-3.5-flash-lite",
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


async def test_voice_status_redacts_missing_env_vars_in_production(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(environment="development")
    dev_resp = await async_client.get("/api/v1/voice/status")
    assert dev_resp.status_code == 200
    dev_data = dev_resp.json()
    assert dev_data["configured"] is False
    assert dev_data["missing_env_vars"] == ["GEMINI_API_KEY"]
    assert ".wav" in dev_data["supported_extensions"]

    app.dependency_overrides[get_settings] = lambda: _settings(
        environment="production",
        rate_limit_fail_closed_in_production=False,
    )
    prod_resp = await async_client.get("/api/v1/voice/status")
    assert prod_resp.status_code == 200
    prod_data = prod_resp.json()
    assert prod_data["configured"] is False
    assert prod_data["missing_env_vars"] == []


async def test_voice_requires_auth(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        files={"file": ("clip.wav", VALID_WAV_BYTES, "audio/wav")},
    )
    assert resp.status_code == 401


async def test_voice_rejects_invalid_extension_mime_spoofing_and_empty(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    # Unsupported extension
    ext_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("script.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert ext_resp.status_code == 422

    # Valid extension, invalid MIME
    mime_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("clip.wav", VALID_WAV_BYTES, "text/plain")},
    )
    assert mime_resp.status_code == 422

    # Spoofed magic bytes
    spoof_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("fake.mp3", b"not an mp3 file", "audio/mpeg")},
    )
    assert spoof_resp.status_code == 422

    # Format mismatch (WAV bytes uploaded as .ogg)
    mismatch_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("fake.ogg", VALID_WAV_BYTES, "audio/ogg")},
    )
    assert mismatch_resp.status_code == 422

    # Empty audio file
    empty_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("empty.wav", b"", "audio/wav")},
    )
    assert empty_resp.status_code == 422

    # Invalid mode and language
    mode_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("ok.wav", VALID_WAV_BYTES, "audio/wav")},
        data={"mode": "translate_all"},
    )
    assert mode_resp.status_code == 422

    lang_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("ok.wav", VALID_WAV_BYTES, "audio/wav")},
        data={"language_preference": "es"},
    )
    assert lang_resp.status_code == 422


async def test_voice_rejects_oversized_upload(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(max_upload_size_mb=1)
    headers = {"Authorization": f"Bearer {_token()}"}
    oversized = VALID_WAV_BYTES + (b"\x00" * (1024 * 1024 + 10))
    resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("huge.wav", oversized, "audio/wav")},
    )
    assert resp.status_code == 413


async def test_voice_sanitized_503_when_unconfigured(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="")
    headers = {"Authorization": f"Bearer {_token()}"}
    resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("clip.wav", VALID_WAV_BYTES, "audio/wav")},
    )
    assert resp.status_code == 503
    msg = resp.json()["error"]["message"]
    assert "backend/.env" not in msg
    assert "GEMINI_API_KEY" not in msg
    assert msg == "Voice service is not configured on the server."


async def test_voice_mocked_gemini_bilingual_formats_and_header_auth(
    async_client: AsyncClient,
) -> None:
    captured: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert "key=" not in str(request.url)
        assert request.headers.get("x-goog-api-key") == "synth-gemini-voice-key"
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "TRANSCRIPT:\nWhat is photosynthesis?\n\n"
                                        "SECTION 1: SIMPLE ENGLISH\n"
                                        "Plants convert sunlight into chemical energy.\n\n"
                                        "SECTION 2: SIMPLE TELUGU\n"
                                        "మొక్కలు సూర్యకాంతిని శక్తిగా మార్చుకుంటాయి.\n\n"
                                        "SECTION 3: ADDITIONAL INFORMATION\n"
                                        "6CO2 + 6H2O -> C6H12O6 + 6O2"
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"totalTokenCount": 55},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
        provider = GeminiVoiceProvider(
            api_key="synth-gemini-voice-key",
            model="gemini-3.5-flash-lite",
            timeout_seconds=10.0,
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(
            gemini_api_key="synth-gemini-voice-key"
        )
        app.dependency_overrides[get_voice_provider] = lambda: provider
        headers = {"Authorization": f"Bearer {_token()}"}

        # Both mode with path-traversal filename and browser codecs Content-Type
        resp = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("../../etc/note.webm", VALID_WEBM_BYTES, "audio/webm;codecs=opus")},
            data={"mode": "respond", "language_preference": "both"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["mime_type"] == "audio/webm"
        assert body["transcript"] == "What is photosynthesis?"
        assert "sunlight" in body["sections"]["english"]
        assert "సూర్యకాంతి" in body["sections"]["telugu"]
        assert "6CO2" in body["sections"]["additional"]
        assert body["tokens_used"] == 55
        inline = captured[0]["contents"][0]["parts"][1]["inlineData"]
        assert inline["mimeType"] == "audio/webm"

        # English-only mode isolates Telugu; also verify MP3, OGG, M4A accepted
        en_resp = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("note.mp3", VALID_MP3_BYTES, "audio/mpeg")},
            data={"mode": "transcribe", "language_preference": "en"},
        )
        assert en_resp.status_code == 200
        assert en_resp.json()["sections"]["english"] is not None
        assert en_resp.json()["sections"]["telugu"] is None

        # Telugu-only mode isolates English
        te_resp = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("note.ogg", VALID_OGG_BYTES, "audio/ogg")},
            data={"mode": "respond", "language_preference": "te"},
        )
        assert te_resp.status_code == 200
        assert te_resp.json()["sections"]["telugu"] is not None
        assert te_resp.json()["sections"]["english"] is None

        m4a_resp = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("note.m4a", VALID_M4A_BYTES, "audio/mp4")},
            data={"mode": "respond", "language_preference": "both"},
        )
        assert m4a_resp.status_code == 200
        assert m4a_resp.json()["mime_type"] == "audio/mp4"


async def test_voice_maps_timeout_and_provider_error(async_client: AsyncClient) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(gemini_api_key="synth-key")
    headers = {"Authorization": f"Bearer {_token()}"}

    class _TimeoutProvider(GeminiVoiceProvider):
        async def generate_from_audio(self, **kwargs):
            raise VoiceTimeoutError("Voice processing request timed out.")

    app.dependency_overrides[get_voice_provider] = lambda: _TimeoutProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    timeout_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("clip.wav", VALID_WAV_BYTES, "audio/wav")},
    )
    assert timeout_resp.status_code == 504

    class _ErrorProvider(GeminiVoiceProvider):
        async def generate_from_audio(self, **kwargs):
            raise VoiceRequestError("Voice provider authentication failed (HTTP 401).")

    app.dependency_overrides[get_voice_provider] = lambda: _ErrorProvider(
        api_key="synth-key", model="gemini-3.5-flash-lite"
    )
    err_resp = await async_client.post(
        "/api/v1/voice/transcribe-and-respond",
        headers=headers,
        files={"file": ("clip.wav", VALID_WAV_BYTES, "audio/wav")},
    )
    assert err_resp.status_code == 502
    assert "backend/.env" not in err_resp.json()["error"]["message"]


async def test_voice_enforces_expensive_user_rate_limit(async_client: AsyncClient) -> None:
    def _ok_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "TRANSCRIPT:\nHello\n\nSECTION 1: SIMPLE ENGLISH\nHi."}]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as mock_client:
        provider = GeminiVoiceProvider(
            api_key="synth-key",
            model="gemini-3.5-flash-lite",
            max_retries=0,
            async_client=mock_client,
        )
        app.dependency_overrides[get_settings] = lambda: _settings(
            gemini_api_key="synth-key",
            expensive_rate_limit_per_minute=1,
        )
        app.dependency_overrides[get_voice_provider] = lambda: provider
        headers = {"Authorization": f"Bearer {_token('22222222-2222-2222-2222-222222222222')}"}

        r1 = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("a.wav", VALID_WAV_BYTES, "audio/wav")},
        )
        r2 = await async_client.post(
            "/api/v1/voice/transcribe-and-respond",
            headers=headers,
            files={"file": ("b.wav", VALID_WAV_BYTES, "audio/wav")},
        )
        assert r1.status_code == 200
        assert r2.status_code == 429
        assert "retry-after" in r2.headers
