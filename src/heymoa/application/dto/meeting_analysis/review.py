from dataclasses import dataclass, field
from typing import Literal

from heymoa.application.dto.meeting_analysis.input import (
    MeetingProposal,
    OriginalCitation,
    ProposalReference,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind

__all__ = ["AnalysisReference", "ReviewItem", "ReviewReference", "ReviewSnapshot"]


@dataclass(frozen=True, slots=True)
class ReviewReference:
    id: Tsid
    revision: int
    category: Literal["REVIEW"] = field(default="REVIEW", init=False)

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("검토 항목 revision은 양수여야 합니다")


type AnalysisReference = ProposalReference | ReviewReference


@dataclass(frozen=True, slots=True)
class ReviewItem:
    reference: ReviewReference
    kind: ProposalKind
    content: str
    included: bool
    citations: tuple[OriginalCitation, ...]
    original: ProposalReference | None = None

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("검토 항목 내용은 비어 있을 수 없습니다")


@dataclass(frozen=True, slots=True)
class ReviewSnapshot:
    id: Tsid
    revision: int
    items: tuple[ReviewItem, ...]

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("검토본 revision은 양수여야 합니다")
        if len({item.reference.id for item in self.items}) != len(self.items):
            raise ValueError("검토 항목 ID가 중복되었습니다")

    def require_sources(
        self, originals: tuple[MeetingProposal, ...], segment_ids: frozenset[Tsid]
    ) -> None:
        proposals = {item.reference: item for item in originals}
        for item in self.items:
            if any(citation.segment_id not in segment_ids for citation in item.citations):
                raise ValueError("검토 항목의 전사 근거가 입력에 없습니다")
            if item.original is None:
                continue
            source = proposals.get(item.original)
            if source is None:
                raise ValueError("검토 항목의 원본 참조·revision이 입력에 없습니다")
            if item.included and source.close_reason is CloseReason.RETRACTED:
                raise ValueError("철회한 원본은 현재 검토 대상으로 사용할 수 없습니다")
