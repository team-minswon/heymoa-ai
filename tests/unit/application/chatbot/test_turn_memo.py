"""턴 기억 창구가 같은 키를 한 번만 읽고, 실패를 같은 턴에 재사용하고, 대기자 취소에 흔들리지 않는가."""

import asyncio

import pytest

from heymoa.application.services.chat.turn_memo import TurnMemo


class _Loads:
    """키마다 몇 번 읽었는지 세고, 풀어 줄 때까지 기다립니다."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.release = asyncio.Event()

    def load(self, key: str) -> "asyncio.Future[str]":
        async def _read() -> str:
            self.asked.append(key)
            await self.release.wait()
            return key.upper()

        return asyncio.ensure_future(_read())


async def test_같은_키를_함께_물으면_한_번만_읽는다() -> None:
    memo = TurnMemo[str, str]()
    loads = _Loads()
    waiting = asyncio.gather(*(memo.get("a", lambda: loads.load("a")) for _ in range(3)))
    await asyncio.sleep(0)
    loads.release.set()

    assert (await waiting, loads.asked) == (["A", "A", "A"], ["a"])


async def test_키가_다르면_따로_읽는다() -> None:
    memo = TurnMemo[str, str]()
    loads = _Loads()
    loads.release.set()

    await memo.get("a", lambda: loads.load("a"))
    await memo.get("b", lambda: loads.load("b"))

    assert loads.asked == ["a", "b"]


async def test_실패한_읽기는_같은_턴에_다시_읽지_않는다() -> None:
    memo = TurnMemo[str, str]()
    calls = 0

    async def _broken() -> str:
        nonlocal calls
        calls += 1
        raise LookupError("a")

    for _ in range(2):
        with pytest.raises(LookupError):
            await memo.get("a", _broken)

    assert calls == 1


async def test_대기자_하나가_취소돼도_다른_대기자는_값을_받는다() -> None:
    memo = TurnMemo[str, str]()
    loads = _Loads()
    first = asyncio.create_task(memo.get("a", lambda: loads.load("a")))
    second = asyncio.create_task(memo.get("a", lambda: loads.load("a")))
    await asyncio.sleep(0)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    loads.release.set()

    assert (await second, first.cancelled()) == ("A", True)


async def test_취소하고_비우기_전에_들어온_조회는_새로_읽지_않습니다() -> None:
    memo = TurnMemo[str, int]()
    loads: list[str] = []
    started = asyncio.Event()

    async def load() -> int:
        loads.append("read")
        started.set()
        await asyncio.sleep(10)
        return 1

    first = asyncio.ensure_future(memo.get("a", load))
    await started.wait()
    pending = memo.cancel()

    with pytest.raises(asyncio.CancelledError):
        await memo.get("a", load)
    await asyncio.gather(*pending, first, return_exceptions=True)
    memo.clear()

    assert loads == ["read"]
