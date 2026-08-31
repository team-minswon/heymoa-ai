"""후보 operation 증분 피드가 주는 것입니다.

정본은 heymoa-server 이고 우리는 선별에 쓸 색인을 여기서 쌓습니다. 행은 불변이라 같은
커서는 언제 읽어도 같은 내용을 냅니다.
"""

from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
)

__all__ = [
    "CandidateOperationPage",
    "FeedEvidence",
    "FeedOperation",
    "FeedRevision",
]


@dataclass(frozen=True, slots=True)
class FeedEvidence:
    segment_id: Tsid
    sequence: int
    role: EvidenceRole


@dataclass(frozen=True, slots=True)
class FeedRevision:
    candidate_id: Tsid
    revision: int
    kind: CandidateKind
    status: CandidateStatus
    close_reason: CloseReason | None
    content: str
    created_sequence: int
    evidence: tuple[FeedEvidence, ...]


@dataclass(frozen=True, slots=True)
class FeedOperation:
    cursor: str
    candidate_id: Tsid
    revisions: tuple[FeedRevision, ...]
    added_evidence_revision: int | None
    added_evidence: tuple[FeedEvidence, ...]
    """REAFFIRM 이 `added_evidence_revision` 에 더한 근거입니다. 아니면 비어 있습니다."""


@dataclass(frozen=True, slots=True)
class CandidateOperationPage:
    operations: tuple[FeedOperation, ...]

    @property
    def next_cursor(self) -> str | None:
        """마지막 행의 커서입니다. 비었으면 커서를 안 옮깁니다."""
        return self.operations[-1].cursor if self.operations else None
