from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from typing import Any

logger = logging.getLogger(__name__)

# Atomic sliding-window check in Redis using a sorted set.
_LUA_SLIDING_WINDOW = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call("ZREMRANGEBYSCORE", key, "-inf", now - window)
local count = redis.call("ZCARD", key)
if count >= limit then
    return 0
end
redis.call("ZADD", key, now, member)
redis.call("PEXPIRE", key, math.ceil(window * 1000) + 1000)
return 1
"""


class SlidingWindowLimiter:
    """Sliding-window rate limiter backed by Redis when enabled, else memory."""

    def __init__(self, name: str, max_events: int, window_seconds: float) -> None:
        self._name = name
        self._max_events = max_events
        self._window = window_seconds
        self._events: dict[str, deque[float]] = {}
        self._redis = None
        self._lock = asyncio.Lock()

    def attach_redis(self, redis_client: Any) -> None:
        self._redis = redis_client

    async def allow(self, subject_id: str | int, now: float | None = None) -> bool:
        key_id = str(subject_id)
        ts = time.time() if now is None else now

        if self._redis is not None:
            try:
                redis_key = f"krikbuzz:rl:{self._name}:{key_id}"
                member = f"{ts:.6f}-{uuid.uuid4().hex[:8]}"
                allowed = await self._redis.eval(
                    _LUA_SLIDING_WINDOW,
                    1,
                    redis_key,
                    str(ts),
                    str(self._window),
                    str(self._max_events),
                    member,
                )
                return int(allowed or 0) == 1
            except Exception:
                logger.exception("Redis rate limit failed for %s; falling back to memory.", self._name)

        return await self._allow_memory(key_id, ts)

    async def _allow_memory(self, key_id: str, ts: float) -> bool:
        cutoff = ts - self._window
        async with self._lock:
            bucket = self._events.get(key_id)
            if bucket is None:
                bucket = deque()
                self._events[key_id] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_events:
                return False
            bucket.append(ts)
            # Opportunistically prune idle keys so memory stays bounded.
            if len(self._events) > 2000:
                stale = [k for k, q in self._events.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    self._events.pop(k, None)
            return True
