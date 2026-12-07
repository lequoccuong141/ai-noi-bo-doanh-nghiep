"""Hàng đợi và giới hạn số lượt sinh câu trả lời đồng thời để bảo vệ CPU/GPU."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator


class QueueFullError(RuntimeError):
    """Ném ra khi số yêu cầu chờ vượt ngưỡng MAX_QUEUE_SIZE."""


class LLMQueueGuard:
    def __init__(self, max_concurrent: int, max_queue_size: int) -> None:
        self.max_concurrent = max(1, max_concurrent)
        self.max_queue_size = max(1, max_queue_size)
        self._semaphore = asyncio.Semaphore(self.max_concurrent)
        self._active = 0
        self._waiting = 0

    def status(self) -> dict[str, int]:
        return {
            "active": self._active,
            "queued": self._waiting,
            "max_concurrent": self.max_concurrent,
            "max_queue_size": self.max_queue_size,
        }

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[None]:
        if self._waiting >= self.max_queue_size:
            raise QueueFullError(
                f"Hệ thống AI đang có {self._waiting} yêu cầu chờ xử lý. Vui lòng thử lại sau ít giây."
            )
        self._waiting += 1
        try:
            await self._semaphore.acquire()
        except BaseException:
            self._waiting -= 1
            raise

        self._waiting -= 1
        self._active += 1
        try:
            yield
        finally:
            self._active -= 1
            self._semaphore.release()
