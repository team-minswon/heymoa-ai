"""어떤 역할로 답하고 그 역할이 무엇을 쓰는지 정하는 데이터입니다.

노드가 어떻게 이어지는지는 여기 없습니다. 그건 코드가 갖습니다. 흐름이 되돌아가고
건너뛰는 모양으로 늘어나서 표에 담기지 않기 때문입니다.
"""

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
"""웹 검색 도구 묶음입니다. 맡김을 켜든 끄든 오케스트레이터에 직결합니다."""

WORKSPACE_READS_BUNDLE = "heymoa.reads"
"""업무 조건과 알려진 대상을 읽습니다. 복합 대조는 workspace 탐색에도 맡길 수 있습니다."""

NOTE_READS_BUNDLE = "heymoa.note_reads"
"""알려진 안건·명제·전사를 필요한 페이지만 읽습니다."""

MEETING_READS_BUNDLE = "heymoa.meeting_reads"
"""회의 목록과 출발 회의의 연결을 필요한 페이지만 읽습니다."""


class HistoryLimits(BaseModel):
    """이력을 언제 접나. 세 겹 중 뒤 둘의 문턱입니다.

    코드에 두면 회의 길이나 모델이 바뀔 때마다 배포를 해야 합니다. 늘어나는 축이라
    데이터입니다.
    """

    model_config = ConfigDict(frozen=True)

    intact_turns: int = Field(gt=0)
    """최근 이만큼의 턴만 도구 결과를 온전히 봅니다. 지난 턴의 것은 한 줄로 접습니다.

    개수가 아니라 턴인 이유는 캐시입니다. 개수로 자르면 이번 턴이 도구를 몇 번 부르느냐에
    따라 경계가 접두사 중간으로 들어갑니다. 올리는 신호는 **지난 턴의 검색 결과를 못 봐서
    답이 나빠질 때**입니다.
    """

    max_chars: int = Field(gt=0)
    """이력만의 예산입니다. 전사 블록과 따로 셉니다 — 그쪽은 컨텍스트가 정합니다."""


