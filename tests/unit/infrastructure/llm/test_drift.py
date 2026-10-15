"""드리프트 점검은 경고만 냅니다 — Langfuse가 죽어도 예외가 밖으로 나가면 안 됩니다."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from heymoa.application.policies.runtime import PromptFetchPolicy
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import (
    ProductionPrompts,
    PromptSource,
    ResolvedPrompt,
)

FETCH = PromptFetchPolicy(timeout_seconds=2, max_retries=1, audit_interval_seconds=600)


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
            return ResolvedPrompt(name, "코드-본문")
        return ResolvedPrompt(name, self._production[name], object())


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


async def test_한_이름의_조회가_터져도_나머지_이름을_대조한다() -> None:
    """앞 이름에서 예외가 밖으로 새면 뒤 이름은 영영 안 봅니다."""
    source = _Source({"chat/note": "옛-본문"}, broken=frozenset({"chat/meeting"}))

    report = await drift.audit(source, {"chat/meeting": "본문", "chat/note": "새-본문"})

    assert report.drifted == ("chat/note",)


async def test_갈림과_확인_못_함이_섞이면_경고가_따로_뜬다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """한쪽이 다른 쪽을 삼키면 무엇을 해야 하는지가 안 보입니다."""
    source = _Source({"chat/note": "옛-본문"})

    with caplog.at_level(logging.WARNING):
        await drift.audit(source, {"chat/meeting": "본문", "chat/note": "새-본문"})

    assert _warnings(caplog) == [
        "Langfuse production이 코드와 갈렸습니다: chat/note. `register_prompts`를 돌려야 합니다",
        "Langfuse production을 못 읽어 대조를 건너뜁니다: chat/meeting",
    ]


def test_production이_코드_본문을_품고만_있으면_같음이_아니다() -> None:
    """부분 문자열을 같음으로 세면 지시를 덧붙인 수정이 통째로 안 보입니다."""
    assert not drift.same_text("도구를 쓰세요", "도구를 쓰세요. 그리고 요약하세요")


async def test_기동_직후에는_대조하지_않는다() -> None:
    """배포는 헬스체크 뒤에 프롬프트를 올립니다. 바로 대조하면 정상 배포마다 웁니다."""
    source = _Source({"chat/meeting": "옛-본문"})
    task = asyncio.create_task(drift.watch(source, {"chat/meeting": "새-본문"}, interval=3600))

    await asyncio.sleep(0)  # 태스크를 첫 sleep까지 밀어넣습니다
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    assert source.calls == 0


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


class _StaleCacheClient:
    """Langfuse가 죽은 뒤의 SDK입니다.

    캐시를 허용하면 만료된 옛 값을 `is_fallback=False`로 그대로 주고, 캐시를 건너뛰라고
    하면 네트워크로 나가서 터집니다.
    """

    def get_prompt(self, name: str, /, **kwargs: Any) -> Any:
        if kwargs.get("cache_ttl_seconds") != 0:
            return SimpleNamespace(prompt="옛-본문", is_fallback=False)
        raise RuntimeError("Langfuse가 응답하지 않습니다")


async def test_랑퓨즈가_죽으면_만료_캐시를_같음으로_세지_않는다() -> None:
    """대조용 원본이 캐시를 도로 쓰면 장애 내내 `같음`으로 보입니다. 리뷰가 잡은 자리입니다."""
    report = await drift.audit(
        ProductionPrompts(FETCH, client=_StaleCacheClient()), {"chat/meeting": "옛-본문"}
    )

    assert report.unverified == ("chat/meeting",)
