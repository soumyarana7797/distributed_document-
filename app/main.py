from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import structlog
import logging
import time

from app.config import get_settings
from app.services.database import init_db, close_db
from app.services.search_service import SearchService
from app.services.cache_service import CacheService
from app.services.rate_limiter import RateLimiter
from app.services.document_service import DocumentService
from app.api import documents, search, health
from app.middleware.tenant import (
    search_service, cache_service, rate_limiter, document_service
)

settings = get_settings()

# Configure structured logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logging.basicConfig(
    format="%(message)s",
    level=getattr(logging, settings.log_level),
)

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    global search_service, cache_service, rate_limiter, document_service

    logger.info("Starting application...")

    # Initialize services
    search_service = SearchService()
    await search_service.initialize()

    cache_service = CacheService()
    await cache_service.initialize()

    rate_limiter = RateLimiter()
    await rate_limiter.initialize()

    document_service = DocumentService(
        search_service=search_service,
        cache_service=cache_service,
        rate_limiter=rate_limiter
    )

    # Initialize database
    await init_db()

    # Store in app state for access in routes
    app.state.search_service = search_service
    app.state.cache_service = cache_service
    app.state.rate_limiter = rate_limiter
    app.state.document_service = document_service

    logger.info("Application started")

    yield

    # Shutdown
    logger.info("Shutting down application...")
    await close_db()
    await search_service.close()
    await cache_service.close()
    await rate_limiter.close()
    logger.info("Application stopped")


app = FastAPI(
    title="Distributed Document Search Service",
    description="Multi-tenant document search API with Elasticsearch, PostgreSQL, and Redis",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time

    # Add rate limit headers if present
    if hasattr(request.state, "rate_limit_headers"):
        for k, v in request.state.rate_limit_headers.items():
            response.headers[k] = v

    response.headers["X-Process-Time"] = str(process_time)

    logger.info(
        "request_completed",
        method=request.method,
        url=str(request.url),
        status_code=response.status_code,
        process_time_ms=int(process_time * 1000),
    )

    return response


# Exception handlers
@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return JSONResponse(
        status_code=404,
        content={"detail": "Not found", "path": str(request.url)}
    )


@app.exception_handler(500)
async def internal_error_handler(request: Request, exc):
    logger.error("internal_error", error=str(exc), path=str(request.url))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )


# Include routers
app.include_router(health.router)
app.include_router(documents.router)
app.include_router(search.router)


# Root endpoint
@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "Distributed Document Search Service",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=True,
        log_level=settings.log_level.lower()
    )