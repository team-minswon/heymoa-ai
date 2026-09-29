import asyncio
import logging
import traceback
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from functools import partial

from pydantic import ValidationError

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
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.meeting_analysis import (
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
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_references import validate_evaluation
from heymoa.application.services.meeting_relation_graph import RelationGraph, build_relation_graph
from heymoa.application.services.meeting_relations_generation import (
    RelationsDrafts,
    generate_relations_drafts,
    screen_relations_drafts,
)
from heymoa.application.services.meeting_summary_screening import screen_summary

__all__ = ["MeetingGeneration"]

logger = logging.getLogger(__name__)

type Outcome[T] = RegionSuccess[T] | RegionFailure

_RUN_TIMEOUT = RegionFailure("GENERATION_TIMEOUT", "회의 분석 전체 제한 시간을 넘었습니다.")


class MeetingGeneration:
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

    @classmethod
    def from_policy(
        cls,
        readiness: MeetingReadiness,
        generator: MeetingGenerator,
        policy: MeetingAnalysisPolicy,
        *,
        projects: ProjectRelationTargets,
    ) -> "MeetingGeneration":
        """회의 분석 정책으로 영역 생성을 세웁니다. 제품 조립과 벤치마크가 같은 정책 값을 같은 자리에 꽂습니다."""
        return cls(
            readiness,
            generator,
            result_version_factory=new_tsid,
            projects=projects,
            graph=policy.graph,
            summary_limits=policy.summary_limits,
            assignment_window=policy.assignment_window,
            run_timeout_seconds=policy.run_timeout_seconds,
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

    async def generate(
        self, job: MeetingAnalysisJob
    ) -> AsyncGenerator[tuple[AnalysisRegion, Outcome[RegionResult]]]:
        """준비를 보고 이어서 영역을 만듭니다. 실행 소유권이 없는 벤치마크가 씁니다."""
        failure = await self.find_failure(job)
        async with aclosing(self.generate_regions(job, failure)) as outcomes:
            async for item in outcomes:
                yield item

    async def generate_regions(
        self, job: MeetingAnalysisJob, failure: RegionFailure | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, Outcome[RegionResult]]]:
        """영역 하나를 끝낼 때마다 반환해 호출자가 다음 생성 전에 보관할 수 있게 합니다.

        요약은 같은 요청의 관계 결과 위에 섭니다. 관계가 실패하면 요약도 같은 사유로 실패하고,
        관계 없이 요약만 요청하는 것은 접수가 막으므로 여기서는 오류입니다.
        한 판 기한을 넘기면 도는 호출을 취소하고 남은 영역을 시간 초과로 닫습니다. 끝난 영역은 그대로입니다.
        """
        if (
            AnalysisRegion.SUMMARY in job.requested
            and AnalysisRegion.RELATIONS not in job.requested
        ):
            raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")
        loop = asyncio.get_running_loop()
        deadline = None if self._run_timeout is None else loop.time() + self._run_timeout
        relations: Outcome[RelationResult] | None = None
        graph: RelationGraph | None = None
        for region in AnalysisRegion:
            if region not in job.requested:
                continue
            outcome: Outcome[RegionResult]
            if failure is not None:
                outcome = failure
            elif region is AnalysisRegion.RELATIONS:
                within = await self._before(job, region, deadline, self._relations)
                relations, graph = (within, None) if isinstance(within, RegionFailure) else within
                outcome = relations
            elif region is AnalysisRegion.EVALUATION:
                outcome = await self._before(job, region, deadline, self._evaluation)
            elif isinstance(relations, RegionFailure):
                outcome = relations
            elif graph is not None:
                outcome = await self._before(
                    job, region, deadline, partial(self._summary, graph=graph)
                )
            else:
                raise ValueError("요약은 같은 요청의 관계 결과가 필요합니다")
            yield region, outcome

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
                    _raise_site(error),
                )
            return screening.result

        regenerations = 0 if limits is None else limits.max_regenerations
        return await self._attempt(job, AnalysisRegion.SUMMARY, generate, validate, regenerations)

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
            except TimeoutError:
                logger.warning(
                    "회의 영역 실패: run_id=%s region=%s stage=%s error_type=GENERATION_TIMEOUT",
                    job.run_id,
                    region.value,
                    stage,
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
                        _raise_site(error),
                    )
                    continue
                logger.warning(
                    "회의 영역 출력 거절: run_id=%s region=%s stage=%s error_type=INVALID_OUTPUT "
                    "exception_type=%s%s rule=%s",
                    job.run_id,
                    region.value,
                    stage,
                    type(error).__name__,
                    _fields(error),
                    _raise_site(error),
                )
                return RegionFailure("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
            except Exception as error:
                logger.warning(
                    "회의 영역 실패: run_id=%s region=%s stage=%s error_type=GENERATION_FAILED "
                    "exception_type=%s rule=%s",
                    job.run_id,
                    region.value,
                    stage,
                    type(error).__name__,
                    _raise_site(error),
                )
                return RegionFailure("GENERATION_FAILED", "영역을 생성하지 못했습니다.")


def _raise_site(error: BaseException) -> str:
    """어느 규칙에 걸렸는지를 예외가 난 코드 위치로 남깁니다. 안쪽 두 프레임이라 공용 검사의 호출자도 보입니다.

    메시지는 싣지 않습니다. 우리가 내는 메시지는 규칙 문장이지만 `date.fromisoformat`·`int` 같은 표준
    라이브러리의 `ValueError` 와 `ValidationError` 는 거절한 모델 출력을 메시지에 그대로 담습니다.
    """
    sites = [
        f"{frame.f_globals['__name__'].rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{line}"
        for frame, line in traceback.walk_tb(error.__traceback__)
        if str(frame.f_globals.get("__name__", "")).startswith("heymoa.")
    ]
    return ">".join(sites[-2:]) or "unknown"


def _fields(error: ValueError) -> str:
    """스키마 거절은 위치가 모두 `model_validate` 라, 걸린 필드와 오류 종류를 더합니다. 입력 값은 뺍니다.

    `extra_forbidden` 의 마지막 위치는 모델이 지어낸 키라 모델 출력 본문일 수 있어 가립니다. 출력 스키마에
    dict 필드가 없어 입력에서 온 위치는 그것뿐입니다.
    """
    if not isinstance(error, ValidationError):
        return ""
    failures = error.errors(include_url=False, include_context=False, include_input=False)
    return " fields=" + ",".join(_field(item["loc"], item["type"]) for item in failures[:5])


def _field(loc: tuple[int | str, ...], kind: str) -> str:
    if kind == "extra_forbidden":
        loc = (*loc[:-1], "?")
    return f"{'.'.join(map(str, loc))}:{kind}"


def _is_empty(job: MeetingAnalysisJob) -> bool:
    return not job.inputs.utterances and not job.inputs.proposals


def _empty_evaluation() -> EvaluationResult:
    return EvaluationResult(
        (),
        "현재 회의 전체",
        "결정의 명확성·할 일의 구체성·남은 논점",
        "정상 빈 회의로 평가할 명제와 전사가 없습니다.",
    )
