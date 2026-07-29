"""`_frames`가 이벤트 없는 구간에 SSE comment keepalive를 흘리는지 봅니다.

실제 60초를 기다리지 않고 `KEEPALIVE_INTERVAL_SECONDS`를 짧게 monkeypatch해서
"대기 > 간격"이라는 같은 비율을 재현합니다.
"""

import asyncio
from collections.abc import AsyncIterator

import anyio
import pytest

from heymoa_ai.chat.api import routes as agent_chats
from heymoa_ai.chat.domain.entities import ChatTurnEvent, TextDelta


async def _source(gaps: list[float]) -> AsyncIterator[ChatTurnEvent]:
    """gap[i]만큼 자고 i번째 이벤트를 냅니다. 마지막 gap 뒤 소스가 끝납니다."""
    for i, gap in enumerate(gaps):
        await asyncio.sleep(gap)
        yield TextDelta(delta=f"e{i}")


async def test_긴_공백에는_keepalive가_사이에_낀다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", 0.02)
    # 두 이벤트 사이 공백(0.1초)이 간격(0.02초)보다 훨씬 깁니다.
    frames = [f async for f in agent_chats._frames(_source([0.0, 0.1]))]

    keepalives = [f for f in frames if f == ": keepalive\n\n"]
    data_frames = [f for f in frames if f.startswith("event: ")]
    assert len(keepalives) >= 1
    assert len(data_frames) == 2


async def test_keepalive는_이벤트로_해석되지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", 0.02)
    frames = [f async for f in agent_chats._frames(_source([0.0, 0.1]))]

    keepalive = next(f for f in frames if f == ": keepalive\n\n")
    # 통합 테스트(test_tool_approval.py)와 같은 행 파서에 물립니다.
    for line in keepalive.splitlines():
        assert not line.startswith("event: ")
        assert not line.startswith("data: ")
    assert keepalive.startswith(":")


async def test_소스가_끝나면_frames도_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", 0.02)
    frames = [f async for f in agent_chats._frames(_source([0.0, 0.1]))]
    # keepalive가 무한히 안 나오고 소스 소진과 함께 제너레이터가 종료됩니다.
    assert frames[-1].startswith("event: ")


async def test_이벤트가_제때_오면_keepalive가_없다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", 0.2)
    # 공백(0.0)이 간격보다 짧아 keepalive가 낄 틈이 없습니다.
    frames = [f async for f in agent_chats._frames(_source([0.0, 0.0, 0.0]))]

    assert not any(f == ": keepalive\n\n" for f in frames)
    assert len([f for f in frames if f.startswith("event: ")]) == 3


class _Flag:
    """소스 제너레이터의 finally가 실제로 돌았는지 봅니다."""

    def __init__(self) -> None:
        self.closed = False


async def _tracking_source(flag: _Flag, gaps: list[float]) -> AsyncIterator[ChatTurnEvent]:
    """gap마다 이벤트를 내고, 소진 뒤에도 안 끝나게 오래 대기합니다.

    finally에서 flag를 세워 Lock 해제·승인 정리 같은 소스 자원 정리를 대신합니다.
    """
    try:
        for i, gap in enumerate(gaps):
            await asyncio.sleep(gap)
            yield TextDelta(delta=f"e{i}")
        await asyncio.sleep(3600)
    finally:
        # 실제 정리(Lock 해제·LangGraph teardown)는 await를 거칩니다. 그 체크포인트에서
        # 취소가 다시 걸리면 flag 세팅 전에 끊깁니다 — 취소 스코프 회귀를 여기서 봅니다.
        await asyncio.sleep(0)
        flag.closed = True


async def test_yield에_멈춘_상태에서_aclose하면_소스가_닫힌다() -> None:
    """이벤트를 하나 소비해 pending이 없는(yield에 멈춘) 상태에서 절단해도

    소스 제너레이터의 finally가 그 자리에서 돌아야 합니다 — GC에 기대지 않습니다.
    """
    flag = _Flag()
    frames = agent_chats._frames(_tracking_source(flag, [0.0]))
    first = await frames.__anext__()
    assert first.startswith("event: ")

    await frames.aclose()

    assert flag.closed, "소스 제너레이터 finally가 안 돌았습니다"


async def test_대기_중_취소되면_소스가_닫히고_태스크가_안_남는다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """다음 이벤트를 기다리는(pending이 살아 있는) 중에 절단해도

    소스 finally가 돌고 pending 태스크가 안 남아야 합니다.
    """
    monkeypatch.setattr(agent_chats, "KEEPALIVE_INTERVAL_SECONDS", 3600)
    flag = _Flag()
    frames = agent_chats._frames(_tracking_source(flag, [3600]))
    task = asyncio.ensure_future(frames.__anext__())
    await asyncio.sleep(0.02)  # _frames가 wait에 들어가 pending을 만듭니다
    assert not task.done()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert flag.closed, "소스 제너레이터 finally가 안 돌았습니다"
    # 남은 태스크가 없어야 합니다: 현재 실행 중(자기 자신) 말고 미완료 태스크 0개
    others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    assert others == [], f"태스크가 남았습니다: {others}"


async def test_취소_스코프_안에서도_소스_정리가_완주한다() -> None:
    """구형 ASGI(<2.4) 경로는 취소 스코프 **안**에서 aclose를 돕니다.

    level-triggered 취소는 스코프 안의 모든 await에서 다시 CancelledError를 냅니다.
    정리 await가 그 스코프 안에 있으면 소스 finally가 완주 전에 끊깁니다 — 이 자리를 봅니다.
    """
    flag = _Flag()
    frames = agent_chats._frames(_tracking_source(flag, [0.0]))
    first = await frames.__anext__()
    assert first.startswith("event: ")

    with anyio.CancelScope() as scope:
        scope.cancel()
        await frames.aclose()

    assert flag.closed, "취소 스코프 안에서 소스 정리가 중간에 끊겼습니다"
