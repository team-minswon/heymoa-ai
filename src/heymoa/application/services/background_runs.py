"""응답 뒤에 도는 작업의 자리입니다. 종료 때 lifespan 이 여기를 기다립니다.

요청 수명(`BackgroundTasks`)에 묶으면 uvicorn 이 lifespan 종료보다 그 작업을 먼저 기다려, 큐 받기를
멈추는 것이 늦어지고 드레인이 ECS stopTimeout 을 넘깁니다.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

__all__ = ["BackgroundRuns"]


class BackgroundRuns:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def running(self) -> int:
        return len(self._tasks)

    def start(self, work: Coroutine[Any, Any, None], *, name: str) -> None:
        """작업을 띄워 둡니다. 끝나면 스스로 빠집니다. 실패는 작업이 스스로 남깁니다."""
        task = asyncio.create_task(work, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """띄운 작업이 전부 끝날 때까지 기다립니다. 취소하지 않습니다."""
        if self._tasks:
            await asyncio.wait(set(self._tasks))
