import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import replace

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from tests.doubles.ports import EmptyProjects

from heymoa.application.dto.live.dispatch import LiveProgress
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraft, AssignmentInput
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.progress import AnalysisAttempt, AnalysisProgress
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraft,
    ProjectRelationDrafts,
    ProjectRelationInput,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationAxis,
    EvaluationObservation,
    EvaluationResult,
    MeetingRelation,
    RegionFailure,
    RegionSuccess,
    RelationDraft,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentenceDraft,
    ClusterSet,
    ParagraphDraft,
    SentenceDraft,
    SummaryDrafts,
    SummaryInput,
    SummaryResult,
)
from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.dto.project_knowledge import (
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingReadiness, ProjectRelationTargets
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.meeting_analysis import (
    MeetingInputTooLargeError,
    ReadinessWaitPolicy,
    SummaryLimits,
)
from heymoa.application.services.meeting_generation import AgendaRoute, MeetingGeneration
from heymoa.application.services.meeting_readiness import MeetingReadinessCheck
from heymoa.application.services.meeting_references import label_of
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration

NO_WAIT = ReadinessWaitPolicy(timeout_seconds=0, interval_seconds=1)


class Progress:
    async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
        return AnalysisProgress(
            LiveProgress(note_id, 4, 4),
            (AnalysisAttempt(Tsid(300), note_id, 1, 4, AttemptStatus.PROCESSED),),
        )


class Generator:
    def __init__(self, failed: AnalysisRegion | None = None, error: BaseException | None = None):
        self.failed = failed
        self.error = error or RuntimeError("provider failure")
        self.calls: list[AnalysisRegion] = []

    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        self.calls.append(region)
        if region is self.failed:
            raise self.error
        if region is AnalysisRegion.RELATIONS:
            return RelationDrafts((), ())
        return EvaluationResult((), "현재 회의", "근거의 충분성", "근거 부족")

    async def generate_assignments(
        self, inputs: AssignmentInput, run_id: Tsid
    ) -> tuple[AssignmentDraft, ...]:
        """판정을 내지 않습니다. 선별이 현재 할 일마다 미정으로 채웁니다."""
        return ()

    async def generate_project_relations(
        self, inputs: ProjectRelationInput, run_id: Tsid
    ) -> ProjectRelationDrafts:
        return ProjectRelationDrafts((), ())

    async def generate_summary(
        self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
    ) -> SummaryDrafts:
        """클러스터마다 구성원 하나를 가리키는 문장 하나를 내는 정직한 초안입니다."""
        self.calls.append(AnalysisRegion.SUMMARY)
        if self.failed is AnalysisRegion.SUMMARY:
            raise self.error
        return SummaryDrafts(
            ClusterSentenceDraft("한 줄", (1,)),
            (ClusterSentenceDraft("회의 전체.", (1,)),),
            tuple(
                ParagraphDraft(
                    cluster.ordinal,
                    "주제",
                    (
                        SentenceDraft(
                            "문장.", (label_of(inputs.meeting, cluster.members[0].proposal),), ()
                        ),
                    ),
                )
                for cluster in inputs.clustering.clusters
            ),
        )


class LocalRelationGenerator(Generator):
    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        if region is AnalysisRegion.RELATIONS:
            self.calls.append(region)
            return RelationDrafts(
                (),
                (
                    RelationDraft(
                        MeetingRelationKind.EXECUTES,
                        "D1",
                        "T1",
                        RelationJudgment.PROPOSED,
                        "결정을 실행하는 작업입니다.",
                        (1,),
                    ),
                ),
            )
        return await super().generate_region(inputs, region, run_id)


@pytest.fixture
def job(meeting: MeetingInput) -> MeetingAnalysisJob:
    return MeetingAnalysisJob(
        Tsid(400),
        Tsid(401),
        meeting,
        "fixture-v1",
        frozenset(AnalysisRegion),
        CallbackTarget("http://server/callback", None),
        KnowledgeReader(Tsid(1), Tsid(2)),
    )


def _generation(
    generator: Generator,
    *,
    readiness: MeetingReadiness | None = None,
    projects: ProjectRelationTargets | None = None,
    run_timeout_seconds: float | None = None,
    summary_limits: SummaryLimits | None = None,
    agendas: AgendaRoute | None = None,
) -> LangGraphMeetingGeneration:
    return LangGraphMeetingGeneration(
        MeetingGeneration(
            readiness or MeetingReadinessCheck(Progress(), NO_WAIT),
            generator,
            result_version_factory=_versions(),
            projects=projects or EmptyProjects(),
            summary_limits=summary_limits,
            agendas=agendas,
            assignment_window=3,
            run_timeout_seconds=run_timeout_seconds,
        )
    )


@pytest.mark.parametrize("failed", list(AnalysisRegion))
async def test_한_영역이_실패해도_다른_결과는_성공으로_남습니다(
    job: MeetingAnalysisJob, failed: AnalysisRegion
) -> None:
    """관계 위에 서는 요약만 관계 실패를 따라갑니다. 평가는 어느 쪽에도 매이지 않습니다."""
    results = dict([item async for item in _generation(Generator(failed)).generate(job)])
    assert {region: isinstance(result, RegionFailure) for region, result in results.items()} == {
        region: region is failed
        or (failed is AnalysisRegion.RELATIONS and region is AnalysisRegion.SUMMARY)
        for region in AnalysisRegion
    }


async def test_관계가_실패하면_요약은_같은_사유로_실패하고_모델을_부르지_않습니다(
    job: MeetingAnalysisJob,
) -> None:
    generator = Generator(AnalysisRegion.RELATIONS, TimeoutError())
    results = dict([item async for item in _generation(generator).generate(job)])
    assert (results[AnalysisRegion.SUMMARY], generator.calls.count(AnalysisRegion.SUMMARY)) == (
        results[AnalysisRegion.RELATIONS],
        0,
    )


async def test_관계_없이_요약만_요청하면_오류입니다(job: MeetingAnalysisJob) -> None:
    only_summary = replace(job, requested=frozenset({AnalysisRegion.SUMMARY}))
    generation = _generation(Generator())
    with pytest.raises(ValueError, match="관계 결과"):
        _ = [item async for item in generation.generate(only_summary)]


async def test_요약은_관계_결과의_클러스터_위에_섭니다(job: MeetingAnalysisJob) -> None:
    results = dict([item async for item in _generation(Generator()).generate(job)])
    summary = results[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionSuccess) and isinstance(summary.result, SummaryResult)
    assert len(summary.result.paragraphs) == len(summary.result.clustering.clusters) >= 1


@pytest.mark.parametrize("change", ["speaker_source", "incomplete"])
async def test_준비_실패는_모델을_호출하지_않습니다(job: MeetingAnalysisJob, change: str) -> None:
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
    assert (generator.calls, all(isinstance(result, RegionFailure) for _, result in results)) == (
        [],
        True,
    )


async def test_부분_반영_회의는_요청한_영역을_모두_생성합니다(
    job: MeetingAnalysisJob,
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

    assert all(isinstance(result, RegionSuccess) for result in results.values())


async def test_평가만_요청하면_관계를_다시_생성하지_않습니다(job: MeetingAnalysisJob) -> None:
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
    job: MeetingAnalysisJob,
) -> None:
    generator = Generator()
    stream = _generation(generator).generate(job)
    try:
        region, result = await anext(stream)
        assert (region, isinstance(result, RegionSuccess)) == (AnalysisRegion.RELATIONS, True)
    finally:
        await stream.aclose()


async def test_바깥_취소는_도는_영역까지_취소하고_전파합니다(job: MeetingAnalysisJob) -> None:
    class Hanging(Generator):
        cancelled = 0

        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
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
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        if region is AnalysisRegion.RELATIONS:
            async with asyncio.timeout(1):
                await self.evaluated.wait()
        result = await super().generate_region(inputs, region, run_id)
        if region is AnalysisRegion.EVALUATION:
            self.evaluated.set()
        return result


async def test_평가는_관계를_기다리지_않습니다(job: MeetingAnalysisJob) -> None:
    results = dict([item async for item in _generation(RelationsAfterEvaluation()).generate(job)])
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccess)


