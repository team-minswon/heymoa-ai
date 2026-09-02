"""명제 변경 증분 피드가 주는 것입니다.

정본은 heymoa-server 이고 우리는 선별에 쓸 색인을 여기서 쌓습니다. 행은 불변이라 같은
커서는 언제 읽어도 같은 내용을 냅니다.
"""

from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "ProposalChangePage",
    "FeedCitation",
    "ProposalChange",
    "FeedRevision",
]


@dataclass(frozen=True, slots=True)
class FeedCitation:
    segment_id: Tsid
    sequence: int
    role: CitationRole


@dataclass(frozen=True, slots=True)
class FeedRevision:
    proposal_id: Tsid
    revision: int
    kind: ProposalKind
    status: ProposalStatus
    close_reason: CloseReason | None
    content: str
    created_sequence: int
    citations: tuple[FeedCitation, ...]


@dataclass(frozen=True, slots=True)
class ProposalChange:
    cursor: str
    proposal_id: Tsid
    revisions: tuple[FeedRevision, ...]
    added_citations_revision: int | None
    added_citations: tuple[FeedCitation, ...]
    """REAFFIRM 이 `added_citations_revision` 에 더한 인용입니다. 아니면 비어 있습니다."""


@dataclass(frozen=True, slots=True)
class ProposalChangePage:
    changes: tuple[ProposalChange, ...]

    @property
    def next_cursor(self) -> str | None:
        """마지막 행의 커서입니다. 비었으면 커서를 안 옮깁니다."""
        return self.changes[-1].cursor if self.changes else None
