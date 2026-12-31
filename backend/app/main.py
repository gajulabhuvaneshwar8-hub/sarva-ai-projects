"""FastAPI application factory for SarvaAI."""

import logging
import re
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.agriculture import router as agriculture_router
from app.api.analytics import router as analytics_router
from app.api.astrology import router as astrology_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.code import router as code_router
from app.api.documents import router as documents_router
from app.api.exam_prep import router as exam_prep_router
from app.api.health import router as health_router
from app.api.research import router as research_router
from app.api.study import router as study_router
from app.api.vision import router as vision_router
from app.api.voice import router as voice_router
from app.api.weather import router as weather_router
from app.api.workspace import router as workspace_router
from app.config import get_settings
from app.database import dispose_engine
from app.security.rate_limit import async_close_rate_limit_client
from app.services.weather.providers import async_close_weather_client
from app.utils.exceptions import register_exception_handlers
from app.utils.logging import configure_logging

logger = logging.getLogger(__name__)
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info(
        "Starting %s v%s in %s mode",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )
    yield
    await async_close_weather_client()
    await async_close_rate_limit_client()
    await dispose_engine()
    logger.info("Shutdown complete for %s", settings.app_name)


def create_app() -> FastAPI:
    """Build and configure the SarvaAI FastAPI application."""
    settings = get_settings()
    settings.validate_production_security()
    cors_origins = settings.cors_origin_list

    docs_paths = (
        set()
        if settings.is_production
        else {"/docs", "/docs/oauth2-redirect", "/redoc", f"{settings.api_v1_prefix}/openapi.json"}
    )

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="One AI. Every Question. Every Language. Every Solution.",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else f"{settings.api_v1_prefix}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-CSRF-Token"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(
        request: Request, call_next
    ) -> Response:
        raw_request_id = request.headers.get("X-Request-ID")
        request_id = (
            raw_request_id
            if raw_request_id and _REQUEST_ID_RE.fullmatch(raw_request_id)
            else str(uuid.uuid4())
        )
        request.state.request_id = request_id
        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        if request.url.path not in docs_paths:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        return response

    register_exception_handlers(app)
    app.include_router(health_router, prefix=settings.api_v1_prefix)
    app.include_router(auth_router, prefix=settings.api_v1_prefix)
    app.include_router(chat_router, prefix=settings.api_v1_prefix)
    app.include_router(research_router, prefix=settings.api_v1_prefix)
    app.include_router(study_router, prefix=settings.api_v1_prefix)
    app.include_router(weather_router, prefix=settings.api_v1_prefix)
    app.include_router(agriculture_router, prefix=settings.api_v1_prefix)
    app.include_router(astrology_router, prefix=settings.api_v1_prefix)
    app.include_router(analytics_router, prefix=settings.api_v1_prefix)
    app.include_router(code_router, prefix=settings.api_v1_prefix)
    app.include_router(documents_router, prefix=settings.api_v1_prefix)
    app.include_router(exam_prep_router, prefix=settings.api_v1_prefix)
    app.include_router(vision_router, prefix=settings.api_v1_prefix)
    app.include_router(voice_router, prefix=settings.api_v1_prefix)
    app.include_router(workspace_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
