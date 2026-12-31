"""Structured logging configuration with secret redaction."""

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

_AUTH_HEADER_PATTERN = re.compile(
    r"(?i)(authorization)\s*[:=]\s*['\"]?(?:(?:bearer|basic)\s+)?([^\s,'\";]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_PROVIDER_PREFIX_PATTERN = re.compile(r"\b(?:AIza[0-9A-Za-z_-]{10,}|tvly-[0-9A-Za-z_-]{6,})")
_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|secret|password|token|authorization)\s*[:=]\s*['\"]?([^\s,'\";]+)"
)


def _redact_sensitive_text(message: str) -> str:
    sanitized = _AUTH_HEADER_PATTERN.sub(r"\1=[REDACTED]", message)
    sanitized = _BEARER_PATTERN.sub("[REDACTED]", sanitized)
    sanitized = _PROVIDER_PREFIX_PATTERN.sub("[REDACTED]", sanitized)
    sanitized = _SECRET_PATTERN.sub(r"\1=[REDACTED]", sanitized)
    return sanitized


class SecretRedactionFilter(logging.Filter):
    """Redact credential-like patterns from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        sanitized = _redact_sensitive_text(message)
        if sanitized != message:
            record.msg = sanitized
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """Emit structured single-line JSON log entries."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = record.request_id
        if record.exc_info:
            payload["exception"] = _redact_sensitive_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_level: str = "INFO") -> None:
    """Configure root logging with JSON formatting and secret redaction."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactionFilter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
