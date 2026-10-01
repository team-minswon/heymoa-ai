"""어떤 역할로 답하고 그 역할이 무엇을 쓰는지 정하는 데이터입니다.

노드가 어떻게 이어지는지는 여기 없습니다. 그건 코드가 갖습니다. 흐름이 되돌아가고
건너뛰는 모양으로 늘어나서 표에 담기지 않기 때문입니다.
"""

from collections.abc import Collection, Mapping
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.entities.chat import ChatTurn

__all__ = [
    "ChatPolicy",
    "ContextKind",
    "HistoryLimits",
    "IntentSpec",
    "OrchestratorSpec",
    "ProfileSpec",
    "ProposalMapSpec",
    "ProviderSpec",
    "RenderingLimits",
    "RepairSpec",
    "ResolvedProfile",
    "TurnLimits",
]


class ContextKind(StrEnum):
    """무엇을 읽어 근거로 삼나."""

    SCOPED = "scoped"
    """붙인 것은 통째로, 나머지는 목록으로. **한 턴 안에서 둘 다 합니다.**

    범위가 대화가 아니라 턴에 붙게 되면서 예전의 `whole_note`·`note_index` 둘이 하나로
    접혔습니다. 통째로 실은 노트는 검색에서 빠집니다 -- 근거가 두 벌이 되지 않게.
    """

    INDEX = "index"
    """`scoped` 와 같은 것을 읽되 번호·제목·첫머리만 싣습니다. 본문은 모델이 도구로 읽습니다.

    턴 앞 근거를 줄여 지연과 비용을 낮추는 대신 도구 왕복이 늘 수 있습니다. 실험이 `scoped` 와
    맞대 고르는 스위치입니다.
    """

    AUTO = "auto"
    """범위 회의록·승인 지식이 `scoped` 상한 안이면 `scoped` 처럼, 넘으면 `index` 처럼 싣습니다.

    짧은 회의는 도구 왕복 없이 답하고 긴 회의만 도구로 읽게 하려는 중간 값입니다. 절마다 따로
    고르고, 문턱은 `RenderingLimits` 의 `scoped` 상한을 그대로 씁니다. 기본값이 아니라 실험이
    맞대는 스위치입니다.
    """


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

    note_chars: int = Field(gt=0)
    """노트 하나를 통째로 읽을 때의 상한입니다. 전사 전문이 와서 다른 도구보다 넉넉합니다.
    넘는 회의록은 앞부분을 자르지 않고 요약만 싣고, 전사는 `notes_read` 의 질의로 찾아 읽습니다."""

    passage_hits: int = Field(gt=0)
    """긴 회의록을 질의로 찾을 때 고르는 줄 수입니다. 같은 대상에 대한 말이 여러 번 나와도
    다 실릴 만큼 잡습니다 — 하나만 실리면 번복된 옛 값을 지금 값으로 답합니다."""

    passage_context_lines: int = Field(ge=0)
    """찾은 줄 앞뒤로 같이 싣는 줄 수입니다. 「그걸로 하죠」 같은 맞장구가 무엇을 받는지 보이게 합니다."""

    summary_chars: int = Field(gt=0)
    """요약 세 절을 합친 덩어리의 상한입니다. 요약이 전사를 밀어내지 못하게 잡습니다."""

    tool_result_chars: int = Field(gt=0)
    """도구 결과 하나의 상한입니다. 결과는 checkpoint 에 남아 이후 턴에 계속 실립니다."""

    search_hits: int = Field(gt=0)
    """전사 검색이 한 번에 돌려주는 조각 수입니다."""

    knowledge_page_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """승인 지식 목록·관계·근거를 도구가 한 번에 읽는 수입니다. 한 번 읽기 계약 상한을 넘게
    적으면 기동이 막힙니다."""

    scoped_transcript_chars: int = Field(gt=0)
    """범위에 붙은 회의록의 전사를 통째로 실을 상한입니다. 이 안이면 코드가 싣고, 넘으면
    검색으로 닿게 둡니다 — 전사가 있는데 안 실려서 모델이 "확인할 수 없다" 고 답하던 자리입니다."""

    narration_chars: int = Field(gt=0)
    """도구를 부르기 직전에 흘리는 계획 문장의 상한입니다. 화면의 단계 줄에 그대로 서는
    문장이라 넘치면 여기서 자릅니다 — 프롬프트의 글자 수 지시에 기대지 않습니다."""

    knowledge_index_items: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 턴 앞에 미리 싣는 승인 항목 수입니다. 턴마다 실리므로 목록 도구의
    페이지보다 작게 잡고, 넘치는 것은 모델이 목록 도구로 이어 읽습니다."""

    knowledge_index_tasks: int = Field(gt=0, le=MAX_PAGE_SIZE)
    """선택 프로젝트마다 승인 항목과 따로 미리 싣는 할 일 수입니다. 항목 색인은 id 순 앞쪽만
    실어 할 일이 밀려나므로, 담당·기한·상태를 묻는 턴이 도구 없이 답하게 따로 읽습니다."""

    index_summary_chars: int = Field(gt=0)
    """`context: index` 에서 범위 회의록마다 싣는 요약 첫머리의 상한입니다. 두 줄(200자 안팎)이면
    어느 회의인지 가를 수 있고, 그 이상은 `notes_read` 로 읽습니다."""

    index_item_chars: int = Field(gt=0)
    """`context: index` 에서 승인 항목·할 일 내용을 자르는 길이입니다. 제목 한 줄(80자 안팎)이면
    무엇인지 가를 수 있고, 전문은 `project_knowledge_read`(item) 로 읽습니다."""

    relation_item_chars: int = Field(gt=0)
    """탐색 결과의 관계·사슬 문장에서 번호 옆에 붙이는 항목 내용의 길이입니다. 번호만 이으면 모델이
    그 줄을 답에 옮기고 번호가 걷혀 내용이 사라져서, 무엇인지 가를 만큼만 붙입니다."""

    proposal_map_items: int = Field(gt=0)
    """명제 지도 절에 싣는 명제 수입니다. 범위 회의 전체의 합이고, 넘으면 실은 수와 전체 수를 밝힙니다.
    지도는 턴마다 실리므로 회의가 길어지면 이 값이 턴 앞 토큰을 정합니다."""

    proposal_content_chars: int = Field(gt=0)
    """지도 한 줄에 싣는 명제 내용의 길이입니다. 첫 줄만 이 길이까지 싣고 전문은 `proposal_open` 이 엽니다."""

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

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.TOOLS}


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


class ProposalMapSpec(BaseModel):
    """범위 회의의 명제 지도를 싣을지입니다. 배포는 끄고 실험이 켭니다.

    켜면 범위 회의마다 명제 변경 피드를 처음부터 읽어 턴 앞에 지도를 싣습니다. 그 읽기와 토큰이
    켜는 값이고, 정답 회수율과 거짓 부재율로 판정합니다.
    """

    model_config = ConfigDict(frozen=True)

    enabled: bool = False


class ProfileSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    context: ContextKind
    orchestrator: OrchestratorSpec
    """라우터이면서 최종 답을 쓰는 쪽입니다. 별도 프리앰블 노드는 없습니다 — 핸드오프
    도구를 부르기 전에 흘리는 텍스트가 그 역할을 하고, 도구를 안 부르면 그게 곧 답입니다."""

    tools: tuple[str, ...] = ()
    """오케스트레이터에 직결하는 도구 묶음입니다. 검색처럼 답의 일부인 읽기 도구가
    여기 옵니다. **읽기 전용이어야 합니다** — 승인 게이트가 provider 루프에만 있어서,
    쓰기가 여기 섞이면 승인 없이 실행됩니다. 기동 검증이 막습니다."""
    providers: tuple[str, ...] = ()
    """이 역할이 넘길 수 있는 곳입니다. 좁히면 오케스트레이터가 읽는 스키마도 줄어듭니다."""

    repair: RepairSpec = Field(default_factory=RepairSpec)

    proposal_map: ProposalMapSpec = Field(default_factory=ProposalMapSpec)

    overrides: Mapping[str, Mapping[str, object]] = Field(default_factory=dict)


class ResolvedProfile(BaseModel):
    """고른 역할과 그 역할이 실제로 쓸 provider들입니다. override가 이미 얹혀 있습니다."""

    model_config = ConfigDict(frozen=True)

    key: str
    spec: ProfileSpec
    providers: Mapping[str, ProviderSpec]
    limits: TurnLimits

    def connected_providers(self, integrations: Collection[str]) -> Mapping[str, ProviderSpec]:
        """연동된 provider만 남깁니다. 연동 안 된 핸드오프는 모델에게 안 보입니다.

        직결 도구(`spec.tools`)는 내부 것이라 여기 안 걸립니다.
        """
        return {name: spec for name, spec in self.providers.items() if name in integrations}


class ChatPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    limits: TurnLimits
    providers: Mapping[str, ProviderSpec] = Field(min_length=1)
    profiles: Mapping[str, ProfileSpec] = Field(min_length=1)

    def select_profile(self, turn: ChatTurn) -> ResolvedProfile:
        """역할이 하나뿐입니다. **고를 축이 없어졌습니다.**

        예전에는 `(scope, kind)`로 셋 중 하나를 골랐는데 공유 챗봇이 사라지면서 `kind`가,
        범위가 턴에 붙으면서 `scope`가 없어졌습니다. 조건 0개인 선택 기구는 분기 없는 분기라
        `when:`과 함께 지웠습니다.

        갈림은 리트리버 안으로 갔습니다 -- 거기가 "무엇을 근거로 삼나"를 이미 한 곳에
        모아 둔 자리입니다. 되살릴 신호는 **범위 유무로 프롬프트가 실제로 달라져야 할 때**입니다.
        """
        key, spec = next(iter(self.profiles.items()))
        return ResolvedProfile(
            key=key, spec=spec, providers=self._providers_of(spec), limits=self.limits
        )

    def call_specs(self) -> tuple[NodeSpec, ...]:
        """실제로 부를 자리 전부입니다. **override 가 얹힌 뒤의 것입니다** —
        기본값만 대조하면 진짜 부르는 이름은 아무도 안 봅니다."""
        return tuple(
            spec
            for profile in self.profiles.values()
            for spec in (profile.orchestrator, *self._providers_of(profile).values())
        )

    def _providers_of(self, spec: ProfileSpec) -> Mapping[str, ProviderSpec]:
        """**`model_copy(update=...)`를 안 씁니다.** 그쪽은 validator 를 건너뛰어서,
        override 로 들어온 값이 아무 검사 없이 호출 인자가 됩니다."""
        return {
            name: ProviderSpec.model_validate(
                self.providers[name].model_dump() | dict(spec.overrides.get(name, {}))
            )
            for name in spec.providers
        }

    @model_validator(mode="after")
    def _every_conversation_lands_somewhere(self) -> Self:
        _reject_unknown_providers(self.providers, self.profiles)
        if len(self.profiles) != 1:
            # 고를 축이 없으므로 둘 이상이면 어느 것이 도는지 파일만 봐서는 모릅니다.
            raise ValueError(f"역할은 하나여야 합니다: {sorted(self.profiles)}")
        # override 를 여기서 한 번 얹어 봅니다. 턴에서 처음 얹으면 그 실패가 기동이 아니라
        # 사용자의 첫 handoff 에서 납니다.
        self.call_specs()
        return self


def _reject_unknown_providers(
    providers: Mapping[str, ProviderSpec], profiles: Mapping[str, ProfileSpec]
) -> None:
    for key, spec in profiles.items():
        if unknown := set(spec.providers) - set(providers):
            raise ValueError(f"`{key}`가 없는 provider를 가리킵니다: {sorted(unknown)}")
        if stray := set(spec.overrides) - set(spec.providers):
            raise ValueError(f"`{key}`가 안 쓰는 provider를 덮어씁니다: {sorted(stray)}")
