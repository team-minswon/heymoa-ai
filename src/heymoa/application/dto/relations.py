"""관계 판정 port를 넘는 우리 말입니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import EndpointChange, RelationEventVo

__all__ = [
    "EndpointChangeDto",
    "RelateAnswerDto",
    "RelateCellDto",
    "RelateRequestDto",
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


class Stance(StrEnum):
    """이유 쪽 사실이 그 결정의 선택에 어느 쪽인가입니다. 유리할 때만 「결정의 이유」입니다."""

    FOR = "FOR"
    AGAINST = "AGAINST"
    NEUTRAL = "NEUTRAL"


@dataclass(frozen=True, slots=True)
class RelateRequestDto:
    """회의 중 관계 호출 하나의 입력입니다. 결정마다 그 이유 후보 사실을 한 줄로 싣습니다.

    새 명제 기준으로 물으면 두 새 명제의 쌍을 두 번 묻습니다(병렬 트랙 실험에서 25%).
    """

    proposals: tuple[SettleProposalDto, ...]
    """결정과 후보 전부입니다. 이 순서가 모델이 보는 번호입니다."""
    candidates: Mapping[Tsid, tuple[Tsid, ...]]
    """결정마다 이유 후보 사실입니다. 결정·사실 모두 근거 순서이고, 후보 밖과는 잇지 않습니다."""


@dataclass(frozen=True, slots=True)
class RelateCellDto:
    """결정 하나에 모델이 고른 사실 하나와, 그 사실이 결정의 선택에 어느 쪽인가입니다."""

    decision: Tsid
    fact: Tsid
    stance: Stance


@dataclass(frozen=True, slots=True)
class RelateAnswerDto:
    cells: tuple[RelateCellDto, ...]


@dataclass(frozen=True, slots=True)
class EndpointChangeDto:
    """분류 cycle 이 적용한 끝점 변화 하나입니다. 관계 thread 가 다음 구간에 반응합니다.

    대상 명제의 종류와 적용 전 판을 같이 듭니다. 철회된 명제는 적용 뒤 스냅숏에 없어, 이것이 없으면 반응에
    판을 댈 수 없습니다.
    """

    proposition: str
    change: EndpointChange
    kind: ProposalKind
    revision: int
