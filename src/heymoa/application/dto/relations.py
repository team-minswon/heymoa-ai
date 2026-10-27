"""관계 판정 port를 넘는 우리 말입니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.relation_lifecycle import (
    EndpointChange,
    RelationEdgeVo,
    RelationEventVo,
)

__all__ = [
    "EndpointChangeDto",
    "RelateAnswerDto",
    "RelateCandidateDto",
    "RelateRequestDto",
    "RelationHistoryDto",
    "RelationQueryDto",
    "RelationQuestionDto",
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
class RelateCandidateDto:
    """새 명제의 검색 결과에서 정책의 종류와 방향을 붙인 후보입니다."""

    anchor: Tsid
    edge: RelationEdgeVo
    rule: RelationRule


@dataclass(frozen=True, slots=True)
class RelateRequestDto:
    """검색으로 고른 명제와 방향이 명시된 관계 후보입니다."""

    proposals: tuple[SettleProposalDto, ...]
    candidates: tuple[RelateCandidateDto, ...]
    new: tuple[Tsid, ...] = ()
    language: Language = Language.KO


@dataclass(frozen=True, slots=True)
class RelateAnswerDto:
    edges: tuple[RelationEdgeVo, ...]
    unavailable: frozenset[Tsid] = frozenset()
    """누락·충돌 칸이 남아 처리 완료로 기록하면 안 되는 새 명제입니다."""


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
