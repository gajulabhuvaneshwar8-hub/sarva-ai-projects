"""Remote sandbox HTTP client and static AST validator (ZERO local code execution)."""

import ast
from dataclasses import dataclass
import logging
import re
from urllib.parse import urlparse

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

SUPPORTED_SANDBOX_LANGUAGES = ("python",)
MAX_CODE_BYTES = 32_768
_TEMP_PATH_RE = re.compile(r"(/tmp/sbx_[A-Za-z0-9_]+|[A-Za-z]:\\[^\s'\"]+\\sbx_[A-Za-z0-9_]+)")


class SandboxError(Exception):
    """Base error for sandbox client failures."""


class SandboxNotConfiguredError(SandboxError):
    """Raised when SANDBOX_SERVICE_URL is missing or invalid."""


class SandboxTimeoutError(SandboxError):
    """Raised when the sandbox service times out."""


class SandboxRequestError(SandboxError):
    """Raised when the sandbox service returns an error or invalid response."""


@dataclass(frozen=True)
class CodeValidationResult:
    valid: bool
    language: str
    error_message: str | None = None
    error_line: int | None = None
    error_column: int | None = None


@dataclass(frozen=True)
class SandboxExecutionResult:
    execution_id: str
    status: str
    stdout: str
    stderr: str
    exit_code: int | None
    execution_time_ms: int
    language: str
    truncated: bool


def _sanitize_text(text: str, max_bytes: int) -> tuple[str, bool]:
    sanitized = _TEMP_PATH_RE.sub("<sandbox>", text)
    encoded = sanitized.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return sanitized, False
    return encoded[:max_bytes].decode("utf-8", errors="replace"), True


def validate_code_submission(language: str, code: str) -> CodeValidationResult:
    """Validate language, payload size, and static Python AST syntax WITHOUT executing code."""
    lang = (language or "").strip().lower()
    if lang not in SUPPORTED_SANDBOX_LANGUAGES:
        return CodeValidationResult(
            valid=False,
            language=lang or "unknown",
            error_message=f"Unsupported language '{lang}'. Currently supported: python.",
        )

    if not isinstance(code, str) or not code.strip():
        return CodeValidationResult(
            valid=False,
            language=lang,
            error_message="Code cannot be empty.",
        )

    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        return CodeValidationResult(
            valid=False,
            language=lang,
            error_message=f"Code exceeds maximum allowed size ({MAX_CODE_BYTES} bytes).",
        )

    try:
        # Static AST parsing only — never executes or compiles bytecode for execution.
        ast.parse(code)
    except SyntaxError as exc:
        return CodeValidationResult(
            valid=False,
            language=lang,
            error_message=f"SyntaxError: {exc.msg}",
            error_line=exc.lineno,
            error_column=exc.offset,
        )

    return CodeValidationResult(valid=True, language=lang)


def get_sandbox_status(settings: Settings) -> dict:
    raw_url = settings.sandbox_service_url.strip()
    parsed = urlparse(raw_url) if raw_url else None
    url_valid = bool(parsed and parsed.scheme in {"http", "https"} and parsed.hostname)
    token_present = bool(settings.sandbox_auth_token.get_secret_value().strip())
    missing: list[str] = []
    if not url_valid:
        missing.append("SANDBOX_SERVICE_URL")
    if not token_present:
        missing.append("SANDBOX_AUTH_TOKEN")
    return {
        "configured": url_valid and token_present,
        "supported_languages": list(SUPPORTED_SANDBOX_LANGUAGES),
        "limits": {
            "max_code_bytes": MAX_CODE_BYTES,
            "timeout_seconds": settings.sandbox_timeout_seconds,
            "max_memory_mb": settings.sandbox_max_memory_mb,
            "max_output_bytes": settings.sandbox_max_output_bytes,
        },
        "missing_env_vars": missing,
    }


class SandboxClient:
    """Async HTTP client talking strictly to the isolated sandbox service."""

    def __init__(self, settings: Settings) -> None:
        raw_url = settings.sandbox_service_url.strip().rstrip("/")
        parsed = urlparse(raw_url) if raw_url else None
        self._base_url = raw_url if (parsed and parsed.scheme in {"http", "https"} and parsed.hostname) else ""
        self._auth_token = settings.sandbox_auth_token.get_secret_value().strip()
        self._timeout_seconds = settings.sandbox_timeout_seconds
        self._max_memory_mb = settings.sandbox_max_memory_mb
        self._max_output_bytes = settings.sandbox_max_output_bytes

    def is_configured(self) -> bool:
        return bool(self._base_url and self._auth_token)

    async def execute(
        self,
        *,
        language: str,
        code: str,
        timeout_seconds: int | None = None,
    ) -> SandboxExecutionResult:
        if not self._base_url:
            raise SandboxNotConfiguredError(
                "Code sandbox service is not configured. Set SANDBOX_SERVICE_URL in backend/.env. "
                "Local host execution is intentionally disabled."
            )
        if not self._auth_token:
            raise SandboxNotConfiguredError(
                "Code sandbox authentication is not configured. Set SANDBOX_AUTH_TOKEN in backend/.env. "
                "Unauthenticated sandbox execution is disabled."
            )

        effective_timeout = max(
            1, min(timeout_seconds or self._timeout_seconds, self._timeout_seconds)
        )
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._auth_token}",
        }

        payload = {
            "language": language,
            "code": code,
            "timeout_seconds": effective_timeout,
            "max_memory_mb": self._max_memory_mb,
            "max_output_bytes": self._max_output_bytes,
        }

        try:
            async with httpx.AsyncClient(timeout=effective_timeout + 5) as client:
                response = await client.post(
                    f"{self._base_url}/execute",
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            raise SandboxTimeoutError(
                f"Sandbox execution timed out after {effective_timeout}s."
            ) from exc
        except httpx.RequestError as exc:
            raise SandboxRequestError(
                "Unable to reach the isolated code sandbox service."
            ) from exc

        if response.status_code >= 400:
            logger.warning("Sandbox service returned HTTP %s", response.status_code)
            raise SandboxRequestError(
                f"Sandbox service rejected the request (HTTP {response.status_code})."
            )

        data = response.json()
        if not isinstance(data, dict) or "execution_id" not in data or "status" not in data:
            raise SandboxRequestError("Sandbox service returned an invalid response payload.")

        stdout, out_trunc = _sanitize_text(str(data.get("stdout", "")), self._max_output_bytes)
        stderr, err_trunc = _sanitize_text(str(data.get("stderr", "")), self._max_output_bytes)

        return SandboxExecutionResult(
            execution_id=str(data["execution_id"]),
            status=str(data["status"]),
            stdout=stdout,
            stderr=stderr,
            exit_code=data.get("exit_code"),
            execution_time_ms=int(data.get("execution_time_ms") or 0),
            language=str(data.get("language") or language),
            truncated=bool(data.get("truncated")) or out_trunc or err_trunc,
        )
