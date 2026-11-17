"""같은·이전 회의와 승격 항목을 같은 조건표로 비교할 쌍입니다."""

from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    LinkCandidateProposalDto,
    LinkEvidenceDto,
    MeetingLinkDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkFate

__all__ = ["RelationTargetDto", "RelationPairDto", "RelationPairsDto", "RelationCallResultDto"]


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


@dataclass(frozen=True, slots=True)
class RelationCallResultDto:
    """정상 빈 판정과 실행 실패를 구분하는 관계 호출 결과입니다."""

    links: tuple[MeetingLinkDto, ...] = ()
    completed: int = 0
    failed: int = 0
    checked: int = 0
    """검증까지 끝났거나 후보가 없다고 정상 판정한 호출 수입니다."""

    def __post_init__(self) -> None:
        if min(self.completed, self.failed, self.checked) < 0:
            raise ValueError("관계 호출 수는 음수일 수 없습니다")
        if self.checked > self.completed:
            raise ValueError("최종 판정 수는 성공한 호출 수를 넘을 수 없습니다")

    def __add__(self, other: "RelationCallResultDto") -> "RelationCallResultDto":
        """두 호출 묶음을 합칩니다. 관계는 이어 붙이고 호출 수는 더합니다."""
        return RelationCallResultDto(
            self.links + other.links,
            self.completed + other.completed,
            self.failed + other.failed,
            self.checked + other.checked,
        )
