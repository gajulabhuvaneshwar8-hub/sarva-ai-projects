"""Typed, environment-based application configuration for SarvaAI."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.security.client_ip import parse_trusted_proxy_cidrs

_DEV_DB_PASSWORD = "sarvaai_dev_password"

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=_BACKEND_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "SarvaAI"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database (Supabase PostgreSQL / local PostgreSQL + pgvector)
    database_url: str = (
        "postgresql+asyncpg://sarvaai:sarvaai_dev_password@localhost:5432/sarvaai"
    )
    database_sync_url: str = (
        "postgresql+psycopg://sarvaai:sarvaai_dev_password@localhost:5432/sarvaai"
    )

    # Security / Rate Limiting
    secret_key: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=5, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    cookie_secure: bool = False
    rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    auth_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)
    expensive_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)
    agriculture_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    trust_proxy_headers: bool = False
    trusted_proxy_cidrs: str = ""
    # Optional shared Redis/Upstash REST credentials for multi-worker distributed rate limiting.
    redis_rest_url: SecretStr = SecretStr("")
    redis_rest_token: SecretStr = SecretStr("")
    redis_rate_limit_timeout_seconds: float = Field(default=2.0, ge=0.2, le=10.0)
    rate_limit_fail_closed_in_production: bool = True

    # Supabase Auth & JWT Verification
    supabase_url: str = ""
    supabase_anon_key: SecretStr = SecretStr("")
    supabase_service_role_key: SecretStr = SecretStr("")
    supabase_jwt_secret: SecretStr = SecretStr("")
    supabase_jwt_audience: str = "authenticated"
    supabase_jwks_url: str = ""

    # AI Provider Configuration
    ai_provider: Literal["gemini", "openai", "anthropic"] = "gemini"
    ai_model: str = ""
    ai_vision_model: str = ""
    ai_embedding_model: str = ""
    ai_embedding_dimensions: int = Field(default=768, ge=64, le=4096)
    ai_request_timeout_seconds: float = Field(default=45.0, ge=5.0, le=300.0)
    ai_max_retries: int = Field(default=2, ge=0, le=5)

    # AI Provider Secrets
    gemini_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")

    # External Providers
    weather_provider: str = "open-meteo"
    weather_api_key: SecretStr = SecretStr("")
    weather_units: Literal["metric", "imperial"] = "metric"
    search_provider: str = "tavily"
    search_api_key: SecretStr = SecretStr("")

    # Uploads & RAG Processing
    max_upload_size_mb: int = Field(default=20, ge=1, le=200)
    upload_storage_dir: str = "./uploads"
    rag_chunk_size: int = Field(default=1000, ge=200, le=4000)
    rag_chunk_overlap: int = Field(default=180, ge=0, le=1000)
    rag_max_chunks_per_doc: int = Field(default=500, ge=10, le=5000)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_min_similarity: float = Field(default=0.35, ge=0.0, le=1.0)
    rag_processing_timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0)

    # Code Sandbox
    sandbox_service_url: str = ""
    sandbox_auth_token: SecretStr = SecretStr("")
    sandbox_timeout_seconds: int = Field(default=10, ge=1, le=60)
    sandbox_max_memory_mb: int = Field(default=256, ge=64, le=2048)
    sandbox_max_output_bytes: int = Field(default=65536, ge=1024, le=1048576)

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}")
        return upper

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def validate_trusted_proxy_cidrs(cls, value: str) -> str:
        parse_trusted_proxy_cidrs(value)
        return value.strip()

    def validate_production_security(self) -> None:
        """Fail fast on insecure or incomplete production security configuration."""
        if not self.is_production:
            return
        if any(origin == "*" for origin in self.cors_origin_list):
            raise ValueError(
                "Wildcard '*' CORS origin is not allowed when ENVIRONMENT=production."
            )
        raw_url = self.supabase_url.strip()
        if not raw_url:
            raise ValueError(
                "SUPABASE_URL must be configured with a valid HTTPS URL when ENVIRONMENT=production."
            )
        if any(ch.isspace() for ch in raw_url):
            raise ValueError(
                "SUPABASE_URL must not contain whitespace when ENVIRONMENT=production."
            )
        parsed = urlparse(raw_url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError(
                "SUPABASE_URL must be a valid HTTPS origin without credentials, query, fragment, or path when ENVIRONMENT=production."
            )
        if not self.supabase_auth_configured:
            raise ValueError(
                "Supabase authentication verification must be configured when ENVIRONMENT=production."
            )
        self._validate_production_database_url(self.database_url, "DATABASE_URL")
        self._validate_production_database_url(self.database_sync_url, "DATABASE_SYNC_URL")

    @staticmethod
    def _validate_production_database_url(raw_db_url: str, env_name: str) -> None:
        if not raw_db_url or not raw_db_url.strip():
            raise ValueError(f"{env_name} must be configured when ENVIRONMENT=production.")
        try:
            parsed = make_url(raw_db_url.strip())
        except Exception as exc:
            raise ValueError(
                f"{env_name} must be a valid database URL when ENVIRONMENT=production."
            ) from exc
        password = parsed.password
        if password is not None:
            if password == _DEV_DB_PASSWORD or unquote(password) == _DEV_DB_PASSWORD:
                raise ValueError(
                    f"{env_name} must not use the default development password when ENVIRONMENT=production."
                )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def resolved_jwks_url(self) -> str:
        if self.supabase_jwks_url.strip():
            return self.supabase_jwks_url.strip()
        base = self.supabase_url.strip().rstrip("/")
        if base:
            return f"{base}/auth/v1/.well-known/jwks.json"
        return ""

    @property
    def supabase_auth_configured(self) -> bool:
        return bool(self.supabase_jwt_secret.get_secret_value().strip() or self.resolved_jwks_url)

    def provider_status(self) -> dict[str, bool]:
        """Return non-sensitive boolean flags indicating configured integrations."""
        weather_provider = self.weather_provider.strip().lower()
        weather_key_present = bool(self.weather_api_key.get_secret_value().strip())
        weather_configured = (
            weather_provider == "open-meteo"
            or (weather_provider == "openweathermap" and weather_key_present)
        )
        raw_sandbox_url = self.sandbox_service_url.strip()
        parsed_sandbox = urlparse(raw_sandbox_url) if raw_sandbox_url else None
        sandbox_url_valid = bool(
            parsed_sandbox
            and parsed_sandbox.scheme in {"http", "https"}
            and parsed_sandbox.hostname
        )
        sandbox_token_present = bool(self.sandbox_auth_token.get_secret_value().strip())
        redis_configured = bool(
            self.redis_rest_url.get_secret_value().strip()
            and self.redis_rest_token.get_secret_value().strip()
        )
        return {
            "secret_key": bool(self.secret_key.get_secret_value().strip()),
            "supabase_auth": bool(
                self.supabase_url.strip() and self.supabase_anon_key.get_secret_value().strip()
            ),
            "supabase_jwt_verification": self.supabase_auth_configured,
            "supabase_jwt_secret": bool(self.supabase_jwt_secret.get_secret_value().strip()),
            "supabase_jwks": bool(self.resolved_jwks_url),
            "gemini_api_key": bool(self.gemini_api_key.get_secret_value().strip()),
            "openai_api_key": bool(self.openai_api_key.get_secret_value().strip()),
            "anthropic_api_key": bool(self.anthropic_api_key.get_secret_value().strip()),
            "weather": weather_configured,
            "weather_api_key": weather_key_present,
            "search_api_key": bool(self.search_api_key.get_secret_value().strip()),
            "sandbox_service_url": sandbox_url_valid,
            "sandbox_auth_token": sandbox_token_present,
            "sandbox_configured": sandbox_url_valid and sandbox_token_present,
            "redis_rate_limit": redis_configured,
        }

    def missing_credentials(self) -> list[str]:
        """Return environment variable names for integrations not yet configured."""
        labels = {
            "supabase_auth": "SUPABASE_URL / SUPABASE_ANON_KEY",
            "supabase_jwt_verification": "SUPABASE_JWT_SECRET (or SUPABASE_URL for JWKS)",
            "gemini_api_key": "GEMINI_API_KEY",
            "openai_api_key": "OPENAI_API_KEY",
            "anthropic_api_key": "ANTHROPIC_API_KEY",
            "search_api_key": "SEARCH_API_KEY",
            "sandbox_service_url": "SANDBOX_SERVICE_URL",
            "sandbox_auth_token": "SANDBOX_AUTH_TOKEN",
        }
        status = self.provider_status()
        missing = [env_name for key, env_name in labels.items() if not status.get(key, False)]
        if self.weather_provider.strip().lower() == "openweathermap" and not status.get(
            "weather_api_key", False
        ):
            missing.append("WEATHER_API_KEY")
        if (
            self.is_production
            and self.rate_limit_fail_closed_in_production
            and not status.get("redis_rate_limit", False)
        ):
            missing.append("REDIS_REST_URL / REDIS_REST_TOKEN")
        return missing


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
