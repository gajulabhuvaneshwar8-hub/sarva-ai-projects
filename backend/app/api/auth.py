"""Authentication status and user profile API endpoints."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.schemas.auth import AuthStatusResponse, UserProfileResponse, UserProfileUpdate
from app.security.audit import record_audit_event
from app.security.rate_limit import (
    rate_limit_dependency,
    user_rate_limit_dependency,
)
from app.security.supabase_auth import (
    AuthenticatedUser,
    ensure_user_profile,
    get_current_user,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get(
    "/status",
    response_model=AuthStatusResponse,
    summary="Supabase authentication readiness flags",
    dependencies=[Depends(rate_limit_dependency("auth"))],
)
async def auth_status(settings: Settings = Depends(get_settings)) -> AuthStatusResponse:
    """Return non-sensitive boolean flags for Supabase JWT configuration."""
    return AuthStatusResponse(
        supabase_auth_configured=settings.supabase_auth_configured,
        jwt_secret_configured=bool(settings.supabase_jwt_secret.get_secret_value().strip()),
        jwks_configured=bool(settings.resolved_jwks_url),
        audience=settings.supabase_jwt_audience,
    )


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Get authenticated user profile",
    dependencies=[
        Depends(rate_limit_dependency("auth")),
        Depends(user_rate_limit_dependency("auth")),
    ],
)
async def get_me(
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """Verify Supabase JWT and return (or initialize) the owner's profile."""
    profile = await ensure_user_profile(db, auth_user)
    return UserProfileResponse.model_validate(profile)


@router.patch(
    "/me",
    response_model=UserProfileResponse,
    summary="Update authenticated user profile",
    dependencies=[
        Depends(rate_limit_dependency("auth")),
        Depends(user_rate_limit_dependency("auth")),
    ],
)
async def update_me(
    payload: UserProfileUpdate,
    request: Request,
    auth_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """Update allowed preference fields for the authenticated user only."""
    profile = await ensure_user_profile(db, auth_user)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(profile, field, value)

    if updates:
        await db.commit()
        await db.refresh(profile)
        await record_audit_event(
            db,
            user_id=auth_user.id,
            action="profile.updated",
            resource_type="user_profile",
            resource_id=str(auth_user.id),
            request=request,
            metadata={"updated_fields": sorted(updates.keys())},
        )

    return UserProfileResponse.model_validate(profile)
