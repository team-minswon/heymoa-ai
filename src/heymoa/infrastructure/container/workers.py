"""백그라운드 워커를 띄우고 멈춥니다."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from functools import partial
from typing import Any, Protocol

import anyio

from heymoa.application.services.chat.turn_run_service import TurnRunService
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.observability.tasks import report_task_exit
from heymoa.infrastructure.workers.queue_consumer import AnalysisQueueConsumer

__all__ = [
    "Worker",
    "serving_turns",
    "spawn",
    "spawn_consumer",
    "start_live_lane",
    "stop_intake",
    "stop_workers",
]

logger = logging.getLogger(__name__)


class Worker(Protocol):
    async def run(self) -> None: ...


@asynccontextmanager
async def serving_turns(
    turns: TurnRunService, stop_intake: Callable[[], None]
) -> AsyncGenerator[None]:
    """턴 취소 감시를 띄우고, 닫을 때 받기 중단 → 턴 드레인 → 감시 해제 순서로 멈춥니다.

    드레인하는 동안 큐에서 새 분석을 받으면 꺼지는 태스크가 쥐게 되니 받기부터 멈추고, 드레인
    중에도 사용자 중지가 닿도록 감시는 드레인 뒤에 거둡니다.
    """
    async with turns.watching():
        try:
            yield
        finally:
            stop_intake()
            await turns.drain()


def start_live_lane(
    settings: RuntimeSettings, factory: Callable[[], Sequence[tuple[Worker, str]]]
) -> tuple[asyncio.Task[None], ...]:
    """실시간 lane 이 꺼져 있으면 색인 작업도 관계 흐름도 안 돕니다 — 그것을 읽는 쪽이 없습니다."""
    if not settings.live_context_enabled:
        return ()
    return tuple(spawn(worker.run(), name) for worker, name in factory())


def spawn(
    work: Coroutine[Any, Any, None],
    name: str,
    *,
    stop_requested: Callable[[], bool] = lambda: False,
) -> asyncio.Task[None]:
    """백그라운드 작업을 띄우고, 죽으면 종료를 기다리지 않고 그 순간 한 줄을 남깁니다."""
    task = asyncio.create_task(work, name=name)
    task.add_done_callback(partial(report_task_exit, stop_requested=stop_requested))
    return task


def spawn_consumer(consumer: AnalysisQueueConsumer, name: str) -> asyncio.Task[None]:
    return spawn(consumer.run(), name, stop_requested=consumer.is_stopped)


def stop_intake(consumers: Sequence[tuple[AnalysisQueueConsumer, asyncio.Task[None]]]) -> None:
    for consumer, _ in consumers:
        consumer.stop()


async def stop_workers(
    consumers: Sequence[tuple[AnalysisQueueConsumer, asyncio.Task[None]]],
    *tasks: asyncio.Task[None] | None,
) -> None:
    """분석 큐는 취소하지 않고 멈춘 뒤 끝나길 기다리고, 그동안 나머지는 끕니다. 상한은 소비자가 갖습니다.

    곧바로 취소하면 LLM 생성 중인 분석이 끊겨 재배달로 처음부터 다시 돕니다.
    """
    analyses = [analysis for _, analysis in consumers]
    stop_intake(consumers)
    async with anyio.create_task_group() as group:
        if analyses:
            group.start_soon(asyncio.wait, analyses)
        group.start_soon(_stop_background, *tasks)
    await _stop_background(*analyses)


async def _stop_background(*tasks: asyncio.Task[None] | None) -> None:
    """등록한 순서대로 끕니다. 죽어 있던 작업의 예외는 `report_task_exit` 가 이미 남겼습니다."""
    for task in tasks:
        if task is None:
            continue
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as error:  # noqa: BLE001
            logger.debug(
                "background task 종료를 회수했습니다: error_type=%s %s",
                type(error).__name__,
                failure_where(error),
            )