async def test_평가가_먼저_끝나도_결과는_영역_순서로_냅니다(job: MeetingAnalysisJob) -> None:
    regions = [region async for region, _ in _generation(RelationsAfterEvaluation()).generate(job)]
    assert regions == list(AnalysisRegion)


async def test_정상_빈_회의는_모델_없이_관계_없음과_평가_불가입니다(
    job: MeetingAnalysisJob,
) -> None:
    class EmptyProgress:
        async def load_progress(self, note_id: Tsid) -> AnalysisProgress:
            return AnalysisProgress(None, ())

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
                generator, readiness=MeetingReadinessCheck(EmptyProgress(), NO_WAIT)
            ).generate(replace(job, inputs=empty))
        ]
    )
    relations, evaluation = results[AnalysisRegion.RELATIONS], results[AnalysisRegion.EVALUATION]
    summary = results[AnalysisRegion.SUMMARY]
    assert (
        generator.calls,
        isinstance(relations, RegionSuccess) and relations.result == RelationResult((), ()),
        isinstance(evaluation, RegionSuccess)
        and isinstance(evaluation.result, EvaluationResult)
        and bool(evaluation.result.unavailable_reason),
        isinstance(summary, RegionSuccess)
        and isinstance(summary.result, SummaryResult)
        and summary.result.headline is None,
    ) == ([], True, True, True)


