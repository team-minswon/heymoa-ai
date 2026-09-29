"""응답 뒤에 도는 작업 — 요청 수명에 묶지 않고 종료 때 기다립니다."""

import asyncio

from heymoa.application.services.background_runs import BackgroundRuns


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
