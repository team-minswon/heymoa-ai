"""채팅이 어떤 역할로 답하고 그 역할이 무엇을 쓰는지 정하는 정책입니다."""

from collections.abc import Collection, Mapping
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE
from heymoa.application.policies.chat_scope import SCOPES, ProfileMatch, scope_of
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.entities.chat import ChatTurn

__all__ = [
    "ChatPolicy",
    "ContextBlock",
    "ContextSources",
    "DelegationSpec",
    "ExplorerSpec",
    "HistoryLimits",
    "IntentSpec",
    "OrchestratorSpec",
    "PlanSpec",
    "ProgressLines",
    "ProfileSpec",
    "ProviderSpec",
    "RenderingLimits",
    "RepairSpec",
    "ResolvedProfile",
    "TitleSpec",
    "WEB_BUNDLE",
    "WORKSPACE_READS_BUNDLE",
    "NOTE_READS_BUNDLE",
    "MEETING_READS_BUNDLE",
    "TurnLimits",
    "WebSearchSpec",
]

WEB_BUNDLE = "web.search"
"""웹 검색 도구 묶음 이름입니다."""

WORKSPACE_READS_BUNDLE = "heymoa.reads"
"""업무 조건과 알려진 대상을 읽는 도구 묶음 이름입니다."""

NOTE_READS_BUNDLE = "heymoa.note_reads"
"""알려진 안건·명제·전사를 필요한 페이지만 읽는 도구 묶음 이름입니다."""

MEETING_READS_BUNDLE = "heymoa.meeting_reads"
"""회의 목록과 출발 회의의 연결을 필요한 페이지만 읽는 도구 묶음 이름입니다."""


class HistoryLimits(BaseModel):
    """이력을 접는 문턱입니다."""

    model_config = ConfigDict(frozen=True)

    intact_turns: int = Field(gt=0)
    """최근 이만큼의 턴만 도구 결과를 온전히 싣고, 지난 턴의 것은 한 줄로 접습니다."""

    max_chars: int = Field(gt=0)
    """이력에 쓰는 글자 수 예산입니다. 전사 블록과 따로 셉니다."""


class RenderingLimits(BaseModel):
    """모델에게 실어 보낼 텍스트의 예산입니다."""

    model_config = ConfigDict(frozen=True)

    found_line_chars: int = Field(gt=0)
    """전사 검색이 조각마다 싣는 후보 줄 하나의 본문 길이입니다."""

    hop_window_lines: int = Field(ge=0)
    """`transcript_hop` 이 출발 시각 줄 앞뒤로 함께 읽는 줄 수입니다."""

    summary_chars: int = Field(gt=0)
    """`meeting_summary` 가 싣는 요약 세 절(개요·액션아이템·결정사항)을 합친 덩어리의 상한입니다."""

    tool_result_chars: int = Field(gt=0)
    """도구 결과 하나의 글자 수 상한입니다."""

    explorer_result_chars: int = Field(gt=0)
    """탐색 agent 가 부른 도구 결과 하나의 글자 수 상한입니다."""

    def as_explorer(self) -> "RenderingLimits":
        """탐색 agent 의 도구가 쓰는 예산을 만듭니다. 결과 상한만 탐색 쪽 값으로 바꿉니다."""
        return self.model_copy(update={"tool_result_chars": self.explorer_result_chars})

    search_hits: int = Field(gt=0)
    """전사·명제 검색이 질의를 합친 뒤 돌려주는 조각 수입니다."""

    proposal_candidate_pool: int = Field(gt=0)
    """명제 검색의 RRF 후보 수입니다."""

    knowledge_page_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """승인 지식 목록·관계·근거를 도구가 한 번에 읽는 수입니다."""

    plan_hold_chars: int = Field(gt=0)
    """오케스트레이터 응답의 앞머리를 붙잡는 글자 수입니다. 그 안에 도구 호출이 오면 진행 줄로 보내고, 넘으면 답으로 흘립니다."""

    knowledge_index_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 턴 앞에 미리 싣는 승인 항목 수입니다."""

    knowledge_index_tasks: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 승인 항목과 따로 미리 싣는 할 일 수입니다."""

    index_summary_chars: int = Field(gt=0)
    """지도에서 범위 회의록마다 싣는 요약 첫머리의 글자 수 상한입니다."""

    index_item_chars: int = Field(gt=0)
    """지도에서 승인 항목·할 일 내용을 싣는 글자 수입니다."""

    relation_item_chars: int = Field(gt=0)
    """탐색 결과의 관계·사슬 문장에서 번호 옆에 붙이는 항목 내용의 글자 수입니다."""

    hop_neighbors: int = Field(gt=0)
    """전사 앞뒤 조회(`transcript_hop`)가 가까운 순서로 싣는 이웃 수입니다."""

    proposal_content_chars: int = Field(gt=0)
    """명제 검색 결과 한 줄에 싣는 명제 내용의 글자 수입니다. 전문은 `proposal_open` 이 읽습니다."""

    proposal_window_lines: int = Field(gt=0, le=100)
    """`proposal_open` 이 인용 발화 앞뒤로 여는 전사 줄 수입니다."""