class RenderingLimits(BaseModel):
    """모델에게 실어 보낼 텍스트의 예산입니다. 회의 길이나 모델이 바뀌면 같이 움직입니다."""

    model_config = ConfigDict(frozen=True)

    found_line_chars: int = Field(gt=0)
    """전사 검색이 조각마다 싣는 후보 줄 하나의 본문 길이입니다. 줄이 짧아야 결과 하나에 후보가 많이 실려
    정답 줄이 상한 밖으로 밀리지 않습니다. 전문은 그 시각을 읽어 읽습니다."""

    hop_window_lines: int = Field(ge=0)
    """`transcript_hop` 이 출발 시각 줄 앞뒤로 늘 읽는 줄 수입니다. 「그걸로 하죠」 같은 맞장구가 무엇을 받는지,
    앞의 값을 누가 뒤집었는지가 보일 만큼 잡습니다."""

    summary_chars: int = Field(gt=0)
    """`meeting_summary` 가 싣는 요약 세 절(개요·액션아이템·결정사항)을 합친 덩어리의 상한입니다."""

    tool_result_chars: int = Field(gt=0)
    """도구 결과 하나의 상한입니다. 결과는 checkpoint 에 남아 이후 턴에 계속 실립니다."""

    explorer_result_chars: int = Field(gt=0)
    """탐색 agent 가 부른 도구 결과 하나의 상한입니다. 그 결과는 탐색 루프 안에서만 살고 보고 뒤
    버려져 이후 턴에 쌓이지 않으므로, 대목을 많이 실어 한 번에 찾게 넓게 잡습니다."""

    def as_explorer(self) -> "RenderingLimits":
        """탐색 agent 의 도구가 쓰는 예산입니다. 결과 상한만 탐색 쪽 값으로 바꿉니다."""
        return self.model_copy(update={"tool_result_chars": self.explorer_result_chars})

    search_hits: int = Field(gt=0)
    """전사·명제 검색이 질의를 합친 뒤 돌려주는 조각 수입니다. 같은 대상에 대한 말이 여러 번 나와도
    다 실릴 만큼 잡습니다 — 하나만 실리면 번복된 옛 값을 지금 값으로 답합니다."""

    proposal_candidate_pool: int = Field(gt=0)
    """명제 검색의 RRF 후보 수입니다. 원본 조건에서 탈락한 후보를 보충할 범위이며,
    본문을 반환하는 search_hits와 별도로 조절합니다."""

    knowledge_page_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """승인 지식 목록·관계·근거를 도구가 한 번에 읽는 수입니다. 한 번 읽기 계약 상한을 넘게
    적으면 기동이 막힙니다."""

    plan_hold_chars: int = Field(gt=0)
    """오케스트레이터 응답의 앞머리를 붙잡는 글자 수입니다. 그 안에 도구 호출이 오면 계획 문장이라
    진행 줄로 보내고, 넘으면 답으로 흘리기 시작합니다. 크면 첫 글자가 늦고, 작으면 긴 계획 문장이
    답에 샙니다(`narration_leaked`)."""

    knowledge_index_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 턴 앞에 미리 싣는 승인 항목 수입니다. 턴마다 실리므로 목록 도구의
    페이지보다 작게 잡고, 넘치는 것은 모델이 목록 도구로 이어 읽습니다."""

    knowledge_index_tasks: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 승인 항목과 따로 미리 싣는 할 일 수입니다. 항목 색인은 id 순 앞쪽만
    실어 할 일이 밀려나므로, 담당·기한·상태를 묻는 턴이 도구 없이 답하게 따로 읽습니다."""

    index_summary_chars: int = Field(gt=0)
    """지도에서 범위 회의록마다 싣는 요약 첫머리의 상한입니다. 두 줄(200자 안팎)이면
    어느 회의인지 가를 수 있고, 그 이상은 `meeting_summary` 로 읽습니다."""

    index_item_chars: int = Field(gt=0)
    """지도에서 승인 항목·할 일 내용을 싣는 길이입니다. 제목 한 줄(80자 안팎)이면
    무엇인지 가를 수 있고, 전문은 `workspace_project_item`(project·item) 로 읽습니다."""

    relation_item_chars: int = Field(gt=0)
    """탐색 결과의 관계·사슬 문장에서 번호 옆에 붙이는 항목 내용의 길이입니다. 번호만 이으면 모델이
    그 줄을 답에 옮기고 번호가 걷혀 내용이 사라져서, 무엇인지 가를 만큼만 붙입니다."""

    hop_neighbors: int = Field(gt=0)
    """전사 앞뒤 조회(`transcript_hop`)가 찾는 것과 가까운 순서로 싣는 이웃 수입니다.
    이웃을 다 실으면 한 걸음 결과가 회의·프로젝트 크기만큼 커져, 다음 걸음을 고를 판단이 묻힙니다."""

    proposal_content_chars: int = Field(gt=0)
    """명제 검색 결과 한 줄에 싣는 명제 내용의 길이입니다. 첫 줄만 이 길이까지 싣고 전문은 `proposal_open` 이 읽습니다."""

    proposal_window_lines: int = Field(gt=0, le=100)
    """`proposal_open` 이 인용 발화 앞뒤로 여는 전사 줄 수입니다. 구간 하나가 전사 한 번 읽기
    상한(500줄) 안에 들어야 해서 100 을 넘지 않습니다."""


class TurnLimits(BaseModel):
    """한 턴이 태울 수 있는 예산입니다. 역할 정의의 일부라 환경이 아니라 yml에 있습니다."""

    model_config = ConfigDict(frozen=True)

    history: HistoryLimits
    rendering: RenderingLimits
    orchestrator_steps: int = Field(gt=0)
    """오케스트레이터가 갈래를 오갈 수 있는 횟수입니다. provider의 `max_steps`와 다릅니다 —
    이쪽은 갈래를 몇 번 갔다 오나이고, 넘으면 그 턴을 실패로 끊습니다."""

    max_concurrent_reads: int = Field(gt=0)
    """한 턴 안에서 함께 도는 서버·DB 읽기 수입니다. 탐색이 여럿 병렬로 돌고 각자 조회를 한 응답에 몰아
    부르면 한 턴이 서버와 DB 를 수십 갈래로 칩니다. 넘는 읽기는 버리지 않고 자리가 날 때까지 기다립니다."""


