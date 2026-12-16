from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["ProposalDto"]


@dataclass(frozen=True, slots=True)
class ProposalDto:
    """회의에서 뽑아낸 명제 하나의 현재 판입니다."""

    id: Tsid
    revision: int
    """판 번호입니다. 변경을 보낼 때 이 판을 대상으로 지목합니다."""
    kind: ProposalKind
    content: str
    closed: bool
    created_sequence: int
    """이 명제를 만든 구간의 시작 sequence 입니다."""
    last_evidence_sequence: int
    """가장 늦은 근거 발화의 sequence 입니다."""
