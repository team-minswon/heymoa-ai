"""`_frames`가 이벤트 없는 구간에 SSE comment keepalive를 흘리는지 봅니다.

실제 60초를 기다리지 않고 `KEEPALIVE_INTERVAL_SECONDS`를 짧게 monkeypatch해서
"대기 > 간격"이라는 같은 비율을 재현합니다.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest

from heymoa_ai.domain.entities.chat import TextDelta
from heymoa_ai.presentation.api import agent_chats


async def _source(gaps: list[float]) -> AsyncIterator[object]:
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
