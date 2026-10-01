from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "ClassificationPolicy",
    "RetrievalPolicy",
    "LiveContextPolicy",
    "LiveContextSpec",
    "OutputFormat",
    "PrecisionJudgeSpec",
    "RetrievalScope",
]

type RetrievalScope = Literal["batch", "window+batch"]
type OutputFormat = Literal["changes", "candidate"]
type JudgeSource = Literal["model", "jev"]


@dataclass(frozen=True, slots=True)
class ClassificationPolicy:
    max_deltas: int = 7
    max_window_tokens: int = 300
    max_batch_lines: int = 40
    """모델이 보는 BATCH 줄 번호의 상한입니다. **값이 아니라 상한만 문법에 들어갑니다.**

    이번 batch 의 실제 줄번호를 enum 으로 박으면 스키마가 cycle 마다 바뀌고, 그러면 프롬프트
    캐시가 아무것도 못 씁니다 — 스키마가 메시지보다 앞이라 그 뒤가 전부 무효가 됩니다.
    직접 재봤습니다: 1,080 tok 짜리 고정 프롬프트를 두고 스키마 enum 만 5→23→41 로 바꾸니
    세 호출 다 캐시 읽기 0 에 쓰기만 1,128·1,164·1,200 이었습니다.

    40 은 게이트(150 tok / 15s)에서 잡았고 실측으로 확인했습니다 — 이 데이터셋에서 batch 는
    최대 6줄, 평균 2.9줄이고 40 을 넘은 cycle 이 0 입니다. 줄이면 스키마가 작아지지만 그
    토큰은 어차피 캐시되므로 아끼는 게 없고, 최소 단위까지의 여유만 깎입니다.
    """
    max_window_lines: int = 40
    """모델이 보는 WINDOW 줄 번호의 상한입니다. 배치와 같은 이유로 값이 아니라 상한만 문법에 들어갑니다.

    원본은 `LiveContextPolicy.max_context_segments` 이고 조립(`build_live_context_classifier`)이
    그 값을 여기 넣습니다. 기본값은 정책 파일 없이 만드는 테스트용입니다.
    """
    agenda_window_utterances: int = 15
    """안건(AGENDA)을 받아 주는 회의 앞부분의 발화 수입니다. 안건은 시작에 선언되는 틀이라 이 밖에서
    온 AGENDA 는 내용을 틀로 착각한 것으로 보고 버립니다. 원본은 `LiveContextPolicy.agenda_window_utterances`."""
    max_shortlist_items: int = 12
    """모델에게 보이는 후보 수이자 `target` 슬롯 enum 의 상한입니다.

    **여기 못 들면 문법적으로 이을 수 없습니다.** 슬롯에 없는 후보는 `target` 으로 가리킬
    수 없으므로 모델이 할 수 있는 것은 CREATE 뿐이고, near-duplicate 가 거기서 납니다.
    실측에서 최장 세션은 후보가 최대 76개였고 64개가 매 cycle 탈락했습니다.
    """
    max_shortlist_tokens: int = 1_500
    max_candidate_codepoints: int = 500
    max_candidate_tokens: int = 512
    retrieval_scope: RetrievalScope = "window+batch"
    """검색 질의로 쓸 전사 범위입니다. `retrieve.build_retrieval_query` 에 이유가 있습니다.

    단일 호출로 돌아오면서 질의가 정제 명제에서 raw 전사로 되돌아왔습니다. 둘 다 그럴듯해서
    팔로 갈라 재야 하는 자리이고, 그래서 상수가 아니라 정책입니다.
    """
    # 선별 칸(`retrieval_scope`·`max_shortlist_*`·`max_window_tokens`·`rrf_k`·`*_weight`)의 기본값은
    # 정책 파일 없이 만드는 테스트용입니다. 배포 값은 `live.yml` 의 `retrieval` 이 조립에서 덮어씁니다.
    rrf_k: int = 60
    """RRF 상수입니다. 작을수록 축마다 윗순위가 크게 이깁니다."""
    surface_weight: float = 1.0
    identifier_weight: float = 1.0
    semantic_weight: float = 1.0
    revival_weight: float = 1.0
    """축마다 RRF 에 곱하는 가중치입니다. 0 이면 그 축을 안 세웁니다. 기본은 전부 1(표준 RRF)이고,
    실제 회의 재생(`tests/replay/lane.py --index pg`)으로 재서 바꿉니다."""
    prompt: str = "live/context"
    output_format: OutputFormat = "changes"
    shortlist_version: str = "v4"
    """v4 는 축(표면형·의미·식별자)을 **색인이 재고** RRF 로 합치는 판입니다.

    v3 는 같은 RRF 였지만 재료가 snapshot 이 매 배치 다시 싣는 후보 전문이었고, 어휘 축을
    수제 3-gram 으로 쟀습니다. v4 는 세 축 전부를 후보 색인이 재고, 색인이 snapshot 보다
    낡은 후보는 그 cycle 에서 뺍니다."""


class LiveContextSpec(NodeSpec):
    """실시간 맥락 분류 호출 자리입니다. 구조화 출력으로 받습니다."""

    output_token_limit: int = Field(gt=0)
    """reasoning tail 이 8초 cycle 을 넘지 않게 하는 상한입니다."""
    output_format: OutputFormat = "changes"

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class PrecisionJudgeSpec(NodeSpec):
    """추출된 새 명제 중 결정·할 일·현안을 다시 보는 정밀 판정 호출 자리입니다(APP-773).

    추출은 재현율을, 이 자리는 정밀도를 맡습니다. 한 프롬프트에 둘을 시키면 놓친 결정·할 일이
    2.4배로 늘었습니다.
    """

    enabled: bool
    judge_source: JudgeSource = "model"
    """새 명제를 거르는 판정자입니다. `model` 이면 이 자리가 Jev 의 명제 거름을 대신합니다."""
    timeout_seconds: float = Field(gt=0)
    """판정 호출 하나의 상한입니다. 넘으면 추출 결과를 그대로 씁니다."""
    output_token_limit: int = Field(gt=0)
    max_items: int = Field(gt=0)
    """한 호출에 싣는 명제 수이자 출력 항목 번호 enum 의 상한입니다. 넘는 명제는 판정 없이 남습니다."""
    judged_kinds: frozenset[ProposalKind]

    def has_model_judge(self) -> bool:
        """정밀 판정 모델이 새 명제를 거르나입니다. 아니면 Jev 가 지금처럼 거릅니다."""
        return self.enabled and self.judge_source == "model"

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class RetrievalPolicy(BaseModel):
    """선별이 모델에게 무엇을 얼마나 보이나입니다. 실제 회의 재생으로 재서 바꾸는 값이라 `live.yml` 에 둡니다.

    이름이 `ClassificationPolicy` 의 칸과 같아서 조립이 그대로 덮어씁니다.
    """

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
    """batch 앞에 붙여 주는 이전 발화의 최대 개수입니다."""
    agenda_window_utterances: int = Field(gt=0)
    """안건 선언을 받아 주는 회의 앞부분의 발화 수입니다. 그 밖의 AGENDA 는 코드가 버립니다."""
    judge: JudgementPolicy
    precision_judge: PrecisionJudgeSpec
