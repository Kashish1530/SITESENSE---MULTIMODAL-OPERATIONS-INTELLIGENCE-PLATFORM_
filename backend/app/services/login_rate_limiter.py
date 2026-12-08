"""Shared Redis-backed fixed-window limiter for login attempts."""

import hashlib
from typing import Optional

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
    ) -> None:
        self.redis_url = redis_url
        self.max_ip_attempts = max_ip_attempts
        self.max_account_attempts = max_account_attempts
        self.window_seconds = window_seconds
        self._redis: Optional[Redis] = redis_client

    def _client(self) -> Redis:
        if self._redis is None:
            self._redis = Redis.from_url(
                self.redis_url,
                socket_connect_timeout=1,
                socket_timeout=1,
                decode_responses=True,
            )
        return self._redis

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
        except (RedisError, OSError, TimeoutError, ValueError):
            # Do not include connection details, identifiers, or credentials in logs.
            logger.error("Login rate-limit storage unavailable; rejecting login request.")
            raise ServiceUnavailableError() from None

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
