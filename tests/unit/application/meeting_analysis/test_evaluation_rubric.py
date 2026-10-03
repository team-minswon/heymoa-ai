from collections.abc import Iterator

import pytest
from tests.doubles.ports import EmptyAgendas, EmptyProjects, NoRelations

from heymoa.application.dto.meeting_analysis.assignment import (
    AssignmentDraftsDto,
    AssignmentInputDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationDraftsDto,
    ProjectRelationInputDto,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationAxis,
    EvaluationDraftsDto,
    EvaluationResultDto,
    ObservationDraftDto,
    RegionFailureDto,
    RegionSuccessDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.policies.meeting_analysis import EvaluationRubric
from heymoa.application.services.meeting_analysis.evaluation import (
    EvaluationReport,
    EvaluationRoute,
)
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.application.services.meeting_analysis.references import ObservationDrop
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.policies.loading import load_policies


def observation(axis: EvaluationAxis, *labels: str) -> ObservationDraftDto:
    return ObservationDraftDto(
        axis, "할 일의 담당이 비었습니다.", "담당을 정해 주세요.", labels, (1,)
    )


class Generator:
    """평가 초안 하나만 냅니다. 다른 영역은 이 테스트가 부르지 않습니다."""

    def __init__(self, *observations: ObservationDraftDto) -> None:
        self.drafts = EvaluationDraftsDto(observations, "모델이 쓴 범위", "모델이 쓴 기준", None)

    async def generate_evaluation(
        self, inputs: MeetingInputDto, run_id: Tsid
    ) -> EvaluationDraftsDto:
        return self.drafts

    async def generate_assignments(
        self, inputs: AssignmentInputDto, run_id: Tsid
    ) -> AssignmentDraftsDto:
        raise AssertionError

    async def generate_project_relations(
        self, inputs: ProjectRelationInputDto, run_id: Tsid
    ) -> ProjectRelationDraftsDto:
        raise AssertionError


class Ready:
    async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        return None


@pytest.fixture
def rubric() -> EvaluationRubric:
    return load_policies().meeting_analysis.evaluation.rubric


@pytest.fixture
def job(meeting: MeetingInputDto) -> MeetingAnalysisJobDto:
    return MeetingAnalysisJobDto(
        Tsid(400),
        Tsid(401),
        meeting,
        "fixture-v1",
        frozenset({AnalysisRegion.EVALUATION}),
        CallbackTarget("http://server/callback", None),
        KnowledgeReaderDto(Tsid(1), Tsid(2)),
    )


def _versions() -> Iterator[Tsid]:
    return iter((Tsid(500), Tsid(501)))


def generation_of(
    generator: Generator, rubric: EvaluationRubric | None, sink: list[EvaluationReport]
) -> MeetingGenerationService:
    return MeetingGenerationService(
        Ready(),
        generator,
        result_version_factory=_versions().__next__,
        relations=LangGraphRelationsDrafts(generator, NoRelations(), EmptyProjects(), 3),
        agendas=AgendaRoute(EmptyAgendas(), False, lambda _run, _summary: None),
        evaluation=EvaluationRoute(
            "meeting/evaluation", rubric, lambda _run_id, report: sink.append(report)
        ),
    )


async def evaluate(
    job: MeetingAnalysisJobDto,
    generator: Generator,
    rubric: EvaluationRubric | None,
    reports: list[EvaluationReport] | None = None,
) -> EvaluationResultDto:
    sink = [] if reports is None else reports
    outcome = await generation_of(generator, rubric, sink).generate_evaluation(job, None)
    assert isinstance(outcome, RegionSuccessDto)
    return outcome.result


DECISION = EvaluationAxis.DECISION_CLARITY
ACTION = EvaluationAxis.ACTION_SPECIFICITY


async def test_고정_루브릭을_켜면_생성_기준은_코드가_루브릭_버전으로_씁니다(
    job: MeetingAnalysisJobDto, rubric: EvaluationRubric
) -> None:
    result = await evaluate(job, Generator(observation(ACTION, "T1")), rubric)
    assert result.criteria == f"루브릭 {rubric.version} — 축 셋, 고칠 것·확인할 것만 관찰"


async def test_고정_루브릭을_켜면_평가_범위는_코드가_명제와_발화를_세어_씁니다(
    job: MeetingAnalysisJobDto, rubric: EvaluationRubric
) -> None:
    result = await evaluate(job, Generator(observation(ACTION, "T1")), rubric)
    assert result.scope == "명제 7개(결정 2·할 일 3·이슈 1·질문 1), 발화 4개"


async def test_고정_루브릭을_끄면_모델이_쓴_범위를_그대로_둡니다(
    job: MeetingAnalysisJobDto,
) -> None:
    result = await evaluate(job, Generator(observation(ACTION, "T1")), None)
    assert (result.scope, result.criteria) == ("모델이 쓴 범위", "모델이 쓴 기준")


async def test_관측_값은_축마다_남은_관찰을_셉니다(
    job: MeetingAnalysisJobDto, rubric: EvaluationRubric
) -> None:
    reports: list[EvaluationReport] = []
    generator = Generator(observation(ACTION, "T1"), observation(ACTION, "T2"))
    await evaluate(job, generator, rubric, reports)
    assert reports[0].observations == (
        (EvaluationAxis.DECISION_CLARITY, 0),
        (EvaluationAxis.ACTION_SPECIFICITY, 2),
        (EvaluationAxis.REMAINING_QUESTIONS, 0),
    )


async def test_관측_값은_버린_관찰을_축과_사유_코드로_남깁니다(
    job: MeetingAnalysisJobDto, rubric: EvaluationRubric
) -> None:
    reports: list[EvaluationReport] = []
    generator = Generator(observation(ACTION, "T1"), observation(DECISION, "D99"))
    await evaluate(job, generator, rubric, reports)
    assert [(item.axis, item.code) for item in reports[0].dropped] == [
        (DECISION, ObservationDrop.REFERENCE)
    ]


async def test_관측_값은_루브릭을_끄면_버전이_없습니다(job: MeetingAnalysisJobDto) -> None:
    reports: list[EvaluationReport] = []
    await evaluate(job, Generator(observation(ACTION, "T1")), None, reports)
    assert reports[0].rubric is None


async def test_관찰을_전부_버리면_영역은_실패하고_버린_축과_사유는_관측에_남습니다(
    job: MeetingAnalysisJobDto, rubric: EvaluationRubric
) -> None:
    """버린 것이 가장 궁금한 판입니다. 평가 불가 사유도 없어 빈 평가를 성공으로 세지 않습니다."""
    reports: list[EvaluationReport] = []
    generation = generation_of(Generator(observation(DECISION, "D99")), rubric, reports)
    outcome = await generation.generate_evaluation(job, None)
    assert (
        isinstance(outcome, RegionFailureDto),
        [(item.axis, item.code) for report in reports for item in report.dropped],
    ) == (True, [(DECISION, ObservationDrop.REFERENCE)])
