"""회의 하나를 제품의 영역 생성(`MeetingGenerationService` 과 그것을 엮는 회의 그래프)으로 돌립니다.

**제품 use case 를 그대로 부릅니다.** 관계 다듬기 → 담당·기한 → 프로젝트 대비 → 평가 → 요약의 순서와
선별은 제품이 갖고, 정책 값을 꽂는 조립도 제품 container 와 같은 `MeetingGenerationService.from_policy` 입니다. 바깥과 닿는
셋만 갈아끼웁니다 — 준비 확인은 DB 의 진행 기록을 읽는 일이라 늘 준비됨이고, 프로젝트 대비의 도착 항목은
서버 승인 지식이라 비어 그 호출을 건너뜁니다. 관계 원장은 실시간 lane 의 DB 라 없어 초안 없이 다듬습니다.

요약은 안건 경계·안건별 해석으로 만듭니다. 안건 해석이 관계를 읽을지는 설정의 `meeting` 절이 정하고, 그 경로의
정책 값은 조건의 덮어쓰기(`meeting_analysis.agenda_summary.…`)로 바꿉니다.
"""

from collections.abc import Callable

from benchmarks.meeting.cases import MeetingCase
from benchmarks.settings import MeetingSettings
from heymoa.application.dto.meeting_analysis.agenda import AgendaSummaryDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJobDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
    RegionResult,
    RegionSuccessDto,
)
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.agenda_graph import LangGraphAgendaSummarizer
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.agent.analysis.relation_refinement_graph import LangGraphRelationRefiner
from heymoa.infrastructure.agent.analysis.relations_drafts_graph import LangGraphRelationsDrafts
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["AgendaReport", "RegionOutcome", "analyze_meeting"]

type RegionOutcome = RegionSuccessDto[RegionResult] | RegionFailureDto

type AgendaReport = Callable[[Tsid, AgendaSummaryDto], None]
"""안건 요약의 단계별 대체 사유를 받습니다. 대체 결과도 영역으로는 성공이라 여기서만 보입니다."""

_RUN_ID = Tsid(9)
"""모델 요청 본문에 실리지 않는 값이라 고정합니다. 케이스끼리 같아도 카세트 키가 갈리지 않습니다."""


class _AlwaysReady:
    async def find_failure(self, inputs: MeetingInputDto) -> RegionFailureDto | None:
        return None


class _NoProjectTargets:
    async def collect_targets(
        self, reader: KnowledgeReaderDto, inputs: MeetingInputDto
    ) -> ProjectRelationInputDto:
        return ProjectRelationInputDto(inputs, (), (), ())


async def analyze_meeting(
    case: MeetingCase,
    regions: frozenset[AnalysisRegion],
    *,
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    meeting: MeetingSettings,
    report: AgendaReport = lambda _run_id, _summary: None,
) -> tuple[tuple[AnalysisRegion, RegionOutcome], ...]:
    """요청한 영역을 제품처럼 함께 돌려 영역 순서로 한 번씩 받습니다. 영역 실패는 예외가 아니라 결과로 돌아옵니다.

    Args:
        regions: 요약을 요청하면 관계도 같이 요청해야 합니다. 제품 접수 규칙과 같습니다.
    """
    policy = policies.meeting_analysis
    generator = LangChainMeetingGenerator(
        policy,
        models,
        prompts,
        relations=policies.relations,
        decision=policies.live.judge.criteria[ProposalKind.DECISION],
    )
    agendas = AgendaRoute(
        LangGraphAgendaSummarizer(generator, policy.agenda_summary),
        meeting.summary_relations,
        report,
    )
    generation = LangGraphMeetingGeneration(
        MeetingGenerationService.from_policy(
            _AlwaysReady(),
            generator,
            policy,
            relations=LangGraphRelationsDrafts(
                generator,
                LangGraphRelationRefiner(generator, policies.relations, policy.relation_refinement),
                _NoProjectTargets(),
                policy.assignment_window,
            ),
            agendas=agendas,
        )
    )
    job = MeetingAnalysisJobDto(
        request_id=_RUN_ID,
        run_id=_RUN_ID,
        inputs=case.inputs,
        input_version="benchmark",
        requested=regions,
        callback=CallbackTarget("http://server.benchmark", None),
        reader=KnowledgeReaderDto(Tsid(1), Tsid(1)),
    )
    return tuple([outcome async for outcome in generation.generate(job)])
