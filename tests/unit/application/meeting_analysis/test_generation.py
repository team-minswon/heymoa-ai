import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import replace

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from tests.doubles.ports import EmptyProjects

from heymoa.application.dto.live.dispatch import LiveProgressDto
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttemptDto, AnalysisProgressDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftDto,
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.dto.meeting_analysis.refinement import (
    RefinedRelationsDto,
    RefinementReportDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationAxis,
    EvaluationDraftsDto,
    EvaluationResultDto,
    MeetingRelationDto,
    ObservationDraftDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.summary import ClusterSetDto, SummaryResultDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingReadiness, ProjectRelationTargets
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.meeting_analysis import (
    MeetingInputTooLargeError,
    ReadinessWaitPolicy,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.application.services.meeting_analysis.meeting_readiness_service import (
    MeetingReadinessService,
)
from heymoa.application.services.meeting_analysis.references import resolve_label
from heymoa.application.services.meeting_analysis.relations.refinement import build_relation
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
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
    """영역 하나에 호출 하나인 가짜입니다. 관계 다듬기는 `Refiner` 가 이것의 RELATIONS 를 한 번 부릅니다."""

    def __init__(self, failed: AnalysisRegion | None = None, error: BaseException | None = None):
        self.failed = failed
        self.error = error or RuntimeError("provider failure")
        self.calls: list[AnalysisRegion] = []

    async def generate_region(
        self, inputs: object, region: AnalysisRegion, run_id: Tsid
    ) -> EvaluationDraftsDto | None:
        self.calls.append(region)
        if region is self.failed:
            raise self.error
        if region is AnalysisRegion.RELATIONS:
            return None
        return EvaluationDraftsDto((), "현재 회의", "근거의 충분성", "근거 부족")

    async def generate_evaluation(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> EvaluationDraftsDto:
        drafts = await self.generate_region(inputs, AnalysisRegion.EVALUATION, run_id)
        if drafts is None:
            raise ValueError("요청 영역과 생성 결과가 다릅니다")
        return drafts

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        """판정을 내지 않습니다. 선별이 현재 할 일마다 미정으로 채웁니다."""
        return AssignmentDraftsDto(())

    async def generate_project_relations(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> ProjectRelationDraftsDto:
        return ProjectRelationDraftsDto((), ())


class Refiner:
    """다듬기를 한 번의 RELATIONS 생성으로 셉니다. 판정은 내지 않아 받은 초안이 그대로 결과입니다."""

    def __init__(self, generator: Generator, drafts: tuple[MeetingRelationDto, ...] = ()) -> None:
        self._generator = generator
        self._drafts = drafts

    async def refine_relations(self, inputs: MeetingInputDto, run_id: Tsid) -> RefinedRelationsDto:
        if await self._generator.generate_region(inputs, AnalysisRegion.RELATIONS, run_id):
            raise ValueError("요청 영역과 생성 결과가 다릅니다")
        return RefinedRelationsDto(self._drafts, RefinementReportDto(0, 0, 0, 0, (), 0, (), 0))


class LocalRelationGenerator(Generator):
    """실시간 원장에 할 일 T1 → 결정 D1 실행 관계 초안이 하나 있는 회의입니다."""


def one_draft(meeting: MeetingInputDto) -> tuple[MeetingRelationDto, ...]:
    return (
        build_relation(
            POLICIES.relations,
            resolve_label(meeting, "T1"),
            resolve_label(meeting, "D1"),
            MeetingRelationKind.IMPLEMENTS,
            RelationJudgment.UNCERTAIN,
            "실시간 판정을 이어받은 관계입니다.",
            (),
        ),
    )


@pytest.fixture
def job(meeting: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        Tsid(400),
        Tsid(401),
        meeting,
        "fixture-v1",
        frozenset(AnalysisRegion),
        CallbackTarget("http://server/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


def _generation(
    generator: Generator,
    *,
    readiness: MeetingReadiness | None = None,
    projects: ProjectRelationTargets | None = None,
    run_timeout_seconds: float | None = None,
    agendas: AgendaRoute | None = None,
    drafts: tuple[MeetingRelationDto, ...] = (),
) -> LangGraphMeetingGeneration:
    return LangGraphMeetingGeneration(
        MeetingGenerationService(
            readiness or MeetingReadinessService(Progress(), NO_WAIT),
            generator,
            result_version_factory=_versions(),
            relations=LangGraphRelationsDrafts(
                generator, Refiner(generator, drafts), projects or EmptyProjects(), 3
            ),
            agendas=agendas or _route(AgendaSummaries()),
            run_timeout_seconds=run_timeout_seconds,
        )
    )


@pytest.mark.parametrize("failed", [AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION])
async def test_한_영역이_실패해도_다른_결과는_성공으로_남습니다(
    job: MeetingAnalysisJobDto, failed: AnalysisRegion
) -> None:
    """관계 위에 서는 요약만 관계 실패를 따라갑니다. 평가는 어느 쪽에도 매이지 않습니다."""
    results = dict([item async for item in _generation(Generator(failed)).generate(job)])
    assert {region: isinstance(result, RegionFailureDto) for region, result in results.items()} == {
        region: region is failed
        or (failed is AnalysisRegion.RELATIONS and region is AnalysisRegion.SUMMARY)
        for region in AnalysisRegion
    }


async def test_관계가_실패하면_요약은_같은_사유로_실패하고_모델을_부르지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generator = Generator(AnalysisRegion.RELATIONS, TimeoutError())
    results = dict([item async for item in _generation(generator).generate(job)])
    assert (results[AnalysisRegion.SUMMARY], generator.calls.count(AnalysisRegion.SUMMARY)) == (
        results[AnalysisRegion.RELATIONS],
        0,
    )


async def test_관계_없이_요약만_요청하면_오류입니다(job: MeetingAnalysisJobDto) -> None:
    only_summary = replace(job, requested=frozenset({AnalysisRegion.SUMMARY}))
    generation = _generation(Generator())
    with pytest.raises(ValueError, match="관계 결과"):
        _ = [item async for item in generation.generate(only_summary)]


@pytest.mark.parametrize("change", ["speaker_source", "incomplete"])
async def test_준비_실패는_모델을_호출하지_않습니다(
    job: MeetingAnalysisJobDto, change: str
) -> None:
    read = job.inputs.read
    changed = {
        "speaker_source": replace(read, speaker_source_revision=None),
        "incomplete": replace(read, complete=False),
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


async def test_평가만_요청하면_관계를_다시_생성하지_않습니다(job: MeetingAnalysisJobDto) -> None:
    generator = Generator()
    results = [
        item
        async for item in _generation(generator).generate(
            replace(job, requested=frozenset({AnalysisRegion.EVALUATION}))
        )
    ]
    assert (generator.calls, [region for region, _ in results]) == (
        [AnalysisRegion.EVALUATION],
        [AnalysisRegion.EVALUATION],
    )


async def test_관계를_먼저_내고_호출자가_보관하는_동안_평가는_계속_돕니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generator = Generator()
    stream = _generation(generator).generate(job)
    try:
        region, result = await anext(stream)
        assert (region, isinstance(result, RegionSuccessDto)) == (AnalysisRegion.RELATIONS, True)
    finally:
        await stream.aclose()


async def test_바깥_취소는_도는_영역까지_취소하고_전파합니다(job: MeetingAnalysisJobDto) -> None:
    class Hanging(Generator):
        cancelled = 0

        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                self.cancelled += 1
                raise
            raise AssertionError

    generator = Hanging()
    consume = asyncio.ensure_future(_drain(_generation(generator).generate(job)))
    await asyncio.sleep(0.05)
    consume.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consume
    assert generator.cancelled == 2


async def _drain(stream: AsyncIterator[object]) -> None:
    async for _ in stream:
        pass


class RelationsAfterEvaluation(Generator):
    """관계 생성이 평가가 끝나기를 기다립니다. 평가가 관계 뒤에 시작하면 관계가 시간을 넘깁니다."""

    def __init__(self) -> None:
        super().__init__()
        self.evaluated = asyncio.Event()

    async def generate_region(
        self, inputs: object, region: AnalysisRegion, run_id: Tsid
    ) -> EvaluationDraftsDto | None:
        if region is AnalysisRegion.RELATIONS:
            async with asyncio.timeout(1):
                await self.evaluated.wait()
        result = await super().generate_region(inputs, region, run_id)
        if region is AnalysisRegion.EVALUATION:
            self.evaluated.set()
        return result


async def test_평가는_관계를_기다리지_않습니다(job: MeetingAnalysisJobDto) -> None:
    results = dict([item async for item in _generation(RelationsAfterEvaluation()).generate(job)])
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccessDto)


async def test_평가가_먼저_끝나도_결과는_영역_순서로_냅니다(job: MeetingAnalysisJobDto) -> None:
    regions = [region async for region, _ in _generation(RelationsAfterEvaluation()).generate(job)]
    assert regions == list(AnalysisRegion)


async def test_정상_빈_회의는_모델_없이_관계_없음과_평가_불가입니다(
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
        read=replace(job.inputs.read, boundary_sequence=0, applies=()),
    )
    results = dict(
        [
            item
            async for item in _generation(
                generator, readiness=MeetingReadinessService(EmptyProgress(), NO_WAIT)
            ).generate(replace(job, inputs=empty))
        ]
    )
    relations, evaluation = results[AnalysisRegion.RELATIONS], results[AnalysisRegion.EVALUATION]
    summary = results[AnalysisRegion.SUMMARY]
    assert (
        generator.calls,
        isinstance(relations, RegionSuccessDto) and relations.result == RelationResultDto((), ()),
        isinstance(evaluation, RegionSuccessDto)
        and isinstance(evaluation.result, EvaluationResultDto)
        and bool(evaluation.result.unavailable_reason),
        isinstance(summary, RegionSuccessDto)
        and isinstance(summary.result, SummaryResultDto)
        and summary.result.headline is None,
    ) == ([], True, True, True)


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
    ) == [
        Tsid(500),
        Tsid(501),
        Tsid(502),
    ]


@pytest.mark.parametrize("stage", ["generation"])
async def test_출력_거절은_단계를_남기고_응답_본문은_로그에_싣지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    class InvalidGenerator(Generator):
        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            if region is AnalysisRegion.RELATIONS:
                if stage == "generation":
                    raise ValueError("private-model-response")
                return EvaluationDraftsDto((), "private-model-response", "기준", "근거 부족")
            return await super().generate_region(inputs, region, run_id)

    results = dict([item async for item in _generation(InvalidGenerator()).generate(job)])
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionFailureDto)
    assert isinstance(results[AnalysisRegion.EVALUATION], RegionSuccessDto)
    assert f"run_id={job.run_id} region=RELATIONS stage={stage}" in caplog.text
    assert "error_type=INVALID_OUTPUT exception_type=ValueError" in caplog.text
    assert "private-model-response" not in caplog.text


async def test_출력_거절_로그는_걸린_규칙의_위치를_남기고_사용자_글은_싣지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class UnknownCitation(Generator):
        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            if region is AnalysisRegion.EVALUATION:
                observation = ObservationDraftDto(
                    EvaluationAxis.DECISION_CLARITY,
                    "private-user-text",
                    "private-user-text",
                    (),
                    (987654321,),
                )
                return EvaluationDraftsDto((observation,), "현재 회의", "기준", None)
            return await super().generate_region(inputs, region, run_id)

    results = dict([item async for item in _generation(UnknownCitation()).generate(job)])

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailureDto)
    [record] = [r for r in caplog.records if "출력 거절" in r.getMessage()]
    assert re.search(
        r"rule=result\.__init__:\d+>result\.__post_init__:\d+$",
        record.getMessage(),
    )
    assert "private-user-text" not in caplog.text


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

    generation = _generation(Generator(AnalysisRegion.EVALUATION, invalid))
    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailureDto)
    assert "error_type=INVALID_OUTPUT" in caplog.text
    assert "fields=due:int_parsing,?:extra_forbidden" in caplog.text
    assert "private-user-text" not in caplog.text
    assert "private-invented-key" not in caplog.text


async def test_생성_실패_로그도_난_위치를_남깁니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    generation = _generation(
        Generator(AnalysisRegion.EVALUATION, RuntimeError("private-user-text"))
    )
    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailureDto)
    [record] = [r for r in caplog.records if "GENERATION_FAILED" in r.getMessage()]
    assert re.search(r"rule=meeting_generation_service\.\w+:\d+", record.getMessage())
    assert "private-user-text" not in caplog.text


async def test_도착_항목이_없으면_프로젝트_대비_모델을_부르지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    class Refusing(Generator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInputDto, run_id: Tsid
        ) -> ProjectRelationDraftsDto:
            raise AssertionError("도착 항목 없이 프로젝트 대비 모델을 불렀습니다")

    results = dict([item async for item in _generation(Refusing()).generate(job)])
    assert not isinstance(results[AnalysisRegion.RELATIONS], RegionFailureDto)


async def test_담당_기한_생성_실패는_미정으로_줄이고_다른_분석을_유지합니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingAssignments(LocalRelationGenerator):
        async def generate_assignments(
            self, inputs: AssignmentInputDto, run_id: Tsid
        ) -> AssignmentDraftsDto:
            raise RuntimeError("private-assignment-response")

    results = dict(
        [
            item
            async for item in _generation(
                FailingAssignments(), drafts=one_draft(job.inputs)
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccessDto)
        and isinstance(relations.result, RelationResultDto)
        and len(relations.result.relations) == 1
        and bool(relations.result.assignments)
        and all(
            assignment.assignee is None and assignment.due is None
            for assignment in relations.result.assignments
        )
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)
        and "stage=assignments exception_type=RuntimeError" in caplog.text
        and "private-assignment-response" not in caplog.text
    )


async def test_프로젝트_지식_실패는_회의_관계와_요약을_유지합니다(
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
                LocalRelationGenerator(), projects=Conflicting(), drafts=one_draft(job.inputs)
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccessDto)
        and isinstance(relations.result, RelationResultDto)
        and len(relations.result.relations) == 1
        and relations.result.project_relations == ()
        and relations.result.task_changes == ()
        and isinstance(results[AnalysisRegion.EVALUATION], RegionSuccessDto)
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)
        and "stage=project_targets exception_type=KnowledgeReadError" in caplog.text
    )


