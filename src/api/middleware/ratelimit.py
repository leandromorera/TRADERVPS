"""Rate limiting middleware using Redis."""

from typing import Optional, Callable
from fastapi import Request, HTTPException, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.config import settings
from src.db.redis_client import redis_client
from src.logger import get_logger

logger = get_logger("ratelimit")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Rate limiting middleware using Redis INCR.
    Limits requests per user/IP to configurable requests per window.
    Returns 429 Too Many Requests with Retry-After header.
    """

    def __init__(
        self,
        app,
        max_requests: int = None,
        window_seconds: int = None,
    ):
        super().__init__(app)
        self.max_requests = max_requests or settings.rate_limit_requests
        self.window_seconds = window_seconds or settings.rate_limit_window_seconds

    async def dispatch(self, request: Request, call_next: Callable):
        # Skip rate limiting for health check and metrics
        if request.url.path in ("/api/v1/health", "/metrics"):
            return await call_next(request)

        # Get client identifier (user from JWT or IP)
        client_id = self._get_client_id(request)

        # Build Redis key
        key = f"ratelimit:{client_id}:{request.url.path}"

        # Check rate limit
        allowed = await redis_client.check_rate_limit(
            key=key,
            max_requests=self.max_requests,
            window_seconds=self.window_seconds,
        )

        if not allowed:
            remaining = await redis_client.get_rate_limit_remaining(key, self.max_requests)
            reset_ttl = await redis_client.get_rate_limit_reset(key)

            logger.warning(f"Rate limit exceeded for {client_id} on {request.url.path}")

            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": "Too many requests",
                    "retry_after_seconds": reset_ttl,
                },
                headers={
                    "Retry-After": str(reset_ttl),
                    "X-RateLimit-Limit": str(self.max_requests),
                    "X-RateLimit-Remaining": str(remaining),
                    "X-RateLimit-Reset": str(reset_ttl),
                },
            )

        # Process request
        response = await call_next(request)

        # Add rate limit headers
        remaining = await redis_client.get_rate_limit_remaining(key, self.max_requests)
        reset_ttl = await redis_client.get_rate_limit_reset(key)
        response.headers["X-RateLimit-Limit"] = str(self.max_requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset_ttl)

        return response

    def _get_client_id(self, request: Request) -> str:
        """Extract client identifier from request."""
        # Try to get user from JWT
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            try:
                from src.api.middleware.auth import decode_token
                payload = decode_token(auth_header[7:])
                if "sub" in payload:
                    return f"user:{payload['sub']}"
            except Exception:
                pass

        # Fall back to IP
        forwarded = request.headers.get("X-Forwarded-For", "")
        client_ip = forwarded.split(",")[0].strip() if forwarded else request.client.host
        return f"ip:{client_ip}"
