"""어떤 역할로 답하고 그 역할이 무엇을 쓰는지 정하는 데이터입니다.

노드가 어떻게 이어지는지는 여기 없습니다. 그건 코드가 갖습니다. 흐름이 되돌아가고
건너뛰는 모양으로 늘어나서 표에 담기지 않기 때문입니다.
"""

from collections.abc import Collection, Mapping
from enum import StrEnum
from itertools import product
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import NodeSpec
from heymoa.domain.entities.chat import ChatKind, ChatScope, ChatTurn, ProfileMatch

__all__ = [
    "ChatPolicy",
    "ContextKind",
    "HistoryLimits",
    "IntentSpec",
    "ProfileSpec",
    "ProviderSpec",
    "ResolvedProfile",
    "TurnLimits",
]


class ContextKind(StrEnum):
    """무엇을 읽어 근거로 삼나."""

    WHOLE_NOTE = "whole_note"
    """그 노트를 통째로 넣습니다. **그래서 검색이 그 노트를 다시 찾지 않습니다.**
    이미 들고 있는 것을 또 넣으면 근거가 두 벌이 됩니다."""

    NOTE_INDEX = "note_index"
    """노트 목록만 넣습니다. 본문은 도구가 필요할 때 읽습니다."""


class HistoryLimits(BaseModel):
    """이력을 언제 접나. 세 겹 중 뒤 둘의 문턱입니다.

    코드에 두면 회의 길이나 모델이 바뀔 때마다 배포를 해야 합니다. 늘어나는 축이라
    데이터입니다.
    """

    model_config = ConfigDict(frozen=True)

    demote_after: int = Field(gt=0)
    """이만큼 뒤로 밀린 도구 결과는 한 줄로 접습니다. 방금 부른 것은 온전히 봐야 합니다."""

    max_chars: int = Field(gt=0)
    """이력만의 예산입니다. 전사 블록과 따로 셉니다 — 그쪽은 컨텍스트가 정합니다."""


class TurnLimits(BaseModel):
    """한 턴이 태울 수 있는 예산입니다. 역할 정의의 일부라 환경이 아니라 yml에 있습니다."""

    model_config = ConfigDict(frozen=True)

    history: HistoryLimits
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
    """provider 하나를 맡는 하위 agent입니다. 체인이 아니라 탈출 지점이 있는 루프입니다."""

    intents: Mapping[str, IntentSpec] = Field(min_length=1)
    """오케스트레이터가 핸드오프할 때 고르는 값입니다. 도구 범위를 여기서 좁힙니다."""

    max_steps: int = Field(gt=0)
    """모델 호출을 이만큼까지 합니다. 없으면 헛도는 호출이 계속됩니다."""

    max_failures: int = Field(gt=0, default=2)
    """도구가 이만큼 잇달아 실패하면 남은 단계를 안 태우고 끊습니다.

    거절은 실패가 아닙니다. 사용자가 막은 작업을 provider가 설명할 기회는 남깁니다.
    """

    """탈출 넷 중 둘이 데이터입니다. 나머지 둘(도구를 더 안 부름, 같은 인자로 같은
    도구를 다시 부름)은 판정이 표현식이라 코드가 봅니다."""


class ProfileSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    when: ProfileMatch = ProfileMatch()
    context: ContextKind
    orchestrator: NodeSpec
    """라우터이면서 최종 답을 쓰는 쪽입니다. 별도 프리앰블 노드는 없습니다 — 핸드오프
    도구를 부르기 전에 흘리는 텍스트가 그 역할을 하고, 도구를 안 부르면 그게 곧 답입니다."""

    tools: tuple[str, ...] = ()
    """오케스트레이터에 직결하는 도구 묶음입니다. 검색처럼 답의 일부인 읽기 도구가
    여기 옵니다. **읽기 전용이어야 합니다** — 승인 게이트가 provider 루프에만 있어서,
    쓰기가 여기 섞이면 승인 없이 실행됩니다. 기동 검증이 막습니다."""
    providers: tuple[str, ...] = ()
    """이 역할이 넘길 수 있는 곳입니다. 좁히면 오케스트레이터가 읽는 스키마도 줄어듭니다."""

    overrides: Mapping[str, Mapping[str, object]] = Field(default_factory=dict)