class TurnLimits(BaseModel):
    """한 턴이 쓸 수 있는 예산입니다."""

    model_config = ConfigDict(frozen=True)

    history: HistoryLimits
    rendering: RenderingLimits
    orchestrator_steps: int = Field(gt=0)
    """오케스트레이터가 갈래를 오갈 수 있는 횟수입니다. 넘으면 그 턴을 실패로 끊습니다."""

    max_concurrent_reads: int = Field(gt=0)
    """한 턴 안에서 함께 도는 서버·DB 읽기 수입니다. 넘는 읽기는 자리가 날 때까지 기다립니다."""


class IntentSpec(BaseModel):
    """provider 안에서 하러 들어온 일입니다. 그 일에 필요한 도구만 붙습니다."""

    model_config = ConfigDict(frozen=True)

    tools: tuple[str, ...] = Field(min_length=1)
    """도구 묶음의 이름입니다."""


class ProviderSpec(NodeSpec):
    """provider 하나를 맡는 하위 agent 입니다."""

    intents: Mapping[str, IntentSpec] = Field(min_length=1)
    """오케스트레이터가 핸드오프할 때 고르는 값입니다. 도구 범위를 여기서 좁힙니다."""

    max_steps: int = Field(gt=0)
    """모델 호출 횟수의 상한입니다."""

    max_failures: int = Field(gt=0, default=2)
    """도구가 이만큼 잇달아 실패하면 남은 단계를 쓰지 않고 끊습니다. 거절은 실패로 세지 않습니다."""

    internal: bool = False
    """heymoa 자신의 provider 인지 정합니다. 연동 키가 없어도 늘 보입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class ExplorerSpec(NodeSpec):
    """회의나 승인 지식에서 답을 찾는 하위 agent 입니다."""

    tools: tuple[str, ...] = Field(min_length=1)
    """이 agent 가 쓰는 읽기 도구 묶음입니다. 읽기 전용이어야 합니다."""

    max_steps: int = Field(gt=0)
    """모델 호출 횟수의 상한입니다. 마지막 걸음에는 도구를 떼고 보고만 하게 합니다."""

    max_failures: int = Field(gt=0, default=2)
    """도구가 이만큼 잇달아 실패하면 더 찾지 않고 보고하게 합니다."""

    max_reports: int = Field(gt=0, default=2)
    """보고를 받는 횟수의 상한입니다. 못 찾은 하위 질문이 남은 보고는 이 안에서 다시 찾게 돌려보냅니다."""

    max_hop_depth: int = Field(gt=0, default=6)
    """전사 앞뒤 조회(`transcript_hop`)를 한 탐색에서 이어 부를 수 있는 횟수입니다."""

    requires_projects: bool = False
    """선택 프로젝트가 있어야 쓸 수 있는 agent 입니다. 없는 턴에는 오케스트레이터에게 안 보입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class DelegationSpec(BaseModel):
    """오케스트레이터가 탐색 agent 에 맡기는 구조를 쓸지 정합니다. 끄면 읽기 도구를 오케스트레이터에 직결합니다."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = False

    direct_prompt: str = Field(default="chat/scoped", min_length=1)
    """끈 구조에서 오케스트레이터가 쓰는 지시문입니다."""


class WebSearchSpec(NodeSpec):
    """웹 검색 도구 안에서 한 번 묻는 자리입니다."""

    engine: Literal["native"]
    """검색 제공자입니다. 모델 사업자의 내장 검색만 씁니다."""

    mode: str = Field(min_length=1)
    """엔진의 검색 깊이입니다(`fast`·`auto`)."""

    max_results: int = Field(gt=0)
    """검색 한 번이 돌려주는 출처 수입니다."""

    searches_per_turn: int = Field(gt=0)
    """한 턴에 부를 수 있는 검색 수입니다."""

    query_chars: int = Field(gt=0)
    """검색어 길이의 상한입니다."""

    timeout_seconds: float = Field(gt=0)
    """검색 한 번을 기다리는 시간 상한(초)입니다. 넘으면 웹 없이 답합니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class TitleSpec(NodeSpec):
    """첫 질문과 답으로 채팅 제목 하나를 짓는 자리입니다. 도구 없이 짧게 한 번 묻습니다."""

    timeout_seconds: float = Field(gt=0)
    """제목 호출의 시간 상한(초)입니다."""

    output_token_limit: int = Field(gt=0)
    """제목 한 줄을 덮는 출력 상한입니다."""