def _versions() -> Callable[[], Tsid]:
    return iter((Tsid(500), Tsid(501), Tsid(502))).__next__


async def test_준비_판정과_결과_버전은_주입한_구현을_사용합니다(job: MeetingAnalysisJob) -> None:
    class Ready:
        async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
            return None

    results = [
        outcome async for outcome in _generation(Generator(), readiness=Ready()).generate(job)
    ]
    assert sorted(result.version for _, result in results if isinstance(result, RegionSuccess)) == [
        Tsid(500),
        Tsid(501),
        Tsid(502),
    ]


@pytest.mark.parametrize("stage", ["generation", "validation"])
async def test_출력_거절은_단계를_남기고_응답_본문은_로그에_싣지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    class InvalidGenerator(Generator):
        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
            if region is AnalysisRegion.RELATIONS:
                if stage == "generation":
                    raise ValueError("private-model-response")
                return EvaluationResult((), "private-model-response", "기준", "근거 부족")
            return await super().generate_region(inputs, region, run_id)

    results = dict([item async for item in _generation(InvalidGenerator()).generate(job)])
    assert isinstance(results[AnalysisRegion.RELATIONS], RegionFailure)
    assert isinstance(results[AnalysisRegion.EVALUATION], RegionSuccess)
    assert f"run_id={job.run_id} region=RELATIONS stage={stage}" in caplog.text
    assert "error_type=INVALID_OUTPUT exception_type=ValueError" in caplog.text
    assert "private-model-response" not in caplog.text


async def test_출력_거절_로그는_걸린_규칙의_위치를_남기고_사용자_글은_싣지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    class UnknownCitation(Generator):
        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
            if region is AnalysisRegion.EVALUATION:
                observation = EvaluationObservation(
                    EvaluationAxis.DECISION_CLARITY,
                    "private-user-text",
                    "private-user-text",
                    (),
                    (Tsid(987654321),),
                )
                return EvaluationResult((observation,), "현재 회의", "기준")
            return await super().generate_region(inputs, region, run_id)

    results = dict([item async for item in _generation(UnknownCitation()).generate(job)])

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailure)
    [record] = [r for r in caplog.records if "출력 거절" in r.getMessage()]
    assert re.search(
        r"rule=meeting_references\.validate_evaluation:\d+>meeting_references\._require_references:\d+$",
        record.getMessage(),
    )
    assert "private-user-text" not in caplog.text


async def test_스키마_거절은_필드_위치와_오류_종류만_남깁니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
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

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailure)
    assert "error_type=INVALID_OUTPUT" in caplog.text
    assert "fields=due:int_parsing,?:extra_forbidden" in caplog.text
    assert "private-user-text" not in caplog.text
    assert "private-invented-key" not in caplog.text


