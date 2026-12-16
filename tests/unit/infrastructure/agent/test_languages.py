"""언어 선택 표의 완전성과 스트림 종료를 확인합니다."""

import asyncio
from collections.abc import AsyncGenerator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from heymoa.application.dto.agendas import SettleAnswerDto, SettleRequestDto
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.interfaces.agendas import AgendaSettler
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.meeting_analysis import MeetingRegionGeneration
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.languages import (
    ByLanguageAgendaSettler,
    ByLanguageAgentRunner,
    ByLanguageContextClassifier,
    ByLanguageMeetingGeneration,
    ByLanguageRelationLinker,
)


@pytest.mark.parametrize(
    "build",
    [
        ByLanguageAgentRunner,
        ByLanguageContextClassifier,
        ByLanguageMeetingGeneration,
        ByLanguageAgendaSettler,
        ByLanguageRelationLinker,
    ],
)
def test_어느_언어든_구현이_빠지면_기동을_막습니다(build: Any) -> None:
    with pytest.raises(ValueError, match="모두 필요"):
        build({Language.KO: Mock()})


class Settler:
    def __init__(self, seen: list[str], label: str) -> None:
        self.seen, self.label = seen, label

    async def settle_agendas(self, request: SettleRequestDto, run_key: str) -> SettleAnswerDto:
        self.seen.append(self.label)
        return SettleAnswerDto((), ())


async def test_표를_바꿔도_기동한_선택기가_보는_언어가_바뀌지_않습니다() -> None:
    seen: list[str] = []
    choices: dict[Language, AgendaSettler] = {
        Language.KO: Settler(seen, "ko"),
        Language.EN: Settler(seen, "en"),
    }
    select = ByLanguageAgendaSettler(choices)
    choices[Language.EN] = choices[Language.KO]
    request = SettleRequestDto((), (), ())
    for language in (Language.KO, Language.EN, Language.KO):
        await select.settle_agendas(replace(request, language=language), "run")
    assert seen == ["ko", "en", "ko"]


class Generation:
    def __init__(self) -> None:
        self.closed = False

    async def find_failure(self, job: Any) -> RegionFailureDto | None:
        return None

    async def generate_regions(self, job: Any, failure: Any) -> AsyncGenerator[Any]:
        try:
            yield AnalysisRegion.SUMMARY, RegionFailureDto("TEST", "Example")
        finally:
            self.closed = True


async def test_선택한_회의_스트림을_도중에_닫으면_원본도_닫힙니다() -> None:
    ko, en = Generation(), Generation()
    select = ByLanguageMeetingGeneration(
        cast(dict[Language, MeetingRegionGeneration], {Language.KO: ko, Language.EN: en})
    )
    stream = select.generate_regions(cast(Any, type("Job", (), {"language": Language.EN})()), None)
    await anext(stream)
    await stream.aclose()
    assert (ko.closed, en.closed) == (False, True)


class StreamingClassifier(ContextClassifier):
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.closed = False
        self.started = asyncio.Event()

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        raise AssertionError("스트리밍을 일반 분류로 바꾸면 안 됩니다")

    async def stream_results(
        self, snapshot: LiveSnapshotDto, *, run_key: str
    ) -> AsyncGenerator[ClassificationResultDto]:
        try:
            self.started.set()
            if self.error is not None:
                raise self.error
            await asyncio.Event().wait()
            yield cast(ClassificationResultDto, None)
        finally:
            self.closed = True


@pytest.mark.parametrize("error", [ValueError("모델 실패"), asyncio.CancelledError("취소")])
async def test_영어_분류_실패를_한국어로_재시도하거나_성공으로_감추지_않습니다(
    error: BaseException,
) -> None:
    ko, en = StreamingClassifier(), StreamingClassifier(error)
    select = ByLanguageContextClassifier({Language.KO: ko, Language.EN: en})
    snapshot = cast(LiveSnapshotDto, SimpleNamespace(language=Language.EN))
    with pytest.raises(type(error)) as caught:
        await anext(select.stream_results(snapshot, run_key="run"))
    assert (caught.value is error, ko.started.is_set(), en.closed) == (True, False, True)


async def test_영어_분류_소비자가_취소되면_선택한_모델_스트림도_닫힙니다() -> None:
    ko, en = StreamingClassifier(), StreamingClassifier()
    select = ByLanguageContextClassifier({Language.KO: ko, Language.EN: en})
    snapshot = cast(LiveSnapshotDto, SimpleNamespace(language=Language.EN))
    stream = select.stream_results(snapshot, run_key="run")
    task = asyncio.create_task(anext(stream))
    async with asyncio.timeout(1):
        await en.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert (ko.started.is_set(), en.closed) == (False, True)
