"""같은·이전 회의와 승격 항목을 같은 조건표로 비교할 쌍입니다."""

from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkCandidateProposalDto,
    LinkEvidenceDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_link import LinkFate
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["RelationTargetDto", "RelationPairDto", "RelationPairsDto"]


@dataclass(frozen=True, slots=True)
class RelationTargetDto:
    note_id: Tsid | None
    reference: ProposalReferenceDto | ApprovedReferenceDto
    kind: ProposalKind
    content: str
    evidence: tuple[LinkEvidenceDto, ...]
    started_at: datetime | None = None

    def __post_init__(self) -> None:
        if (self.note_id is None) != isinstance(self.reference, ApprovedReferenceDto):
            raise ValueError("회의 명제에는 노트 참조가 필요하고 승격 항목에는 두지 않습니다")
        if not self.content.strip():
            raise ValueError("관계 비교 대상의 본문은 비울 수 없습니다")


@dataclass(frozen=True, slots=True)
class RelationPairDto:
    source: LinkCandidateProposalDto
    target: RelationTargetDto
    hypothesis: LinkFate | None = None
    """후보 단계가 고른 관계입니다. 같은 회의의 직접 쌍 판정에는 없습니다."""


@dataclass(frozen=True, slots=True)
class RelationPairsDto:
    note_id: Tsid
    pairs: tuple[RelationPairDto, ...]