async def test_생성_실패_로그도_난_위치를_남깁니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    generation = _generation(
        Generator(AnalysisRegion.EVALUATION, RuntimeError("private-user-text"))
    )
    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.EVALUATION], RegionFailure)
    [record] = [r for r in caplog.records if "GENERATION_FAILED" in r.getMessage()]
    assert re.search(r"rule=meeting_generation\.\w+:\d+", record.getMessage())
    assert "private-user-text" not in caplog.text


async def test_도착_항목이_없으면_프로젝트_대비_모델을_부르지_않습니다(
    job: MeetingAnalysisJob,
) -> None:
    class Refusing(Generator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInput, run_id: Tsid
        ) -> ProjectRelationDrafts:
            raise AssertionError("도착 항목 없이 프로젝트 대비 모델을 불렀습니다")

    results = dict([item async for item in _generation(Refusing()).generate(job)])
    assert not isinstance(results[AnalysisRegion.RELATIONS], RegionFailure)


async def test_담당_기한_생성_실패는_미정으로_줄이고_다른_분석을_유지합니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingAssignments(LocalRelationGenerator):
        async def generate_assignments(
            self, inputs: AssignmentInput, run_id: Tsid
        ) -> tuple[AssignmentDraft, ...]:
            raise RuntimeError("private-assignment-response")

    results = dict([item async for item in _generation(FailingAssignments()).generate(job)])
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccess)
        and isinstance(relations.result, RelationResult)
        and len(relations.result.relations) == 1
        and bool(relations.result.assignments)
        and all(
            assignment.assignee is None and assignment.due is None
            for assignment in relations.result.assignments
        )
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccess)
        and "stage=assignments exception_type=RuntimeError" in caplog.text
        and "private-assignment-response" not in caplog.text
    )


async def test_프로젝트_지식_실패는_회의_관계와_요약을_유지합니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    class Conflicting:
        async def collect_targets(
            self, reader: KnowledgeReader, inputs: MeetingInput
        ) -> ProjectRelationInput:
            raise KnowledgeReadError(KnowledgeReadFailure.CONFLICT)

    results = dict(
        [
            item
            async for item in _generation(
                LocalRelationGenerator(), projects=Conflicting()
            ).generate(job)
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccess)
        and isinstance(relations.result, RelationResult)
        and len(relations.result.relations) == 1
        and relations.result.project_relations == ()
        and relations.result.task_changes == ()
        and isinstance(results[AnalysisRegion.EVALUATION], RegionSuccess)
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccess)
        and "stage=project_targets exception_type=KnowledgeReadError" in caplog.text
    )


async def test_프로젝트_대비_생성_실패는_회의_관계와_요약을_유지합니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    target = ApprovedItem(
        ApprovedReference(Tsid(50), 1),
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
            self, reader: KnowledgeReader, inputs: MeetingInput
        ) -> ProjectRelationInput:
            return ProjectRelationInput(inputs, (), (target,), ())

    class FailingProjectRelations(LocalRelationGenerator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInput, run_id: Tsid
        ) -> ProjectRelationDrafts:
            raise TimeoutError("private-project-response")

    results = dict(
        [
            item
            async for item in _generation(FailingProjectRelations(), projects=OneTarget()).generate(
                job
            )
        ]
    )
    relations = results[AnalysisRegion.RELATIONS]

    assert (
        isinstance(relations, RegionSuccess)
        and isinstance(relations.result, RelationResult)
        and len(relations.result.relations) == 1
        and relations.result.project_relations == ()
        and isinstance(results[AnalysisRegion.SUMMARY], RegionSuccess)
        and "stage=project_relations exception_type=TimeoutError" in caplog.text
        and "private-project-response" not in caplog.text
    )