class OrchestratorSpec(NodeSpec):
    """라우터이면서 최종 답을 쓰는 자리입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class RepairSpec(BaseModel):
    """인용 실패가 난 답을 한 번 고쳐 쓰게 할지 정합니다. 켜면 답을 다 쓸 때까지 모아 두었다 흘립니다."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = False

    max_uncited_ratio: float | None = Field(default=None, gt=0, le=1)
    """표식 없는 줄의 비율이 이 값에 닿으면 고쳐 씁니다. 비우면 번호표에 없는 번호만 봅니다."""

    timeout_seconds: float = Field(default=20.0, gt=0)
    """고쳐 쓰는 호출 하나를 기다리는 시간 상한(초)입니다. 넘으면 처음 답을 냅니다."""

    max_answer_chars: int = Field(default=4000, gt=0)
    """고쳐 쓰는 답 길이의 상한입니다. 이보다 긴 답은 고쳐 쓰지 않습니다."""


class ProgressLines(BaseModel):
    """모델 문장이 없는 두 시점에 코드가 내는 진행 줄 문구입니다."""

    model_config = ConfigDict(frozen=True)

    reporting: str = Field(default="찾은 내용을 정리하고 있어요", min_length=1)
    """탐색 agent 가 보고를 쓰기 시작할 때입니다."""

    answering: str = Field(default="찾은 내용을 모았어요", min_length=1)
    """맡긴 탐색이 모두 돌아왔을 때입니다."""


class PlanSpec(BaseModel):
    """오케스트레이터가 할 일 목록을 만들어 탐색 agent 에 나눠 맡길 때의 상한입니다."""

    model_config = ConfigDict(frozen=True)

    max_todos: int = Field(default=8, gt=0)
    """한 계획의 할 일 수입니다."""

    max_replans: int = Field(default=3, ge=0)
    """한 턴에 목록을 고칠 수 있는 횟수입니다. 첫 계획은 세지 않습니다."""

    max_parallel_workers: int = Field(default=4, gt=0)
    """함께 도는 탐색 수입니다. 넘는 할 일은 앞 묶음이 끝난 뒤 돕니다."""


