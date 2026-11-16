"""실행기의 단계가 어떻게 열리는가. 워커를 멈추는 순서는 `test_container.py` 가 봅니다."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from heymoa.infrastructure.config.settings import RuntimeSettings
from heymoa.infrastructure.container.runtime import Runtime, _opening
from heymoa.presentation.schemas.events import entry_of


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


def test_실시간_lane이_꺼져_있으면_실시간_워커를_등록하지_않습니다() -> None:
    """읽는 쪽이 없는 색인 작업과 관계 흐름을 돌리지 않습니다."""
    settings: Any = SimpleNamespace(runtime=RuntimeSettings())
    runtime = Runtime(settings, turn_entry=entry_of)

    runtime._build_live()

    assert runtime._workers._workers == []
