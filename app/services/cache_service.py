import redis.asyncio as redis
from redis.asyncio import Redis
from typing import Optional, Any, List
import json
import logging
import hashlib
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class CacheService:
    def __init__(self):
        self.client: Optional[Redis] = None

    async def initialize(self):
        """Initialize Redis client."""
        self.client = redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=50,
        )
        await self.client.ping()
        logger.info("Redis connected")

    async def close(self):
        """Close Redis client."""
        if self.client:
            await self.client.close()

    def _search_key(self, tenant_id: str, query: str, page: int, size: int, filters: dict = None) -> str:
        """Generate cache key for search."""
        filter_str = json.dumps(filters, sort_keys=True) if filters else ""
        key_data = f"{tenant_id}:{query}:{page}:{size}:{filter_str}"
        return f"search:{hashlib.sha256(key_data.encode()).hexdigest()[:32]}"

    def _doc_key(self, tenant_id: str, doc_id: str) -> str:
        """Generate cache key for document."""
        return f"doc:{tenant_id}:{doc_id}"

    async def get_search(self, tenant_id: str, query: str, page: int, size: int, filters: dict = None) -> Optional[dict]:
        """Get cached search results."""
        key = self._search_key(tenant_id, query, page, size, filters)
        try:
            data = await self.client.get(key)
            if data:
                return json.loads(data)
        except Exception as e:
            logger.warning(f"Cache get failed: {e}")
        return None

    async def set_search(self, tenant_id: str, query: str, page: int, size: int, filters: dict, results: dict, ttl: int = None):
        """Cache search results."""
        key = self._search_key(tenant_id, query, page, size, filters)
        ttl = ttl or settings.cache_ttl_search
        try:
            await self.client.setex(key, ttl, json.dumps(results))
        except Exception as e:
            logger.warning(f"Cache set failed: {e}")

    async def get_document(self, tenant_id: str, doc_id: str) -> Optional[dict]:
        """Get cached document."""
        key = self._doc_key(tenant_id, doc_id)
        try:
            data = await self.client.get(key)
            if data:
                return json.loads(data)
        except Exception as e:
            logger.warning(f"Cache get failed: {e}")
        return None

    async def set_document(self, tenant_id: str, doc_id: str, document: dict, ttl: int = None):
        """Cache document."""
        key = self._doc_key(tenant_id, doc_id)
        ttl = ttl or settings.cache_ttl_document
        try:
            await self.client.setex(key, ttl, json.dumps(document, default=str))
        except Exception as e:
            logger.warning(f"Cache set failed: {e}")

    async def invalidate_document(self, tenant_id: str, doc_id: str):
        """Invalidate document cache."""
        key = self._doc_key(tenant_id, doc_id)
        try:
            await self.client.delete(key)
            # Also invalidate search caches for this tenant (pattern-based)
            # In production, use Redis pub/sub or tags for better invalidation
            pattern = f"search:*"
            # Note: SCAN + DEL for production, here we just delete the doc key
        except Exception as e:
            logger.warning(f"Cache invalidate failed: {e}")

    async def invalidate_tenant_searches(self, tenant_id: str):
        """Invalidate all search caches for a tenant (use with caution)."""
        try:
            pattern = f"search:*{tenant_id}*"
            cursor = 0
            while True:
                cursor, keys = await self.client.scan(cursor, match=pattern, count=100)
                if keys:
                    await self.client.delete(*keys)
                if cursor == 0:
                    break
        except Exception as e:
            logger.warning(f"Cache invalidate tenant failed: {e}")

    async def health_check(self) -> dict:
        """Check Redis health."""
        try:
            import time
            start = time.time()
            await self.client.ping()
            latency = int((time.time() - start) * 1000)
            return {"status": "healthy", "latency_ms": latency}
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}