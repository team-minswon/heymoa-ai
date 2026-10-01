import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDrafts,
    EvaluationResult,
    MeetingRelation,
    RegionFailure,
    RegionSuccess,
    RelationDrafts,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSet,
    SummaryDrafts,
    SummaryInput,
    SummaryResult,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.meeting_analysis import (
    AgendaSummarizer,
    MeetingGenerator,
    MeetingReadiness,
    ProjectRelationTargets,
)
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingInputTooLargeError,
    RelationGraphPolicy,
    SummaryLimits,
)
from heymoa.application.services.failure_sites import first_stack, raise_site, schema_fields
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_evaluation import (
    EvaluationReport,
    EvaluationRoute,
    apply_rubric,
    build_evaluation_report,
)
from heymoa.application.services.meeting_references import (
    DroppedObservation,
    EvaluationRejectedError,
    screen_evaluation,
)
from heymoa.application.services.meeting_relation_graph import RelationGraph, build_relation_graph
from heymoa.application.services.meeting_relations_generation import (
    RelationsDrafts,
    generate_relations_drafts,
    screen_relations_drafts,
)
from heymoa.application.services.meeting_summary_screening import screen_summary

__all__ = ["AgendaRoute", "MeetingGeneration", "Outcome", "close_summary", "require_relations"]

logger = logging.getLogger(__name__)

type Outcome[T] = RegionSuccess[T] | RegionFailure

_RUN_TIMEOUT = RegionFailure("GENERATION_TIMEOUT", "회의 분석 전체 제한 시간을 넘었습니다.")


@dataclass(frozen=True, slots=True)
class AgendaRoute:
    """SUMMARY 를 안건 경계·안건별 병렬 해석으로 만드는 경로입니다."""

    summarizer: AgendaSummarizer
    with_relations: bool
    """안건 해석이 같은 run 의 관계를 읽습니다. 끄면 SUMMARY 가 관계를 기다리지 않고 RELATIONS 와 함께 시작합니다."""
    report: Callable[[Tsid, AgendaSummary], None]
    """단계별 대체 사유를 관측에 넘깁니다. 대체 결과도 영역으로는 성공이라 여기서만 보입니다."""


