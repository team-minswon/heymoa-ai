"""프로세스 안에서 도는 분석 요청 큐.

프로세스가 죽으면 처리 중이던 요청이 사라집니다. heymoa-server의 워치독이 다시 보내고
멱등성 캐시가 중복 분석을 막습니다(APP-73).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa_ai.analysis.application.dto import AnalysisJob

__all__ = ["InProcessQueue"]

logger = logging.getLogger(__name__)

Handler = Callable[[AnalysisJob], Awaitable[None]]


class InProcessQueue:
    def __init__(self, handler: Handler, workers: int = 2) -> None:
        self._handler = handler
        self._workers = workers
        self._queue: asyncio.Queue[AnalysisJob] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []
        self._inflight: set[str] = set()

    async def enqueue(self, job: AnalysisJob) -> None:
        """이미 처리 중인 analysisId면 버립니다.

        완료된 건은 use case의 멱등성 캐시가 결과를 다시 보내지만, **진행 중인 건은
        캐시에 아직 없어서** 소비자가 둘이면 같은 전사를 두 번 분석하게 됩니다.
        계약이 "진행 중이든 완료됐든 새 작업을 만들지 않는다"고 정한 부분입니다.

        ponytail: 단일 프로세스 가정입니다. 인스턴스가 늘면 DB advisory lock으로 올려야 합니다.
        """
        if job.analysis_id in self._inflight:
            logger.info("이미 처리 중이라 건너뜁니다: analysis_id=%s", job.analysis_id)
            return
        self._inflight.add(job.analysis_id)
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
                # 여기서 예외가 새면 소비자가 끝나고 뒤에 쌓인 요청이 전부 멈춥니다.
                logger.exception("분석에 실패했습니다: analysis_id=%s", job.analysis_id)
            finally:
                self._inflight.discard(job.analysis_id)
                self._queue.task_done()
