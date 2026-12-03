"""Redis connects the API and the workers: a job queue, plus wake-ups for events and cancels."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.services.events import Signal

log = logging.getLogger(__name__)

QUEUE = "rp:jobs"
EVENTS = "rp:events"
CANCEL = "rp:cancel"


class QueueError(Exception):
    """Message is safe to show to the user."""


class JobQueue:
    """A job is only a project id. The database says what to do with it."""

    def __init__(self, redis: Redis):
        self._redis = redis

    async def push(self, project_id: uuid.UUID) -> None:
        try:
            await self._redis.lpush(QUEUE, str(project_id))
        except (RedisError, OSError) as exc:
            raise QueueError("The job queue is unavailable. Check that Redis is running.") from exc

    async def pop(self, timeout: float) -> uuid.UUID | None:
        item = await self._redis.brpop([QUEUE], timeout=timeout)
        if item is None:
            return None
        try:
            return uuid.UUID(item[1].decode() if isinstance(item[1], bytes) else item[1])
        except ValueError:
            log.warning("ignored a malformed job")
            return None

    async def cancel(self, project_id: uuid.UUID) -> None:
        try:
            await self._redis.publish(CANCEL, str(project_id))
        except (RedisError, OSError) as exc:
            raise QueueError("The job queue is unavailable. Check that Redis is running.") from exc


class RedisSignal(Signal):
    """Wakes live streams in every process, not only the one that saved the event."""

    def __init__(self, redis: Redis):
        super().__init__()
        self._redis = redis
        self._listener: asyncio.Task | None = None

    async def wake(self, project_id: uuid.UUID) -> None:
        await super().wake(project_id)
        try:
            await self._redis.publish(EVENTS, str(project_id))
        except (RedisError, OSError):
            # Streams also re-read the database every few seconds, so this only adds delay.
            log.warning("could not publish an event wake-up")

    async def start(self) -> None:
        self._listener = asyncio.create_task(
            listen(self._redis, EVENTS, lambda pid: Signal.wake(self, pid))
        )

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            await asyncio.gather(self._listener, return_exceptions=True)


async def listen(
    redis: Redis, channel: str, handle: Callable[[uuid.UUID], Awaitable[None] | None]
) -> None:
    """Calls handle for every project id published on the channel. Reconnects on errors."""
    while True:
        try:
            pubsub = redis.pubsub()
            await pubsub.subscribe(channel)
            try:
                while True:
                    # Short waits: an idle channel must not look like a dropped connection.
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if message is None or message.get("type") != "message":
                        continue
                    data = message["data"]
                    try:
                        project_id = uuid.UUID(data.decode() if isinstance(data, bytes) else data)
                    except ValueError:
                        continue
                    result = handle(project_id)
                    if asyncio.iscoroutine(result):
                        await result
            finally:
                await pubsub.aclose()
        except asyncio.CancelledError:
            raise
        except (RedisError, OSError):
            log.warning("lost the Redis subscription to %s; retrying", channel)
            await asyncio.sleep(2)
