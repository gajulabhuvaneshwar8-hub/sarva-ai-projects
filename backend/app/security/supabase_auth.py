"""Supabase JWT verification and authenticated user dependencies for FastAPI."""

from dataclasses import dataclass
import logging
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models.entities import UserProfile

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)
_ALLOWED_SYMMETRIC_ALGS = ["HS256"]
_ALLOWED_ASYMMETRIC_ALGS = ["RS256", "ES256"]


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity extracted from a valid Supabase JWT."""

    id: UUID
    email: str | None
    role: str
    full_name: str | None
    claims: dict[str, Any]


class SupabaseJWTVerifier:
    """Verify Supabase access tokens via HS256 secret or asymmetric JWKS."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks_client: PyJWKClient | None = None
        jwks_url = settings.resolved_jwks_url
        if jwks_url:
            self._jwks_client = PyJWKClient(jwks_url, cache_keys=True, timeout=5)

    def _get_algorithm(self, token: str) -> str:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        if not isinstance(alg, str) or alg.lower() == "none":
            raise InvalidTokenError("Disallowed JWT algorithm.")
        return alg

    def verify(self, token: str) -> AuthenticatedUser:
        """Decode and cryptographically validate a Supabase JWT access token."""
        if not self._settings.supabase_auth_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication verification is not configured on the server.",
            )

        audience = self._settings.supabase_jwt_audience or "authenticated"
        secret = self._settings.supabase_jwt_secret.get_secret_value().strip()
        base_url = self._settings.supabase_url.strip().rstrip("/")
        expected_issuer = f"{base_url}/auth/v1" if base_url else None

        try:
            alg = self._get_algorithm(token)
            if alg in _ALLOWED_SYMMETRIC_ALGS:
                if not secret:
                    raise InvalidTokenError("HS256 secret is not configured.")
                decode_kwargs: dict[str, Any] = {
                    "algorithms": _ALLOWED_SYMMETRIC_ALGS,
                    "audience": audience,
                    "options": {"require": ["exp", "sub"]},
                }
                if expected_issuer:
                    decode_kwargs["issuer"] = expected_issuer
                    decode_kwargs["options"] = {"require": ["exp", "sub", "iss"]}
                claims = jwt.decode(
                    token,
                    secret,
                    **decode_kwargs,
                )
            elif alg in _ALLOWED_ASYMMETRIC_ALGS:
                if self._jwks_client is None:
                    raise InvalidTokenError("JWKS endpoint is not configured.")
                signing_key = self._jwks_client.get_signing_key_from_jwt(token)
                decode_kwargs = {
                    "algorithms": _ALLOWED_ASYMMETRIC_ALGS,
                    "audience": audience,
                    "options": {"require": ["exp", "sub"]},
                }
                if expected_issuer:
                    decode_kwargs["issuer"] = expected_issuer
                    decode_kwargs["options"] = {"require": ["exp", "sub", "iss"]}
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    **decode_kwargs,
                )
            else:
                raise InvalidTokenError("Unsupported JWT signing algorithm.")
        except (InvalidTokenError, PyJWKClientError) as exc:
            logger.warning("Rejected invalid Supabase token: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        sub = claims.get("sub")
        try:
            user_id = UUID(str(sub))
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token subject identifier.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        email = claims.get("email") if isinstance(claims.get("email"), str) else None
        role = claims.get("role") if isinstance(claims.get("role"), str) else "authenticated"
        user_meta = claims.get("user_metadata")
        full_name = None
        if isinstance(user_meta, dict) and isinstance(user_meta.get("full_name"), str):
            full_name = user_meta["full_name"].strip()[:120] or None

        return AuthenticatedUser(
            id=user_id,
            email=email,
            role=role,
            full_name=full_name,
            claims=claims,
        )


_verifier_cache: tuple[str, str, str, str, SupabaseJWTVerifier] | None = None


def get_jwt_verifier(settings: Settings = Depends(get_settings)) -> SupabaseJWTVerifier:
    """Return a cached SupabaseJWTVerifier matching current settings."""
    global _verifier_cache
    cache_key = (
        settings.supabase_url.strip().rstrip("/"),
        settings.resolved_jwks_url,
        settings.supabase_jwt_secret.get_secret_value(),
        settings.supabase_jwt_audience,
    )
    if _verifier_cache is None or _verifier_cache[:4] != cache_key:
        _verifier_cache = (*cache_key, SupabaseJWTVerifier(settings))
    return _verifier_cache[4]


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    verifier: SupabaseJWTVerifier = Depends(get_jwt_verifier),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing a valid Supabase Bearer JWT on protected routes."""
    if not settings.supabase_auth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured on the backend.",
        )

    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials are required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = verifier.verify(credentials.credentials)
    request.state.user_id = str(user.id)
    return user


async def ensure_user_profile(
    db: AsyncSession,
    auth_user: AuthenticatedUser,
) -> UserProfile:
    """Fetch or safely create a user_profiles record tied strictly to the verified JWT ID.

    Handles concurrent/duplicate profile creation (e.g., React StrictMode double calls
    or an auth.users trigger racing the first API request) without raising 500 errors
    or overwriting existing profile details.
    """
    result = await db.execute(select(UserProfile).where(UserProfile.id == auth_user.id))
    profile = result.scalar_one_or_none()
    if profile is None:
        profile = UserProfile(
            id=auth_user.id,
            email=auth_user.email,
            full_name=auth_user.full_name,
        )
        db.add(profile)
        try:
            await db.commit()
            await db.refresh(profile)
        except IntegrityError:
            await db.rollback()
            retry = await db.execute(select(UserProfile).where(UserProfile.id == auth_user.id))
            profile = retry.scalar_one_or_none()
            if profile is None:
                raise
    elif auth_user.email and profile.email != auth_user.email:
        profile.email = auth_user.email
        try:
            await db.commit()
            await db.refresh(profile)
        except IntegrityError:
            await db.rollback()
            retry = await db.execute(select(UserProfile).where(UserProfile.id == auth_user.id))
            profile = retry.scalar_one_or_none()
            if profile is None:
                raise
    return profile