class RecentTranscriptSpec(BaseModel):
    """회의 중 질문 앞에 싣는 최근 확정 발언입니다."""

    model_config = ConfigDict(frozen=True)

    lines: int = Field(gt=0)
    """끝에서부터 읽는 순번 구간의 길이입니다."""

    line_chars: int = Field(gt=0)
    """한 줄 본문의 글자 수 상한입니다."""


class ReviewDigestSpec(BaseModel):
    """검토 가능한 회의의 질문 앞에 싣는 검토 현황입니다."""

    model_config = ConfigDict(frozen=True)

    overview_chars: int = Field(gt=0)
    """분석 개요 첫머리의 글자 수 상한입니다."""


class ContextSources(BaseModel):
    """profile 이 이름으로 고르는 보조 블록의 예산입니다."""

    model_config = ConfigDict(frozen=True)

    recent_transcript: RecentTranscriptSpec
    review_digest: ReviewDigestSpec


type ContextBlock = Literal["recent_transcript", "review_digest"]


class ProfileSpec(BaseModel):
    """활성 범위와 노트 상태 하나에서 무엇으로 답할지 정합니다. 도구는 고르지 않습니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    when: ProfileMatch = Field(default_factory=ProfileMatch)
    """이 profile 을 고르는 활성 범위입니다. 순서대로 처음 맞는 것을 고릅니다."""

    context: tuple[ContextBlock, ...] = ()
    """이 상황에서 질문 앞에 더 싣는 보조 블록입니다."""

    guide: str | None = Field(default=None, min_length=1)
    """이 상황의 안내 절 이름입니다. 오케스트레이터가 기본 지시문의 근거 앞에 끼웁니다."""

    orchestrator: OrchestratorSpec
    """라우터이면서 최종 답을 쓰는 자리입니다."""


class ResolvedProfile(BaseModel):
    """고른 역할과 그 역할이 쓰는 도구·예산입니다."""

    model_config = ConfigDict(frozen=True)

    key: str
    spec: ProfileSpec
    providers: Mapping[str, ProviderSpec]
    limits: TurnLimits
    sources: ContextSources | None = None
    """보조 블록의 예산입니다. profile 의 `context` 가 비면 쓰지 않습니다."""
    explorers: Mapping[str, ExplorerSpec] = Field(default_factory=dict)
    delegation: DelegationSpec = Field(default_factory=DelegationSpec)
    repair: RepairSpec = Field(default_factory=RepairSpec)
    plan: PlanSpec = Field(default_factory=PlanSpec)

    def delegates(self) -> bool:
        """탐색 agent 에 맡기는 구조인지 판정합니다. 스위치가 켜졌고 탐색 agent 가 있을 때입니다."""
        return self.delegation.enabled and bool(self.explorers)

    def orchestrator(self) -> OrchestratorSpec:
        """오케스트레이터 호출 자리를 돌려줍니다. 끈 구조면 직결 도구용 지시문으로 바꿉니다."""
        if self.delegates():
            return self.spec.orchestrator
        return OrchestratorSpec.model_validate(
            self.spec.orchestrator.model_dump() | {"prompt": self.delegation.direct_prompt}
        )

    def delegated(self) -> Mapping[str, ExplorerSpec]:
        """맡길 탐색 agent 를 돌려줍니다. 끈 구조면 비어 있습니다."""
        return self.explorers if self.delegates() else {}

    def direct_tools(self) -> tuple[str, ...]:
        """오케스트레이터에 직결할 도구 묶음을 돌려줍니다. 맡기지 않는 구조면 탐색 도구도 함께 둡니다."""
        explored = (
            ()
            if self.delegates()
            else (tool for spec in self.explorers.values() for tool in spec.tools)
        )
        return tuple(
            dict.fromkeys(
                (
                    *explored,
                    "meeting.summary",
                    WORKSPACE_READS_BUNDLE,
                    NOTE_READS_BUNDLE,
                    MEETING_READS_BUNDLE,
                    WEB_BUNDLE,
                )
            )
        )

    def connected_providers(self, integrations: Collection[str]) -> Mapping[str, ProviderSpec]:
        """연동된 provider 와 내부 provider 만 남깁니다.

        Args:
            integrations: 사용자가 연동한 provider 이름입니다.
        """
        return {
            name: spec
            for name, spec in self.providers.items()
            if spec.internal or name in integrations
        }


class ChatPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    limits: TurnLimits
    sources: ContextSources | None = None
    """보조 블록의 예산입니다. profile 이 `context` 로 고르면 있어야 합니다."""
    providers: Mapping[str, ProviderSpec] = Field(min_length=1)
    profiles: Mapping[str, ProfileSpec] = Field(min_length=1)
    """활성 범위마다의 profile 입니다. 순서대로 처음 맞는 것을 고릅니다."""

    explorers: Mapping[str, ExplorerSpec] = Field(default_factory=dict)
    """탐색 agent 의 정의입니다. 정의된 것 전부가 모든 profile 에 붙고, 정의 순서가 도구 순서입니다."""

    delegation: DelegationSpec = Field(default_factory=DelegationSpec)

    repair: RepairSpec = Field(default_factory=RepairSpec)
    """profile 과 상관없이 같은 고쳐 쓰기 스위치입니다."""

    plan: PlanSpec = Field(default_factory=PlanSpec)

    progress: ProgressLines = Field(default_factory=ProgressLines)

    web_search: WebSearchSpec

    title: TitleSpec

    def select_profile(self, turn: ChatTurn) -> ResolvedProfile:
        """턴의 활성 범위와 노트 상태에 처음 맞는 profile 을 고릅니다."""
        scope = scope_of(turn)
        key = next(key for key, spec in self.profiles.items() if spec.when.accepts(scope))
        spec = self.profiles[key]
        return ResolvedProfile(
            key=key,
            spec=spec,
            providers=self.providers,
            limits=self.limits,
            sources=self.sources,
            explorers=self.explorers,
            delegation=self.delegation,
            repair=self.repair,
            plan=self.plan,
        )

    def call_specs(self) -> tuple[NodeSpec, ...]:
        """실제로 부를 호출 자리 전부를 돌려줍니다. 기동 검증이 모델 이름을 대조합니다."""
        return (
            *(profile.orchestrator for profile in self.profiles.values()),
            *self.explorers.values(),
            *self.providers.values(),
            self.web_search,
            self.title,
        )

    @model_validator(mode="after")
    def _every_conversation_lands_somewhere(self) -> Self:
        _reject_unreachable_profiles(self.profiles)
        if self.sources is None and any(spec.context for spec in self.profiles.values()):
            raise ValueError("profile 이 보조 블록을 고르는데 sources 예산이 없습니다")
        return self


def _reject_unreachable_profiles(profiles: Mapping[str, ProfileSpec]) -> None:
    """마지막 profile 에 조건이 없고 모든 profile 이 어떤 범위에서든 골라지는지 확인합니다.

    Raises:
        ValueError: 조건이 남은 마지막 profile 이나 골라지지 않는 profile 이 있을 때입니다.
    """
    *_, last = profiles.values()
    if not last.when.is_unconditional():
        raise ValueError(
            "마지막 profile 은 조건(when)이 없어야 합니다. 고르지 못하는 범위가 생깁니다"
        )
    chosen = {
        next(key for key, spec in profiles.items() if spec.when.accepts(scope)) for scope in SCOPES
    }
    if unreachable := set(profiles) - chosen:
        raise ValueError(f"어떤 범위에서도 안 골라지는 profile 입니다: {sorted(unreachable)}")
