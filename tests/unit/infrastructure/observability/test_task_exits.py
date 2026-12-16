"""백그라운드 작업이 끝난 순간의 한 줄 — 죽었으면 그때 바로 ERROR."""

import asyncio
import logging
from functools import partial

import pytest

from heymoa.infrastructure.observability.process.tasks import report_task_exit


async def _crash() -> None:
    raise ValueError("본문")


async def _return() -> None:
    return None


async def _finish(coroutine: object) -> asyncio.Task[None]:
    task: asyncio.Task[None] = asyncio.create_task(coroutine, name="live-dispatch")  # type: ignore[arg-type]
    task.add_done_callback(report_task_exit)
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    return task


async def test_죽은_작업은_그_순간_오류_한_줄입니다(caplog: pytest.LogCaptureFixture) -> None:
    await _finish(_crash())
    assert [(r.levelno, "live-dispatch" in r.getMessage()) for r in caplog.records] == [
        (logging.ERROR, True)
    ]


async def test_돌아야_할_작업이_돌아오면_경고입니다(caplog: pytest.LogCaptureFixture) -> None:
    await _finish(_return())
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


async def test_취소로_멈춘_작업은_안내_한_줄입니다(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    task = asyncio.create_task(asyncio.sleep(10), name="sweep")
    task.add_done_callback(report_task_exit)
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    assert [r.levelno for r in caplog.records] == [logging.INFO]


async def test_종료를_요청해_돌아온_작업은_안내_한_줄입니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """분석 큐 소비자는 멈추라고 하면 스스로 돌아옵니다. 그것을 경고로 올리면 배포마다 경보입니다."""
    caplog.set_level(logging.INFO)
    task = asyncio.create_task(_return(), name="analysis-queue")
    task.add_done_callback(partial(report_task_exit, stop_requested=lambda: True))
    await asyncio.gather(task)
    await asyncio.sleep(0)
    assert [r.levelno for r in caplog.records] == [logging.INFO]
