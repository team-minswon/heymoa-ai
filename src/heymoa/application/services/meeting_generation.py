import logging
from collections.abc import AsyncGenerator, Awaitable, Callable

from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationResult,
    RegionFailure,
    RegionResult,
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
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.meeting_analysis import MeetingGenerator, MeetingReadiness
from heymoa.application.policies.meeting_analysis import (
    MeetingInputTooLargeError,
    RelationGraphPolicy,
    SummaryLimits,
)
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_references import screen_relations, validate_evaluation
from heymoa.application.services.meeting_relation_graph import RelationGraph, build_relation_graph
from heymoa.application.services.meeting_summary_screening import screen_summary

__all__ = ["MeetingGeneration"]

logger = logging.getLogger(__name__)

type Outcome[T] = RegionSuccess[T] | RegionFailure


class MeetingGeneration:
    def __init__(
        self,
        readiness: MeetingReadiness,
        generator: MeetingGenerator,
        *,
        result_version_factory: Callable[[], Tsid],
        graph: RelationGraphPolicy | None = None,
        summary_limits: SummaryLimits | None = None,
    ) -> None:
        self._readiness = readiness
        self._result_version_factory = result_version_factory
        self._generator = generator
        self._graph = graph
        """관계 차수 상한입니다. 없으면 검증·정렬만 하고 상한은 두지 않습니다."""
        self._summary_limits = summary_limits
        """묶음을 주제로 나눌 수 있는 크기입니다. 없으면 나누지 않습니다."""

    async def generate(
        self, job: MeetingAnalysisJob
    ) -> AsyncGenerator[tuple[AnalysisRegion, Outcome[RegionResult]]]:
        """영역 하나를 끝낼 때마다 반환해 호출자가 다음 생성 전에 보관할 수 있게 합니다.

        요약은 같은 요청의 관계 결과 위에 섭니다. 관계가 실패하면 요약도 같은 사유로 실패하고,
        관계 없이 요약만 요청하는 것은 접수가 막으므로 여기서는 오류입니다.
        """
        if (
            AnalysisRegion.SUMMARY in job.requested
            and AnalysisRegion.RELATIONS not in job.requested
        ):
            raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")
        failure = await self._readiness.find_failure(job.inputs)
        relations: Outcome[RelationResult] | None = None
        graph: RelationGraph | None = None
        for region in AnalysisRegion:
            if region not in job.requested:
                continue
            outcome: Outcome[RegionResult]
            if failure is not None:
                outcome = failure
            elif region is AnalysisRegion.RELATIONS:
                relations, graph = await self._relations(job)
                outcome = relations
            elif region is AnalysisRegion.EVALUATION:
                outcome = await self._evaluation(job)
            elif isinstance(relations, RegionFailure):
                outcome = relations
            elif graph is not None:
                outcome = await self._summary(job, graph)
            else:
                raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")
            yield region, outcome

    async def _relations(
        self, job: MeetingAnalysisJob
    ) -> tuple[Outcome[RelationResult], RelationGraph | None]:
        async def generate() -> RelationDrafts | EvaluationResult | RelationResult:
            if _is_empty(job):
                return RelationResult((), ())
            return await self._generator.generate_region(
                job.inputs, AnalysisRegion.RELATIONS, job.run_id
            )

        def validate(raw: RelationDrafts | EvaluationResult | RelationResult) -> RelationGraph:
            if isinstance(raw, EvaluationResult):
                raise ValueError("요청 영역과 생성 결과가 다릅니다")
            result = raw if isinstance(raw, RelationResult) else self._screen(job, raw)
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

        outcome = await self._attempt(job, AnalysisRegion.RELATIONS, generate, validate)
        if isinstance(outcome, RegionFailure):
            return outcome, None
        return RegionSuccess(outcome.version, outcome.result.result), outcome.result

    def _screen(self, job: MeetingAnalysisJob, drafts: RelationDrafts) -> RelationResult:
        screening = screen_relations(job.inputs, drafts)
        if screening.merged or screening.dropped:
            logger.warning(
                "회의 관계 선별: run_id=%s merged=%d dropped=%d reasons=%s",
                job.run_id,
                screening.merged,
                len(screening.dropped),
                [f"{item.kind}: {item.reason}" for item in screening.dropped],
            )
        return screening.result

    async def _evaluation(self, job: MeetingAnalysisJob) -> Outcome[EvaluationResult]:
        async def generate() -> RelationDrafts | EvaluationResult:
            if _is_empty(job):
                return _empty_evaluation()
            return await self._generator.generate_region(
                job.inputs, AnalysisRegion.EVALUATION, job.run_id
            )

        def validate(raw: RelationDrafts | EvaluationResult) -> EvaluationResult:
            if not isinstance(raw, EvaluationResult):
                raise ValueError("요청 영역과 생성 결과가 다릅니다")
            return validate_evaluation(job.inputs, raw)

        return await self._attempt(job, AnalysisRegion.EVALUATION, generate, validate)

    async def _summary(
        self, job: MeetingAnalysisJob, graph: RelationGraph
    ) -> Outcome[SummaryResult]:
        clustering = build_clusters(job.inputs, graph)
        inputs = SummaryInput(job.inputs, graph.result, clustering, self._splittable(clustering))

        async def generate() -> SummaryDrafts | None:
            # 클러스터가 없으면(정상 빈 회의) 말할 것이 없어 모델을 부르지 않습니다.
            if not clustering.clusters:
                return None
            return await self._generator.generate_summary(inputs, job.run_id)

        def validate(drafts: SummaryDrafts | None) -> SummaryResult:
            if drafts is None:
                return SummaryResult(ClusterSet(()), None, (), ())
            return screen_summary(inputs, drafts)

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
        generate: Callable[[], Awaitable[R]],
        validate: Callable[[R], T],
    ) -> Outcome[T]:
        """생성과 검증을 한 번 시도하고 실패를 영역 실패로 옮깁니다. 응답 본문은 로그에 싣지 않습니다."""
        stage = "generation"
        try:
            raw = await generate()
            stage = "validation"
            return RegionSuccess(self._result_version_factory(), validate(raw))
        except MeetingInputTooLargeError:
            return RegionFailure("INPUT_TOO_LARGE", "회의 전체 입력이 처리 한도를 넘었습니다.")
        except TimeoutError:
            return RegionFailure("GENERATION_TIMEOUT", "영역 생성 제한 시간을 넘었습니다.")
        except ValueError as error:
            logger.warning(
                "회의 영역 출력 거절: run_id=%s region=%s stage=%s error_type=INVALID_OUTPUT exception_type=%s",
                job.run_id,
                region.value,
                stage,
                type(error).__name__,
            )
            return RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
        except Exception:
            return RegionFailure("GENERATION_FAILED", "영역을 생성하지 못했습니다.")


def _is_empty(job: MeetingAnalysisJob) -> bool:
    return not job.inputs.utterances and not job.inputs.analysis_items


def _empty_evaluation() -> EvaluationResult:
    return EvaluationResult(
        (),
        "현재 회의 전체",
        "결정의 명확성·할 일의 구체성·남은 논점",
        "정상 빈 회의로 평가할 명제와 전사가 없습니다.",
    )