async def test_프로젝트_대비_판정이_관계_결과에_실립니다(job: MeetingAnalysisJob) -> None:
    """fixture 의 D1 은 열린 결정이고 발화 1 을 인용합니다."""
    target = ApprovedItem(
        ApprovedReference(Tsid(50), 1),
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
            self, reader: KnowledgeReader, inputs: MeetingInput
        ) -> ProjectRelationInput:
            return ProjectRelationInput(inputs, (), (target,), ())

    class Relating(Generator):
        async def generate_project_relations(
            self, inputs: ProjectRelationInput, run_id: Tsid
        ) -> ProjectRelationDrafts:
            draft = ProjectRelationDraft(
                ProjectRelationKind.REPLACES,
                "D1",
                1,
                RelationJudgment.PROPOSED,
                "뒤집음",
                None,
                (1,),
            )
            return ProjectRelationDrafts((draft,), ())

    results = dict(
        [item async for item in _generation(Relating(), projects=OneTarget()).generate(job)]
    )
    relations = results[AnalysisRegion.RELATIONS]
    assert isinstance(relations, RegionSuccess) and isinstance(relations.result, RelationResult)
    assert [(item.target, item.ends_target) for item in relations.result.project_relations] == [
        (target.reference, True)
    ]


async def test_사전_판정_거절은_사유를_남깁니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    """이 실패는 요청 영역 전부에 그대로 쓰입니다 — 모델은 한 번도 안 불립니다.

    APP-643 에서 사용자가 8번 재시도했는데 왜 막혔는지가 로그에 없었습니다.
    """

    class NotReady:
        async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
            return RegionFailure("NEW_SOURCE_REQUIRED", "짝 없는 시도가 있습니다.")

    with caplog.at_level(logging.WARNING):
        results = dict(
            [item async for item in _generation(Generator(), readiness=NotReady()).generate(job)]
        )

    assert all(isinstance(result, RegionFailure) for result in results.values())
    assert "회의 분석 사전 판정 거절" in caplog.text
    assert f"run_id={job.run_id}" in caplog.text
    assert "code=NEW_SOURCE_REQUIRED" in caplog.text


async def test_입력_상한_초과는_조용히_지나가지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    """상한 초과는 **정책 값을 고쳐야 하는 실패**라 운영이 제일 먼저 봐야 합니다."""

    class TooLargeGenerator(Generator):
        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
            if region is AnalysisRegion.RELATIONS:
                raise MeetingInputTooLargeError("입력이 큽니다")
            return await super().generate_region(inputs, region, run_id)

    with caplog.at_level(logging.WARNING):
        results = dict([item async for item in _generation(TooLargeGenerator()).generate(job)])

    failure = results[AnalysisRegion.RELATIONS]
    assert isinstance(failure, RegionFailure) and failure.code == "INPUT_TOO_LARGE"
    assert "error_type=INPUT_TOO_LARGE" in caplog.text
    assert f"run_id={job.run_id} region=RELATIONS" in caplog.text


async def test_영역_시간_초과는_조용히_지나가지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    class SlowGenerator(Generator):
        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
            if region is AnalysisRegion.RELATIONS:
                raise TimeoutError
            return await super().generate_region(inputs, region, run_id)

    with caplog.at_level(logging.WARNING):
        results = dict([item async for item in _generation(SlowGenerator()).generate(job)])

    failure = results[AnalysisRegion.RELATIONS]
    assert isinstance(failure, RegionFailure) and failure.code == "GENERATION_TIMEOUT"
    assert "error_type=GENERATION_TIMEOUT" in caplog.text


async def test_한_판_기한을_넘기면_남은_영역을_시간_초과로_닫고_성공한_영역은_남깁니다(
    job: MeetingAnalysisJob,
) -> None:
    """평가가 끝나지 않아도 기한에 도는 호출을 취소하고 시간 초과로 닫습니다. 관계와 그 위의 요약은
    평가를 기다리지 않아 성공으로 남습니다."""

    class HangingEvaluation(Generator):
        cancelled = False

        async def generate_region(
            self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
        ) -> RelationDrafts | EvaluationResult:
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
        region: result.code if isinstance(result, RegionFailure) else "OK"
        for region, result in results.items()
    } == {
        AnalysisRegion.RELATIONS: "OK",
        AnalysisRegion.EVALUATION: "GENERATION_TIMEOUT",
        AnalysisRegion.SUMMARY: "OK",
    }
    assert generator.cancelled


