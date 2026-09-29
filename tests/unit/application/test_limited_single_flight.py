import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import anyio
import pytest

from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.services.limited_single_flight import LimitedSingleFlight


class Lock(SingleFlight):
    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield key != "busy"


@pytest.mark.parametrize("error", [RuntimeError(), asyncio.CancelledError()])
async def test_실패와_취소_뒤_실행_자리를_반환합니다(error: BaseException) -> None:
    running = LimitedSingleFlight(Lock(), 1)
    with pytest.raises(type(error)):
        async with running.claim("first"):
            raise error
    async with running.claim("next") as acquired:
        assert acquired


async def test_다른_프로세스가_잠근_경우에도_실행_자리를_반환합니다() -> None:
    running = LimitedSingleFlight(Lock(), 1)
    async with running.claim("busy") as acquired:
        assert not acquired
    async with running.claim("next") as acquired:
        assert acquired


@pytest.mark.parametrize("phase", ["enter", "exit"])
async def test_내부_잠금_오류도_실행_자리를_반환합니다(phase: str) -> None:
    class BrokenLock(Lock):
        @asynccontextmanager
        async def claim(self, key: str) -> AsyncGenerator[bool]:
            if key == "broken" and phase == "enter":
                raise OSError("lock unavailable")
            yield True
            if key == "broken" and phase == "exit":
                raise OSError("unlock unavailable")

    running = LimitedSingleFlight(BrokenLock(), 1)
    with pytest.raises(OSError):
        async with running.claim("broken"):
            pass
    async with running.claim("next") as acquired:
        assert acquired


async def test_관측_실패가_포화_응답과_자리_반환을_막지_않습니다() -> None:
    def report(available: bool) -> None:
        raise OSError("metrics unavailable")

    running = LimitedSingleFlight(Lock(), 1, report)
    decisions: list[bool] = []

    async def competing() -> None:
        async with running.claim("second") as acquired:
            decisions.append(acquired)

    async with running.claim("first") as acquired:
        decisions.append(acquired)
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(competing)
    async with running.claim("next") as acquired:
        decisions.append(acquired)
    assert decisions == [True, False, True]


async def test_예약은_자리가_날_때까지_기다리고_같은_자리를_나눠_씁니다() -> None:
    """큐 소비자는 받기 전에 자리를 잡습니다. HTTP 접수·프로젝트 분석과 같은 수를 셉니다."""
    running = LimitedSingleFlight(Lock(), 1)
    reserved = anyio.Event()
    release = anyio.Event()
    order: list[str] = []

    async def reserve() -> None:
        async with running.reserve() as locking:
            order.append("reserved")
            reserved.set()
            async with locking.claim("queued") as acquired:
                assert acquired, "잡은 자리 안의 잠금은 자리를 두 번 세지 않습니다"
            await release.wait()

    async with anyio.create_task_group() as tasks:
        async with running.claim("http") as acquired:
            assert acquired
            tasks.start_soon(reserve)
            await anyio.wait_all_tasks_blocked()
            assert order == [], "자리가 없으면 기다립니다"
        await reserved.wait()
        async with running.claim("project") as acquired:
            assert not acquired, "예약이 자리를 쥐고 있습니다"
        release.set()
    async with running.claim("next") as acquired:
        assert acquired