class IntentSpec(BaseModel):
    """provider 안에서 무슨 일을 하러 들어왔나. 그 일에 필요한 도구만 붙습니다."""

    model_config = ConfigDict(frozen=True)

    tools: tuple[str, ...] = Field(min_length=1)
    """도구 묶음의 이름입니다. 하나씩 적지 않습니다.

    provider는 자기가 할 수 있는 것을 전부 내놓고, 카탈로그가 그것을 묶음으로 갈라
    둡니다. provider에 도구가 늘어도 여기는 안 바뀝니다.
    """


class ProviderSpec(NodeSpec):
    """provider 하나를 맡는 하위 agent입니다. 체인이 아니라 탈출 지점이 있는 루프입니다.

    탈출 넷 중 둘이 데이터입니다. 나머지 둘(도구를 더 안 부름, 같은 인자로 같은 도구를
    다시 부름)은 판정이 표현식이라 코드가 봅니다.
    """

    intents: Mapping[str, IntentSpec] = Field(min_length=1)
    """오케스트레이터가 핸드오프할 때 고르는 값입니다. 도구 범위를 여기서 좁힙니다."""

    max_steps: int = Field(gt=0)
    """모델 호출을 이만큼까지 합니다. 없으면 헛도는 호출이 계속됩니다."""

    max_failures: int = Field(gt=0, default=2)
    """도구가 이만큼 잇달아 실패하면 남은 단계를 안 태우고 끊습니다.

    거절은 실패가 아닙니다. 사용자가 막은 작업을 provider가 설명할 기회는 남깁니다.
    """

    internal: bool = False
    """heymoa 자신의 provider 입니다. 연동 키가 없어도 늘 보입니다. 끄는 스위치가 아니라 provider 의 성질입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class ExplorerSpec(NodeSpec):
    """회의나 승인 지식에서 답을 찾는 하위 agent 입니다. 한 번 부르고 끝나는 단계가 아니라 루프입니다.

    받은 목표(원 질문과 찾을 것)를 하위 질문으로 나눠 찾고, 결과를 읽고, 모자라면 질의를 바꾸거나 다른
    도구로 다시 찾습니다. 멈추는 것은 근거 번호가 붙은 발견을 보고할 때이고, 보고에 「못 찾은 하위
    질문」이 남았으면 상한(`max_reports`) 안에서 한 번 더 찾게 합니다. `max_steps` 는 안전장치입니다.
    """

    tools: tuple[str, ...] = Field(min_length=1)
    """이 agent 가 쓰는 읽기 도구 묶음입니다. **읽기 전용이어야 합니다** — 승인 게이트가 없습니다."""

    max_steps: int = Field(gt=0)
    """모델 호출 상한입니다. 마지막 걸음에는 도구를 떼고 보고만 하게 해서, 상한에 닿아도 찾은 것은 남습니다."""

    max_failures: int = Field(gt=0, default=2)
    """도구가 이만큼 잇달아 실패하면 더 찾지 않고 보고하게 합니다."""

    max_reports: int = Field(gt=0, default=2)
    """보고를 몇 번까지 받나입니다. 못 찾은 하위 질문이 남은 보고는 이 안에서 다시 찾게 돌려보냅니다."""

    max_hop_depth: int = Field(gt=0, default=6)
    """전사 앞뒤 조회(`transcript_hop`)를 이 탐색에서 이어 탈 수 있는 횟수입니다.
    걸음마다 서버·DB 를 읽으므로, 다음 걸음을 모델이 정하는 구조에서 읽기 수의 상한이 이것입니다."""

    requires_projects: bool = False
    """선택 프로젝트가 있어야 쓸 수 있는 agent 입니다. 없는 턴에는 오케스트레이터에게 안 보입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class DelegationSpec(BaseModel):
    """오케스트레이터가 탐색 agent 에 맡기는 구조를 쓰나입니다. 끄면 읽기 도구를 오케스트레이터에 직결합니다.

    켜면 오케스트레이터는 지도와 탐색 agent 의 발견만 보고, 원 도구 결과는 탐색 agent 안에서만 삽니다.
    턴마다 모델 호출이 하나둘 늘고 오케스트레이터 맥락이 주는 것이 켜는 값입니다.
    """

    model_config = ConfigDict(frozen=True)

    enabled: bool = False

    direct_prompt: str = Field(default="chat/scoped", min_length=1)
    """끈 구조에서 오케스트레이터가 쓰는 지시문입니다. 직결 도구를 직접 부르는 규칙을 갖습니다."""


