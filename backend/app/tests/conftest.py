"""Shared pytest fixtures for SarvaAI backend tests."""

import os

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("ENVIRONMENT", "test")

from app.main import app


@pytest.fixture
async def async_client() -> AsyncClient:
    """Return an async HTTP test client wired directly to the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
