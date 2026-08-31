"""무엇을 분석할지 정하는 데이터입니다."""

from collections.abc import Mapping
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.entities.analysis import MAX_EVIDENCE
from heymoa.domain.value_objects.speaker_state import SpeakerState

__all__ = ["AnalysisLimits", "AnalysisPolicy", "SectionPolicy"]


class AnalysisLimits(BaseModel):
    """한 섹션이 태울 예산입니다.

    **재시도는 섹션마다 독립입니다.** 섹션이 서로를 안 보니까 흔들린 섹션 하나만 다시
    부르면 됩니다. 전체를 다시 도는 것과 다릅니다 — 그건 이미 성공한 섹션의 돈까지
    다시 씁니다.

    여기 값은 모든 섹션의 기본일 뿐이고 섹션이 자기 값으로 덮을 수 있습니다.
    **어느 섹션이 흔들리는지는 Langfuse가 알려주고, 그때 그 섹션만
    `SectionPolicy`에서 올립니다.**
    """

    model_config = ConfigDict(frozen=True)

    retry: int = Field(ge=0)
    """재시도 횟수입니다. 첫 시도는 안 셉니다. `0`이면 한 번만 부릅니다."""

    timeout_seconds: float = Field(gt=0)
    """한 번의 시도가 쓸 시간입니다. 재시도까지 하면 그 섹션의 최악이 이것의 두 배입니다.

    **성능 목표가 아니라 실패 경계입니다.**
    `docs/decisions/2026-08-08-section-timeout-is-a-failure-boundary.md`
    """

    max_items: int = Field(gt=0)
    """한 섹션이 담을 항목의 수입니다. 계약에 없는 값이라 우리가 정합니다.

    모델에 보내는 스키마가 막고, 그래도 넘어온 것은 노드가 자릅니다.
    """

    max_evidence: int = Field(gt=0, le=MAX_EVIDENCE)
    """한 항목이 댈 근거의 수입니다. **계약이 정한 `MAX_EVIDENCE` 아래에서만 움직입니다.**

    더 올리려면 계약(`openapi3-ai.yml`)이 먼저입니다. 넘게 적으면 기동에서 거절합니다.
    """


class SectionPolicy(NodeSpec):
    """구조화 출력으로 받습니다 — 항목의 모양은 프롬프트가 아니라 스키마가 정합니다."""

    key: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    depends_on: tuple[str, ...] = ()
    """**비우는 것이 기본입니다.** 걸면 그 항목이 끝날 때까지 기다려서 전체 시간이
    가장 느린 항목 하나가 아니라 사슬의 합이 됩니다."""

    retry: int | None = Field(default=None, ge=0)
    """이 섹션만 다르게 할 때 씁니다. 비우면 `limits.retry`입니다.

    **여기가 섹션별 조절점입니다.** Langfuse에서 이 섹션만 재시도가 늘어난 것이
    보이면, 전체를 올리지 않고 이 한 줄만 올립니다.
    """

    timeout_seconds: float | None = Field(default=None, gt=0)
    """같은 이유의 조절점입니다. 긴 지시를 받는 섹션이 더 오래 걸립니다."""

    max_items: int | None = Field(default=None, gt=0)
    """섹션마다 담을 항목 수가 다릅니다. 비우면 `limits.max_items`입니다.

    근거 개수는 계약이 3으로 못박아서 섹션마다 다를 이유가 없고, 그래서 여기 없습니다.
    """

    speaker_instructions: Mapping[SpeakerState, str] = Field(default_factory=dict)
    """화자 정보 수준마다 덧붙일 한 줄입니다. **비우는 것이 기본입니다.**

    지금 이것을 쓰는 것은 `action_items` 하나입니다. 담당자를 뽑는 섹션만 화자에 기대고,
    `decisions`는 「담당자가 붙는 문장은 실행 항목으로 보낸다」라 붙이면 지시가 서로 밉니다.
    """

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}

    def instruction_for(self, speaker_state: SpeakerState) -> str:
        """그 상태에서 실제로 보낼 지시입니다.

        **덧붙이지 갈아 끼우지 않습니다.** 프롬프트를 상태별로 두 벌 만들면 갈라집니다 —
        한쪽만 고쳐지고 그 차이는 요약이 이상해진 뒤에야 드러납니다.

        안 적은 상태는 지시가 그대로입니다. 셋을 다 채울 의무가 없습니다.
        """
        extra = self.speaker_instructions.get(speaker_state)
        return f"{self.instruction.rstrip()}\n{extra}" if extra else self.instruction


class AnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    limits: AnalysisLimits
    """섹션이 자기 값을 안 적었을 때의 기본입니다."""

    sections: tuple[SectionPolicy, ...] = Field(min_length=1)

    def limits_for(self, section: SectionPolicy) -> AnalysisLimits:
        """그 섹션이 실제로 쓸 예산입니다. 섹션 값이 기본을 덮습니다."""
        return AnalysisLimits(
            retry=self.limits.retry if section.retry is None else section.retry,
            timeout_seconds=(
                self.limits.timeout_seconds
                if section.timeout_seconds is None
                else section.timeout_seconds
            ),
            max_items=self.limits.max_items if section.max_items is None else section.max_items,
            max_evidence=self.limits.max_evidence,
        )

    @model_validator(mode="after")
    def _dependencies_resolve(self) -> Self:
        _reject_duplicate_keys(self.sections)
        _reject_unknown_dependencies(self.sections)
        _reject_cycles(self.sections)
        return self


def _reject_duplicate_keys(sections: tuple[SectionPolicy, ...]) -> None:
    keys = [section.key for section in sections]
    if len(keys) != len(set(keys)):
        raise ValueError(f"섹션 키가 중복됩니다: {sorted(k for k in keys if keys.count(k) > 1)}")


def _reject_unknown_dependencies(sections: tuple[SectionPolicy, ...]) -> None:
    known = {section.key for section in sections}
    for section in sections:
        if unknown := set(section.depends_on) - known:
            raise ValueError(f"`{section.key}`가 없는 섹션에 의존합니다: {sorted(unknown)}")


def _reject_cycles(sections: tuple[SectionPolicy, ...]) -> None:
    pending = {section.key: set(section.depends_on) for section in sections}
    resolved: set[str] = set()
    while ready := {key for key, deps in pending.items() if deps <= resolved} - resolved:
        resolved |= ready
    if stuck := set(pending) - resolved:
        raise ValueError(f"섹션 의존에 순환이 있습니다: {sorted(stuck)}")
