from fastapi import Request, HTTPException, Depends
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import logging

from app.services.database import get_db, set_tenant_context
from app.services.document_service import DocumentService
from app.services.search_service import SearchService
from app.services.cache_service import CacheService
from app.services.rate_limiter import RateLimiter
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Header names
TENANT_HEADER = "X-Tenant-ID"
API_KEY_HEADER = "X-API-Key"

# Global service instances (initialized in main.py)
search_service: Optional[SearchService] = None
cache_service: Optional[CacheService] = None
rate_limiter: Optional[RateLimiter] = None
document_service: Optional[DocumentService] = None


async def get_services():
    """Dependency to get service instances."""
    return document_service, search_service, cache_service, rate_limiter


async def extract_tenant_id(request: Request) -> str:
    """Extract and validate tenant ID from header."""
    tenant_id = request.headers.get(TENANT_HEADER)
    if not tenant_id:
        raise HTTPException(
            status_code=401,
            detail=f"Missing required header: {TENANT_HEADER}",
            headers={"WWW-Authenticate": "Tenant"}
        )
    return tenant_id


async def verify_tenant(
    request: Request,
    tenant_id: str = Depends(extract_tenant_id),
    db: AsyncSession = Depends(get_db)
) -> str:
    """Verify tenant exists and is active."""
    # Set tenant context for RLS
    await set_tenant_context(db, tenant_id)

    # Check tenant in database
    tenant = await document_service.get_tenant(db, tenant_id)
    if not tenant:
        raise HTTPException(
            status_code=403,
            detail="Invalid or inactive tenant"
        )

    if tenant.is_active != "true":
        raise HTTPException(
            status_code=403,
            detail="Tenant is inactive"
        )

    # Check rate limit
    limit, window = await rate_limiter.get_tenant_limits(tenant_id)
    allowed, headers = await rate_limiter.check_rate_limit(tenant_id, limit, window)

    # Add rate limit headers to request state for response
    request.state.rate_limit_headers = headers

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers=headers
        )

    return tenant_id


async def get_verified_tenant(
    request: Request,
    tenant_id: str = Depends(verify_tenant)
) -> str:
    """Get verified tenant ID (alias for clarity)."""
    return tenant_id