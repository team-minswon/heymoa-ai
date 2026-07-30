"""프레이밍·keepalive·절단. `sse.py` 하나만 봅니다.

실제 15초를 기다리지 않고 `KEEPALIVE_INTERVAL_SECONDS`를 짧게 갈아서 "대기 > 간격"이라는
같은 비율을 재현합니다.

이 모듈이 서비스와 함께 지키는 사슬(끊으면 승인이 사라진다)은 `test_stream_teardown.py`에
있습니다. 여기는 소스가 무엇이든 프레임이 계약대로 나가는가입니다.
"""

import asyncio
from collections.abc import AsyncIterator

import anyio
import pytest

from heymoa.application.dto.turn_events import TextDelta, TurnEvent
from heymoa.presentation import sse

KEEPALIVE = sse.KEEPALIVE_FRAME


async def _source(gaps: list[float]) -> AsyncIterator[TurnEvent]:
    """gap[i]만큼 자고 i번째 사건을 냅니다. 마지막 gap 뒤 소스가 끝납니다."""
    for i, gap in enumerate(gaps):
        await asyncio.sleep(gap)
        yield TextDelta(f"e{i}")


def _events(frames: list[str]) -> list[str]:
    return [frame for frame in frames if frame.startswith("event: ")]


async def test_긴_공백에는_keepalive가_사이에_낀다(monkeypatch: pytest.MonkeyPatch) -> None:
    """server의 유휴 read timeout이 60초입니다. 이보다 뜸하면 대기 중 스트림이 끊깁니다."""
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 0.02)

    frames = [frame async for frame in sse.frames(_source([0.0, 0.1]))]

    assert KEEPALIVE in frames


async def test_keepalive가_사건을_잡아먹지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 0.02)

    frames = [frame async for frame in sse.frames(_source([0.0, 0.1]))]

    assert len(_events(frames)) == 2


async def test_keepalive는_이벤트로_해석되지_않는다() -> None:
    """comment는 web으로 흘러가지 않습니다. server가 받는 자리에서 소비합니다."""
    assert KEEPALIVE.startswith(":") and "event: " not in KEEPALIVE


async def test_사건이_제때_오면_keepalive가_없다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 0.2)

    frames = [frame async for frame in sse.frames(_source([0.0, 0.0, 0.0]))]

    assert KEEPALIVE not in frames


async def test_소스가_끝나면_스트림도_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """keepalive가 무한히 안 나오고 소스 소진과 함께 제너레이터가 종료됩니다."""
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 0.02)

    frames = [frame async for frame in sse.frames(_source([0.0, 0.1]))]

    assert frames[-1].startswith("event: ")


class _Flag:
    """소스 제너레이터의 `finally`가 실제로 돌았는지 봅니다."""

    def __init__(self) -> None:
        self.closed = False


async def _tracking_source(flag: _Flag, gaps: list[float]) -> AsyncIterator[TurnEvent]:
    """gap마다 사건을 내고, 소진 뒤에도 안 끝나게 오래 대기합니다.

    `finally`에서 깃발을 세워 락 해제·승인 정리 같은 소스 자원 정리를 대신합니다.
    """
    try:
        for i, gap in enumerate(gaps):
            await asyncio.sleep(gap)
            yield TextDelta(f"e{i}")
        await asyncio.sleep(3600)
    finally:
        # 실제 정리는 await를 거칩니다. 그 체크포인트에서 취소가 다시 걸리면 깃발을
        # 세우기 전에 끊깁니다 — 취소 스코프 회귀를 여기서 봅니다.
        await asyncio.sleep(0)
        flag.closed = True


async def test_yield에_멈춘_상태에서_닫으면_소스도_닫힌다() -> None:
    """사건을 하나 소비해 대기 중인 것이 없는 상태입니다. GC에 기대지 않습니다."""
    flag = _Flag()
    frames = sse.frames(_tracking_source(flag, [0.0]))
    await anext(frames)

    await frames.aclose()

    assert flag.closed


async def test_대기_중_취소되면_소스가_닫힌다(monkeypatch: pytest.MonkeyPatch) -> None:
    """다음 사건을 기다리는 중에 절단해도 소스 `finally`가 돌아야 합니다."""
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 3600)
    flag = _Flag()
    frames = sse.frames(_tracking_source(flag, [3600]))
    task = asyncio.ensure_future(anext(frames))
    await asyncio.sleep(0.02)  # `frames`가 대기에 들어가 pending을 만듭니다

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert flag.closed


async def test_대기_중_취소되면_태스크가_안_남는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """남으면 끝난 요청의 모델 호출이 혼자 돌면서 돈을 씁니다."""
    monkeypatch.setattr(sse, "KEEPALIVE_INTERVAL_SECONDS", 3600)
    frames = sse.frames(_tracking_source(_Flag(), [3600]))
    task = asyncio.ensure_future(anext(frames))
    await asyncio.sleep(0.02)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    assert others == []


async def test_취소_스코프_안에서도_소스_정리가_완주한다() -> None:
    """구형 ASGI(<2.4) 경로는 취소 스코프 **안**에서 닫습니다.

    level-triggered 취소는 스코프 안의 모든 await에서 다시 `CancelledError`를 냅니다.
    정리 await가 그 스코프 안에 있으면 소스 `finally`가 완주 전에 끊깁니다.
    """
    flag = _Flag()
    frames = sse.frames(_tracking_source(flag, [0.0]))
    await anext(frames)

    with anyio.CancelScope() as scope:
        scope.cancel()
        await frames.aclose()

    assert flag.closed
