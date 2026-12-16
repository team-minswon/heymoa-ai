import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from tests.doubles.ports import NO_AGENDAS, EmptyProjects

from heymoa.application.dto.live.dispatch import LiveProgressDto
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDto,
    MeetingLinkDto,
    PriorNoteDto,
)
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttemptDto, AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    AnalysisRegion,
    ItemEnrichmentResultDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import Agendas, SettledAgendas
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import (
    MeetingLinker,
    MeetingModelBlockedError,
    MeetingReadiness,
    ProjectRelationTargets,
)
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.meeting_analysis import (
    MeetingInputTooLargeError,
    ReadinessWaitPolicy,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
    ModelRoute,
)
from heymoa.application.services.meeting_analysis.meeting_readiness_service import (
    MeetingReadinessService,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.policies.loading import load_policies

NO_WAIT = ReadinessWaitPolicy(timeout_seconds=0, interval_seconds=1)
POLICIES = load_policies()


class Progress:
    async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
        return AnalysisProgressDto(
            LiveProgressDto(note_id, 4, 4),
            (AnalysisAttemptDto(Tsid(300), note_id, 1, 4, AttemptStatus.PROCESSED),),
        )


class Generator:
    """담당·기한 호출 대역입니다. 부른 호출을 `calls` 에 남깁니다."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        """판정을 내지 않습니다. 선별이 현재 할 일마다 미정으로 채웁니다."""
        self.calls.append("assignments")
        return AssignmentDraftsDto(())


@pytest.fixture
def job(meeting: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        Tsid(400),
        Tsid(401),
        meeting,
        "fixture-v1",
        frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}),
        CallbackTarget("http://server/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


def _generation(
    generator: Generator,
    *,
    readiness: MeetingReadiness | None = None,
    projects: ProjectRelationTargets | None = None,
    linker: MeetingLinker | None = None,
    run_timeout_seconds: float | None = None,
    agendas: AgendaRoute | None = None,
) -> LangGraphMeetingGeneration:
    return LangGraphMeetingGeneration(
        MeetingGenerationService(
            readiness or MeetingReadinessService(Progress(), NO_WAIT),
            result_version_factory=_versions(),
            models=ModelRoute(generator, projects or EmptyProjects(), 3, linker),
            agendas=agendas or _route(AgendaSummaries()),
            run_timeout_seconds=run_timeout_seconds,
        )
    )


async def test_요약이_실패해도_관계는_성공으로_남습니다(job: MeetingAnalysisJobDto) -> None:
    agendas = _route(AgendaSummaries(error=TimeoutError()))
    results = dict([item async for item in _generation(Generator(), agendas=agendas).generate(job)])
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccessDto)


async def test_요약만_요청하면_관계_없이_요약만_만듭니다(job: MeetingAnalysisJobDto) -> None:
    generator = Generator()
    only_summary = replace(job, requested=frozenset({AnalysisRegion.SUMMARY}))
    results = [item async for item in _generation(generator).generate(only_summary)]
    assert (generator.calls, [region for region, _ in results]) == ([], [AnalysisRegion.SUMMARY])


@pytest.mark.parametrize("change", ["speaker_source", "not_ended"])
async def test_준비_실패는_모델을_호출하지_않습니다(
    job: MeetingAnalysisJobDto, change: str
) -> None:
    read = job.inputs.read
    changed = {
        "speaker_source": replace(read, speaker_source_segment_ids=None),
        "not_ended": replace(read, meeting_ended=False),
    }[change]
    generator = Generator()
    results = [
        item
        async for item in _generation(generator).generate(
            replace(job, inputs=replace(job.inputs, read=changed))
        )
    ]
    assert (
        generator.calls,
        all(isinstance(result, RegionFailureDto) for _, result in results),
    ) == (
        [],
        True,
    )


async def test_부분_반영_회의는_요청한_영역을_모두_생성합니다(
    job: MeetingAnalysisJobDto,
) -> None:
    read = replace(
        job.inputs.read,
        applies=(replace(job.inputs.read.applies[0], status=ApplyStatus.PARTIAL_RECORDED),),
    )
    generator = Generator()

    results = dict(
        [
            item
            async for item in _generation(generator).generate(
                replace(job, inputs=replace(job.inputs, read=read))
            )
        ]
    )

    assert all(isinstance(result, RegionSuccessDto) for result in results.values())


async def test_한_영역을_먼저_내고_호출자가_보관하는_동안_다른_영역은_계속_돕니다(
    job: MeetingAnalysisJobDto,
) -> None:
    stream = _generation(Generator()).generate(job)
    try:
        first, _ = await anext(stream)
        second, _ = await anext(stream)
        assert {first, second} == {AnalysisRegion.RELATIONS, AnalysisRegion.SUMMARY}
    finally:
        await stream.aclose()


async def test_바깥_취소는_도는_영역까지_취소하고_전파합니다(job: MeetingAnalysisJobDto) -> None:
    projects = HangingProjects()
    consume = asyncio.ensure_future(
        _drain(_generation(Generator(), projects=projects, linker=Linker()).generate(job))
    )
    await asyncio.sleep(0.05)
    consume.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consume
    assert projects.cancelled


class HangingProjects:
    """프로젝트 항목 수집이 멈춥니다. 취소되면 `cancelled` 가 섭니다."""

    cancelled = False

    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        raise AssertionError


async def _drain(stream: AsyncIterator[object]) -> None:
    async for _ in stream:
        pass


async def test_정상_빈_회의는_모델_없이_관계_없음입니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class EmptyProgress:
        async def find_by_note_id(self, note_id: Tsid) -> AnalysisProgressDto:
            return AnalysisProgressDto(None, ())

    generator = Generator()
    empty = replace(
        job.inputs,
        proposals=(),
        utterances=(),
        speakers=(),
        read=replace(
            job.inputs.read, boundary_sequence=0, applies=(), speaker_source_segment_ids=None
        ),
    )
    results = dict(
        [
            item
            async for item in _generation(
                generator, readiness=MeetingReadinessService(EmptyProgress(), NO_WAIT)
            ).generate(replace(job, inputs=empty))
        ]
    )
    relations, summary = results[AnalysisRegion.RELATIONS], results[AnalysisRegion.SUMMARY]
    assert (
        generator.calls,
        isinstance(relations, RegionSuccessDto) and relations.result == RelationResultDto(),
        isinstance(summary, RegionSuccessDto)
        and isinstance(summary.result, SummaryResultDto)
        and summary.result.headline is None,
    ) == ([], True, True)


def _versions() -> Callable[[], Tsid]:
    return iter((Tsid(500), Tsid(501), Tsid(502))).__next__


async def test_준비_판정과_결과_버전은_주입한_구현을_사용합니다(job: MeetingAnalysisJobDto) -> None:
    class Ready:
        async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
            return None

    results = [
        outcome async for outcome in _generation(Generator(), readiness=Ready()).generate(job)
    ]
    assert sorted(
        result.version for _, result in results if isinstance(result, RegionSuccessDto)
    ) == [Tsid(500), Tsid(501)]


@pytest.mark.parametrize("stage", ["generation"])
async def test_출력_거절은_단계를_남기고_응답_본문은_로그에_싣지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    agendas = _route(AgendaSummaries(error=ValueError("private-model-response")))
    results = dict([item async for item in _generation(Generator(), agendas=agendas).generate(job)])
    assert isinstance(results[AnalysisRegion.SUMMARY], RegionFailureDto)
    assert f"run_id={job.run_id} region=SUMMARY stage={stage}" in caplog.text
    assert "error_type=INVALID_OUTPUT exception_type=ValueError" in caplog.text
    assert "private-model-response" not in caplog.text


async def test_스키마_거절은_필드_위치와_오류_종류만_남깁니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class Due(BaseModel):
        model_config = ConfigDict(extra="forbid")
        due: int

    try:
        Due.model_validate({"due": "private-user-text", "private-invented-key": 1})
    except ValidationError as error:
        invalid = error

    generation = _generation(Generator(), agendas=_route(AgendaSummaries(error=invalid)))
    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.SUMMARY], RegionFailureDto)
    assert "error_type=INVALID_OUTPUT" in caplog.text
    assert "fields=due:int_parsing,?:extra_forbidden" in caplog.text
    assert "private-user-text" not in caplog.text
    assert "private-invented-key" not in caplog.text


async def test_생성_실패_로그도_난_위치를_남깁니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    agendas = _route(AgendaSummaries(error=RuntimeError("private-user-text")))
    generation = _generation(Generator(), agendas=agendas)
    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.SUMMARY], RegionFailureDto)
    [record] = [r for r in caplog.records if "GENERATION_FAILED" in r.getMessage()]
    assert re.search(r"rule=\w+\.\w+:\d+", record.getMessage())
    assert "private-user-text" not in caplog.text


async def test_담당_기한_생성_실패는_할_일마다_미정으로_줄입니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingAssignments(Generator):
        async def generate_assignments(
            self, inputs: AssignmentInputDto, run_id: Tsid
        ) -> AssignmentDraftsDto:
            raise RuntimeError("private-assignment-response")

    enrichment = replace(job, requested=frozenset({AnalysisRegion.ITEM_ENRICHMENT}))
    results = dict([item async for item in _generation(FailingAssignments()).generate(enrichment)])
    outcome = results[AnalysisRegion.ITEM_ENRICHMENT]

    assert (
        isinstance(outcome, RegionSuccessDto)
        and isinstance(outcome.result, ItemEnrichmentResultDto)
        and bool(outcome.result.assignments)
        and all(
            assignment.assignee is None and assignment.due is None
            for assignment in outcome.result.assignments
        )
        and "stage=assignments exception_type=RuntimeError" in caplog.text
        and "private-assignment-response" not in caplog.text
    )


async def test_승격_후보_조회_실패는_관계_실패로_남기고_요약을_유지합니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class Conflicting:
        async def collect_targets(
            self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
        ) -> ProjectRelationInputDto:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)

    results = dict(
        [
            item
            async for item in _generation(
                Generator(), projects=Conflicting(), linker=Linker()
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionFailureDto)
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)
        and "exception_type=KnowledgeReadError" in caplog.text
    )


async def test_승격_판정_실패는_관계_실패로_남기고_요약을_유지합니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    target = ApprovedItemDto(
        ApprovedReferenceDto(Tsid(50), 1),
        ProposalKind.DECISION,
        "이전 결정",
        True,
        None,
        None,
        None,
        (),
    )

    class OneTarget:
        async def collect_targets(
            self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
        ) -> ProjectRelationInputDto:
            return ProjectRelationInputDto(inputs, (), (target,), ())

    class FailingProjectRelations(Linker):
        async def link_projects(
            self, inputs: ProjectRelationInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            raise TimeoutError("private-project-response")

    results = dict(
        [
            item
            async for item in _generation(
                Generator(), projects=OneTarget(), linker=FailingProjectRelations()
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionFailureDto)
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)
        and "error_type=GENERATION_TIMEOUT" in caplog.text
        and "private-project-response" not in caplog.text
    )


async def test_사전_판정_거절은_사유를_남깁니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    """이 실패는 요청 영역 전부에 그대로 쓰입니다 — 모델은 한 번도 안 불립니다.

    APP-643 에서 사용자가 8번 재시도했는데 왜 막혔는지가 로그에 없었습니다.
    """

    class NotReady:
        async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
            return RegionFailureDto("NEW_SOURCE_REQUIRED", "짝 없는 시도가 있습니다.")

    with caplog.at_level(logging.WARNING):
        results = dict(
            [item async for item in _generation(Generator(), readiness=NotReady()).generate(job)]
        )

    assert all(isinstance(result, RegionFailureDto) for result in results.values())
    assert "회의 분석 사전 판정 거절" in caplog.text
    assert f"run_id={job.run_id}" in caplog.text
    assert "code=NEW_SOURCE_REQUIRED" in caplog.text


async def test_입력_상한_초과는_조용히_지나가지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    """상한 초과는 **정책 값을 고쳐야 하는 실패**라 운영이 제일 먼저 봐야 합니다."""

    agendas = _route(AgendaSummaries(error=MeetingInputTooLargeError("입력이 큽니다")))
    with caplog.at_level(logging.WARNING):
        results = dict(
            [item async for item in _generation(Generator(), agendas=agendas).generate(job)]
        )

    failure = results[AnalysisRegion.SUMMARY]
    assert isinstance(failure, RegionFailureDto) and failure.code == "INPUT_TOO_LARGE"
    assert "error_type=INPUT_TOO_LARGE" in caplog.text
    assert f"run_id={job.run_id} region=SUMMARY" in caplog.text


async def test_영역_시간_초과는_조용히_지나가지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    agendas = _route(AgendaSummaries(error=TimeoutError()))
    with caplog.at_level(logging.WARNING):
        results = dict(
            [item async for item in _generation(Generator(), agendas=agendas).generate(job)]
        )

    failure = results[AnalysisRegion.SUMMARY]
    assert isinstance(failure, RegionFailureDto) and failure.code == "GENERATION_TIMEOUT"
    assert "error_type=GENERATION_TIMEOUT" in caplog.text


async def test_한_판_기한을_넘기면_도는_영역을_시간_초과로_닫고_끝난_영역은_남깁니다(
    job: MeetingAnalysisJobDto,
) -> None:
    projects = HangingProjects()
    generation = _generation(
        Generator(), projects=projects, linker=Linker(), run_timeout_seconds=0.05
    )
    async with asyncio.timeout(2):
        results = dict([item async for item in generation.generate(job)])

    assert {
        region: result.code if isinstance(result, RegionFailureDto) else "OK"
        for region, result in results.items()
    } == {AnalysisRegion.RELATIONS: "GENERATION_TIMEOUT", AnalysisRegion.SUMMARY: "OK"}
    assert projects.cancelled


async def test_준비_조회도_한_판_기한_안에서_끊고_모델을_부르지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class SlowReadiness:
        async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
            await asyncio.sleep(3600)
            return None

    generator = Generator()
    generation = _generation(generator, readiness=SlowReadiness(), run_timeout_seconds=0.05)
    async with asyncio.timeout(2):
        results = dict([item async for item in generation.generate(job)])

    assert {
        region: result.code if isinstance(result, RegionFailureDto) else "OK"
        for region, result in results.items()
    } == dict.fromkeys(job.requested, "GENERATION_TIMEOUT")
    assert generator.calls == []


AGENDA_SUMMARY = AgendaSummaryDto(SummaryResultDto(None, (), ()), None, (), None, 0)


class AgendaSummaries:
    """`AgendaSummarizer` 의 가짜입니다. 빈 요약을 돌려주거나 `error` 를 올립니다."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.started = asyncio.Event()
        """안건 요약이 시작되면 섭니다."""
        self.error = error

    async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
        return NO_AGENDAS

    async def load_agendas(self, inputs: MeetingInputDto) -> SettledAgendas:
        return NO_AGENDAS

    async def summarize_agendas(
        self, inputs: MeetingInputDto, run_id: Tsid, settled: SettledAgendas | None = None
    ) -> AgendaSummaryDto:
        self.started.set()
        if self.error is not None:
            raise self.error
        return AGENDA_SUMMARY


def _route(
    agendas: AgendaSummaries, *, reported: list[tuple[Tsid, AgendaSummaryDto]] | None = None
) -> AgendaRoute:
    sink = [] if reported is None else reported
    return AgendaRoute(agendas, lambda run_id, s: sink.append((run_id, s)))


class RelationsAfterAgendas(Generator):
    """관계 생성이 안건 경계 호출을 기다립니다. 요약이 관계 뒤에 시작하면 관계가 시간을 넘깁니다."""

    def __init__(self, agendas: AgendaSummaries) -> None:
        super().__init__()
        self.agendas = agendas

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        async with asyncio.timeout(1):
            await self.agendas.started.wait()
        return await super().generate_assignments(inputs, run_id)


async def test_요약은_안건_경로의_결과를_그대로_싣습니다(job: MeetingAnalysisJobDto) -> None:
    generation = _generation(Generator(), agendas=_route(AgendaSummaries()))

    results = dict([item async for item in generation.generate(job)])

    summary = results[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionSuccessDto) and summary.result == AGENDA_SUMMARY.result


async def test_요약은_관계와_동시에_시작합니다(
    job: MeetingAnalysisJobDto,
) -> None:
    agendas = AgendaSummaries()
    generation = _generation(RelationsAfterAgendas(agendas), agendas=_route(agendas))

    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccessDto)


