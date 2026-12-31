"""Stage D (Phase 14) automated tests for isolated Code Sandbox integration."""

from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient

from app.api.code import get_sandbox_client
from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.code_sandbox.client import (
    SandboxClient,
    SandboxExecutionResult,
    SandboxTimeoutError,
)

TEST_JWT_SECRET = "stage-d-test-secret-key-at-least-32-bytes!!"
REPO_ROOT = Path(__file__).resolve().parents[3]


def _settings(**overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "sandbox_service_url": "",
        "sandbox_timeout_seconds": 5,
        "sandbox_max_memory_mb": 256,
        "sandbox_max_output_bytes": 2048,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token() -> str:
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def _load_sandbox_server():
    server_path = REPO_ROOT / "sandbox_service" / "server.py"
    spec = importlib.util.spec_from_file_location("sandbox_server_mod", server_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_backend_never_uses_exec_eval_or_subprocess() -> None:
    app_dir = REPO_ROOT / "backend" / "app"
    forbidden = ["exec(", "eval(", "import subprocess", "from subprocess"]
    for py_file in app_dir.rglob("*.py"):
        if "tests" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in content, f"Forbidden '{token}' found in {py_file}"


def test_sandbox_container_hardening_config() -> None:
    dockerfile = (REPO_ROOT / "sandbox_service" / "Dockerfile").read_text(encoding="utf-8")
    compose = (REPO_ROOT / "docker-compose.sandbox.yml").read_text(encoding="utf-8")
    assert "USER 10002:10002" in dockerfile
    assert "read_only: true" in compose
    assert "no-new-privileges:true" in compose
    assert "ALL" in compose and "cap_drop" in compose
    assert "internal: true" in compose
    assert "pids_limit" in compose
    assert "mem_limit" in compose


async def test_code_endpoints_require_auth_and_fail_closed_503(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    status_resp = await async_client.get("/api/v1/code/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["configured"] is False
    assert "SANDBOX_SERVICE_URL" in status_resp.json()["missing_env_vars"]

    assert (
        await async_client.post(
            "/api/v1/code/validate", json={"language": "python", "code": "x = 1"}
        )
    ).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/code/execute", json={"language": "python", "code": "print(1)"}
        )
    ).status_code == 401

    resp = await async_client.post(
        "/api/v1/code/execute",
        headers={"Authorization": f"Bearer {_token()}"},
        json={"language": "python", "code": "print(1)"},
    )
    assert resp.status_code == 503
    assert resp.json()["error"]["message"] == "Code sandbox service is not configured."


async def test_code_validate_checks_ast_and_rejects_unsupported_language(
    async_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings()
    headers = {"Authorization": f"Bearer {_token()}"}

    ok = await async_client.post(
        "/api/v1/code/validate",
        headers=headers,
        json={"language": "python", "code": "print(2 + 2)"},
    )
    assert ok.status_code == 200
    assert ok.json()["valid"] is True

    bad_syntax = await async_client.post(
        "/api/v1/code/validate",
        headers=headers,
        json={"language": "python", "code": "def broken(:\n  pass"},
    )
    assert bad_syntax.status_code == 200
    assert bad_syntax.json()["valid"] is False
    assert bad_syntax.json()["error_line"] == 1

    bad_lang = await async_client.post(
        "/api/v1/code/execute",
        headers=headers,
        json={"language": "bash", "code": "echo hi"},
    )
    assert bad_lang.status_code == 422


async def test_code_execute_sanitizes_response_and_maps_timeout(
    async_client: AsyncClient,
) -> None:
    settings = _settings(
        sandbox_service_url="http://sandbox.internal:8080",
        sandbox_auth_token="test-sandbox-token",
    )
    client = SandboxClient(settings)

    class _FakeSandbox(SandboxClient):
        async def execute(self, *, language, code, timeout_seconds=None):
            return SandboxExecutionResult(
                execution_id="exec-123",
                status="completed",
                stdout="4\n",
                stderr="",
                exit_code=0,
                execution_time_ms=12,
                language=language,
                truncated=False,
            )

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_sandbox_client] = lambda: _FakeSandbox(settings)
    resp = await async_client.post(
        "/api/v1/code/execute",
        headers={"Authorization": f"Bearer {_token()}"},
        json={"language": "python", "code": "print(2 + 2)"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"
    assert resp.json()["stdout"] == "4\n"

    class _TimeoutSandbox(SandboxClient):
        async def execute(self, *, language, code, timeout_seconds=None):
            raise SandboxTimeoutError("Sandbox execution timed out after 5s.")

    app.dependency_overrides[get_sandbox_client] = lambda: _TimeoutSandbox(settings)
    t_resp = await async_client.post(
        "/api/v1/code/execute",
        headers={"Authorization": f"Bearer {_token()}"},
        json={"language": "python", "code": "while True: pass"},
    )
    assert t_resp.status_code == 504
    assert client.is_configured() is True


def test_isolated_sandbox_worker_valid_syntax_timeout_output_and_secret_isolation() -> None:
    mod = _load_sandbox_server()

    # Valid Python
    ok = mod.execute_python_isolated("print(2 + 2)", timeout_s=3, mem_mb=256, max_output_bytes=1024)
    assert ok["status"] == "completed"
    assert ok["exit_code"] == 0
    assert ok["stdout"].strip() == "4"

    # Syntax error
    syn = mod.execute_python_isolated("def bad(:\n  pass", timeout_s=3, mem_mb=256, max_output_bytes=1024)
    assert syn["status"] == "syntax_error"
    assert syn["exit_code"] != 0

    # Infinite loop timeout
    to = mod.execute_python_isolated("while True:\n  pass", timeout_s=1, mem_mb=256, max_output_bytes=1024)
    assert to["status"] == "timeout"

    # Output size truncation
    trunc = mod.execute_python_isolated("print('A' * 5000)", timeout_s=3, mem_mb=256, max_output_bytes=1024)
    assert trunc["truncated"] is True
    assert len(trunc["stdout"].encode("utf-8")) <= 1024

    # Environment secret isolation
    secret_marker = "TOP_SECRET_MARKER_DO_NOT_LEAK"
    with patch.dict(os.environ, {"TEST_SECRET_KEY": secret_marker}):
        sec = mod.execute_python_isolated(
            "import os; print(os.environ.get('TEST_SECRET_KEY', 'ABSENT'))",
            timeout_s=3,
            mem_mb=256,
            max_output_bytes=1024,
        )
    assert secret_marker not in sec["stdout"]
    assert "ABSENT" in sec["stdout"]


def test_sandbox_http_auth_fail_closed_and_numeric_validation() -> None:
    from http.server import ThreadingHTTPServer
    import threading
    import httpx

    mod = _load_sandbox_server()
    server = ThreadingHTTPServer(("127.0.0.1", 0), mod.SandboxHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _req(method: str, path: str, body: dict | None = None, auth: str | None = None) -> tuple[int, dict]:
        headers = {}
        if auth is not None:
            headers["Authorization"] = auth
        with httpx.Client(trust_env=False, timeout=5) as http_client:
            resp = http_client.request(
                method,
                f"http://127.0.0.1:{port}{path}",
                json=body,
                headers=headers,
            )
            return resp.status_code, resp.json()

    try:
        # 1. Empty token -> /execute fails closed with 503 and does NOT execute code; /health stays 200
        with patch.object(mod, "AUTH_TOKEN", ""):
            h_status, h_body = _req("GET", "/health")
            assert h_status == 200
            assert h_body["status"] == "ok"

            with patch.object(mod, "execute_python_isolated") as exec_mock:
                e_status, e_body = _req("POST", "/execute", {"language": "python", "code": "print(1)"})
                assert e_status == 503
                assert exec_mock.call_count == 0
                assert "not configured" in e_body["error"].lower()

        # 2. Configured token -> missing & wrong tokens return 401; valid token executes
        with patch.object(mod, "AUTH_TOKEN", "synthetic-stage-b1-token"):
            assert _req("POST", "/execute", {"language": "python", "code": "print(1)"})[0] == 401
            assert _req("POST", "/execute", {"language": "python", "code": "print(1)"}, auth="Bearer wrong")[0] == 401

            ok_status, ok_body = _req(
                "POST",
                "/execute",
                {"language": "python", "code": "print(6 * 7)"},
                auth="Bearer synthetic-stage-b1-token",
            )
            assert ok_status == 200
            assert ok_body["status"] == "completed"
            assert ok_body["stdout"].strip() == "42"

            # 3. Numeric parameter validation -> HTTP 400
            invalid_payloads = [
                {"language": "python", "code": "print(1)", "timeout_seconds": "abc"},
                {"language": "python", "code": "print(1)", "timeout_seconds": None},
                {"language": "python", "code": "print(1)", "timeout_seconds": True},
                {"language": "python", "code": "print(1)", "timeout_seconds": 0},
                {"language": "python", "code": "print(1)", "timeout_seconds": -5},
                {"language": "python", "code": "print(1)", "timeout_seconds": 999},
                {"language": "python", "code": "print(1)", "max_memory_mb": "big"},
                {"language": "python", "code": "print(1)", "max_memory_mb": 16},
                {"language": "python", "code": "print(1)", "max_memory_mb": 4096},
                {"language": "python", "code": "print(1)", "max_output_bytes": 0},
                {"language": "python", "code": "print(1)", "max_output_bytes": None},
                {"language": "python", "code": "print(1)", "max_output_bytes": 9999999},
            ]
            for bad in invalid_payloads:
                b_status, _ = _req("POST", "/execute", bad, auth="Bearer synthetic-stage-b1-token")
                assert b_status == 400, f"Expected 400 for {bad}, got {b_status}"
    finally:
        server.shutdown()
        server.server_close()


async def test_sandbox_client_requires_auth_token() -> None:
    from app.services.code_sandbox.client import SandboxNotConfiguredError, get_sandbox_status

    no_token_settings = _settings(
        sandbox_service_url="http://sandbox.internal:8080",
        sandbox_auth_token="",
    )
    st = get_sandbox_status(no_token_settings)
    assert st["configured"] is False
    assert "SANDBOX_AUTH_TOKEN" in st["missing_env_vars"]

    client = SandboxClient(no_token_settings)
    assert client.is_configured() is False
    with pytest.raises(SandboxNotConfiguredError, match="SANDBOX_AUTH_TOKEN"):
        await client.execute(language="python", code="print(1)")


def test_sandbox_handler_socket_timeout_and_stalled_body() -> None:
    from http.server import ThreadingHTTPServer
    import socket
    import threading
    import time
    import httpx

    mod = _load_sandbox_server()
    assert mod.SandboxHandler.timeout == 5

    observed_timeouts: list[float | None] = []

    class _FastTimeoutHandler(mod.SandboxHandler):
        timeout = 0.25

        def setup(self) -> None:
            super().setup()
            observed_timeouts.append(self.connection.gettimeout())

    server = ThreadingHTTPServer(("127.0.0.1", 0), _FastTimeoutHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with patch.object(mod, "AUTH_TOKEN", "synthetic-timeout-token"):
            # 1. Stalled body declaring Content-Length without sending bytes finishes quickly
            start = time.monotonic()
            with socket.create_connection(("127.0.0.1", port), timeout=2.0) as sock:
                sock.sendall(
                    b"POST /execute HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Authorization: Bearer synthetic-timeout-token\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 1024\r\n\r\n"
                )
                # Server must time out and close without stalling indefinitely
                sock.settimeout(2.0)
                chunk = sock.recv(1024)
                elapsed = time.monotonic() - start
            assert elapsed < 1.8
            assert observed_timeouts and observed_timeouts[0] == 0.25
            assert chunk == b"" or b"400" in chunk or b"408" in chunk or b"503" in chunk

            # 2. Oversized body rejection still returns 413 cleanly without TCP RST race
            big_sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
            try:
                big_sock.settimeout(2.0)
                big_sock.sendall(
                    b"POST /execute HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Authorization: Bearer synthetic-timeout-token\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 50000\r\n\r\n"
                )
                big_raw = big_sock.recv(4096)
            finally:
                big_sock.close()
            assert b" 413 " in big_raw.splitlines()[0]

            # 3. Normal authenticated execution still works
            with httpx.Client(trust_env=False, timeout=5) as http_client:
                ok_resp = http_client.post(
                    f"http://127.0.0.1:{port}/execute",
                    json={"language": "python", "code": "print(3 + 4)"},
                    headers={"Authorization": "Bearer synthetic-timeout-token"},
                )
                assert ok_resp.status_code == 200
                assert ok_resp.json()["stdout"].strip() == "7"
    finally:
        server.shutdown()
        server.server_close()


def test_sandbox_handler_drain_timeout_returns_without_sending_response() -> None:
    from http.server import ThreadingHTTPServer
    import socket
    import threading
    import time

    mod = _load_sandbox_server()
    drain_results: list[bool] = []
    sent_codes: list[int] = []

    class _RecordingTimeoutHandler(mod.SandboxHandler):
        timeout = 0.25

        def _drain_small_body(self) -> bool:
            ok = super()._drain_small_body()
            drain_results.append(ok)
            return ok

        def _send_json(self, code: int, payload: dict) -> None:
            sent_codes.append(code)
            super()._send_json(code, payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RecordingTimeoutHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with patch.object(mod, "AUTH_TOKEN", "synthetic-drain-token"):
            start = time.monotonic()
            with socket.create_connection(("127.0.0.1", port), timeout=2.0) as sock:
                sock.settimeout(2.0)
                sock.sendall(
                    b"POST /execute HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Authorization: Bearer wrong-token\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 512\r\n\r\n"
                )
                raw = sock.recv(1024)
                elapsed = time.monotonic() - start
            assert elapsed < 1.5
            assert raw == b""
            assert drain_results == [False]
            assert sent_codes == []
    finally:
        server.shutdown()
        server.server_close()


async def test_code_convert_valid_same_language_empty_unauth_and_unconfigured(
    async_client: AsyncClient,
) -> None:
    import json
    from app.api.code import get_code_llm_provider
    from app.services.ai.providers import LLMProvider, LLMResult

    class _FakeLLM(LLMProvider):
        provider_name = "gemini"
        model_name = "gemini-3.5-flash-lite"

        def __init__(self, configured: bool = True, reply_text: str = "") -> None:
            self._configured = configured
            self._reply_text = reply_text

        def is_configured(self) -> bool:
            return self._configured

        async def generate(self, *, system_prompt: str, history: list, user_message: str) -> LLMResult:
            return LLMResult(
                text=self._reply_text,
                provider=self.provider_name,
                model=self.model_name,
                prompt_tokens=10,
                completion_tokens=20,
                total_tokens=30,
                latency_ms=42,
            )

        async def stream(self, *, system_prompt: str, history: list, user_message: str):
            yield ""

    app.dependency_overrides[get_settings] = lambda: _settings()

    # Unauthenticated request -> 401
    unauth = await async_client.post(
        "/api/v1/code/convert",
        json={
            "source_language": "python",
            "target_language": "javascript",
            "code": "print(1)",
        },
    )
    assert unauth.status_code == 401

    headers = {"Authorization": f"Bearer {_token()}"}

    # Unconfigured AI provider -> 503
    app.dependency_overrides[get_code_llm_provider] = lambda: _FakeLLM(configured=False)
    unconf = await async_client.post(
        "/api/v1/code/convert",
        headers=headers,
        json={
            "source_language": "python",
            "target_language": "javascript",
            "code": "print(1)",
        },
    )
    assert unconf.status_code == 503
    assert "backend/.env" not in unconf.json()["error"]["message"]

    # Valid mocked conversion (also strips accidental markdown fences around converted_code)
    mock_payload = json.dumps(
        {
            "converted_code": "```javascript\nconsole.log('hi');\n```",
            "notes": ["Replaced Python print() with JavaScript console.log()."],
            "warnings": [],
        }
    )
    app.dependency_overrides[get_code_llm_provider] = lambda: _FakeLLM(
        configured=True, reply_text=mock_payload
    )

    same_lang = await async_client.post(
        "/api/v1/code/convert",
        headers=headers,
        json={
            "source_language": "python",
            "target_language": "python",
            "code": "print(1)",
        },
    )
    assert same_lang.status_code == 400

    empty_code = await async_client.post(
        "/api/v1/code/convert",
        headers=headers,
        json={
            "source_language": "python",
            "target_language": "java",
            "code": "   ",
        },
    )
    assert empty_code.status_code == 400

    oversized = await async_client.post(
        "/api/v1/code/convert",
        headers=headers,
        json={
            "source_language": "python",
            "target_language": "java",
            "code": "x" * 40_000,
        },
    )
    assert oversized.status_code == 413

    ok = await async_client.post(
        "/api/v1/code/convert",
        headers=headers,
        json={
            "source_language": "python",
            "target_language": "javascript",
            "code": "print('hi')",
            "language_preference": "en",
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["source_language"] == "python"
    assert body["target_language"] == "javascript"
    assert body["converted_code"] == "console.log('hi');"
    assert body["notes"] == ["Replaced Python print() with JavaScript console.log()."]
    assert body["warnings"] == []
