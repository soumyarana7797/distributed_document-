from fastapi import APIRouter, Request
from datetime import datetime

from app.config import get_settings
from app.models import HealthResponse, HealthDependency
from app.services.search_service import SearchService
from app.services.cache_service import CacheService

router = APIRouter(prefix="/health", tags=["health"])
settings = get_settings()


@router.get(
    "",
    response_model=HealthResponse,
    summary="Health check",
    description="Check health of service and all dependencies."
)
async def health_check(request: Request):
    """Full health check with dependency status."""
    search_service: SearchService = request.app.state.search_service
    cache_service: CacheService = request.app.state.cache_service

    # Check dependencies in parallel
    import asyncio
    es_health, redis_health = await asyncio.gather(
        search_service.health_check(),
        cache_service.health_check(),
        return_exceptions=True
    )

    # Handle exceptions
    if isinstance(es_health, Exception):
        es_health = {"status": "unhealthy", "error": str(es_health)}
    if isinstance(redis_health, Exception):
        redis_health = {"status": "unhealthy", "error": str(redis_health)}

    # PostgreSQL check
    pg_health = {"status": "healthy", "latency_ms": 0}
    try:
        from app.services.database import engine
        from sqlalchemy import text
        import time
        start = time.time()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        pg_health["latency_ms"] = int((time.time() - start) * 1000)
    except Exception as e:
        pg_health = {"status": "unhealthy", "error": str(e)}

    # Determine overall status
    all_healthy = all(
        h.get("status") == "healthy"
        for h in [es_health, redis_health, pg_health]
    )

    return HealthResponse(
        status="healthy" if all_healthy else "degraded",
        timestamp=datetime.utcnow(),
        version="1.0.0",
        dependencies={
            "elasticsearch": HealthDependency(**es_health),
            "redis": HealthDependency(**redis_health),
            "postgresql": HealthDependency(**pg_health),
        }
    )


@router.get(
    "/ready",
    summary="Readiness probe",
    description="Kubernetes readiness probe - checks if service can handle requests."
)
async def readiness_check(request: Request):
    """Readiness probe."""
    search_service: SearchService = request.app.state.search_service
    cache_service: CacheService = request.app.state.cache_service

    try:
        es_health = await search_service.health_check()
        redis_health = await cache_service.health_check()

        if es_health.get("status") == "healthy" and redis_health.get("status") == "healthy":
            return {"status": "ready"}
        else:
            return {"status": "not ready", "details": {"es": es_health, "redis": redis_health}}
    except Exception:
        return {"status": "not ready"}


@router.get(
    "/live",
    summary="Liveness probe",
    description="Kubernetes liveness probe - checks if service is alive."
)
async def liveness_check():
    """Liveness probe."""
    return {"status": "alive"}