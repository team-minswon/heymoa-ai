"""관계 판정 port를 넘는 우리 말입니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import RelationEventVo

__all__ = [
    "RelateAnswerDto",
    "RelateCellDto",
    "RelateRequestDto",
    "RelationCountsDto",
    "RelationHistoryDto",
    "RelationQueryDto",
    "RelationQuestionDto",
    "Stance",
]


@dataclass(frozen=True, slots=True)
class RelationQuestionDto:
    relation: str
    rule: RelationRule
    candidates: tuple[str, ...]
    """질문 안에서 1부터 매기는 번호의 순서입니다."""


@dataclass(frozen=True, slots=True)
class RelationQueryDto:
    """새 명제 하나에 대해 모델에게 묻는 관계 질문 묶음입니다."""

    note_id: Tsid
    kind: ProposalKind
    content: str
    utterance: str
    context: Sequence[str]
    questions: tuple[RelationQuestionDto, ...]
    contents: Mapping[str, str]
    """후보 명제 → 본문입니다. 질문의 후보가 전부 들어 있어야 합니다."""

    def __post_init__(self) -> None:
        if not self.questions:
            raise ValueError("물을 질문이 없습니다")
        candidates = {item for question in self.questions for item in question.candidates}
        if missing := candidates - set(self.contents):
            raise ValueError(f"본문이 없는 후보가 있습니다: {sorted(missing)}")


@dataclass(frozen=True, slots=True)
class RelationHistoryDto:
    """원장에서 읽은 한 회의의 이력입니다."""

    events: tuple[RelationEventVo, ...]
    dropped: int = 0
    """우리 사건으로 읽지 못해 뺀 원장 사건 수입니다."""


@dataclass(frozen=True, slots=True)
class RelationCountsDto:
    """관계 흐름 한 번이 한 일의 수입니다. 관측 어댑터가 그립니다."""

    judged: int = 0
    """판정을 부른 새 명제 수입니다. 물을 후보가 없거나 이미 물어본 명제는 세지 않습니다."""
    failed: int = 0
    """판정자가 답하지 못해 관계 없음으로 닫은 도착 수입니다. `judged`에 들어 있습니다."""
    deferred: int = 0
    """도착 상한(`max_arrivals`)에 밀려 다음 흐름으로 넘긴 도착 수입니다."""
    questions: int = 0
    """판정자에게 물은 관계 × 후보 수입니다."""
    truncated_questions: int = 0
    """질문 하나의 후보 상한에 잘려 묻지 못한 관계 × 후보 수입니다."""
    failure_types: tuple[str, ...] = ()
    """관계 없음으로 닫은 도착마다 판정자가 실패한 예외 유형입니다. 상한을 넘으면 `TimeoutError` 입니다."""
    ledger_rejections: tuple[str, ...] = ()
    """원장이 거절한 사건마다의 사유입니다."""
    dropped_history: int = 0
    """읽은 이력에서 생애주기 규칙을 어겨 접지 않고 뺀 사건 수입니다."""


class Stance(StrEnum):
    """이유 쪽 사실이 그 결정의 선택에 어느 쪽인가입니다. 유리할 때만 「결정의 이유」입니다."""

    FOR = "FOR"
    AGAINST = "AGAINST"
    NEUTRAL = "NEUTRAL"


@dataclass(frozen=True, slots=True)
class RelateRequestDto:
    """회의 중 관계 호출 하나의 입력입니다. 새 명제와 그 후보만 싣습니다."""

    proposals: tuple[SettleProposalDto, ...]
    """새 명제와 후보 전부입니다. 이 순서가 모델이 보는 번호입니다."""
    new: tuple[Tsid, ...]
    candidates: Mapping[Tsid, tuple[Tsid, ...]]
    """새 명제마다 관계를 볼 후보입니다. 후보 밖과는 잇지 않습니다."""


@dataclass(frozen=True, slots=True)
class RelateCellDto:
    """새 명제 하나에 대한 모델의 답입니다. 고른 후보가 없으면 `partner` 가 비어 있습니다."""

    new: Tsid
    partner: Tsid | None
    stance: Stance


@dataclass(frozen=True, slots=True)
class RelateAnswerDto:
    cells: tuple[RelateCellDto, ...]