async def test_프로젝트_대비_생성_실패는_회의_관계와_요약을_유지합니다(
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

    class FailingProjectRelations(LocalRelationGenerator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInputDto, run_id: Tsid
        ) -> ProjectRelationDraftsDto:
            raise TimeoutError("private-project-response")

    results = dict(
        [
            item
            async for item in _generation(
                FailingProjectRelations(), projects=OneTarget(), drafts=one_draft(job.inputs)
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccessDto)
        and isinstance(relations.result, RelationResultDto)
        and len(relations.result.relations) == 1
        and relations.result.project_relations == ()
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccessDto)
        and "stage=project_relations exception_type=TimeoutError" in caplog.text
        and "private-project-response" not in caplog.text
    )


async def test_프로젝트_대비_판정이_관계_결과에_실립니다(job: MeetingAnalysisJobDto) -> None:
    """fixture 의 D1 은 열린 결정이고 발화 1 을 인용합니다."""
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
            sources = tuple(
                ProjectRelationSourceDto(item.reference, ()) for item in inputs.current_items
            )
            return ProjectRelationInputDto(inputs, sources, (target,), ())

    class Relating(Generator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInputDto, run_id: Tsid
        ) -> ProjectRelationDraftsDto:
            draft = ProjectRelationDraftDto(
                ProjectRelationKind.REPLACES,
                "D1",
                1,
                RelationJudgment.PROPOSED,
                "뒤집음",
                None,
                (1,),
            )
            return ProjectRelationDraftsDto((draft,), ())

    results = dict(
        [item async for item in _generation(Relating(), projects=OneTarget()).generate(job)]
    )
    relations = results[AnalysisRegion.RELATIONS]
    assert isinstance(relations, RegionSuccessDto) and isinstance(
        relations.result, RelationResultDto
    )
    assert [(item.target, item.ends_target) for item in relations.result.project_relations] == [
        (target.reference, True)
    ]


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

    class TooLargeGenerator(Generator):
        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            if region is AnalysisRegion.RELATIONS:
                raise MeetingInputTooLargeError("입력이 큽니다")
            return await super().generate_region(inputs, region, run_id)

    with caplog.at_level(logging.WARNING):
        results = dict([item async for item in _generation(TooLargeGenerator()).generate(job)])

    failure = results[AnalysisRegion.RELATIONS]
    assert isinstance(failure, RegionFailureDto) and failure.code == "INPUT_TOO_LARGE"
    assert "error_type=INPUT_TOO_LARGE" in caplog.text
    assert f"run_id={job.run_id} region=RELATIONS" in caplog.text


async def test_영역_시간_초과는_조용히_지나가지_않습니다(
    job: MeetingAnalysisJobDto, caplog: pytest.LogCaptureFixture
) -> None:
    class SlowGenerator(Generator):
        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            if region is AnalysisRegion.RELATIONS:
                raise TimeoutError
            return await super().generate_region(inputs, region, run_id)

    with caplog.at_level(logging.WARNING):
        results = dict([item async for item in _generation(SlowGenerator()).generate(job)])

    failure = results[AnalysisRegion.RELATIONS]
    assert isinstance(failure, RegionFailureDto) and failure.code == "GENERATION_TIMEOUT"
    assert "error_type=GENERATION_TIMEOUT" in caplog.text


async def test_한_판_기한을_넘기면_남은_영역을_시간_초과로_닫고_성공한_영역은_남깁니다(
    job: MeetingAnalysisJobDto,
) -> None:
    """평가가 끝나지 않아도 기한에 도는 호출을 취소하고 시간 초과로 닫습니다. 관계와 그 위의 요약은
    평가를 기다리지 않아 성공으로 남습니다."""

    class HangingEvaluation(Generator):
        cancelled = False

        async def generate_region(
            self, inputs: object, region: AnalysisRegion, run_id: Tsid
        ) -> EvaluationDraftsDto | None:
            if region is AnalysisRegion.EVALUATION:
                self.calls.append(region)
                try:
                    await asyncio.sleep(3600)
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            return await super().generate_region(inputs, region, run_id)

    generator = HangingEvaluation()
    generation = _generation(generator, run_timeout_seconds=0.05)
    async with asyncio.timeout(2):
        results = dict([item async for item in generation.generate(job)])

    assert {
        region: result.code if isinstance(result, RegionFailureDto) else "OK"
        for region, result in results.items()
    } == {
        AnalysisRegion.RELATIONS: "OK",
        AnalysisRegion.EVALUATION: "GENERATION_TIMEOUT",
        AnalysisRegion.SUMMARY: "OK",
    }
    assert generator.cancelled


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
    } == dict.fromkeys(AnalysisRegion, "GENERATION_TIMEOUT")
    assert generator.calls == []


