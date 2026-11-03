import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.assignment import AssignmentDraftsDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto, MeetingLinkDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import (
    EVALUATION_RETIRED,
    AnalysisRegion,
    ItemEnrichmentResultDto,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.dto.meeting_analysis.settled_agendas import SettledAgendas
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.meeting_analysis import (
    AgendaSummarizer,
    AssignmentGenerator,
    MeetingLinker,
    MeetingModelBlockedError,
    MeetingReadiness,
    ProjectRelationTargets,
)
from heymoa.application.policies.meeting_analysis import (
    MeetingAnalysisPolicy,
    MeetingInputTooLargeError,
)
from heymoa.application.services.failure_sites import first_stack, raise_site, schema_fields
from heymoa.application.services.meeting_analysis.relations.generation import (
    generate_assignment_drafts,
    screen_item_enrichment,
)
from heymoa.domain.value_objects.meeting_link import LinkFate

__all__ = [
    "AgendaRoute",
    "MeetingGenerationService",
    "ModelRoute",
    "Outcome",
    "retired_outcomes",
]

logger = logging.getLogger(__name__)

type Outcome[T] = RegionSuccessDto[T] | RegionFailureDto

_RUN_TIMEOUT = RegionFailureDto("GENERATION_TIMEOUT", "회의 분석 전체 제한 시간을 넘었습니다.")


@dataclass(frozen=True, slots=True)
class ModelRoute:
    """RELATIONS 와 ITEM_ENRICHMENT 가 부르는 모델 호출과 프로젝트 항목 수집입니다."""

    assignments: AssignmentGenerator
    projects: ProjectRelationTargets
    assignment_window: int
    """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다."""
    linker: MeetingLinker | None = None
    """회의 명제·승격 항목의 관계와 안건 이어짐입니다. 없으면 새 연결을 만들지 않습니다."""


@dataclass(frozen=True, slots=True)
class AgendaRoute:
    """SUMMARY 를 안건 경계·안건별 병렬 해석으로 만드는 경로입니다."""

    summarizer: AgendaSummarizer
    report: Callable[[Tsid, AgendaSummaryDto], None]
    """단계별 대체 사유를 관측에 넘깁니다. 대체 결과도 영역으로는 성공이라 여기서만 보입니다."""


class MeetingGenerationService:
    """회의 뒤 분석의 영역 하나씩을 한 판 기한 안에서 만들고 실패를 사유 코드로 옮깁니다.

    영역을 어떤 순서로, 무엇과 함께 돌릴지는 이것을 부르는 흐름(`MeetingRegionGeneration` 구현)이 정합니다.
    파일이 쪼개는 선을 넘지만 영역마다 같은 기한(`_before`)·실패 사유(`_attempt`)를 거쳐야 해서 한 클래스에 둡니다.
    """

    def __init__(
        self,
        readiness: MeetingReadiness,
        *,
        result_version_factory: Callable[[], Tsid],
        models: ModelRoute,
        agendas: AgendaRoute,
        run_timeout_seconds: float | None = None,
    ) -> None:
        self._readiness = readiness
        self._result_version_factory = result_version_factory
        self._models = models
        self._run_timeout = run_timeout_seconds
        """한 판 전체 기한입니다. 없으면 영역별 기한만 둡니다."""
        self._agendas = agendas
        """SUMMARY 를 안건 경계·안건별 해석으로 만듭니다."""

    @classmethod
    def from_policy(
        cls,
        readiness: MeetingReadiness,
        policy: MeetingAnalysisPolicy,
        *,
        assignments: AssignmentGenerator,
        projects: ProjectRelationTargets,
        agendas: AgendaRoute,
        linker: MeetingLinker | None = None,
    ) -> "MeetingGenerationService":
        """회의 분석 정책으로 영역 생성을 세웁니다. 제품 조립과 벤치마크가 같은 정책 값을 같은 자리에 꽂습니다."""
        return cls(
            readiness,
            result_version_factory=new_tsid,
            models=ModelRoute(assignments, projects, policy.assignment_window, linker),
            run_timeout_seconds=policy.run_timeout_seconds,
            agendas=agendas,
        )

    async def find_failure(self, job: MeetingAnalysisJobDto) -> RegionFailureDto | None:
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

    def find_deadline(self) -> float | None:
        """지금부터 한 판 기한이 끝나는 이벤트 루프 시각입니다. 기한이 없으면 None 입니다."""
        if self._run_timeout is None:
            return None
        return asyncio.get_running_loop().time() + self._run_timeout

    async def generate_relations(
        self, job: MeetingAnalysisJobDto, deadline: float | None
    ) -> Outcome[RelationCallResultDto]:
        """회의 명제를 프로젝트 지식에 견줍니다."""
        return await self._before(job, AnalysisRegion.RELATIONS, deadline, self._generate_relations)

    async def generate_item_enrichment(
        self, job: MeetingAnalysisJobDto, deadline: float | None
    ) -> Outcome[ItemEnrichmentResultDto]:
        """할 일마다 담당·기한을 정합니다."""
        return await self._before(
            job, AnalysisRegion.ITEM_ENRICHMENT, deadline, self._generate_item_enrichment
        )

    async def settle_agendas(
        self, job: MeetingAnalysisJobDto, deadline: float | None
    ) -> SettledAgendas | RegionFailureDto:
        """SUMMARY 와 회의 간 안건 이어짐이 함께 쓰는 안건입니다. 실패는 SUMMARY 의 실패로 옮깁니다.

        RELATIONS 만 다시 도는 요청(server 의 관계 재시도)은 확정하지 않고 저장된 안건 행을 읽습니다. 확정하면 같은
        노트의 SUMMARY 가 이미 낸 안건과 다른 안건이 생깁니다. 확정 자체의 실패는 물러선 안건으로 끝나므로, 여기서
        실패가 되는 것은 안건 행을 못 읽은 경우뿐입니다.
        """
        summarizer = self._agendas.summarizer

        async def work(job: MeetingAnalysisJobDto) -> SettledAgendas | RegionFailureDto:
            try:
                if AnalysisRegion.SUMMARY in job.requested:
                    return await summarizer.settle_agendas(job.inputs, job.run_id)
                return await summarizer.load_agendas(job.inputs)
            except MeetingModelBlockedError:
                raise
            except Exception as error:
                logger.warning(
                    "회의 안건 읽기 실패: run_id=%s exception_type=%s rule=%s",
                    job.run_id,
                    type(error).__name__,
                    raise_site(error),
                )
                return RegionFailureDto("GENERATION_FAILED", "영역을 생성하지 못했습니다.")

        return await self._before(job, AnalysisRegion.SUMMARY, deadline, work)

    async def generate_summary(
        self,
        job: MeetingAnalysisJobDto,
        deadline: float | None,
        settled: SettledAgendas | RegionFailureDto | None = None,
    ) -> Outcome[SummaryResultDto]:
        """안건 경로의 SUMMARY 입니다. 확정 결과를 안 주면 요약이 스스로 확정합니다. 확정이 실패했으면 그 실패입니다."""
        if isinstance(settled, RegionFailureDto):
            return settled

        async def work(job: MeetingAnalysisJobDto) -> Outcome[SummaryResultDto]:
            return await self._agenda_summary(job, settled)

        return await self._before(job, AnalysisRegion.SUMMARY, deadline, work)

    async def link_meetings(
        self, job: MeetingAnalysisJobDto, deadline: float | None
    ) -> RelationCallResultDto | RegionFailureDto:
        """같은·이전 회의의 관계와 정상 빈 판정·실패 수를 함께 받습니다."""
        linker = self._models.linker
        if linker is None:
            return RelationCallResultDto()

        async def work(job: MeetingAnalysisJobDto) -> RelationCallResultDto:
            return await linker.analyze_meetings(job.inputs, job.run_id)

        return await self._links(job, AnalysisRegion.RELATIONS, deadline, work, "meeting_links")

    async def link_agendas(
        self,
        job: MeetingAnalysisJobDto,
        deadline: float | None,
        settled: SettledAgendas | RegionFailureDto | None,
    ) -> tuple[AgendaLinkDto, ...] | RegionFailureDto:
        """같은·이전 회의의 앞 안건으로 이어짐을 만듭니다. 안건을 못 정했으면 내지 않습니다."""
        linker = self._models.linker
        if linker is None or not isinstance(settled, SettledAgendas):
            return ()
        agendas = settled.agendas

        async def work(job: MeetingAnalysisJobDto) -> tuple[AgendaLinkDto, ...]:
            return await linker.link_agendas(job.inputs, agendas, job.run_id)

        outcome = await self._links(job, AnalysisRegion.SUMMARY, deadline, work, "agenda_links")
        if isinstance(outcome, RegionFailureDto) and outcome.code == "MODERATION_BLOCKED":
            return outcome
        return () if isinstance(outcome, RegionFailureDto) else outcome

    @staticmethod
    def with_summary_links(
        outcome: Outcome[SummaryResultDto],
        agenda_links: tuple[AgendaLinkDto, ...] | RegionFailureDto,
    ) -> Outcome[SummaryResultDto]:
        if isinstance(agenda_links, RegionFailureDto):
            return agenda_links
        if isinstance(outcome, RegionFailureDto):
            return outcome
        return RegionSuccessDto(outcome.version, replace(outcome.result, agenda_links=agenda_links))

    def with_links(
        self,
        outcome: Outcome[RelationCallResultDto],
        meeting_links: RelationCallResultDto | RegionFailureDto,
    ) -> Outcome[RelationResultDto]:
        """생성한 강한 관계와 이어짐을 각각의 전송 칸에 둡니다."""
        for result in (outcome, meeting_links):
            if isinstance(result, RegionFailureDto) and result.code == "MODERATION_BLOCKED":
                return result
        project = (
            outcome.result
            if isinstance(outcome, RegionSuccessDto)
            else RelationCallResultDto(failed=1)
        )
        meeting = (
            RelationCallResultDto(failed=1)
            if isinstance(meeting_links, RegionFailureDto)
            else meeting_links
        )
        calls = RelationCallResultDto(
            project.links + meeting.links,
            project.completed + meeting.completed,
            project.failed + meeting.failed,
            project.checked + meeting.checked,
        )
        if calls.failed and not calls.checked:
            if isinstance(outcome, RegionFailureDto):
                return outcome
            if isinstance(meeting_links, RegionFailureDto):
                return meeting_links
            return RegionFailureDto("GENERATION_FAILED", "관계 판정을 완료하지 못했습니다.")
        version = (
            outcome.version
            if isinstance(outcome, RegionSuccessDto)
            else self._result_version_factory()
        )
        return RegionSuccessDto(version, _relation_result(calls.links))

    async def _links[T](
        self,
        job: MeetingAnalysisJobDto,
        region: AnalysisRegion,
        deadline: float | None,
        work: Callable[[MeetingAnalysisJobDto], Awaitable[T]],
        stage: str,
    ) -> T | RegionFailureDto:
        """연결을 한 판 기한 안에서 돌리고 실패를 결과에 남깁니다. 취소는 전파합니다."""
        try:
            return await self._before(job, region, deadline, work)
        except Exception as error:  # noqa: BLE001 — 다른 범위의 완료 결과는 보존합니다.
            logger.warning(
                "회의 연결 실패: run_id=%s stage=%s error_type=GENERATION_FAILED "
                "exception_type=%s rule=%s",
                job.run_id,
                stage,
                type(error).__name__,
                raise_site(error),
            )
            return RegionFailureDto("GENERATION_FAILED", "관계 판정을 완료하지 못했습니다.")

    async def _before[T](
        self,
        job: MeetingAnalysisJobDto,
        region: AnalysisRegion,
        deadline: float | None,
        work: Callable[[MeetingAnalysisJobDto], Awaitable[T]],
    ) -> T | RegionFailureDto:
        """영역 하나를 한 판 기한 안에서 돌립니다. 기한이 지났으면 모델을 부르지 않고 닫습니다."""
        try:
            if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            async with asyncio.timeout_at(deadline):
                return await work(job)
        except MeetingModelBlockedError:
            return RegionFailureDto("MODERATION_BLOCKED", "제공사가 회의 분석을 차단했습니다.")
        except TimeoutError:
            logger.warning(
                "회의 영역 실패: run_id=%s region=%s stage=run_deadline error_type=GENERATION_TIMEOUT",
                job.run_id,
                region.value,
            )
            return _RUN_TIMEOUT

    async def _generate_relations(
        self, job: MeetingAnalysisJobDto
    ) -> Outcome[RelationCallResultDto]:
        """서버의 현재 승격 후보를 명제와 같은 조건표로 판정합니다."""
        models = self._models

        async def generate() -> RelationCallResultDto:
            if _is_empty(job) or models.linker is None:
                return RelationCallResultDto()
            project = await models.projects.collect_targets(job.reader, job.inputs)
            return await models.linker.analyze_projects(project, job.run_id)

        return await self._attempt(job, AnalysisRegion.RELATIONS, generate, lambda result: result)

    async def _generate_item_enrichment(
        self, job: MeetingAnalysisJobDto
    ) -> Outcome[ItemEnrichmentResultDto]:
        """호출이 실패하면 할 일마다 미정으로 줄입니다(`generate_assignment_drafts`)."""
        models = self._models

        async def generate() -> AssignmentDraftsDto:
            return await generate_assignment_drafts(
                models.assignments, job, models.assignment_window
            )

        def validate(drafts: AssignmentDraftsDto) -> ItemEnrichmentResultDto:
            return screen_item_enrichment(job, drafts)

        return await self._attempt(job, AnalysisRegion.ITEM_ENRICHMENT, generate, validate)

    async def _agenda_summary(
        self, job: MeetingAnalysisJobDto, settled: SettledAgendas | None
    ) -> Outcome[SummaryResultDto]:
        """단위 실패는 대체 결과로 채워 영역은 성공입니다. 조립이 불변식에 걸린 것만 영역 실패입니다."""
        route = self._agendas

        async def generate() -> AgendaSummaryDto:
            return await route.summarizer.summarize_agendas(job.inputs, job.run_id, settled)

        def validate(summary: AgendaSummaryDto) -> SummaryResultDto:
            route.report(job.run_id, summary)
            return summary.result

        return await self._attempt(job, AnalysisRegion.SUMMARY, generate, validate)

    async def _attempt[R, T](
        self,
        job: MeetingAnalysisJobDto,
        region: AnalysisRegion,
        generate: Callable[[], Awaitable[R]],
        validate: Callable[[R], T],
    ) -> Outcome[T]:
        """생성과 검증을 한 번 시도하고 실패를 영역 실패로 옮깁니다. 응답 본문은 로그에 싣지 않습니다.

        모델 호출의 재시도는 어댑터가 갖고(`retry`), 영역은 다시 하지 않습니다.
        """
        stage = "generation"
        try:
            raw = await generate()
            stage = "validation"
            result = validate(raw)
            return RegionSuccessDto(self._result_version_factory(), result)
        except MeetingModelBlockedError:
            raise
        except MeetingInputTooLargeError:
            # 아래 두 갈래는 로그를 남기는데 여기만 조용했다. 상한 초과와 시간 초과는
            # **정책 값을 고쳐야 하는 실패**라 오히려 운영이 제일 먼저 봐야 한다
            logger.warning(
                "회의 영역 실패: run_id=%s region=%s stage=%s error_type=INPUT_TOO_LARGE",
                job.run_id,
                region.value,
                stage,
            )
            return RegionFailureDto("INPUT_TOO_LARGE", "회의 전체 입력이 처리 한도를 넘었습니다.")
        except TimeoutError as error:
            logger.warning(
                "회의 영역 실패: run_id=%s region=%s stage=%s error_type=GENERATION_TIMEOUT "
                "rule=%s",
                job.run_id,
                region.value,
                stage,
                raise_site(error),
            )
            return RegionFailureDto("GENERATION_TIMEOUT", "영역 생성 제한 시간을 넘었습니다.")
        except ValueError as error:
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
            return RegionFailureDto("INVALID_OUTPUT", "영역 출력 검증에 실패했습니다.")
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
            return RegionFailureDto("GENERATION_FAILED", "영역을 생성하지 못했습니다.")


def retired_outcomes(job: MeetingAnalysisJobDto) -> dict[AnalysisRegion, RegionFailureDto]:
    """더 만들지 않는 영역을 모델 없이 닫습니다. 옛 요청이 EVALUATION 을 실어 와도 실패 사유로 끝납니다."""
    if AnalysisRegion.EVALUATION not in job.requested:
        return {}
    return {AnalysisRegion.EVALUATION: EVALUATION_RETIRED}


def _is_empty(job: MeetingAnalysisJobDto) -> bool:
    return not job.inputs.utterances and not job.inputs.proposals


def _relation_result(links: tuple[MeetingLinkDto, ...]) -> RelationResultDto:
    return RelationResultDto(
        conflicts=tuple(link for link in links if link.fate.is_strong()),
        meeting_links=tuple(link for link in links if link.fate is LinkFate.SUCCEEDS),
    )
