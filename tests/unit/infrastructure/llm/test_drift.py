"""드리프트 점검은 경고만 냅니다 — Langfuse가 죽어도 예외가 밖으로 나가면 안 됩니다."""

import asyncio
import logging
from collections.abc import Mapping

import pytest

from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt


class _Source(PromptSource):
    """`production`에 담긴 이름만 등록된 것으로 봅니다. `broken`은 조회가 터집니다."""

    def __init__(self, production: Mapping[str, str], broken: frozenset[str] = frozenset()) -> None:
        self._production = production
        self._broken = broken
        self.calls = 0
        self.called_twice = asyncio.Event()

    async def resolve(self, name: str) -> ResolvedPrompt:
        self.calls += 1
        if self.calls >= 2:
            self.called_twice.set()
        if name in self._broken:
            raise RuntimeError(name)
        if name not in self._production:
            return ResolvedPrompt("코드-본문", None)
        return ResolvedPrompt(self._production[name], object())


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


async def test_본문이_같으면_경고가_없다(caplog: pytest.LogCaptureFixture) -> None:
    source = _Source({"chat/meeting": "같은-본문"})

    with caplog.at_level(logging.WARNING):
        await drift.audit(source, {"chat/meeting": "같은-본문"})

    assert _warnings(caplog) == []


async def test_갈린_이름만_경고에_담긴다(caplog: pytest.LogCaptureFixture) -> None:
    source = _Source({"chat/meeting": "옛-본문", "chat/note": "같은-본문"})

    with caplog.at_level(logging.WARNING):
        await drift.audit(source, {"chat/meeting": "새-본문", "chat/note": "같은-본문"})

    assert _warnings(caplog) == [
        "Langfuse production이 코드와 갈렸습니다: chat/meeting. `register_prompts`를 돌려야 합니다"
    ]


async def test_production이_없으면_갈림이_아니라_확인_못_함이다() -> None:
    source = _Source({})

    report = await drift.audit(source, {"chat/meeting": "코드-본문"})

    assert report == drift.DriftReport(drifted=(), unverified=("chat/meeting",))


async def test_조회가_터져도_예외를_안_내고_확인_못_함으로_센다() -> None:
    source = _Source({}, broken=frozenset({"chat/meeting"}))

    report = await drift.audit(source, {"chat/meeting": "코드-본문"})

    assert report.unverified == ("chat/meeting",)


async def test_끝_개행만_다르면_갈림이_아니다() -> None:
    source = _Source({"chat/meeting": "본문"})

    report = await drift.audit(source, {"chat/meeting": "본문\n"})

    assert report.drifted == ()


async def test_주기마다_다시_대조하고_취소하면_조용히_끝난다() -> None:
    source = _Source({"chat/meeting": "같은-본문"})
    task = asyncio.create_task(drift.watch(source, {"chat/meeting": "같은-본문"}, interval=0))

    await asyncio.wait_for(source.called_twice.wait(), timeout=1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_대조가_터져도_루프가_안_죽는다(monkeypatch: pytest.MonkeyPatch) -> None:
    twice = asyncio.Event()
    calls = 0

    async def _boom(*_: object, **__: object) -> drift.DriftReport:
        nonlocal calls
        calls += 1
        if calls >= 2:
            twice.set()
        raise RuntimeError("langfuse")

    monkeypatch.setattr(drift, "audit", _boom)
    task = asyncio.create_task(drift.watch(_Source({}), {}, interval=0))

    await asyncio.wait_for(twice.wait(), timeout=1)
    task.cancel()

    assert calls >= 2