AGENDA_SUMMARY = AgendaSummaryDto(
    SummaryResultDto(ClusterSetDto(()), None, (), ()), None, (), None, 0
)


class AgendaSummaries:
    """`AgendaSummarizer` 의 가짜입니다. 받은 관계를 남기고 빈 요약을 돌려줍니다."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        """안건 요약이 시작되면 섭니다."""
        self.relations: list[tuple[MeetingRelationDto, ...]] = []

    async def summarize_agendas(
        self, inputs: MeetingInputDto, relations: Sequence[MeetingRelationDto], run_id: Tsid
    ) -> AgendaSummaryDto:
        self.started.set()
        self.relations.append(tuple(relations))
        return AGENDA_SUMMARY


def _route(
    agendas: AgendaSummaries,
    *,
    with_relations: bool = False,
    reported: list[tuple[Tsid, AgendaSummaryDto]] | None = None,
) -> AgendaRoute:
    sink = [] if reported is None else reported
    return AgendaRoute(agendas, with_relations, lambda run_id, s: sink.append((run_id, s)))


class RelationsAfterAgendas(Generator):
    """관계 생성이 안건 경계 호출을 기다립니다. 요약이 관계 뒤에 시작하면 관계가 시간을 넘깁니다."""

    def __init__(self, agendas: AgendaSummaries) -> None:
        super().__init__()
        self.agendas = agendas

    async def generate_region(
        self, inputs: object, region: AnalysisRegion, run_id: Tsid
    ) -> EvaluationDraftsDto | None:
        if region is AnalysisRegion.RELATIONS:
            async with asyncio.timeout(1):
                await self.agendas.started.wait()
        return await super().generate_region(inputs, region, run_id)


async def test_안건_경로를_켜면_요약을_안건_경로로_만들고_기존_요약_모델은_부르지_않습니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generator = Generator()
    generation = _generation(generator, agendas=_route(AgendaSummaries()))

    results = dict([item async for item in generation.generate(job)])

    summary = results[AnalysisRegion.SUMMARY]
    assert (
        generator.calls.count(AnalysisRegion.SUMMARY),
        isinstance(summary, RegionSuccessDto) and summary.result,
    ) == (0, AGENDA_SUMMARY.result)


async def test_관계_해석을_끈_안건_경로는_요약을_관계와_동시에_시작합니다(
    job: MeetingAnalysisJobDto,
) -> None:
    agendas = AgendaSummaries()
    generation = _generation(RelationsAfterAgendas(agendas), agendas=_route(agendas))

    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccessDto)


async def test_요약을_관계와_동시에_시작해도_결과는_영역_순서로_냅니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generation = _generation(Generator(), agendas=_route(AgendaSummaries()))

    regions = [region async for region, _ in generation.generate(job)]

    assert regions == list(AnalysisRegion)


async def test_요약을_관계와_동시에_시작해도_관계가_실패하면_요약은_같은_사유입니다(
    job: MeetingAnalysisJobDto,
) -> None:
    generation = _generation(Generator(AnalysisRegion.RELATIONS), agendas=_route(AgendaSummaries()))

    results = dict([item async for item in generation.generate(job)])

    assert results[AnalysisRegion.SUMMARY] == results[AnalysisRegion.RELATIONS]


@pytest.mark.parametrize(("with_relations", "expected"), [(True, 1), (False, 0)])
async def test_관계_해석을_켜야_안건_해석이_관계를_읽습니다(
    job: MeetingAnalysisJobDto, with_relations: bool, expected: int
) -> None:
    agendas = AgendaSummaries()
    generation = _generation(
        LocalRelationGenerator(),
        agendas=_route(agendas, with_relations=with_relations),
        drafts=one_draft(job.inputs),
    )

    _ = [item async for item in generation.generate(job)]

    assert sum(len(r) for r in agendas.relations) == expected


async def test_안건_요약의_단계별_결과를_관측에_넘깁니다(job: MeetingAnalysisJobDto) -> None:
    reported: list[tuple[Tsid, AgendaSummaryDto]] = []
    generation = _generation(Generator(), agendas=_route(AgendaSummaries(), reported=reported))

    _ = [item async for item in generation.generate(job)]

    assert [run_id for run_id, _ in reported] == [job.run_id]