async def test_요약이_먼저_끝나면_관계를_기다리지_않고_요약을_먼저_냅니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class WaitingProjects:
        def __init__(self) -> None:
            self.release = asyncio.Event()

        async def collect_targets(
            self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
        ) -> ProjectRelationInputDto:
            await self.release.wait()
            return ProjectRelationInputDto(inputs, (), (), ())

    projects = WaitingProjects()
    stream = _generation(Generator(), projects=projects, linker=Linker()).generate(job)
    async with asyncio.timeout(2):
        first, _ = await anext(stream)
        projects.release.set()
        rest = [region async for region, _ in stream]

    assert [first, *rest] == [AnalysisRegion.SUMMARY, AnalysisRegion.RELATIONS]


async def test_안건_요약의_단계별_결과를_관측에_넘깁니다(job: MeetingAnalysisJobDto) -> None:
    reported: list[tuple[Tsid, AgendaSummaryDto]] = []
    generation = _generation(Generator(), agendas=_route(AgendaSummaries(), reported=reported))

    _ = [item async for item in generation.generate(job)]

    assert [run_id for run_id, _ in reported] == [job.run_id]


async def test_평가를_요청하면_모델_없이_퇴역_사유로_닫습니다(job: MeetingAnalysisJobDto) -> None:
    generator = Generator()
    results = dict(
        [
            item
            async for item in _generation(generator).generate(
                replace(job, requested=frozenset({AnalysisRegion.EVALUATION}))
            )
        ]
    )
    assert (generator.calls, results) == ([], {AnalysisRegion.EVALUATION: EVALUATION_RETIRED})