async def test_준비_조회도_한_판_기한_안에서_끊고_모델을_부르지_않습니다(
    job: MeetingAnalysisJob,
) -> None:
    class SlowReadiness:
        async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None:
            await asyncio.sleep(3600)
            return None

    generator = Generator()
    generation = _generation(generator, readiness=SlowReadiness(), run_timeout_seconds=0.05)
    async with asyncio.timeout(2):
        results = dict([item async for item in generation.generate(job)])

    assert {
        region: result.code if isinstance(result, RegionFailure) else "OK"
        for region, result in results.items()
    } == dict.fromkeys(AnalysisRegion, "GENERATION_TIMEOUT")
    assert generator.calls == []


LIMITS = SummaryLimits(
    max_lead_sentences=2,
    max_paragraph_sentences=6,
    max_sentence_characters=200,
    max_headline_characters=60,
    max_cluster_members=8,
    max_regenerations=1,
    merge_rejected_splits=True,
)


class Rejected(Generator):
    """앞 `rejected` 번은 단락 하나를 빠뜨린 요약을 냅니다. 받은 교정 지시를 남깁니다."""

    def __init__(self, rejected: int) -> None:
        super().__init__()
        self.rejected = rejected
        self.corrections: list[str | None] = []

    async def generate_summary(
        self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
    ) -> SummaryDrafts:
        self.corrections.append(correction)
        drafts = await super().generate_summary(inputs, run_id, correction)
        if len(self.corrections) > self.rejected:
            return drafts
        return replace(drafts, paragraphs=drafts.paragraphs[:-1])


async def test_요약이_검증에_걸리면_걸린_규칙을_교정_지시로_붙여_한_번_더_만듭니다(
    job: MeetingAnalysisJob,
) -> None:
    generator = Rejected(1)
    results = dict(
        [item async for item in _generation(generator, summary_limits=LIMITS).generate(job)]
    )
    corrections = generator.corrections
    assert (
        isinstance(results[AnalysisRegion.SUMMARY], RegionSuccess),
        corrections[0],
        len(corrections),
        "단락은 클러스터마다" in (corrections[-1] or ""),
    ) == (True, None, 2, True)


async def test_다시_생성은_INFO_로_run_id_와_규칙_위치만_남기고_규칙_문장은_싣지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        _ = [item async for item in _generation(Rejected(1), summary_limits=LIMITS).generate(job)]
    [record] = [r for r in caplog.records if "다시 생성" in r.getMessage()]
    message = record.getMessage()
    assert (
        record.levelno,
        bool(
            re.search(rf"run_id={job.run_id} region=SUMMARY rule=\S*screen_summary:\d+$", message)
        ),
        "단락은 클러스터마다" in message,
    ) == (logging.INFO, True, False)


async def test_다시_만든_요약도_거절되면_출력_거절로_닫고_더_부르지_않습니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    generator = Rejected(2)
    with caplog.at_level(logging.WARNING):
        results = dict(
            [item async for item in _generation(generator, summary_limits=LIMITS).generate(job)]
        )
    summary = results[AnalysisRegion.SUMMARY]
    assert (
        isinstance(summary, RegionFailure) and summary.code,
        generator.calls.count(AnalysisRegion.SUMMARY),
        f"회의 영역 출력 거절: run_id={job.run_id} region=SUMMARY stage=validation" in caplog.text,
    ) == ("INVALID_OUTPUT", 2, True)


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("provider failure"),
        TimeoutError(),
        MeetingInputTooLargeError("입력이 큽니다"),
        ValueError("영역 구조화 출력을 읽지 못했습니다"),
    ],
    ids=["생성 실패", "시간 초과", "입력 초과", "읽히지 않은 출력"],
)
async def test_생성_단계의_실패는_다시_만들지_않습니다(
    job: MeetingAnalysisJob, error: BaseException
) -> None:
    generator = Generator(AnalysisRegion.SUMMARY, error)
    _ = [item async for item in _generation(generator, summary_limits=LIMITS).generate(job)]
    assert generator.calls.count(AnalysisRegion.SUMMARY) == 1