class WebSearchSpec(NodeSpec):
    """웹 검색 도구 안에서 한 번 묻는 자리입니다. 작은 모델이 검색 서버 도구로 찾고 출처를 돌려줍니다.

    웹은 회의 탐색의 보충이라 비용을 위해서도 최소로 씁니다. 엔진과 도구 안 모델은 측정으로 확정합니다.
    """

    engine: Literal["native"]
    """검색 제공자입니다. 모델 사업자의 내장 검색만 씁니다(APP-1372).

    외부 엔진(`exa`·`parallel` 등)은 학습 거부 조건이 닿지 않고 Exa 는 검색어를 학습에 씁니다.
    `auto` 는 내장 검색이 없으면 Exa 로 갑니다."""

    mode: str = Field(min_length=1)
    """엔진의 검색 깊이입니다(`fast`·`auto`)."""

    max_results: int = Field(gt=0)
    """검색 한 번이 돌려줄 출처 수입니다. 결과는 오케스트레이터 맥락에 그대로 실립니다."""

    searches_per_turn: int = Field(gt=0)
    """한 턴에 부를 수 있는 검색 수입니다. 비용의 상한입니다."""

    query_chars: int = Field(gt=0)
    """검색어 길이 상한입니다. 회의 문장을 통째로 붙여 넣는 것을 막습니다."""

    timeout_seconds: float = Field(gt=0)
    """검색 한 번을 기다리는 상한입니다. 넘으면 웹 없이 답합니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class TitleSpec(NodeSpec):
    """첫 질문과 답으로 채팅 제목 하나를 짓는 자리입니다. 도구 없이 짧게 한 번 묻습니다."""

    timeout_seconds: float = Field(gt=0)
    """넘으면 422 이고 server 는 임시 제목을 그대로 둡니다."""

    output_token_limit: int = Field(gt=0)
    """제목 한 줄을 덮는 출력 상한입니다."""


class OrchestratorSpec(NodeSpec):
    """라우터이면서 최종 답을 쓰는 자리입니다. 핸드오프도 도구라 도구 호출이 필요합니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


class RepairSpec(BaseModel):
    """코드로 확정되는 인용 실패가 난 답을 한 번 고쳐 쓰게 할지입니다. 배포는 끄고 실험이 켭니다.

    켜면 오케스트레이터의 답을 다 쓸 때까지 모아 두었다 흘립니다. 토큰은 덧붙이기만 되는 계약이라
    이미 흘린 답을 바꿀 수 없어서입니다. 그만큼 첫 글자가 늦어지는 것이 켜는 값입니다.
    """

    model_config = ConfigDict(frozen=True)

    enabled: bool = False

    max_uncited_ratio: float | None = Field(default=None, gt=0, le=1)
    """표식 없는 줄의 비율이 이 값에 닿으면 고쳐 씁니다. 비우면 번호표에 없는 번호만 봅니다.

    인사·되묻기처럼 표식이 없어야 맞는 줄도 같이 세므로, 문턱은 실험으로 잡습니다.
    """

    timeout_seconds: float = Field(default=20.0, gt=0)
    """고쳐 쓰는 호출 하나를 기다리는 상한입니다. 넘으면 처음 답을 냅니다."""

    max_answer_chars: int = Field(default=4000, gt=0)
    """이보다 긴 답은 고쳐 쓰지 않습니다. 고쳐 쓰는 호출의 출력이 처음 답 길이만큼 들어서, 비용의 상한입니다."""


