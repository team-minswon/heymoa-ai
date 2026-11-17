"""관계 판정 port 를 넘는 값입니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.agendas import SettleProposalDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.lifecycle import (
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
    """후보 명제입니다. 질문 안에서 이 순서대로 1 부터 번호를 매깁니다."""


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
    """후보 명제별 본문입니다. 질문의 후보가 전부 들어 있어야 합니다."""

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
    """읽지 못해 뺀 원장 사건 수입니다."""


@dataclass(frozen=True, slots=True)
class RelateCandidateDto:
    """새 명제의 검색 결과에 정책의 관계 종류와 방향을 붙인 후보입니다."""

    anchor: Tsid
    edge: RelationEdgeVo
    rule: RelationRule


@dataclass(frozen=True, slots=True)
class RelateRequestDto:
    """관계 판정 요청입니다. 검색으로 고른 명제와 방향이 정해진 관계 후보를 담습니다."""

    proposals: tuple[SettleProposalDto, ...]
    candidates: tuple[RelateCandidateDto, ...]
    new: tuple[Tsid, ...] = ()
    language: Language = Language.KO


@dataclass(frozen=True, slots=True)
class RelateAnswerDto:
    edges: tuple[RelationEdgeVo, ...]
    unavailable: frozenset[Tsid] = frozenset()
    """답이 누락되거나 충돌해 처리 완료로 기록하면 안 되는 새 명제입니다."""


@dataclass(frozen=True, slots=True)
class EndpointChangeDto:
    """분류 cycle 이 적용한 끝점 변화 하나입니다. 대상 명제의 종류와 적용 전 판을 함께 담습니다."""

    proposition: str
    change: EndpointChange
    kind: ProposalKind
    revision: int
