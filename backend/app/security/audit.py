"""Audit logging helper for sensitive user actions."""

from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.entities import AuditLog
from app.security.client_ip import extract_client_ip


async def record_audit_event(
    db: AsyncSession,
    *,
    user_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    request: Request | None = None,
    metadata: dict[str, Any] | None = None,
    trust_proxy_headers: bool | None = None,
    trusted_proxy_cidrs: str | None = None,
) -> None:
    """Persist a non-sensitive audit log record for security traceability.

    Only consults `X-Forwarded-For` when proxy header trust is explicitly enabled
    (`TRUST_PROXY_HEADERS=true`) AND the immediate peer matches `TRUSTED_PROXY_CIDRS`.
    """
    ip_address = None
    if request is not None:
        settings = get_settings() if (trust_proxy_headers is None or trusted_proxy_cidrs is None) else None
        trust_proxy = (
            settings.trust_proxy_headers
            if trust_proxy_headers is None and settings is not None
            else bool(trust_proxy_headers)
        )
        cidrs = (
            settings.trusted_proxy_cidrs
            if trusted_proxy_cidrs is None and settings is not None
            else (trusted_proxy_cidrs or "")
        )
        resolved = extract_client_ip(
            request,
            trust_proxy_headers=trust_proxy,
            trusted_proxy_cidrs=cidrs,
        )
        if resolved != "unknown":
            ip_address = resolved[:64]

    entry = AuditLog(
        user_id=user_id,
        action=action[:100],
        resource_type=resource_type[:60],
        resource_id=resource_id[:100] if resource_id else None,
        ip_address=ip_address,
        metadata_json=metadata,
    )
    db.add(entry)
    await db.commit()