class ProgressLines(BaseModel):
    """모델 문장이 없는 두 시점에 코드가 내는 진행 줄 문구입니다(APP-848).

    글을 고치는 것이 아니라 상태가 바뀐 사실을 알립니다. 탐색 agent 가 보고를 쓰는 동안과 답을 쓰기 직전이
    한 턴에서 가장 오래 화면이 비던 구간이었습니다. 문구를 바꿔 보려면 배포 없이 정책만 고칩니다.
    """

    model_config = ConfigDict(frozen=True)

    reporting: str = Field(default="찾은 내용을 정리하고 있어요", min_length=1)
    """탐색 agent 가 보고를 쓰기 시작할 때입니다."""

    answering: str = Field(default="찾은 내용을 모았어요", min_length=1)
    """맡긴 탐색이 모두 돌아왔을 때입니다. 다음이 답인지 외부 작업인지는 아직 모르므로 답을 약속하지 않습니다."""


class PlanSpec(BaseModel):
    """오케스트레이터가 할 일 목록을 만들어 탐색 agent 에 나눠 맡길 때의 상한입니다. 셋 다 안전장치입니다.

    넘는 계획·재계획은 실행하지 않고 안내하며, 상한에 닿아도 지금까지 찾은 것으로 답합니다.
    """

    model_config = ConfigDict(frozen=True)

    max_todos: int = Field(default=8, gt=0)
    """한 계획의 할 일 수입니다. 할 일 하나가 탐색 하나라 턴의 비용과 지연이 이 수를 따라갑니다."""

    max_replans: int = Field(default=3, ge=0)
    """한 턴에 목록을 고칠 수 있는 횟수입니다. 첫 계획은 세지 않습니다."""

    max_parallel_workers: int = Field(default=4, gt=0)
    """함께 도는 탐색 수입니다. 넘는 할 일은 앞 묶음이 끝난 뒤 돕니다."""


class RecentTranscriptSpec(BaseModel):
    """회의 중 질문 앞에 싣는 최근 확정 발언입니다. 「방금」을 도구 왕복 없이 답하게 합니다."""

    model_config = ConfigDict(frozen=True)

    lines: int = Field(gt=0)
    """끝에서 이만큼의 순번 구간을 읽습니다. 공백을 채우려고 앞쪽 전사까지 조회하지 않습니다."""

    line_chars: int = Field(gt=0)
    """한 줄 본문의 상한입니다. 긴 발언은 앞부분만 싣고 전문은 탐색이 찾습니다."""


class ReviewDigestSpec(BaseModel):
    """검토 가능한 회의의 질문 앞에 싣는 검토 현황입니다."""

    model_config = ConfigDict(frozen=True)

    overview_chars: int = Field(gt=0)
    """분석 개요 첫머리의 상한입니다. 전문은 탐색이 읽습니다."""


class ContextSources(BaseModel):
    """profile 이 이름으로 고르는 보조 블록의 예산입니다. 블록을 더하면 여기 한 칸과 소스 하나입니다."""

    model_config = ConfigDict(frozen=True)

    recent_transcript: RecentTranscriptSpec
    review_digest: ReviewDigestSpec


type ContextBlock = Literal["recent_transcript", "review_digest"]


