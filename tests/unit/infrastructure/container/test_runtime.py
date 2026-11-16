"""실행기의 단계가 어떻게 열리는가. 워커를 멈추는 순서는 `test_container.py` 가 봅니다."""

import asyncio
from contextlib import AsyncExitStack
from types import SimpleNamespace
from typing import Any, cast

import pytest

from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.lanes import Lane, LaneParts
from heymoa.infrastructure.container.runtime import Runtime, _opening
from heymoa.infrastructure.container.workers import WorkerSupervisor


async def test_닫을_것이_없는_단계는_비동기_단계를_끝까지_기다립니다() -> None:
    ran: list[str] = []

    async def check() -> None:
        await asyncio.sleep(0)
        ran.append("check")

    async with _opening(check)():
        assert ran == ["check"]


async def test_닫을_것이_없는_단계는_동기_단계를_그대로_부릅니다() -> None:
    ran: list[str] = []

    async with _opening(lambda: ran.append("share"))():
        assert ran == ["share"]


async def test_단계의_예외가_기동_밖으로_나갑니다() -> None:
    """삼키면 조립이 덜 된 채로 앱이 뜹니다."""

    async def check() -> None:
        raise ValueError("게이트웨이와 설정이 어긋남")

    with pytest.raises(ValueError, match="게이트웨이"):
        async with _opening(check)():
            pass


class _Lane(Lane):
    def __init__(self, built: list[str], name: str, *, enabled: bool = True) -> None:
        self._built = built
        self._name = name
        self._enabled = enabled

    def is_enabled(self, settings: Any) -> bool:
        return self._enabled

    def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
        self._built.append(self._name)


def _runtime(*lanes: Lane) -> Runtime:
    """lane 단계만 돌릴 수 있게 앞 단계가 남기는 것을 대역으로 채웁니다."""
    settings: Any = SimpleNamespace(runtime=RuntimeSettings())
    runtime = Runtime(settings, lanes=lanes)
    runtime._policy = cast(Any, None)
    runtime._opened = cast(Any, None)
    runtime.shared = cast(Any, None)
    return runtime


async def test_lane_단계는_받은_lane을_순서대로_만듭니다() -> None:
    built: list[str] = []
    runtime = _runtime(_Lane(built, "chat"), _Lane(built, "live"))

    async with AsyncExitStack() as stack:
        for stage in runtime.stages[4:-1]:
            await stack.enter_async_context(stage())

    assert built == ["chat", "live"]


async def test_꺼진_lane은_아무것도_만들지_않습니다() -> None:
    """실시간 lane 이 꺼져 있으면 분류기도 색인 작업도 만들지 않습니다."""
    built: list[str] = []
    runtime = _runtime(_Lane(built, "chat"), _Lane(built, "live", enabled=False))

    async with AsyncExitStack() as stack:
        for stage in runtime.stages[4:-1]:
            await stack.enter_async_context(stage())

    assert built == ["chat"]


def test_lane을_빼도_단계_수만_줄어듭니다() -> None:
    """lane 을 더하거나 빼도 실행기를 고치지 않습니다."""
    built: list[str] = []

    assert len(_runtime(_Lane(built, "a")).stages) + 1 == len(
        _runtime(_Lane(built, "a"), _Lane(built, "b")).stages
    )


async def test_lane이_만들다_실패하면_기동이_실패하고_뒤_lane은_만들지_않습니다() -> None:
    """삼키면 서비스가 빈 채로 앱이 뜹니다."""
    built: list[str] = []

    class _Broken(_Lane):
        def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
            raise RuntimeError("lane 조립 실패")

    runtime = _runtime(_Broken(built, "broken"), _Lane(built, "after"))

    with pytest.raises(RuntimeError, match="조립 실패"):
        async with AsyncExitStack() as stack:
            for stage in runtime.stages[4:-1]:
                await stack.enter_async_context(stage())

    assert built == []
