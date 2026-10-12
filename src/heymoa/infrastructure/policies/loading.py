"""정책 파일을 읽어 한 덩어리로 합성합니다.

**manifest 하나가 정본이고 나머지는 그것이 가리킵니다.** 자리별 파일을 합치지 않는
이유는, 합치면 자리 정의와 그 자리의 설정이 갈라져서 하나를 지웠을 때 다른 쪽이
고아가 되기 때문입니다.

환경변수는 여기서 안 읽습니다. 접속 정보와 시크릿은 `config/settings.py`가 읽고
조립이 둘을 합칩니다 — 그래야 yml 에 자격 증명이 들어갈 자리가 안 생깁니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, RootModel

from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.application.policies.chat import ChatPolicy
from heymoa.application.policies.classification import LiveContextPolicy
from heymoa.application.policies.gateway import GatewayPolicy
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy
from heymoa.application.policies.nodes import ModelSpec
from heymoa.application.policies.project_analysis import ProjectAnalysisPolicy
from heymoa.application.policies.relations import RelationPolicy
from heymoa.application.policies.runtime import (
    AnalysisQueuePolicy,
    ChatAdmissionPolicy,
    ChatDrainPolicy,
    IndexingPolicy,
    LiveLanePolicy,
    PromptFetchPolicy,
    ServerReadRetryPolicy,
    ToolsPolicy,
    TurnLockPolicy,
)

__all__ = ["MANIFEST_FILE", "Manifest", "Policies", "load_policies"]

MANIFEST_FILE = "heymoa.yml"


class PolicyFiles(BaseModel):
    """자리별 정책 파일의 이름입니다. manifest 옆에서 찾습니다."""

    model_config = ConfigDict(frozen=True)

    chat: str
    live: str
    meeting_analysis: str
    project_analysis: str
    knowledge_graph: str
    relations: str
    agendas: str
    prompts: str


class Manifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    gateway: GatewayPolicy
    turn_lock: TurnLockPolicy
    live: LiveLanePolicy
    indexing: IndexingPolicy
    prompt_fetch: PromptFetchPolicy
    tools: ToolsPolicy
    server_reads: ServerReadRetryPolicy
    chat_admission: ChatAdmissionPolicy = ChatAdmissionPolicy()
    chat_drain: ChatDrainPolicy
    analysis_queue: AnalysisQueuePolicy
    policies: PolicyFiles


@dataclass(frozen=True, slots=True)
class Policies:
    """부르는 자리가 주입받는 것입니다. 어느 파일에서 왔는지는 여기서 사라집니다."""

    gateway: GatewayPolicy
    turn_lock: TurnLockPolicy
    lane: LiveLanePolicy
    indexing: IndexingPolicy
    prompt_fetch: PromptFetchPolicy
    tools: ToolsPolicy
    server_reads: ServerReadRetryPolicy
    chat_admission: ChatAdmissionPolicy
    chat_drain: ChatDrainPolicy
    analysis_queue: AnalysisQueuePolicy
    chat: ChatPolicy
    live: LiveContextPolicy
    meeting_analysis: MeetingAnalysisPolicy
    project_analysis: ProjectAnalysisPolicy
    knowledge_graph: KnowledgeGraphPolicy
    relations: RelationPolicy
    agendas: AgendaSettlePolicy
    prompt_fallbacks: Mapping[str, str]

    def __post_init__(self) -> None:
        """회의 뒤 확정 · 해석 · 결론 대조(종합은 대조와 동시)가 차례로 실행 기한 안에 들어가야 요약 전체가 취소되지 않습니다."""
        meeting = self.meeting_analysis
        summary = meeting.agenda_summary
        # 확정 뒤 해석 → 대조, 종합은 해석과 함께 돌거나 해석 뒤 대조와 함께 돌아 단계를 더하지 않습니다
        stages = self.agendas.final_budget_seconds + 2 * summary.unit_timeout_seconds
        if stages >= meeting.run_timeout_seconds:
            raise ValueError(
                "회의 뒤 안건 확정 예산과 그 뒤 단계 시간의 합이 실행 기한보다 짧아야 합니다"
            )

    def call_sites(self) -> tuple[ModelSpec, ...]:
        """모델을 부르는 채팅 자리 전부입니다. 기동 검증이 이것을 게이트웨이와 대조합니다.

        지식 그래프 예산은 모델을 부르지 않아 여기 없습니다. 임베딩은 빠집니다 — 게이트웨이 모델 목록에 임베딩이 하나도 없어서 대조할
        대상이 없습니다. 그쪽은 기동에서 한 번 불러 살아있음만 봅니다.
        """
        return (
            *self.chat.call_specs(),
            self.live.context,
            self.live.precision_judge,
            self.meeting_analysis.assignments,
            self.meeting_analysis.project_relations,
            self.agendas.live,
            self.meeting_analysis.agenda_reading,
            self.meeting_analysis.decision_synthesis,
            self.meeting_analysis.agenda_reconciliation,
            self.meeting_analysis.meeting_links.candidate,
            self.meeting_analysis.meeting_links.verify,
            self.meeting_analysis.meeting_links.agenda,
            self.project_analysis.concept_summary,
        )


class PromptFallbacks(RootModel[dict[str, str]]):
    pass


def load_policies(path: Path | None = None) -> Policies:
    """`path`를 주면 그 manifest 를, 안 주면 패키지에 담긴 것을 읽습니다."""
    beside = path.parent if path else None
    manifest = _parse(Manifest, _read(MANIFEST_FILE, beside) if path is None else _text(path))
    files = manifest.policies
    return Policies(
        gateway=manifest.gateway,
        turn_lock=manifest.turn_lock,
        lane=manifest.live,
        indexing=manifest.indexing,
        prompt_fetch=manifest.prompt_fetch,
        tools=manifest.tools,
        server_reads=manifest.server_reads,
        chat_admission=manifest.chat_admission,
        chat_drain=manifest.chat_drain,
        analysis_queue=manifest.analysis_queue,
        chat=_load(ChatPolicy, files.chat, beside),
        live=_load(LiveContextPolicy, files.live, beside),
        meeting_analysis=_load(MeetingAnalysisPolicy, files.meeting_analysis, beside),
        project_analysis=_load(ProjectAnalysisPolicy, files.project_analysis, beside),
        knowledge_graph=_load(KnowledgeGraphPolicy, files.knowledge_graph, beside),
        relations=_load(RelationPolicy, files.relations, beside),
        agendas=_load(AgendaSettlePolicy, files.agendas, beside),
        prompt_fallbacks=_load(PromptFallbacks, files.prompts, beside).root,
    )


def _load[P: BaseModel](policy: type[P], name: str, beside: Path | None) -> P:
    return _parse(policy, _read(name, beside))


def _parse[P: BaseModel](policy: type[P], raw: str) -> P:
    return policy.model_validate(yaml.safe_load(raw))


def _read(name: str, beside: Path | None) -> str:
    if beside is None:
        return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")
    return _text(beside / name)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")
