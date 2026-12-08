"""
Per-user and per-endpoint Rate Limiting and Daily Quota Backstop (Feature 5.6).

Prevents runaway agent loops, rapid retries, or bulk upload floods from degrading
the service or driving up unbounded LLM / storage / compute costs.
"""

from collections import defaultdict, deque
from datetime import datetime, timezone
import math
import threading
import time
from typing import Any, Deque, Dict, Optional, Tuple

from app.config.settings import get_settings
from app.core.exceptions import TooManyRequestsError


class RateLimitService:
    """Thread-safe sliding-window rate limiter and daily per-user quota tracker."""

    _lock = threading.Lock()
    # Keyed by (user_key, endpoint_bucket) -> timestamps in monotonic seconds
    _windows: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
    # Keyed by (user_key, quota_bucket, yyyy_mm_dd) -> integer count consumed
    _daily_usage: Dict[Tuple[str, str, str], int] = defaultdict(int)

    @classmethod
    def reset(cls) -> None:
        """Clear all rate limit windows and daily quotas (used by tests/diagnostics)."""
        with cls._lock:
            cls._windows.clear()
            cls._daily_usage.clear()

    @staticmethod
    def _today_key() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @classmethod
    def enforce(
        cls,
        *,
        user_key: str,
        bucket: str,
        limit: int,
        window_seconds: Optional[int] = None,
        cost: int = 1,
        daily_quota: Optional[int] = None,
        quota_bucket: Optional[str] = None,
        endpoint_label: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Check sliding-window rate limit AND optional daily quota for `(user_key, bucket)`.
        Raises TooManyRequestsError (429) with Retry-After + X-RateLimit-* headers when exceeded.
        Returns headers dict on success.
        """
        settings = get_settings()
        if not getattr(settings, "RATE_LIMIT_ENABLED", True):
            return {}

        win = max(1, int(window_seconds or settings.RATE_LIMIT_WINDOW_SECONDS or 60))
        eff_limit = max(1, int(limit))
        eff_cost = max(1, int(cost))
        target_label = endpoint_label or bucket
        now = time.monotonic()
        cutoff = now - win
        today = cls._today_key()
        q_bucket = quota_bucket or bucket

        with cls._lock:
            # 1. Check daily quota before consuming sliding window capacity
            if daily_quota is not None:
                eff_quota = max(1, int(daily_quota))
                q_key = (user_key, q_bucket, today)
                used_today = cls._daily_usage[q_key]
                if used_today + eff_cost > eff_quota:
                    now_utc = datetime.now(timezone.utc)
                    seconds_to_midnight = max(
                        1,
                        int(
                            (
                                now_utc.replace(hour=23, minute=59, second=59) - now_utc
                            ).total_seconds()
                        )
                        + 1,
                    )
                    headers = {
                        "Retry-After": str(seconds_to_midnight),
                        "X-RateLimit-Limit": str(eff_limit),
                        "X-RateLimit-Remaining": "0",
                        "X-Quota-Limit": str(eff_quota),
                        "X-Quota-Remaining": str(max(0, eff_quota - used_today)),
                    }
                    raise TooManyRequestsError(
                        message=(
                            f"Daily {target_label} quota exceeded: {used_today}/{eff_quota} units used today. "
                            f"Requested {eff_cost} additional unit(s). Please retry after daily reset."
                        ),
                        detail={
                            "limit_type": "daily_quota",
                            "bucket": q_bucket,
                            "user_key": user_key,
                            "quota_limit": eff_quota,
                            "quota_used": used_today,
                            "requested_units": eff_cost,
                            "resets_in_seconds": seconds_to_midnight,
                        },
                        headers=headers,
                    )

            # 2. Check per-user & per-endpoint sliding-window limit
            win_key = (user_key, bucket)
            dq = cls._windows[win_key]
            while dq and dq[0] <= cutoff:
                dq.popleft()

            current_count = len(dq)
            if current_count + eff_cost > eff_limit:
                oldest = dq[0] if dq else now
                retry_after = max(1, int(math.ceil(win - (now - oldest))))
                headers = {
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(eff_limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(retry_after),
                }
                if daily_quota is not None:
                    headers["X-Quota-Limit"] = str(int(daily_quota))
                    headers["X-Quota-Remaining"] = str(
                        max(0, int(daily_quota) - cls._daily_usage[(user_key, q_bucket, today)])
                    )
                raise TooManyRequestsError(
                    message=(
                        f"Rate limit exceeded for '{target_label}': maximum {eff_limit} request(s) per {win}s. "
                        f"Retry after {retry_after}s."
                    ),
                    detail={
                        "limit_type": "rate_limit",
                        "bucket": bucket,
                        "endpoint": target_label,
                        "user_key": user_key,
                        "limit": eff_limit,
                        "window_seconds": win,
                        "current_usage": current_count,
                        "requested_units": eff_cost,
                        "retry_after_seconds": retry_after,
                    },
                    headers=headers,
                )

            # 3. Record usage atomically
            for _ in range(eff_cost):
                dq.append(now)

            if daily_quota is not None:
                cls._daily_usage[(user_key, q_bucket, today)] += eff_cost

            remaining = max(0, eff_limit - len(dq))
            reset_after = max(1, int(math.ceil(win - (now - dq[0])))) if dq else win
            out_headers = {
                "X-RateLimit-Limit": str(eff_limit),
                "X-RateLimit-Remaining": str(remaining),
                "X-RateLimit-Reset": str(reset_after),
            }
            if daily_quota is not None:
                eff_quota = max(1, int(daily_quota))
                used_now = cls._daily_usage[(user_key, q_bucket, today)]
                out_headers["X-Quota-Limit"] = str(eff_quota)
                out_headers["X-Quota-Remaining"] = str(max(0, eff_quota - used_now))
            return out_headers

    @classmethod
    def get_user_status(cls, user_key: str) -> Dict[str, Any]:
        """Return active per-bucket usage & daily quota snapshot for a user."""
        settings = get_settings()
        win = max(1, int(settings.RATE_LIMIT_WINDOW_SECONDS or 60))
        now = time.monotonic()
        cutoff = now - win
        today = cls._today_key()

        buckets = {
            "agent": (settings.RATE_LIMIT_AGENT_PER_USER, settings.QUOTA_DAILY_AGENT_REQUESTS_PER_USER),
            "upload": (settings.RATE_LIMIT_UPLOAD_PER_USER, settings.QUOTA_DAILY_UPLOAD_FILES_PER_USER),
            "report": (settings.RATE_LIMIT_REPORT_PER_USER, None),
            "general": (settings.RATE_LIMIT_GENERAL_PER_USER, None),
        }

        with cls._lock:
            snapshot: Dict[str, Any] = {"user_key": user_key, "window_seconds": win, "buckets": {}}
            for bname, (r_limit, d_quota) in buckets.items():
                dq = cls._windows.get((user_key, bname))
                active_cnt = sum(1 for ts in (dq or ()) if ts > cutoff)
                entry: Dict[str, Any] = {
                    "rate_limit": int(r_limit),
                    "window_used": active_cnt,
                    "window_remaining": max(0, int(r_limit) - active_cnt),
                }
                if d_quota is not None:
                    d_used = cls._daily_usage.get((user_key, bname, today), 0)
                    entry["daily_quota"] = int(d_quota)
                    entry["daily_used"] = d_used
                    entry["daily_remaining"] = max(0, int(d_quota) - d_used)
                snapshot["buckets"][bname] = entry
            return snapshot

    @classmethod
    def consume_extra_daily_quota(
        cls,
        *,
        user_key: str,
        quota_bucket: str,
        daily_quota: int,
        units: int,
        endpoint_label: Optional[str] = None,
    ) -> None:
        """Consume additional daily quota units (e.g. multi-file batch uploads)."""
        settings = get_settings()
        if not getattr(settings, "RATE_LIMIT_ENABLED", True) or units <= 0:
            return
        eff_quota = max(1, int(daily_quota))
        today = cls._today_key()
        target_label = endpoint_label or quota_bucket
        with cls._lock:
            q_key = (user_key, quota_bucket, today)
            used_today = cls._daily_usage[q_key]
            if used_today + units > eff_quota:
                raise TooManyRequestsError(
                    message=(
                        f"Daily {target_label} quota exceeded: {used_today}/{eff_quota} units used today. "
                        f"Cannot process {units} additional item(s)."
                    ),
                    detail={
                        "limit_type": "daily_quota",
                        "bucket": quota_bucket,
                        "user_key": user_key,
                        "quota_limit": eff_quota,
                        "quota_used": used_today,
                        "requested_units": units,
                    },
                    headers={"Retry-After": "3600", "X-Quota-Limit": str(eff_quota), "X-Quota-Remaining": str(max(0, eff_quota - used_today))},
                )
            cls._daily_usage[q_key] += units
