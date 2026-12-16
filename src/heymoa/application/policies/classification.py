from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = [
    "ClassificationPolicy",
    "RetrievalPolicy",
    "LiveContextPolicy",
    "LiveContextSpec",
    "PrecisionJudgeSpec",
    "RetrievalScope",
]

type RetrievalScope = Literal["batch", "window+batch"]
type JudgeSource = Literal["model", "jev"]


@dataclass(frozen=True, slots=True)
class ClassificationPolicy:
    max_deltas: int = 7
    max_window_tokens: int = 300
    max_batch_lines: int = 40
    """모델이 보는 BATCH 줄 번호의 상한입니다."""
    max_window_lines: int = 40
    """모델이 보는 WINDOW 줄 번호의 상한입니다."""
    max_shortlist_items: int = 12
    """모델에게 보이는 후보 수이자 `target` 슬롯 enum 의 상한입니다."""
    max_shortlist_tokens: int = 1_500
    max_candidate_codepoints: int = 500
    max_candidate_tokens: int = 512
    retrieval_scope: RetrievalScope = "window+batch"
    """검색 질의로 쓸 전사 범위입니다."""
    rrf_k: int = 60
    """RRF 상수입니다. 작을수록 축마다 윗순위가 크게 이깁니다."""
    surface_weight: float = 1.0
    identifier_weight: float = 1.0
    semantic_weight: float = 1.0
    revival_weight: float = 1.0
    """축마다 RRF 에 곱하는 가중치입니다. 0 이면 그 축을 쓰지 않습니다."""
    prompt: str = "live/context"
    shortlist_version: str = "v4"
    """후보 선별 방식의 판입니다."""

    def fits_candidate(self, content: str, size_of: Callable[[str], int]) -> bool:
        """명제 본문이 비지 않았고 코드포인트·토큰 예산 안에 드는지 판정합니다.

        Args:
            size_of: 본문의 토큰 수를 세는 함수입니다.
        """
        return (
            bool(content)
            and len(content) <= self.max_candidate_codepoints
            and size_of(content) <= self.max_candidate_tokens
        )


class LiveContextSpec(NodeSpec):
    """실시간 맥락 분류 호출 자리입니다. 구조화 출력으로 받습니다."""

    output_token_limit: int = Field(gt=0)
    """출력 토큰 상한입니다."""

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class PrecisionJudgeSpec(NodeSpec):
    """추출된 새 명제 가운데 결정·할 일·현안을 다시 보는 정밀 판정 호출 자리입니다."""

    enabled: bool
    judge_source: JudgeSource = "model"
    """새 명제를 거르는 판정자입니다. `model` 이면 이 자리가 Jev 대신 거릅니다."""
    timeout_seconds: float = Field(gt=0)
    """판정 호출 하나의 시간 상한(초)입니다. 넘으면 추출 결과를 그대로 씁니다."""
    output_token_limit: int = Field(gt=0)
    max_items: int = Field(gt=0)
    """한 호출에 싣는 명제 수이자 출력 항목 번호 enum 의 상한입니다. 넘는 명제는 판정 없이 남습니다."""
    judged_kinds: frozenset[ProposalKind]

    def has_model_judge(self) -> bool:
        """정밀 판정 모델이 새 명제를 거르는지 판정합니다. 아니면 Jev 가 거릅니다."""
        return self.enabled and self.judge_source == "model"

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class RetrievalPolicy(BaseModel):
    """선별이 모델에게 무엇을 얼마나 보일지 정하는 값입니다. 이름이 같은 `ClassificationPolicy` 의 칸을 덮어씁니다."""

    model_config = ConfigDict(frozen=True)

    retrieval_scope: RetrievalScope
    max_shortlist_items: int = Field(gt=0)
    max_shortlist_tokens: int = Field(gt=0)
    max_window_tokens: int = Field(gt=0)
    rrf_k: int = Field(gt=0)
    surface_weight: float = Field(ge=0)
    identifier_weight: float = Field(ge=0)
    semantic_weight: float = Field(ge=0)
    revival_weight: float = Field(ge=0)


class LiveContextPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    context: LiveContextSpec
    retrieval: RetrievalPolicy
    max_context_segments: int = Field(gt=0)
    """batch 앞에 붙이는 이전 발화의 최대 개수입니다."""
    judge: JudgementPolicy
    precision_judge: PrecisionJudgeSpec