class ProfileSpec(BaseModel):
    """활성 범위와 노트 상태 하나에서 무엇으로 답하나입니다. 도구는 고르지 않습니다.

    도구는 정책에 정의된 탐색 agent·provider 전부이고 profile 과 상관없이 같습니다. 상태마다 도구가
    바뀌면 같은 규칙이 server 와 두 벌이 되고, 도구 목록이 턴마다 바뀌어 캐시가 깨집니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    when: ProfileMatch = Field(default_factory=ProfileMatch)
    """이 profile 을 고르는 활성 범위입니다. 순서대로 처음 맞는 것이 이기고, 마지막은 조건이 없어야 합니다."""

    context: tuple[ContextBlock, ...] = ()
    """이 상황에서 질문 앞에 더 싣는 보조 블록입니다. 없는 이름은 기동에서 막힙니다."""

    guide: str | None = Field(default=None, min_length=1)
    """이 상황의 안내 절 이름입니다. 오케스트레이터가 기본 지시문의 근거 앞에 끼웁니다. 공통 규칙은
    기본 지시문(`orchestrator.prompt`)에 한 번만 두고, 여기에는 이 화면·상태에서 다른 것만 둡니다."""

    orchestrator: OrchestratorSpec
    """라우터이면서 최종 답을 쓰는 쪽입니다. 별도 프리앰블 노드는 없습니다 — 핸드오프
    도구를 부르기 전에 흘리는 텍스트가 그 역할을 하고, 도구를 안 부르면 그게 곧 답입니다."""


class ResolvedProfile(BaseModel):
    """고른 역할과 그 역할이 쓰는 도구·예산입니다. 도구는 profile 과 상관없이 정책의 정의 전부입니다."""

    model_config = ConfigDict(frozen=True)

    key: str
    spec: ProfileSpec
    providers: Mapping[str, ProviderSpec]
    limits: TurnLimits
    sources: ContextSources | None = None
    """보조 블록의 예산입니다. 정책이 정하고, profile 의 `context` 가 비면 쓰지 않습니다."""
    explorers: Mapping[str, ExplorerSpec] = Field(default_factory=dict)
    delegation: DelegationSpec = Field(default_factory=DelegationSpec)
    repair: RepairSpec = Field(default_factory=RepairSpec)
    plan: PlanSpec = Field(default_factory=PlanSpec)

    def delegates(self) -> bool:
        """탐색 agent 에 맡기는 구조인가. 스위치가 켜졌고 이 범위에 탐색 agent 가 있을 때입니다."""
        return self.delegation.enabled and bool(self.explorers)

    def orchestrator(self) -> OrchestratorSpec:
        """오케스트레이터 호출 자리입니다. 끈 구조면 직결 도구용 지시문으로 바꿉니다."""
        if self.delegates():
            return self.spec.orchestrator
        return OrchestratorSpec.model_validate(
            self.spec.orchestrator.model_dump() | {"prompt": self.delegation.direct_prompt}
        )

    def delegated(self) -> Mapping[str, ExplorerSpec]:
        """맡길 탐색 agent 입니다. 끈 구조면 비어 있습니다."""
        return self.explorers if self.delegates() else {}

    def direct_tools(self) -> tuple[str, ...]:
        """업무 읽기와 웹 검색은 직결합니다. 맡기지 않는 구조면 나머지 탐색 도구도 함께 둡니다."""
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
        """연동된 provider와 내부 provider만 남깁니다. 연동 안 된 핸드오프는 모델에게 안 보입니다.

        탐색 agent 와 직결 도구는 내부 것이라 여기 안 걸립니다.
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
    """활성 범위마다의 profile 입니다. **순서가 판정 순서입니다** — 처음 맞는 것을 고릅니다."""

    explorers: Mapping[str, ExplorerSpec] = Field(default_factory=dict)
    """탐색 agent 의 정의입니다. 정의된 것 전부가 모든 profile 에 붙고, 정의 순서가 도구 순서입니다."""

    delegation: DelegationSpec = Field(default_factory=DelegationSpec)

    repair: RepairSpec = Field(default_factory=RepairSpec)
    """profile 과 상관없이 같은 스위치입니다. 실험이 한 키로 켜고 끕니다."""

    plan: PlanSpec = Field(default_factory=PlanSpec)

    progress: ProgressLines = Field(default_factory=ProgressLines)

    web_search: WebSearchSpec

    title: TitleSpec

    def select_profile(self, turn: ChatTurn) -> ResolvedProfile:
        """턴의 활성 범위와 노트 상태(`chat_scope.scope_of`)에 처음 맞는 profile 을 고릅니다.

        기동 검증이 마지막 profile 을 조건 없이 두게 해서 고르지 못하는 범위는 없습니다.
        """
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
        """실제로 부를 자리 전부입니다. 기동 검증이 모델 이름을 대조합니다."""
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
    """마지막 profile 은 조건이 없어야 하고, 모든 profile 이 어떤 범위에서든 한 번은 골라져야 합니다.

    앞 profile 이 범위를 다 가져가 뒤 profile 이 한 번도 안 골라지면, 그 profile 의 지시문과 도구는
    배포돼도 아무도 안 씁니다. 파일만 봐서는 알 수 없어 기동이 막습니다.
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
