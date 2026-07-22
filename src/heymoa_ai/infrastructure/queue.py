"""프로세스 안에서 도는 잡 큐.

`asyncio.Queue`를 쓰는 이유는 세마포어보다 arq와 모양이 같아서다 —
갈아끼울 때 바뀌는 건 "큐가 프로세스 안에 있나 Redis에 있나"뿐이다.
소비자 개수가 곧 동시 실행 상한이라 세마포어가 따로 필요 없다.

프로세스가 죽으면 잡이 유실된다. 그 구멍은 heymoa-server의 워치독이 메운다(APP-73).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["InProcessQueue"]

logger = logging.getLogger(__name__)

Handler = Callable[[AnalysisJob], Awaitable[None]]


class InProcessQueue:
    """핸들러를 주입받는다 — 큐는 use case를 모른다.
    그래야 arq로 갈아낄 때 이쪽이 안 바뀐다.
    """

    def __init__(self, handler: Handler, workers: int = 2) -> None:
        self._handler = handler
        self._workers = workers
        self._queue: asyncio.Queue[AnalysisJob] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []

    async def enqueue(self, job: AnalysisJob) -> None:
        """접수만 한다. 실행 시점은 소비자가 정한다."""
        self._queue.put_nowait(job)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._consume(), name=f"analysis-worker-{i}")
            for i in range(self._workers)
        ]

    async def stop(self) -> None:
        """남은 잡을 마저 처리하고 소비자를 정리한다."""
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
                # 한 잡의 실패가 소비자를 죽이면 이후 잡이 전부 멈춘다.
                logger.exception("분석 잡 처리 실패: analysis_id=%s", job.analysis_id)
            finally:
                self._queue.task_done()
