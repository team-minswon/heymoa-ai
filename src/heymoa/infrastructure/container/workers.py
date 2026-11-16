"""백그라운드 워커를 띄우고, 받기 중단 → 마감 ∥ 취소 순서로 멈춥니다."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from functools import partial
from typing import Protocol

import anyio

from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.observability.tasks import report_task_exit

__all__ = ["DrainingWorker", "Worker", "WorkerSupervisor"]

logger = logging.getLogger(__name__)


class Worker(Protocol):
    """취소될 때까지 돕니다."""

    async def run(self) -> None: ...


class DrainingWorker(Worker, Protocol):
    """`stop_intake()` 뒤에는 맡은 일을 자기 상한 안에 마치고 `run()` 이 돌아옵니다."""

    def stop_intake(self) -> None: ...


class WorkerSupervisor:
    """등록한 워커를 함께 띄우고, 마감하는 워커가 끝나길 기다리는 동안 나머지는 곧바로 끕니다.

    나머지를 마감 뒤로 미루면 안 됩니다. 종료 상한을 넘겨 강제로 죽을 때 실시간 lane 이 쥔 lease 를
    못 놓아, 새 태스크가 그 회의를 lease 가 끝날 때까지 못 잡습니다. 마감하는 워커는 나머지에 기대지 않습니다.

    마감하는 워커를 곧바로 취소하면 LLM 생성 중인 분석이 재배달로 처음부터 다시 돌고, 도는
    채팅 턴은 종료 프레임 없이 끊깁니다. 상한은 각 워커가 갖습니다.
    """

    def __init__(self) -> None:
        self._workers: list[tuple[Worker, str]] = []
        self._draining: list[tuple[DrainingWorker, str]] = []
        self._stopping = False

    def add(self, worker: Worker, name: str) -> None:
        self._workers.append((worker, name))

    def add_draining(self, worker: DrainingWorker, name: str) -> None:
        self._draining.append((worker, name))

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        """띄우다 실패하거나 기다리다 취소돼도 띄운 것은 전부 회수합니다."""
        cancelling: list[asyncio.Task[None]] = []
        draining: list[asyncio.Task[None]] = []
        try:
            for worker, name in self._workers:
                cancelling.append(self._spawn(worker, name))
            for drainer, name in self._draining:
                draining.append(self._spawn(drainer, name))
            yield
        finally:
            self._stopping = True
            for drainer, _ in self._draining:
                drainer.stop_intake()
            try:
                async with anyio.create_task_group() as group:
                    if draining:
                        group.start_soon(asyncio.wait, draining)
                    group.start_soon(_cancel, *cancelling)
            finally:
                await _cancel(*draining, *cancelling)

    def _spawn(self, worker: Worker, name: str) -> asyncio.Task[None]:
        task = asyncio.create_task(worker.run(), name=name)
        task.add_done_callback(partial(report_task_exit, stop_requested=self._is_stopping))
        return task

    def _is_stopping(self) -> bool:
        return self._stopping


async def _cancel(*tasks: asyncio.Task[None]) -> None:
    """등록한 순서대로 끕니다. 죽어 있던 작업의 예외는 `report_task_exit` 가 이미 남겼습니다."""
    for task in tasks:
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
