from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)

QUEUE_MAXSIZE = 1000
REDIS_CHANNEL_PREFIX = "krikbuzz:match:"


class RealtimeHub:
    """Per-match WebSocket fan-out with optional Redis pub/sub bus."""

    def __init__(self) -> None:
        self._rooms: dict[str, dict[asyncio.Queue[str], WebSocket]] = {}
        self.last_seq: dict[str, int] = {}
        self._redis = None
        self._pubsub = None
        self._listener_task: asyncio.Task[None] | None = None

    def register(self, match_id: str, websocket: WebSocket) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        self._rooms.setdefault(match_id, {})[queue] = websocket
        return queue

    def unregister(self, match_id: str, queue: asyncio.Queue[str]) -> None:
        room = self._rooms.get(match_id)
        if not room:
            return
        room.pop(queue, None)
        if not room:
            self._rooms.pop(match_id, None)

    def local_client_count(self, match_id: str) -> int:
        return len(self._rooms.get(match_id, ()))

    def _broadcast_local(self, match_id: str, payload: str) -> None:
        room = self._rooms.get(match_id)
        if not room:
            return
        slow: list[tuple[asyncio.Queue[str], WebSocket]] = []
        for queue, ws in list(room.items()):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                slow.append((queue, ws))

        for queue, ws in slow:
            self.unregister(match_id, queue)
            logger.warning("Closing slow WebSocket client for match=%s", match_id)
            asyncio.create_task(self._safe_close(ws))

    @staticmethod
    async def _safe_close(ws: WebSocket) -> None:
        try:
            await ws.close(code=1013, reason="Slow consumer; reconnect with since")
        except Exception:
            pass

    async def publish(self, match_id: str, event: dict[str, Any]) -> None:
        # Only ball frames are allowed to carry a "seq" field.
        if event.get("type") != "ball" and "seq" in event:
            raise ValueError(f"Non-ball frame '{event.get('type')}' must not include 'seq'")
        if event.get("type") == "ball" and isinstance(event.get("seq"), int):
            self.last_seq[match_id] = max(self.last_seq.get(match_id, 0), event["seq"])
        payload = json.dumps(event, separators=(",", ":"))
        if self._redis is not None:
            try:
                await self._redis.publish(f"{REDIS_CHANNEL_PREFIX}{match_id}", payload)
                return
            except Exception:
                logger.exception("Redis publish failed; falling back to local broadcast.")
        self._broadcast_local(match_id, payload)

    async def attach_redis(self, redis_client: Any) -> None:
        self._redis = redis_client
        self._pubsub = redis_client.pubsub()
        await self._pubsub.psubscribe(f"{REDIS_CHANNEL_PREFIX}*")
        self._listener_task = asyncio.create_task(self._redis_listener())
        logger.info("RealtimeHub attached to Redis pub/sub.")

    async def _redis_listener(self) -> None:
        assert self._pubsub is not None
        while True:
            try:
                message = await self._pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=1.0,
                )
                if message and message.get("type") == "pmessage":
                    channel = message["channel"]
                    if isinstance(channel, bytes):
                        channel = channel.decode("utf-8")
                    data = message["data"]
                    if isinstance(data, bytes):
                        data = data.decode("utf-8")
                    match_id = channel.removeprefix(REDIS_CHANNEL_PREFIX)
                    self._broadcast_local(match_id, data)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Redis pub/sub listener error; retrying in 1s.")
                await asyncio.sleep(1.0)

    async def close(self) -> None:
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None
        if self._pubsub is not None:
            try:
                await self._pubsub.punsubscribe(f"{REDIS_CHANNEL_PREFIX}*")
                await self._pubsub.close()
            except Exception:
                pass
            self._pubsub = None
        self._redis = None
