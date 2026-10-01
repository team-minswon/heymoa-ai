import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob
from heymoa.application.dto.meeting_analysis.refinement import RefinedRelations
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    EvaluationDrafts,
    EvaluationResult,
    MeetingRelation,
    RegionFailure,
    RegionSuccess,
    RelationResult,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResult
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.meeting_analysis import (
    AgendaSummarizer,
    MeetingGenerator,
    MeetingReadiness,
    ProjectRelationTargets,
    RelationRefiner,
)
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingInputTooLargeError,
)
from heymoa.application.services.failure_sites import first_stack, raise_site, schema_fields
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
from heymoa.application.services.meeting_relations_generation import (
    RelationsDrafts,
    generate_relations_drafts,
    screen_relations_drafts,
)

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
        refiner: RelationRefiner,
        assignment_window: int,
        agendas: AgendaRoute,
        run_timeout_seconds: float | None = None,
        evaluation: EvaluationRoute | None = None,
        report_refinement: Callable[[Tsid, RefinedRelations], None] = lambda _run, _refined: None,
    ) -> None:
        self._readiness = readiness
        self._result_version_factory = result_version_factory
        self._generator = generator
        self._projects = projects
        """프로젝트 대비가 견줄 프로젝트 항목을 모읍니다."""
        self._refiner = refiner
        """실시간 초안을 이어받아 회의 뒤 관계를 다듬습니다."""
        self._assignment_window = assignment_window
        """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다."""
        self._run_timeout = run_timeout_seconds
        """한 판 전체 기한입니다. 없으면 영역별 기한만 둡니다."""
        self._agendas = agendas
        """SUMMARY 를 안건 경계·안건별 해석으로 만듭니다."""
        self._report_refinement = report_refinement
        """관계 다듬기의 수를 관측에 넘깁니다."""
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
        refiner: RelationRefiner,
        agendas: AgendaRoute,
        report_evaluation: Callable[[Tsid, EvaluationReport], None] = lambda _run, _report: None,
        report_refinement: Callable[[Tsid, RefinedRelations], None] = lambda _run, _refined: None,
    ) -> "MeetingGeneration":
        """회의 분석 정책으로 영역 생성을 세웁니다. 제품 조립과 벤치마크가 같은 정책 값을 같은 자리에 꽂습니다."""
        evaluation = policy.evaluation
        return cls(
            readiness,
            generator,
            result_version_factory=new_tsid,
            projects=projects,
            refiner=refiner,
            assignment_window=policy.assignment_window,
            run_timeout_seconds=policy.run_timeout_seconds,
            agendas=agendas,
            evaluation=EvaluationRoute(
                evaluation.prompt,
                evaluation.rubric if evaluation.fixed_rubric else None,
                report_evaluation,
            ),
            report_refinement=report_refinement,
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
        return self._agendas.with_relations

    def find_deadline(self) -> float | None:
        """지금부터 한 판 기한이 끝나는 이벤트 루프 시각입니다. 기한이 없으면 None 입니다."""
        if self._run_timeout is None:
            return None
        return asyncio.get_running_loop().time() + self._run_timeout

    async def generate_relations(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> Outcome[RelationResult]:
        """원장 초안을 다듬어 관계를 만듭니다."""
        return await self._before(job, AnalysisRegion.RELATIONS, deadline, self._generate_relations)

    async def generate_evaluation(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> Outcome[EvaluationResult]:
        """평가는 관계 결과를 읽지 않아 관계와 함께 돌 수 있습니다."""
        return await self._before(job, AnalysisRegion.EVALUATION, deadline, self._evaluation)

    async def generate_summary_on(
        self, job: MeetingAnalysisJob, relations: RelationResult, deadline: float | None
    ) -> Outcome[SummaryResult]:
        """관계 결과 위에 SUMMARY 를 만듭니다. 관계를 안건 해석에 넘깁니다."""
        work: Callable[[MeetingAnalysisJob], Awaitable[Outcome[SummaryResult]]] = partial(
            self._agenda_summary, route=self._agendas, relations=relations.relations
        )
        return await self._before(job, AnalysisRegion.SUMMARY, deadline, work)

    async def generate_summary(
        self, job: MeetingAnalysisJob, deadline: float | None
    ) -> Outcome[SummaryResult]:
        """관계를 읽지 않는 안건 경로의 SUMMARY 입니다. 관계와 함께 시작합니다."""
        route = self._agendas
        if route.with_relations:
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

    async def _generate_relations(self, job: MeetingAnalysisJob) -> Outcome[RelationResult]:
        """관계 다듬기는 필수이고 담당·기한과 프로젝트 대비 실패는 선택 결과로 격리합니다."""

        async def generate() -> RelationsDrafts | RelationResult:
            if _is_empty(job):
                return RelationResult((), ())
            return await generate_relations_drafts(
                self._generator, self._refiner, self._projects, job, self._assignment_window
            )

        def validate(raw: RelationsDrafts | RelationResult) -> RelationResult:
            if isinstance(raw, RelationResult):
                return raw
            self._report_refinement(job.run_id, raw.relations)
            return screen_relations_drafts(job, raw)

        return await self._attempt(job, AnalysisRegion.RELATIONS, lambda _: generate(), validate)

    async def _evaluation(self, job: MeetingAnalysisJob) -> Outcome[EvaluationResult]:
        async def generate() -> EvaluationDrafts | EvaluationResult:
            if _is_empty(job):
                return _empty_evaluation()
            return await self._generator.generate_evaluation(job.inputs, job.run_id)

        def validate(raw: EvaluationDrafts | EvaluationResult) -> EvaluationResult:
            dropped: tuple[DroppedObservation, ...] = ()
            if isinstance(raw, EvaluationResult):
                result = raw
            else:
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
            route = self._evaluation_route
            if route is None:
                return result
            if route.rubric is not None:
                result = apply_rubric(job.inputs, result, route.rubric)
            route.report(job.run_id, build_evaluation_report(route, result, dropped))
            return result

        return await self._attempt(job, AnalysisRegion.EVALUATION, lambda _: generate(), validate)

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
