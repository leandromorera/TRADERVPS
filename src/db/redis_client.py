"""Redis client for caching system state and real-time data."""

import json
from typing import Any, Optional, Dict, List
from datetime import timedelta
import redis.asyncio as aioredis
from src.config import settings
from src.logger import get_logger

logger = get_logger(__name__)


class RedisClient:
    """Async Redis client for caching and real-time state."""

    def __init__(self):
        self.client: Optional[aioredis.Redis] = None
        self.default_ttl = 30  # seconds

    async def connect(self):
        """Establish connection to Redis."""
        try:
            redis_url = settings.redis_url
            self.client = aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=5,
                socket_keepalive=True,
            )
            await self.client.ping()
            logger.info("Connected to Redis successfully")
        except Exception as e:
            logger.error(f"Failed to connect to Redis: {e}")
            raise

    async def disconnect(self):
        """Close Redis connection."""
        if self.client:
            await self.client.close()
            logger.info("Disconnected from Redis")

    _NO_TTL = object()  # sentinel — pass as ttl= to persist indefinitely

    async def set(self, key: str, value: Any, ttl: Optional[int] = None):
        """Set a key-value pair with optional TTL.

        ttl omitted  → use self.default_ttl (30 s)
        ttl=<int>    → expire after that many seconds
        ttl=self._NO_TTL → no expiry (persist until deleted)
        """
        if not self.client:
            return
        try:
            serialized = json.dumps(value, default=str)
            if ttl is self._NO_TTL:
                await self.client.set(key, serialized)
            elif ttl is not None:
                await self.client.set(key, serialized, ex=ttl)
            else:
                await self.client.set(key, serialized, ex=self.default_ttl)
        except Exception as e:
            logger.error(f"Redis set error for key '{key}': {e}")

    async def get(self, key: str) -> Optional[Any]:
        """Get a value by key."""
        if not self.client:
            return None
        try:
            value = await self.client.get(key)
            if value:
                return json.loads(value)
            return None
        except Exception as e:
            logger.error(f"Redis get error for key '{key}': {e}")
            return None

    async def delete(self, key: str):
        """Delete a key."""
        if not self.client:
            return
        try:
            await self.client.delete(key)
        except Exception as e:
            logger.error(f"Redis delete error for key '{key}': {e}")

    async def publish(self, channel: str, message: Any):
        """Publish a message to a Redis channel."""
        if not self.client:
            return
        try:
            serialized = json.dumps(message, default=str)
            await self.client.publish(channel, serialized)
        except Exception as e:
            logger.error(f"Redis publish error on channel '{channel}': {e}")

    async def subscribe(self, channel: str):
        """Subscribe to a Redis channel (returns async iterator)."""
        if not self.client:
            return None
        pubsub = self.client.pubsub()
        await pubsub.subscribe(channel)
        return pubsub

    # --- Rate Limiting ---
    async def check_rate_limit(self, key: str, max_requests: int = 100, window_seconds: int = 60) -> bool:
        """Check if request is within rate limit. Returns True if allowed."""
        if not self.client:
            return True
        try:
            current = await self.client.incr(key)
            if current == 1:
                await self.client.expire(key, window_seconds)
            return current <= max_requests
        except Exception as e:
            logger.error(f"Rate limit check error: {e}")
            return True

    async def get_rate_limit_remaining(self, key: str, max_requests: int = 100) -> int:
        """Get remaining requests in current window."""
        if not self.client:
            return max_requests
        try:
            current = await self.client.get(key)
            if current is None:
                return max_requests
            remaining = max_requests - int(current)
            return max(0, remaining)
        except Exception as e:
            logger.error(f"Rate limit remaining error: {e}")
            return max_requests

    async def get_rate_limit_reset(self, key: str) -> int:
        """Get TTL in seconds until rate limit resets."""
        if not self.client:
            return 0
        try:
            ttl = await self.client.ttl(key)
            return max(0, ttl)
        except Exception as e:
            logger.error(f"Rate limit reset error: {e}")
            return 0

    # --- System state caching ---
    async def set_system_state(self, state: Dict[str, Any]):
        """Cache current system state."""
        await self.set("system:state", state, ttl=30)

    async def get_system_state(self) -> Optional[Dict[str, Any]]:
        """Get cached system state."""
        return await self.get("system:state")

    async def set_mode(self, mode: str):
        """Set operation mode in cache — persists until explicitly changed."""
        await self.set("system:mode", mode, ttl=self._NO_TTL)

    async def get_mode(self) -> Optional[str]:
        """Get cached operation mode."""
        return await self.get("system:mode")

    async def set_connection_status(self, connected: bool):
        """Set MT5 connection status."""
        await self.set("system:mt5_connected", connected, ttl=10)

    async def get_connection_status(self) -> Optional[bool]:
        """Get MT5 connection status."""
        return await self.get("system:mt5_connected")

    async def push_tick(self, symbol: str, tick_data: Dict[str, Any]):
        """Push latest tick to real-time stream."""
        await self.set(f"tick:{symbol}", tick_data, ttl=2)
        await self.publish(f"ticks:{symbol}", tick_data)

    async def get_latest_tick(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get latest tick for a symbol."""
        return await self.get(f"tick:{symbol}")

    async def push_signal(self, signal_data: Dict[str, Any]):
        """Push new signal to real-time stream."""
        await self.publish("signals:new", signal_data)

    async def push_decision(self, decision_data: Dict[str, Any]):
        """Push agent decision to real-time stream."""
        await self.publish("decisions:new", decision_data)

    async def push_alert(self, alert_data: Dict[str, Any]):
        """Push alert to real-time stream."""
        await self.publish("alerts:new", alert_data)


redis_client = RedisClient()
