"""Shared Redis-backed fixed-window limiter for login attempts."""

import asyncio
import hashlib
import time
from typing import Dict, Optional, Tuple

from fastapi import Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import ServiceUnavailableError, TooManyRequestsError
from app.core.logging import get_logger

logger = get_logger("app.auth.rate_limit")

_INCREMENT_FIXED_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


class LoginRateLimiter:
    """Count login attempts in shared IP and normalized-account buckets."""

    def __init__(
        self,
        redis_url: Optional[str],
        *,
        max_ip_attempts: int,
        max_account_attempts: int,
        window_seconds: int,
        redis_client=None,
        allow_dev_fallback: bool = False,
    ) -> None:
        self.redis_url = redis_url
        self.max_ip_attempts = max_ip_attempts
        self.max_account_attempts = max_account_attempts
        self.window_seconds = window_seconds
        self._redis: Optional[Redis] = redis_client
        self.allow_dev_fallback = allow_dev_fallback
        self._dev_buckets: Dict[str, Tuple[int, float]] = {}
        self._dev_lock = asyncio.Lock()
        self._warned_dev_fallback = False

    def _client(self) -> Redis:
        if self._redis is None:
            self._redis = Redis.from_url(
                self.redis_url,
                socket_connect_timeout=1,
                socket_timeout=1,
                decode_responses=True,
            )
        return self._redis

    async def _enforce_dev_in_memory(self, ip_key: str, account_key: str) -> Tuple[int, int]:
        now = time.monotonic()
        async with self._dev_lock:
            counts = []
            for bucket_key in (ip_key, account_key):
                count, expires_at = self._dev_buckets.get(bucket_key, (0, 0.0))
                if expires_at <= now:
                    count = 0
                    expires_at = now + float(self.window_seconds)
                count += 1
                self._dev_buckets[bucket_key] = (count, expires_at)
                counts.append(count)
            return counts[0], counts[1]

    async def enforce_attempt(self, client_ip: str, normalized_account: str) -> None:
        account_digest = hashlib.sha256(
            normalized_account.encode("utf-8")
        ).hexdigest()
        ip_key = f"sitesense:login-rate:v1:ip:{client_ip}"
        account_key = f"sitesense:login-rate:v1:account:{account_digest}"

        try:
            if not self.redis_url:
                raise ValueError("REDIS_URL is not configured")
            redis_client = self._client()
            ip_count = int(
                await redis_client.eval(
                    _INCREMENT_FIXED_WINDOW, 1, ip_key, self.window_seconds
                )
            )
            account_count = int(
                await redis_client.eval(
                    _INCREMENT_FIXED_WINDOW, 1, account_key, self.window_seconds
                )
            )
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            if not self.allow_dev_fallback:
                # Do not include connection details, identifiers, or credentials in logs.
                logger.error("Login rate-limit storage unavailable; rejecting login request.")
                raise ServiceUnavailableError() from None
            if not self._warned_dev_fallback:
                if not self.redis_url:
                    logger.info(
                        "REDIS_URL not set in local development; using in-memory fixed-window login rate limiter."
                    )
                else:
                    logger.warning(
                        f"Redis unavailable in local development ({type(exc).__name__}); using in-memory fixed-window login rate limiter."
                    )
                self._warned_dev_fallback = True
            ip_count, account_count = await self._enforce_dev_in_memory(ip_key, account_key)

        if (
            ip_count > self.max_ip_attempts
            or account_count > self.max_account_attempts
        ):
            raise TooManyRequestsError()

    async def aclose(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None


def get_login_rate_limiter(request: Request) -> LoginRateLimiter:
    return request.app.state.login_rate_limiter
