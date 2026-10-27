"""언어 선택 표의 완전성과 스트림 종료를 확인합니다."""

from collections.abc import AsyncGenerator
from dataclasses import replace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from heymoa.application.dto.agendas import SettleAnswerDto, SettleRequestDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailureDto
from heymoa.application.interfaces.agendas import AgendaSettler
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
