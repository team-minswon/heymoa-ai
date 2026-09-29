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


async def test_큐_차례는_빈_자리를_기다리되_자리를_쥐지_않습니다() -> None:
    """큐 소비자는 받기 전에 빈 자리를 기다립니다. long poll 동안 프로젝트 분석을 막지 않습니다."""
    running = LimitedSingleFlight(Lock(), 1)
    turned = anyio.Event()
    release = anyio.Event()
    order: list[str] = []

    async def queue() -> None:
        async with running.queue_turn():
            order.append("turn")
            turned.set()
            await release.wait()

    async with anyio.create_task_group() as tasks:
        async with running.claim("http") as acquired:
            assert acquired
            tasks.start_soon(queue)
            await anyio.wait_all_tasks_blocked()
            assert order == [], "빈 자리가 없으면 기다립니다"
        await turned.wait()
        async with running.claim("project") as acquired:
            assert acquired, "차례를 얻어도 자리는 쥐지 않습니다"
        release.set()


async def test_받은_뒤_잡은_자리는_세고_안의_잠금은_자리를_다시_세지_않습니다() -> None:
    running = LimitedSingleFlight(Lock(), 1)
    others: list[bool] = []

    async def project() -> None:
        async with running.claim("project") as acquired:
            others.append(acquired)

    async def another_message() -> None:
        with running.take() as second:
            others.append(second is not None)

    with running.take() as locking:
        assert locking is not None
        async with locking.claim("queued") as acquired:
            assert acquired
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(project)
            tasks.start_soon(another_message)
        assert others == [False, False], "받은 메시지가 자리를 쥐고, 없으면 기다리지 않습니다"
    async with running.claim("next") as acquired:
        assert acquired


async def test_큐_몫은_전체보다_하나_적습니다() -> None:
    running = LimitedSingleFlight(Lock(), 2)
    entered = anyio.Event()

    async def second_turn() -> None:
        async with running.queue_turn():
            entered.set()

    async with anyio.create_task_group() as tasks, running.queue_turn():
        tasks.start_soon(second_turn)
        await anyio.wait_all_tasks_blocked()
        assert not entered.is_set(), "큐 몫 하나를 이미 썼습니다"
    assert entered.is_set()
