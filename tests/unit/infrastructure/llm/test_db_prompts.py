"""DB 원천 — 활성 버전, yml 대체, 실행별 지정이 서로를 바꾸지 않는지 봅니다."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import pytest

from heymoa.application.dto.prompts import (
    PINNED_PROMPT_VERSIONS,
    PromptOrigin,
    PromptVersionDto,
)
from heymoa.application.interfaces.prompts import PinnedPromptMissingError, PromptLookup
from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.llm.prompts.db_source import DbPrompts
from heymoa.infrastructure.observability.model.prompts import PromptSourceKind, PromptSourceObserver

NAME = "chat/note"
YML = {NAME: "yml 지시"}


def _version(text: str) -> PromptVersionDto:
    return PromptVersionDto(NAME, prompt_version(text), text, PromptOrigin.LAB, datetime.now(UTC))


class _Versions(PromptLookup):
    """읽기만 하는 대역입니다. `down` 이면 DB 장애처럼 올립니다."""

    def __init__(self, active: str | None = None, candidates: Sequence[str] = ()) -> None:
        self.active = {} if active is None else {NAME: _version(active)}
        self.candidates = {v.version: v for v in map(_version, candidates)}
        self.down = False

    async def load_active_versions(self) -> Mapping[str, PromptVersionDto]:
        if self.down:
            raise StorageUnavailableError("DB 에 닿지 못했습니다")
        return self.active

    async def find_version(self, name: str, version: str) -> PromptVersionDto | None:
        return self.candidates.get(version)


class _Sources(PromptSourceObserver):
    def __init__(self) -> None:
        self.seen: list[PromptSourceKind] = []

    def report_source(self, name: str, source: PromptSourceKind) -> None:
        self.seen.append(source)

    def report_yml_fallback(self, name: str, reason: str) -> None:
        self.seen.append(PromptSourceKind.YML)


def _prompts(versions: _Versions, sources: _Sources | None = None) -> DbPrompts:
    return DbPrompts(versions, YML, sources or _Sources())


async def test_활성_버전이_있으면_DB_본문을_쓴다() -> None:
    prompts = _prompts(_Versions(active="DB 지시"))
    assert (await prompts.resolve(NAME)).text == "DB 지시"


async def test_DB를_못_읽으면_yml로_돌고_yml로_센다() -> None:
    versions, sources = _Versions(active="DB 지시"), _Sources()
    versions.down = True
    await _prompts(versions, sources).resolve(NAME)
    assert sources.seen == [PromptSourceKind.YML]


async def test_DB가_돌아오면_다음_호출부터_DB를_읽는다() -> None:
    versions = _Versions(active="DB 지시")
    versions.down = True
    prompts = _prompts(versions)
    await prompts.resolve(NAME)
    versions.down = False
    assert (await prompts.resolve(NAME)).text == "DB 지시"


async def test_지정한_버전이_활성_버전보다_먼저다() -> None:
    prompts = _prompts(_Versions(active="DB 지시", candidates=["후보 지시"]))
    token = PINNED_PROMPT_VERSIONS.set({NAME: prompt_version("후보 지시")})
    try:
        assert (await prompts.resolve(NAME)).text == "후보 지시"
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_지정한_실행과_안_한_실행이_섞이지_않는다() -> None:
    prompts = _prompts(_Versions(active="DB 지시", candidates=["후보 지시"]))

    async def pinned() -> str:
        PINNED_PROMPT_VERSIONS.set({NAME: prompt_version("후보 지시")})
        await asyncio.sleep(0)
        return (await prompts.resolve(NAME)).text

    async def plain() -> str:
        await asyncio.sleep(0)
        return (await prompts.resolve(NAME)).text

    assert list(await asyncio.gather(pinned(), plain())) == ["후보 지시", "DB 지시"]


async def test_지정한_버전이_없으면_yml로_대신하지_않고_실패한다() -> None:
    prompts = _prompts(_Versions(active="DB 지시"))
    token = PINNED_PROMPT_VERSIONS.set({NAME: "sha256:없음"})
    try:
        with pytest.raises(PinnedPromptMissingError):
            await prompts.resolve(NAME)
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_첫_호출이_몰려도_활성_버전은_한_번만_읽는다() -> None:
    versions = _Versions(active="DB 지시")
    loads = 0
    original = versions.load_active_versions

    async def counted() -> Mapping[str, PromptVersionDto]:
        nonlocal loads
        loads += 1
        await asyncio.sleep(0)
        return await original()

    versions.load_active_versions = counted  # type: ignore[method-assign]
    prompts = _prompts(versions)
    await asyncio.gather(*(prompts.resolve(NAME) for _ in range(5)))
    assert loads == 1


async def test_활성_버전이_없다가_생기면_다음_호출부터_DB를_읽는다() -> None:
    versions = _Versions()
    prompts = _prompts(versions)
    await prompts.resolve(NAME)
    versions.active = {NAME: _version("DB 지시")}
    assert (await prompts.resolve(NAME)).text == "DB 지시"


async def test_활성_버전이_없는_이름만_yml로_돈다() -> None:
    sources = _Sources()
    prompts = DbPrompts(_Versions(active="DB 지시"), {**YML, "live/context": "맥락"}, sources)
    await prompts.resolve("live/context")
    assert sources.seen == [PromptSourceKind.YML]


async def test_지정은_그_이름에만_걸린다() -> None:
    prompts = DbPrompts(
        _Versions(active="DB 지시", candidates=["후보 지시"]),
        {**YML, "live/context": "맥락"},
        _Sources(),
    )
    token = PINNED_PROMPT_VERSIONS.set({NAME: prompt_version("후보 지시")})
    try:
        assert (await prompts.resolve("live/context")).text == "맥락"
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_지정_버전을_읽다_DB가_끊기면_yml로_대신하지_않는다() -> None:
    versions = _Versions(active="DB 지시", candidates=["후보 지시"])

    async def down(name: str, version: str) -> PromptVersionDto | None:
        raise StorageUnavailableError("DB 에 닿지 못했습니다")

    versions.find_version = down  # type: ignore[method-assign]
    token = PINNED_PROMPT_VERSIONS.set({NAME: prompt_version("후보 지시")})
    try:
        with pytest.raises(StorageUnavailableError):
            await _prompts(versions).resolve(NAME)
    finally:
        PINNED_PROMPT_VERSIONS.reset(token)


async def test_첫_조회가_실패해도_몰린_호출은_조회를_다시_하지_않는다() -> None:
    versions = _Versions(active="DB 지시")
    loads = 0

    async def failing() -> Mapping[str, PromptVersionDto]:
        nonlocal loads
        loads += 1
        await asyncio.sleep(0)
        raise StorageUnavailableError("DB 에 닿지 못했습니다")

    versions.load_active_versions = failing  # type: ignore[method-assign]
    prompts = _prompts(versions)
    await asyncio.gather(*(prompts.resolve(NAME) for _ in range(5)))
    assert loads == 1
