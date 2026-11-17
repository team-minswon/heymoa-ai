"""회의 하나를 제품의 영역 생성(`MeetingGenerationService` 과 그것을 엮는 회의 그래프)으로 돌립니다.

**제품 use case 를 그대로 부릅니다.** 영역마다의 호출과 선별은 제품이 갖고, 정책 값을 꽂는 조립도 제품
container 와 같은 `MeetingGenerationService.from_policy` 입니다. 바깥과 닿는 둘만 갈아끼웁니다 — 준비 확인은
DB 의 진행 기록을 읽는 일이라 늘 준비됨이고, 프로젝트 대비의 도착 항목은 서버 승인 지식이라 비어 그 호출을
건너뜁니다.

요약은 안건 경계·안건별 해석으로 만들고, 그 경로의 정책 값은 조건의 덮어쓰기
(`meeting_analysis.agenda_summary.…`)로 바꿉니다.
"""

from collections.abc import Callable, Sequence
from functools import partial

from benchmarks.meeting.cases import MeetingCase
from heymoa.application.dto.agendas import NoteAgendasDto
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
from heymoa.application.interfaces.meeting_analysis import TextEmbedder
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.agendas.meeting_settlement import MeetingAgendaSettlement
from heymoa.application.services.meeting_analysis.meeting_generation_service import (
    AgendaRoute,
    MeetingGenerationService,
)
from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases, to_summary_answer
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.analysis.agenda_graph import (
    LangGraphAgendaSummarizer,
)
from heymoa.infrastructure.agent.analysis.link_graph import LangGraphMeetingLinker
from heymoa.infrastructure.agent.analysis.meeting import build_meeting_models
from heymoa.infrastructure.agent.analysis.meeting_graph import LangGraphMeetingGeneration
from heymoa.infrastructure.llm.capacity import ModelCallCapacity
from heymoa.infrastructure.llm.prompts.source import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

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


class _NoPriorAgendas:
    """회의 중 확정이 없던 노트처럼 빈 안건 행을 돌려줍니다. 케이스에는 server 가 없습니다."""

    async def load_agendas(self, note_id: Tsid) -> NoteAgendasDto:
        return NoteAgendasDto(None, ())

    async def save_agendas(self, note_id: Tsid, agendas: NoteAgendasDto) -> NoteAgendasDto:
        return agendas


class _NoPriorEmbeddings:
    async def embed_texts(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        raise AssertionError("이전 회의가 없는 케이스는 바깥 후보를 검색하지 않습니다")


async def analyze_meeting(
    case: MeetingCase,
    regions: frozenset[AnalysisRegion],
    *,
    policies: Policies,
    models: ModelRegistry,
    prompts: PromptSource,
    embedder: TextEmbedder | None = None,
    report: AgendaReport = lambda _run_id, _summary: None,
) -> tuple[tuple[AnalysisRegion, RegionOutcome], ...]:
    """요청한 영역을 제품처럼 함께 돌려 영역 순서로 한 번씩 받습니다. 영역 실패는 예외가 아니라 결과로 돌아옵니다."""
    if case.inputs.prior_notes and embedder is None:
        raise ValueError("이전 회의가 있는 실험에는 실제 임베딩 경계를 주입해 주세요")
    policy = policies.meeting_analysis
    call_limit = ModelCallCapacity(policy.agenda_summary.max_concurrency)
    summary = SummaryPhrases.from_phrases(policies.phrases, policies.language)
    generator = build_meeting_models(
        policy,
        models,
        prompts,
        summary=summary,
        phrases=policies.phrases,
        call_limit=call_limit,
    )
    agendas = AgendaRoute(
        LangGraphAgendaSummarizer(
            generator.prose,
            policy.agenda_summary,
            MeetingAgendaSettlement(
                _NoPriorAgendas(),
                LangChainAgendaSettler(
                    policies.agendas.final,
                    policies.agendas,
                    models,
                    prompts,
                    SettlePhrases.from_phrases(policies.phrases),
                    call_site="agenda-final",
                    call_limit=call_limit,
                    answer_reader=partial(to_summary_answer, language=policies.language),
                ),
                policies.agendas,
            ),
            policies.agendas.final_budget_seconds,
            summary=summary,
            call_limit=call_limit,
        ),
        report,
    )
    generation = LangGraphMeetingGeneration(
        MeetingGenerationService.from_policy(
            _AlwaysReady(),
            policy,
            assignments=generator.assignments,
            projects=_NoProjectTargets(),
            agendas=agendas,
            linker=LangGraphMeetingLinker(
                generator.links,
                embedder if embedder is not None else _NoPriorEmbeddings(),
                policy.meeting_links,
                policy.agenda_summary.max_concurrency,
            ),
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
