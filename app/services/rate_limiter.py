import redis.asyncio as redis
from redis.asyncio import Redis
from typing import Optional, Tuple
import time
import logging
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class RateLimiter:
    def __init__(self):
        self.client: Optional[Redis] = None
        self.default_limit = settings.rate_limit_requests
        self.default_window = settings.rate_limit_window

    async def initialize(self):
        """Initialize Redis client for rate limiting."""
        self.client = redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
        )
        await self.client.ping()
        logger.info("Rate limiter Redis connected")

    async def close(self):
        """Close Redis client."""
        if self.client:
            await self.client.close()

    def _get_key(self, tenant_id: str, window: int) -> str:
        """Generate rate limit key with current window."""
        current_window = int(time.time() // window)
        return f"ratelimit:{tenant_id}:{window}:{current_window}"

    async def check_rate_limit(
        self,
        tenant_id: str,
        limit: int = None,
        window: int = None
    ) -> Tuple[bool, dict]:
        """
        Check if request is within rate limit.
        Returns (allowed, headers_dict)
        """
        limit = limit or self.default_limit
        window = window or self.default_window
        key = self._get_key(tenant_id, window)

        try:
            # Use Lua script for atomic increment with expiry
            lua_script = """
            local current = redis.call('INCR', KEYS[1])
            if current == 1 then
                redis.call('EXPIRE', KEYS[1], ARGV[1])
            end
            return current
            """
            script = self.client.register_script(lua_script)
            current = await script(keys=[key], args=[window])

            remaining = max(0, limit - current)
            reset_time = int(time.time()) + window

            headers = {
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": str(remaining),
                "X-RateLimit-Reset": str(reset_time),
            }

            allowed = current <= limit
            return allowed, headers

        except Exception as e:
            logger.error(f"Rate limit check failed: {e}")
            # Fail open - allow request if rate limiter fails
            return True, {
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": str(limit),
                "X-RateLimit-Reset": str(int(time.time()) + window),
            }

    async def get_tenant_limits(self, tenant_id: str) -> Tuple[int, int]:
        """Get tenant-specific rate limits from cache or defaults."""
        # In production, fetch from tenant config in DB/Redis
        # For now, use defaults
        return self.default_limit, self.default_window