class ResolvedProfile(BaseModel):
    """고른 역할과 그 역할이 실제로 쓸 provider들입니다. override가 이미 얹혀 있습니다."""

    model_config = ConfigDict(frozen=True)

    key: str
    spec: ProfileSpec
    providers: Mapping[str, ProviderSpec]
    limits: TurnLimits

    def connected(self, integrations: Collection[str]) -> Mapping[str, ProviderSpec]:
        """연동된 provider만 남깁니다. 연동 안 된 핸드오프는 모델에게 안 보입니다.

        직결 도구(`spec.tools`)는 내부 것이라 여기 안 걸립니다.
        """
        return {name: spec for name, spec in self.providers.items() if name in integrations}


class ChatPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    limits: TurnLimits
    providers: Mapping[str, ProviderSpec] = Field(min_length=1)
    profiles: Mapping[str, ProfileSpec] = Field(min_length=1)

    def select(self, turn: ChatTurn) -> ResolvedProfile:
        key = _winner(self.profiles, turn)
        spec = self.profiles[key]
        return ResolvedProfile(
            key=key, spec=spec, providers=self._providers_of(spec), limits=self.limits
        )

    def _providers_of(self, spec: ProfileSpec) -> Mapping[str, ProviderSpec]:
        return {
            name: self.providers[name].model_copy(update=dict(spec.overrides.get(name, {})))
            for name in spec.providers
        }

    @model_validator(mode="after")
    def _every_conversation_lands_somewhere(self) -> Self:
        _reject_unknown_providers(self.providers, self.profiles)
        _reject_unreachable_conversations(self.profiles)
        return self


def _winner(profiles: Mapping[str, ProfileSpec], turn: ChatTurn) -> str:
    """조건을 더 많이 적은 쪽이 이깁니다."""
    matched = [key for key, spec in profiles.items() if spec.when.matches(turn)]
    return max(matched, key=lambda key: profiles[key].when.specificity)


def _reject_unknown_providers(
    providers: Mapping[str, ProviderSpec], profiles: Mapping[str, ProfileSpec]
) -> None:
    for key, spec in profiles.items():
        if unknown := set(spec.providers) - set(providers):
            raise ValueError(f"`{key}`가 없는 provider를 가리킵니다: {sorted(unknown)}")
        if stray := set(spec.overrides) - set(spec.providers):
            raise ValueError(f"`{key}`가 안 쓰는 provider를 덮어씁니다: {sorted(stray)}")


def _reject_unreachable_conversations(profiles: Mapping[str, ProfileSpec]) -> None:
    """대화의 모든 모양을 넣어 봅니다. 축이 늘어도 방식은 같고 조합만 커집니다."""
    for scope, kind in product(ChatScope, ChatKind):
        probe = ChatTurn(
            chat_id="probe",
            message="probe",
            scope=scope,
            workspace_id="probe",
            chat_kind=kind,
            note_id="probe",
        )
        matched = [
            (key, spec.when.specificity)
            for key, spec in profiles.items()
            if spec.when.matches(probe)
        ]
        if not matched:
            raise ValueError(
                f"`scope={scope} kind={kind}`인 대화가 갈 역할이 없습니다. "
                "조건 없는 역할을 하나 두세요"
            )
        best = max(specificity for _, specificity in matched)
        if len([key for key, specificity in matched if specificity == best]) > 1:
            tied = sorted(key for key, specificity in matched if specificity == best)
            raise ValueError(f"`scope={scope} kind={kind}`에 역할이 겹칩니다: {tied}")