class MeetingGeneration:
    """회의 뒤 분석의 영역 하나씩을 한 판 기한 안에서 만들고 실패를 사유 코드로 옮깁니다.

    영역을 어떤 순서로, 무엇과 함께 돌릴지는 이것을 부르는 흐름(`MeetingRegionGeneration` 구현)이 정합니다.
    """

    def __init__(
        self,
        readiness: MeetingReadiness,
        generator: MeetingGenerator,
        *,
        result_version_factory: Callable[[], Tsid],
        projects: ProjectRelationTargets,
        graph: RelationGraphPolicy | None = None,
        summary_limits: SummaryLimits | None = None,
        assignment_window: int,
        run_timeout_seconds: float | None = None,
        agendas: AgendaRoute | None = None,
        evaluation: EvaluationRoute | None = None,
    ) -> None:
        self._readiness = readiness
        self._result_version_factory = result_version_factory
        self._generator = generator
        self._projects = projects
        """프로젝트 대비가 견줄 프로젝트 항목을 모읍니다."""
        self._graph = graph
        """관계 차수 상한입니다. 없으면 검증·정렬만 하고 상한은 두지 않습니다."""
        self._summary_limits = summary_limits
        """묶음을 주제로 나눌 수 있는 크기와 요약 복구입니다. 없으면 나누지도 복구하지도 않습니다."""
        self._assignment_window = assignment_window
        """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다."""
        self._run_timeout = run_timeout_seconds
        """한 판 전체 기한입니다. 없으면 영역별 기한만 둡니다."""
        self._agendas = agendas
        """SUMMARY 를 안건 경로로 만듭니다. 없으면 관계 클러스터 위의 현행 요약입니다."""
        self._evaluation_route = evaluation
        """평가의 고정 루브릭과 관측입니다. 없으면 모델이 쓴 기준 그대로이고 관측하지 않습니다."""

    @classmethod
    def from_policy(
        cls,
        readiness: MeetingReadiness,
        generator: MeetingGenerator,
        policy: MeetingAnalysisPolicy,
        *,
        projects: ProjectRelationTargets,
        agendas: AgendaRoute | None = None,
        report_evaluation: Callable[[Tsid, EvaluationReport], None] = lambda _run, _report: None,
    ) -> "MeetingGeneration":
        """회의 분석 정책으로 영역 생성을 세웁니다. 제품 조립과 벤치마크가 같은 정책 값을 같은 자리에 꽂습니다."""
        evaluation = policy.evaluation
        return cls(
            readiness,
            generator,
            result_version_factory=new_tsid,
            projects=projects,
            graph=policy.graph,
            summary_limits=policy.summary_limits,
            assignment_window=policy.assignment_window,
            run_timeout_seconds=policy.run_timeout_seconds,
            agendas=agendas,
            evaluation=EvaluationRoute(
                evaluation.prompt,
                evaluation.rubric if evaluation.fixed_rubric else None,
                report_evaluation,
            ),
        )

    async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
        """모델 호출 전 준비를 봅니다. 한 판 기한 안에서 끊습니다.

        실패는 요청 영역 전부에 그대로 쓰이고 모델은 한 번도 안 불립니다 — 그 사실이 여기 안 남으면
        사용자는 재시도만 반복하고 로그는 조용합니다(APP-643 에서 8번 반복했습니다).
        """
        try:
            async with asyncio.timeout(self._run_timeout):
                failure = await self._readiness.find_failure(job.inputs)
        except TimeoutError:
            failure = _RUN_TIMEOUT
        if failure is not None:
            logger.warning(
                "회의 분석 사전 판정 거절: run_id=%s note_id=%s code=%s regions=%d detail=%s",
                job.run_id,
                job.inputs.note_id,
                failure.code,
                len(job.requested),
                failure.detail,
            )
        return failure

    @property
    def summary_follows_relations(self) -> bool:
        """SUMMARY 가 같은 run 의 RELATIONS 결과 위에 서는가. 아니면 셋이 함께 시작합니다."""
        return self._agendas is None or self._agendas.with_relations

    def find_deadline(self) -> float | None:
        """지금부터 한 판 기한이 끝나는 이벤트 루프 시각입니다. 기한이 없으면 None 입니다."""
        if self._run_timeout is None:
            return None
        return asyncio.get_running_loop().time() + self._run_timeout

    async def generate_relations(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> tuple[Outcome[RelationResult], RelationGraph | None]:
        """관계를 만들고 SUMMARY 가 설 그래프를 함께 돌려줍니다. 실패하면 그래프는 None 입니다."""
        within = await self._before(job, AnalysisRegion.RELATIONS, deadline, self._relations)
        return (within, None) if isinstance(within, RegionFailure) else within

    async def generate_evaluation(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> Outcome[EvaluationResult]:
        """평가는 관계 결과를 읽지 않아 관계와 함께 돌 수 있습니다."""
        return await self._before(job, AnalysisRegion.EVALUATION, deadline, self._evaluation)

    async def generate_summary_on(
        self, job: MeetingAnalysisJob, graph: RelationGraph, deadline: float | None
    ) -> Outcome[SummaryResult]:
        """관계 결과 위에 SUMMARY 를 만듭니다. 안건 경로면 관계를 안건 해석에 넘깁니다."""
        work: Callable[[MeetingAnalysisJob], Awaitable[Outcome[SummaryResult]]] = (
            partial(self._summary, graph=graph)
            if self._agendas is None
            else partial(
                self._agenda_summary, route=self._agendas, relations=graph.result.relations
            )
        )
        return await self._before(job, AnalysisRegion.SUMMARY, deadline, work)

    async def generate_summary(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> Outcome[SummaryResult]:
        """관계를 읽지 않는 안건 경로의 SUMMARY 입니다. 관계와 함께 시작합니다."""
        route = self._agendas
        if route is None or route.with_relations:
            raise ValueError("이 요약 경로는 관계 결과가 필요합니다")
        work = partial(self._agenda_summary, route=route, relations=())
        return await self._before(job, AnalysisRegion.SUMMARY, deadline, work)

    async def _before[T](
        self,
        job: MeetingAnalysisJob,
        region: AnalysisRegion,
        deadline: float | None,
        work: Callable[[MeetingAnalysisJob], Awaitable[T]],
    ) -> T | RegionFailure:
        """영역 하나를 한 판 기한 안에서 돌립니다. 기한이 지났으면 모델을 부르지 않고 닫습니다."""
        try:
            if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            async with asyncio.timeout_at(deadline):
                return await work(job)
        except TimeoutError:
            logger.warning(
                "회의 영역 실패: run_id=%s region=%s stage=run_deadline error_type=GENERATION_TIMEOUT",
                job.run_id,
                region.value,
            )
            return _RUN_TIMEOUT

    async def _relations(
        self, job: MeetingAnalysisJob
    ) -> tuple[Outcome[RelationResult], RelationGraph | None]:
        """기본 관계는 필수이고 담당·기한과 프로젝트 대비 실패는 선택 결과로 격리합니다."""

        async def generate() -> RelationsDrafts | RelationResult:
            if _is_empty(job):
                return RelationResult((), ())
            return await generate_relations_drafts(
                self._generator, self._projects, job, self._assignment_window
            )

        def validate(raw: RelationsDrafts | RelationResult) -> RelationGraph:
            result = raw if isinstance(raw, RelationResult) else screen_relations_drafts(job, raw)
            graph = build_relation_graph(job.inputs, result, self._graph)
            if graph.dropped or graph.round_trips or graph.orphan_agendas:
                logger.info(
                    "회의 관계 그래프: run_id=%s dropped=%d round_trips=%d orphan_agendas=%d",
                    job.run_id,
                    len(graph.dropped),
                    len(graph.round_trips),
                    len(graph.orphan_agendas),
                )
            return graph

        outcome = await self._attempt(job, AnalysisRegion.RELATIONS, lambda _: generate(), validate)
        if isinstance(outcome, RegionFailure):
            return outcome, None
        return RegionSuccess(outcome.version, outcome.result.result), outcome.result

    async def _evaluation(self, job: MeetingAnalysisJob) -> Outcome[EvaluationResult]:
        async def generate() -> RelationDrafts | EvaluationDrafts | EvaluationResult:
            if _is_empty(job):
                return _empty_evaluation()
            return await self._generator.generate_region(
                job.inputs, AnalysisRegion.EVALUATION, job.run_id
            )

        def validate(raw: RelationDrafts | EvaluationDrafts | EvaluationResult) -> EvaluationResult:
            dropped: tuple[DroppedObservation, ...] = ()
            if isinstance(raw, EvaluationResult):
                result = raw
            elif isinstance(raw, EvaluationDrafts):
                try:
                    screening = screen_evaluation(job.inputs, raw)
                except EvaluationRejectedError as error:
                    # 영역은 실패하지만 무엇을 버려 실패했는지는 관측에 남깁니다.
                    if self._evaluation_route is not None:
                        report = build_evaluation_report(
                            self._evaluation_route, None, error.dropped
                        )
                        self._evaluation_route.report(job.run_id, report)
                    raise
                result, dropped = screening.result, screening.dropped
            else:
                raise ValueError("요청 영역과 생성 결과가 다릅니다")
            route = self._evaluation_route
            if route is None:
                return result
            if route.rubric is not None:
                result = apply_rubric(job.inputs, result, route.rubric)
            route.report(job.run_id, build_evaluation_report(route, result, dropped))
            return result

        return await self._attempt(job, AnalysisRegion.EVALUATION, lambda _: generate(), validate)

    async def _summary(
        self, job: MeetingAnalysisJob, graph: RelationGraph
    ) -> Outcome[SummaryResult]:
        clustering = build_clusters(job.inputs, graph)
        inputs = SummaryInput(job.inputs, graph.result, clustering, self._splittable(clustering))
        limits = self._summary_limits
        merge = limits is not None and limits.merge_rejected_splits

        async def generate(correction: str | None) -> SummaryDrafts | None:
            # 클러스터가 없으면(정상 빈 회의) 말할 것이 없어 모델을 부르지 않습니다.
            if not clustering.clusters:
                return None
            return await self._generator.generate_summary(inputs, job.run_id, correction)

        def validate(drafts: SummaryDrafts | None) -> SummaryResult:
            if drafts is None:
                return SummaryResult(ClusterSet(()), None, (), ())
            screening = screen_summary(inputs, drafts)
            for cluster, error in screening.merged.items():
                if not merge:
                    raise error
                logger.info(
                    "회의 요약 나눈 단락 합침: run_id=%s cluster=%d rule=%s",
                    job.run_id,
                    cluster,
                    raise_site(error),
                )
            return screening.result

        regenerations = 0 if limits is None else limits.max_regenerations
        return await self._attempt(job, AnalysisRegion.SUMMARY, generate, validate, regenerations)

    async def _agenda_summary(
        self, job: MeetingAnalysisJob, route: AgendaRoute, relations: Sequence[MeetingRelation]
    ) -> Outcome[SummaryResult]:
        """단위 실패는 대체 결과로 채워 영역은 성공입니다. 조립이 불변식에 걸린 것만 영역 실패입니다."""

        async def generate(_: str | None) -> AgendaSummary:
            return await route.summarizer.summarize_agendas(job.inputs, relations, job.run_id)

        def validate(summary: AgendaSummary) -> SummaryResult:
            route.report(job.run_id, summary)
            return summary.result

        return await self._attempt(job, AnalysisRegion.SUMMARY, generate, validate)

    def _splittable(self, clustering: ClusterSet) -> frozenset[int]:
        if self._summary_limits is None:
            return frozenset()
        return frozenset(
            cluster.ordinal
            for cluster in clustering.clusters
            if len(cluster.members) > self._summary_limits.max_cluster_members
        )

    async def _attempt[R, T](
        self,
        job: MeetingAnalysisJob,
        region: AnalysisRegion,
        generate: Callable[[str | None], Awaitable[R]],
        validate: Callable[[R], T],
        regenerations: int = 0,
    ) -> Outcome[T]:
        """생성과 검증을 시도하고 실패를 영역 실패로 옮깁니다. 응답 본문은 로그에 싣지 않습니다.

        검증에 걸리면 걸린 규칙 문장을 `generate` 에 교정 지시로 주고 `regenerations` 번까지 다시
        만듭니다. 규칙 문장은 모델에게만 가고 로그에는 규칙 위치만 남깁니다. 생성 단계의 실패는 다시
        하지 않습니다.
        """
        correction: str | None = None
        while True:
            stage = "generation"
            try:
                raw = await generate(correction)
                stage = "validation"
                result = validate(raw)
                return RegionSuccess(self._result_version_factory(), result)
            except MeetingInputTooLargeError:
                # 아래 두 갈래는 로그를 남기는데 여기만 조용했다. 상한 초과와 시간 초과는
                # **정책 값을 고쳐야 하는 실패**라 오히려 운영이 제일 먼저 봐야 한다
                logger.warning(
                    "회의 영역 실패: run_id=%s region=%s stage=%s error_type=INPUT_TOO_LARGE",
                    job.run_id,
                    region.value,
                    stage,
                )
                return RegionFailure("INPUT_TOO_LARGE", "회의 전체 입력이 처리 한도를 넘었습니다.")
            except TimeoutError as error:
                logger.warning(
                    "회의 영역 실패: run_id=%s region=%s stage=%s error_type=GENERATION_TIMEOUT "
                    "rule=%s",
                    job.run_id,
                    region.value,
                    stage,
                    raise_site(error),
                )
                return RegionFailure("GENERATION_TIMEOUT", "영역 생성 제한 시간을 넘었습니다.")
            except ValueError as error:
                if stage == "validation" and regenerations > 0:
                    regenerations -= 1
                    correction = str(error)
                    logger.info(
                        "회의 영역 다시 생성: run_id=%s region=%s rule=%s",
                        job.run_id,
                        region.value,
                        raise_site(error),
                    )
                    continue
                logger.warning(
                    "회의 영역 출력 거절: run_id=%s region=%s stage=%s error_type=INVALID_OUTPUT "
                    "exception_type=%s%s rule=%s",
                    job.run_id,
                    region.value,
                    stage,
                    type(error).__name__,
                    schema_fields(error),
                    raise_site(error),
                )
                return RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
            except Exception as error:
                logger.warning(
                    "회의 영역 실패: run_id=%s region=%s stage=%s error_type=GENERATION_FAILED "
                    "exception_type=%s rule=%s%s",
                    job.run_id,
                    region.value,
                    stage,
                    type(error).__name__,
                    raise_site(error),
                    first_stack(error),
                )
                return RegionFailure("GENERATION_FAILED", "영역을 생성하지 못했습니다.")


def require_relations(job: MeetingAnalysisJob) -> None:
    """SUMMARY 는 같은 요청의 관계 결과 위에 섭니다. 관계 없이 요약만 요청하는 것은 접수가 막으므로 오류입니다."""
    if AnalysisRegion.SUMMARY in job.requested and AnalysisRegion.RELATIONS not in job.requested:
        raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")


def close_summary(
    relations: Outcome[RelationResult] | None, summary: Outcome[SummaryResult] | None
) -> Outcome[SummaryResult]:
    """관계가 실패하면 요약도 같은 사유로 닫습니다. 서버도 관계 실패를 요약 실패로 읽습니다.

    요약이 관계와 함께 돌아 이미 끝났어도 버립니다. 관계 없이 선 요약을 사용자에게 내지 않습니다.
    """
    if isinstance(relations, RegionFailure):
        return relations
    if summary is None:
        raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")
    return summary


def _is_empty(job: MeetingAnalysisJob) -> bool:
    return not job.inputs.utterances and not job.inputs.proposals


def _empty_evaluation() -> EvaluationResult:
    return EvaluationResult(
        (),
        "현재 회의 전체",
        "결정의 명확성·할 일의 구체성·남은 논점",
        "정상 빈 회의로 평가할 명제와 전사가 없습니다.",
    )