async def test_정책의_다시_생성이_0_이면_한_번만_만듭니다(job: MeetingAnalysisJob) -> None:
    generator = Rejected(1)
    limits = LIMITS.model_copy(update={"max_regenerations": 0})
    results = dict(
        [item async for item in _generation(generator, summary_limits=limits).generate(job)]
    )
    assert (
        isinstance(results[AnalysisRegion.SUMMARY], RegionFailure),
        generator.calls.count(AnalysisRegion.SUMMARY),
    ) == (True, 1)


async def test_다시_생성도_한_판_기한에_끊기고_앞_영역은_그대로입니다(
    job: MeetingAnalysisJob,
) -> None:
    class HangingRetry(Rejected):
        cancelled = False

        async def generate_summary(
            self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
        ) -> SummaryDrafts:
            if correction is not None:
                try:
                    await asyncio.sleep(3600)
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            return await super().generate_summary(inputs, run_id, correction)

    generator = HangingRetry(1)
    generation = _generation(generator, run_timeout_seconds=0.05, summary_limits=LIMITS)
    async with asyncio.timeout(2):
        results = dict([item async for item in generation.generate(job)])

    assert (
        {
            region: result.code if isinstance(result, RegionFailure) else "OK"
            for region, result in results.items()
        },
        generator.cancelled,
    ) == (
        {
            AnalysisRegion.RELATIONS: "OK",
            AnalysisRegion.EVALUATION: "OK",
            AnalysisRegion.SUMMARY: "GENERATION_TIMEOUT",
        },
        True,
    )


class Tangled(Generator):
    """묶음 1(D1·Q1)을 두 단락으로 나누고 뒤 단락이 앞 단락의 D1 만 다시 말하는 요약입니다."""

    async def generate_summary(
        self, inputs: SummaryInput, run_id: Tsid, correction: str | None = None
    ) -> SummaryDrafts:
        honest = await super().generate_summary(inputs, run_id, correction)
        tangled = (
            ParagraphDraft(1, "결정", (SentenceDraft("private-model-text", ("D1",), ()),)),
            ParagraphDraft(
                1,
                "질문",
                (SentenceDraft("질문.", ("Q1",), ()), SentenceDraft("다시.", ("D1",), ())),
            ),
        )
        return replace(honest, paragraphs=(*tangled, *honest.paragraphs[1:]))


SPLITTABLE = LIMITS.model_copy(update={"max_cluster_members": 1})


async def test_나눈_단락이_규칙에_걸리면_합쳐서_요약을_살리고_run_id_와_규칙만_남깁니다(
    job: MeetingAnalysisJob, caplog: pytest.LogCaptureFixture
) -> None:
    generator = Tangled()
    with caplog.at_level(logging.INFO):
        results = dict(
            [item async for item in _generation(generator, summary_limits=SPLITTABLE).generate(job)]
        )
    summary = results[AnalysisRegion.SUMMARY]
    [record] = [r for r in caplog.records if "합침" in r.getMessage()]
    assert (
        isinstance(summary, RegionSuccess)
        and isinstance(summary.result, SummaryResult)
        and [p.topic for p in summary.result.paragraphs][0],
        generator.calls.count(AnalysisRegion.SUMMARY),
        bool(
            re.search(rf"run_id={job.run_id} cluster=1 rule=\S*_within:\d+$", record.getMessage())
        ),
        "private-model-text" in caplog.text,
    ) == ("결정 · 질문", 1, True, False)


async def test_합치기를_끄면_나눈_단락_규칙에_걸린_요약은_거절합니다(
    job: MeetingAnalysisJob,
) -> None:
    limits = SPLITTABLE.model_copy(update={"merge_rejected_splits": False, "max_regenerations": 0})
    results = dict(
        [item async for item in _generation(Tangled(), summary_limits=limits).generate(job)]
    )
    summary = results[AnalysisRegion.SUMMARY]
    assert isinstance(summary, RegionFailure) and summary.code == "INVALID_OUTPUT"


AGENDA_SUMMARY = AgendaSummary(SummaryResult(ClusterSet(()), None, (), ()), None, (), None, 0)


