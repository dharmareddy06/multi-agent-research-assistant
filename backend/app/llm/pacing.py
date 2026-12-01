import asyncio
import time
from collections import deque

from app.llm.base import LLMError


class TokenPacer:
    """Keeps calls under a tokens-per-minute limit by waiting before each one."""

    WINDOW = 60.0

    def __init__(self, limit: int, clock=time.monotonic, sleep=asyncio.sleep):
        self._limit = limit
        self._clock, self._sleep = clock, sleep
        self._used: deque[list[float]] = deque()  # [time, tokens]
        self._lock = asyncio.Lock()  # first come, first served

    async def reserve(self, tokens: int) -> list[float]:
        if tokens > self._limit:
            raise LLMError("This request is larger than your Groq tokens-per-minute limit.")
        async with self._lock:
            while True:
                now = self._clock()
                while self._used and self._used[0][0] <= now - self.WINDOW:
                    self._used.popleft()
                if sum(u[1] for u in self._used) + tokens <= self._limit:
                    entry = [now, float(tokens)]
                    self._used.append(entry)
                    return entry
                await self._sleep(max(self._used[0][0] + self.WINDOW - now, 0.05))

    @staticmethod
    def settle(entry: list[float], tokens: int) -> None:
        """Replaces the estimate with what the call really used."""
        entry[1] = float(tokens)
