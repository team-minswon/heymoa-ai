"""기동 때 만든 언어별 구현을 요청 값으로 선택합니다."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import AbstractAsyncContextManager, aclosing
from types import MappingProxyType
from typing import cast

from heymoa.application.dto.agendas import SettleAnswerDto, SettleRequestDto
from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.relations import RelateAnswerDto, RelateRequestDto
from heymoa.application.interfaces.agendas import AgendaSettler
from heymoa.application.interfaces.agent import AgentRunner, AgentSession
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.meeting_analysis import MeetingRegionGeneration
from heymoa.application.interfaces.relations import RelationLinker
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.language import Language

__all__ = [
    "ByLanguageAgentRunner",
    "ByLanguageContextClassifier",
    "ByLanguageMeetingGeneration",
    "ByLanguageAgendaSettler",
    "ByLanguageRelationLinker",
]


def _complete[T](choices: Mapping[Language, T]) -> Mapping[Language, T]:
    if set(choices) != set(Language):
        raise ValueError("한국어와 영어 구현이 모두 필요합니다")
    return MappingProxyType(dict(choices))


# 같은 언어 선택 규칙을 적용하는 다섯 port 어댑터라 한 파일에 둡니다.
class ByLanguageAgentRunner(AgentRunner):
    def __init__(self, choices: Mapping[Language, AgentRunner]) -> None:
        self._choices = _complete(choices)

    def session(
        self, turn: ChatTurn, credentials: ToolCredentialsDto
    ) -> AbstractAsyncContextManager[AgentSession]:
        return self._choices[turn.language].session(turn, credentials)

    async def pending_approval(self, turn: ChatTurn) -> str | None:
        return await self._choices[turn.language].pending_approval(turn)


class ByLanguageContextClassifier(ContextClassifier):
    def __init__(self, choices: Mapping[Language, ContextClassifier]) -> None:
        self._choices = _complete(choices)

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        return await self._choices[snapshot.language].classify(snapshot, run_key=run_key)

    async def stream_results(
        self, snapshot: LiveSnapshotDto, *, run_key: str
    ) -> AsyncGenerator[ClassificationResultDto]:
        stream = self._choices[snapshot.language].stream_results(snapshot, run_key=run_key)
        async with aclosing(cast(AsyncGenerator[ClassificationResultDto], stream)) as results:
            async for result in results:
                yield result


class ByLanguageMeetingGeneration:
    def __init__(self, choices: Mapping[Language, MeetingRegionGeneration]) -> None:
        self._choices = _complete(choices)

    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
        return await self._choices[job.language].find_failure(job)

    async def generate_regions(
        self, job: MeetingAnalysisJobDto, failure: RegionFailureDto | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccessDto[RegionResult] | RegionFailureDto]]:
        stream = self._choices[job.language].generate_regions(job, failure)
        async with aclosing(stream) as results:
            async for result in results:
                yield result


class ByLanguageAgendaSettler:
    def __init__(self, choices: Mapping[Language, AgendaSettler]) -> None:
        self._choices = _complete(choices)

    async def settle_agendas(
        self, request: SettleRequestDto, run_key: str
    ) -> SettleAnswerDto | None:
        return await self._choices[request.language].settle_agendas(request, run_key)


class ByLanguageRelationLinker:
    def __init__(self, choices: Mapping[Language, RelationLinker]) -> None:
        self._choices = _complete(choices)

    async def link_relations(
        self, request: RelateRequestDto, run_key: str
    ) -> RelateAnswerDto | None:
        return await self._choices[request.language].link_relations(request, run_key)