class AgendaSummaries:
    """`AgendaSummarizer` 의 가짜입니다. 받은 관계를 남기고 빈 요약을 돌려줍니다."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        """안건 요약이 시작되면 섭니다."""
        self.relations: list[tuple[MeetingRelation, ...]] = []

    async def summarize_agendas(
        self, inputs: MeetingInput, relations: Sequence[MeetingRelation], run_id: Tsid
    ) -> AgendaSummary:
        self.started.set()
        self.relations.append(tuple(relations))
        return AGENDA_SUMMARY


def _route(
    agendas: AgendaSummaries,
    *,
    with_relations: bool = False,
    reported: list[tuple[Tsid, AgendaSummary]] | None = None,
) -> AgendaRoute:
    sink = [] if reported is None else reported
    return AgendaRoute(agendas, with_relations, lambda run_id, s: sink.append((run_id, s)))


class RelationsAfterAgendas(Generator):
    """관계 생성이 안건 경계 호출을 기다립니다. 요약이 관계 뒤에 시작하면 관계가 시간을 넘깁니다."""

    def __init__(self, agendas: AgendaSummaries) -> None:
        super().__init__()
        self.agendas = agendas

    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationDrafts | EvaluationResult:
        if region is AnalysisRegion.RELATIONS:
            async with asyncio.timeout(1):
                await self.agendas.started.wait()
        return await super().generate_region(inputs, region, run_id)


async def test_안건_경로를_켜면_요약을_안건_경로로_만들고_기존_요약_모델은_부르지_않습니다(
    job: MeetingAnalysisJob,
) -> None:
    generator = Generator()
    generation = _generation(generator, agendas=_route(AgendaSummaries()))

    results = dict([item async for item in generation.generate(job)])

    summary = results[AnalysisRegion.SUMMARY]
    assert (
        generator.calls.count(AnalysisRegion.SUMMARY),
        isinstance(summary, RegionSuccess) and summary.result,
    ) == (0, AGENDA_SUMMARY.result)


async def test_관계_해석을_끈_안건_경로는_요약을_관계와_동시에_시작합니다(
    job: MeetingAnalysisJob,
) -> None:
    agendas = AgendaSummaries()
    generation = _generation(RelationsAfterAgendas(agendas), agendas=_route(agendas))

    results = dict([item async for item in generation.generate(job)])

    assert isinstance(results[AnalysisRegion.RELATIONS], RegionSuccess)


async def test_요약을_관계와_동시에_시작해도_결과는_영역_순서로_냅니다(
    job: MeetingAnalysisJob,
) -> None:
    generation = _generation(Generator(), agendas=_route(AgendaSummaries()))

    regions = [region async for region, _ in generation.generate(job)]

    assert regions == list(AnalysisRegion)


async def test_요약을_관계와_동시에_시작해도_관계가_실패하면_요약은_같은_사유입니다(
    job: MeetingAnalysisJob,
) -> None:
    generation = _generation(Generator(AnalysisRegion.RELATIONS), agendas=_route(AgendaSummaries()))

    results = dict([item async for item in generation.generate(job)])

    assert results[AnalysisRegion.SUMMARY] == results[AnalysisRegion.RELATIONS]


@pytest.mark.parametrize(("with_relations", "expected"), [(True, 1), (False, 0)])
async def test_관계_해석을_켜야_안건_해석이_관계를_읽습니다(
    job: MeetingAnalysisJob, with_relations: bool, expected: int
) -> None:
    agendas = AgendaSummaries()
    generation = _generation(
        LocalRelationGenerator(), agendas=_route(agendas, with_relations=with_relations)
    )

    _ = [item async for item in generation.generate(job)]

    assert sum(len(r) for r in agendas.relations) == expected


async def test_안건_요약의_단계별_결과를_관측에_넘깁니다(job: MeetingAnalysisJob) -> None:
    reported: list[tuple[Tsid, AgendaSummary]] = []
    generation = _generation(Generator(), agendas=_route(AgendaSummaries(), reported=reported))

    _ = [item async for item in generation.generate(job)]

    assert [run_id for run_id, _ in reported] == [job.run_id]
