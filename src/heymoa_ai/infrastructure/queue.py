"""프로세스 안에서 도는 분석 요청 큐.

프로세스가 죽으면 처리 중이던 요청이 사라진다. heymoa-server의 워치독이 다시 보내고
멱등성 캐시가 중복 분석을 막는다(APP-73).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["InProcessQueue"]

logger = logging.getLogger(__name__)

Handler = Callable[[AnalysisJob], Awaitable[None]]


class InProcessQueue:
    def __init__(self, handler: Handler, workers: int = 2) -> None:
        self._handler = handler
        self._workers = workers
        self._queue: asyncio.Queue[AnalysisJob] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []

    async def enqueue(self, job: AnalysisJob) -> None:
        self._queue.put_nowait(job)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._consume(), name=f"analysis-worker-{i}")
            for i in range(self._workers)
        ]

    async def stop(self) -> None:
        await self._queue.join()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    async def _consume(self) -> None:
        while True:
            job = await self._queue.get()
            try:
                await self._handler(job)
            except Exception:
                # 여기서 예외가 새면 소비자가 끝나고 뒤에 쌓인 요청이 전부 멈춘다.
                logger.exception("분석에 실패했다: analysis_id=%s", job.analysis_id)
            finally:
                self._queue.task_done()
