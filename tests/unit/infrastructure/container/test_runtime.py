"""실행기의 단계가 어떻게 열리고, 워커 단계가 어떤 순서로 멈추는가."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container import runtime as module
from heymoa.infrastructure.container.runtime import Runtime, _opening
from heymoa.infrastructure.container.workers import stop_workers
from heymoa.presentation.schemas.events import entry_of


class _Turns:
    def __init__(self, order: list[str], *, drain_fails: bool = False) -> None:
        self._order = order
        self._drain_fails = drain_fails

    async def drain(self) -> None:
        self._order.append("drain")
        if self._drain_fails:
            raise RuntimeError("드레인 실패")

    @asynccontextmanager
    async def watching(self) -> AsyncIterator[None]:
        try:
            yield
        finally:
            self._order.append("unwatch")


class _LagMonitor:
    async def run(self) -> None:
        await asyncio.Event().wait()


def _runtime(
    order: list[str], monkeypatch: pytest.MonkeyPatch, *, drain_fails: bool = False
) -> Runtime:
    """워커 단계만 돌릴 수 있게 앞 단계가 남기는 것을 대역으로 채웁니다."""

    async def recording_stop_workers(*args: Any) -> None:
        order.append("stop_workers")
        await stop_workers(*args)

    monkeypatch.setattr(module, "stop_intake", lambda consumers: order.append("stop_intake"))
    monkeypatch.setattr(module, "stop_workers", recording_stop_workers)
    settings: Any = SimpleNamespace(runtime=RuntimeSettings())
    runtime = Runtime(settings, turn_entry=entry_of)
    runtime._shared = SimpleNamespace(lag_monitor=_LagMonitor())  # type: ignore[assignment]
    runtime.turns = _Turns(order, drain_fails=drain_fails)  # type: ignore[assignment]
    return runtime


async def test_워커_단계는_받기_중단_드레인_감시_해제_워커_정리_순서로_멈춥니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """드레인 중 새 분석을 받으면 꺼지는 태스크가 쥐고, 감시를 먼저 거두면 드레인 중 사용자 중지가 안 닿습니다."""
    order: list[str] = []
    runtime = _runtime(order, monkeypatch)

    async with runtime._run_workers():
        pass

    assert order == ["stop_intake", "drain", "unwatch", "stop_workers"]


async def test_서빙_중_예외가_나도_드레인과_워커_정리를_거칩니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []
    runtime = _runtime(order, monkeypatch)

    with pytest.raises(RuntimeError):
        async with runtime._run_workers():
            raise RuntimeError("서빙 실패")

    assert order == ["stop_intake", "drain", "unwatch", "stop_workers"]


async def test_드레인이_실패해도_워커를_정리합니다(monkeypatch: pytest.MonkeyPatch) -> None:
    """정리를 건너뛰면 큐 소비자와 배경 태스크가 꺼지는 루프에 매달립니다."""
    order: list[str] = []
    runtime = _runtime(order, monkeypatch, drain_fails=True)

    with pytest.raises(RuntimeError):
        async with runtime._run_workers():
            pass

    assert order[-1] == "stop_workers"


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


async def test_실시간_워커를_만들다_실패해도_먼저_띄운_워커를_정리합니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """루프 지연 감시가 뜬 뒤 실시간 워커 조립이 실패하면, 감시 태스크가 남지 않아야 합니다."""
    order: list[str] = []
    runtime = _runtime(order, monkeypatch)
    runtime._settings = SimpleNamespace(runtime=RuntimeSettings(LIVE_CONTEXT_ENABLED=True))  # type: ignore[assignment]

    def broken() -> Any:
        raise RuntimeError("실시간 워커 조립 실패")

    runtime._live = broken

    with pytest.raises(RuntimeError, match="조립 실패"):
        async with runtime._run_workers():
            pass

    assert order == ["stop_workers"]
