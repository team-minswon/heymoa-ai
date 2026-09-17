"""관계 판정 port를 넘는 우리 말입니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.relations import RelationRule
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["RelationQuery", "RelationQuestion"]


@dataclass(frozen=True, slots=True)
class RelationQuestion:
    relation: str
    rule: RelationRule
    candidates: tuple[str, ...]
    """질문 안에서 1부터 매기는 번호의 순서입니다."""


@dataclass(frozen=True, slots=True)
class RelationQuery:
    """새 명제 하나에 대해 모델에게 묻는 관계 질문 묶음입니다."""

    note_id: Tsid
    kind: ProposalKind
    content: str
    utterance: str
    context: Sequence[str]
    questions: tuple[RelationQuestion, ...]
    contents: Mapping[str, str]
    """후보 명제 → 본문입니다. 질문의 후보가 전부 들어 있어야 합니다."""

    def __post_init__(self) -> None:
        if not self.questions:
            raise ValueError("물을 질문이 없습니다")
        candidates = {item for question in self.questions for item in question.candidates}
        if missing := candidates - set(self.contents):
            raise ValueError(f"본문이 없는 후보가 있습니다: {sorted(missing)}")
