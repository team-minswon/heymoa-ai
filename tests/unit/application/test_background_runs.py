"""응답 뒤에 도는 작업 — 요청 수명에 묶지 않고 종료 때 기다립니다."""

import asyncio

import pytest

from heymoa.application.services.background_runs import BackgroundRuns
from heymoa.domain.exceptions import DrainingError


async def test_드레인은_시작한_작업이_끝날_때까지_기다립니다() -> None:
    runs = BackgroundRuns()
    release = asyncio.Event()
    done: list[str] = []

    async def work() -> None:
        await release.wait()
        done.append("끝")

    runs.start(work(), name="project:1")
    drain = asyncio.create_task(runs.drain())
    await asyncio.sleep(0)
    assert not drain.done() and runs.running == 1
    release.set()
    await asyncio.wait_for(drain, 1)

    assert (done, runs.running) == (["끝"], 0)


async def test_닫은_뒤에는_새_작업을_받지_않습니다() -> None:
    """드레인이 기다리는 목록 밖에서 작업이 돌면 종료가 그 작업을 끊습니다."""
    runs = BackgroundRuns()
    runs.close()

    async def work() -> None:
        pass

    with pytest.raises(DrainingError):
        runs.start(work(), name="project:2")