async def test_담당_기한은_ITEM_ENRICHMENT_로_할_일마다_하나씩_냅니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generator = Generator()
    enrichment = replace(job, requested=frozenset({AnalysisRegion.ITEM_ENRICHMENT}))
    results = dict([item async for item in _generation(generator).generate(enrichment)])
    outcome = results[AnalysisRegion.ITEM_ENRICHMENT]
    assert (
        generator.calls,
        isinstance(outcome, RegionSuccessDto)
        and isinstance(outcome.result, ItemEnrichmentResultDto)
        and len(outcome.result.assignments),
    ) == (["assignments"], 3)


async def test_관계_영역은_담당_기한을_묻지_않습니다(job: MeetingAnalysisJobDto) -> None:
    generator = Generator()
    relations = replace(job, requested=frozenset({AnalysisRegion.RELATIONS}))
    _ = [item async for item in _generation(generator).generate(relations)]
    assert "assignments" not in generator.calls


_PRIOR = PriorNoteDto(Tsid(70), datetime(2026, 10, 1, tzinfo=UTC), (), (), ())
_AGENDA_LINK = AgendaLinkDto(Tsid(70), Tsid(71), source_ref="a-1")


class Linker:
    """`MeetingLinker` 의 가짜입니다. 안건 이어짐이 받은 안건을 남깁니다."""

    def __init__(self) -> None:
        self.agendas: list[Agendas] = []

    async def analyze_projects(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        links = await self.link_projects(inputs, run_id)
        return RelationCallResultDto(links, int(bool(links)), 0, int(bool(links)))

    async def analyze_meetings(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> RelationCallResultDto:
        links = await self.link_meetings(inputs, run_id)
        return RelationCallResultDto(links, int(bool(links)), 0, int(bool(links)))

    async def link_projects(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> tuple[MeetingLinkDto, ...]:
        return ()

    async def link_meetings(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> tuple[MeetingLinkDto, ...]:
        return ()

    async def link_agendas(
        self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
    ) -> tuple[AgendaLinkDto, ...]:
        self.agendas.append(agendas)
        return (_AGENDA_LINK,)


class StoredAgendas(AgendaSummaries):
    """확정과 저장된 안건 읽기 중 무엇을 불렀는지 남깁니다."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
        self.calls.append("settle")
        return NO_AGENDAS

    async def load_agendas(self, inputs: MeetingInputDto) -> SettledAgendas:
        self.calls.append("load")
        return NO_AGENDAS


def _linked(agendas: StoredAgendas, linker: Linker) -> LangGraphMeetingGeneration:
    return LangGraphMeetingGeneration(
        MeetingGenerationService(
            MeetingReadinessService(Progress(), NO_WAIT),
            result_version_factory=_versions(),
            models=ModelRoute(Generator(), EmptyProjects(), 3, linker),
            agendas=_route(agendas),
        )
    )


async def test_요약은_같은_확정_안건으로_안건_이어짐을_싣습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    linked = replace(job, inputs=replace(job.inputs, prior_notes=(_PRIOR,)))
    linker = Linker()
    results = dict([item async for item in _linked(StoredAgendas(), linker).generate(linked)])

    summary = results[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionSuccessDto)
    assert isinstance(summary.result, SummaryResultDto)
    assert (summary.result.agenda_links, linker.agendas) == (
        (_AGENDA_LINK,),
        [NO_AGENDAS.agendas],
    )


async def test_관계만_다시_돌면_안건을_읽거나_확정하지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    retry = replace(
        job,
        requested=frozenset({AnalysisRegion.RELATIONS}),
        inputs=replace(job.inputs, prior_notes=(_PRIOR,)),
    )
    agendas = StoredAgendas()
    [item async for item in _linked(agendas, Linker()).generate(retry)]

    assert agendas.calls == []


@pytest.mark.parametrize(
    ("stage", "failed"),
    [
        ("summary", AnalysisRegion.SUMMARY),
        ("settlement", AnalysisRegion.SUMMARY),
        ("agenda_links", AnalysisRegion.SUMMARY),
        ("project_links", AnalysisRegion.RELATIONS),
        ("meeting_links", AnalysisRegion.RELATIONS),
        ("assignments", AnalysisRegion.ITEM_ENRICHMENT),
    ],
)
async def test_차단된_영역은_차단_코드로_닫고_다른_영역의_성공은_남깁니다(
    job: MeetingAnalysisJobDto, stage: str, failed: AnalysisRegion
) -> None:
    class BlockedAssignments(Generator):
        async def generate_assignments(
            self, inputs: AssignmentInputDto, run_id: Tsid
        ) -> AssignmentDraftsDto:
            if stage == "assignments":
                raise MeetingModelBlockedError("provider 차단")
            return await super().generate_assignments(inputs, run_id)

    class BlockedAgendas(AgendaSummaries):
        async def settle_agendas(self, inputs: MeetingInputDto, run_id: Tsid) -> SettledAgendas:
            if stage == "settlement":
                raise MeetingModelBlockedError("provider 차단")
            return NO_AGENDAS

    class BlockedLinks(Linker):
        async def link_projects(
            self, inputs: ProjectRelationInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            if stage == "project_links":
                raise MeetingModelBlockedError("provider 차단")
            return ()

        async def link_meetings(
            self, inputs: MeetingInputDto, run_id: Tsid
        ) -> tuple[MeetingLinkDto, ...]:
            if stage == "meeting_links":
                raise MeetingModelBlockedError("provider 차단")
            return ()

        async def link_agendas(
            self, inputs: MeetingInputDto, agendas: Agendas, run_id: Tsid
        ) -> tuple[AgendaLinkDto, ...]:
            if stage == "agenda_links":
                raise MeetingModelBlockedError("provider 차단")
            return ()

    agendas = BlockedAgendas(
        error=MeetingModelBlockedError("provider 차단") if stage == "summary" else None
    )
    generation = _generation(BlockedAssignments(), agendas=_route(agendas), linker=BlockedLinks())
    requested = frozenset(
        {AnalysisRegion.SUMMARY, AnalysisRegion.RELATIONS, AnalysisRegion.ITEM_ENRICHMENT}
    )
    results = dict([item async for item in generation.generate(replace(job, requested=requested))])
    assert {
        region: result.code if isinstance(result, RegionFailureDto) else "OK"
        for region, result in results.items()
    } == {region: "MODERATION_BLOCKED" if region is failed else "OK" for region in requested}


def test_요약_본문도_실패한_경우_안건_이어짐의_차단_코드를_보존합니다() -> None:
    blocked = RegionFailureDto("MODERATION_BLOCKED", "제공사 차단")
    outcome = MeetingGenerationService.with_summary_links(
        RegionFailureDto("GENERATION_TIMEOUT", "요약 시간 초과"), blocked
    )
    assert outcome == blocked
