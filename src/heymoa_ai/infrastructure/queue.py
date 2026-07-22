"""프로세스 안에서 도는 분석 요청 큐.

`asyncio.Queue`를 쓴 이유는 나중에 arq 같은 워커로 옮길 때 구조가 그대로여서다.
세마포어로 동시 실행만 제한하면 그때 다시 짜야 한다. 소비자 수가 곧 동시 실행 상한이라
세마포어를 따로 둘 필요도 없다.

프로세스가 죽으면 처리 중이던 요청이 사라진다. 그 구멍은 heymoa-server의
워치독이 메운다(APP-73) — 응답이 없으면 다시 보내고, 우리 멱등성 캐시가 중복 분석을 막는다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["InProcessQueue"]

logger = logging.getLogger(__name__)

Handler = Callable[[AnalysisJob], Awaitable[None]]


class InProcessQueue:
    """처리 함수를 주입받는다. 큐는 그게 무엇을 하는지 모른다.

    큐가 use case를 직접 알면 워커로 옮길 때 양쪽을 같이 고쳐야 한다.
    """

    def __init__(self, handler: Handler, workers: int = 2) -> None:
        self._handler = handler
        self._workers = workers
        self._queue: asyncio.Queue[AnalysisJob] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []

    async def enqueue(self, job: AnalysisJob) -> None:
        """받아두기만 한다. 언제 처리할지는 소비자가 정한다."""
        self._queue.put_nowait(job)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._consume(), name=f"analysis-worker-{i}")
            for i in range(self._workers)
        ]

    async def stop(self) -> None:
        """남은 요청을 마저 처리한 뒤 소비자를 정리한다."""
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
