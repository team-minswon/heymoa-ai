from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus
from heymoa.infrastructure.server.schemas.envelope import StrictServerBody
from heymoa.infrastructure.server.schemas.wire import (
    NonNegativeInt64Wire,
    PositiveInt64Wire,
    TsidWire,
)

__all__ = [
    "CommittedSegmentBody",
    "DiscoveryBody",
    "ProposalHeadBody",
    "RunBody",
    "SegmentsBody",
    "SnapshotBody",
    "TranscriptSegmentBody",
]


class DiscoveryItem(StrictServerBody):
    note_id: TsidWire
    max_sequence: NonNegativeInt64Wire
    meeting_ended: bool
    boundary_sequence: NonNegativeInt64Wire | None


class DiscoveryBody(StrictServerBody):
    notes: tuple[DiscoveryItem, ...]


class CommittedSegmentBody(StrictServerBody):
    segment_id: TsidWire
    sequence: PositiveInt64Wire
    text: Annotated[str, Field(min_length=1)]
    started_at_ms: NonNegativeInt64Wire
    ended_at_ms: NonNegativeInt64Wire
    finalized_at: AwareDatetime
    speaker_label: str | None


class SegmentsBody(StrictServerBody):
    segments: tuple[CommittedSegmentBody, ...]
    meeting_ended: bool
    boundary_sequence: NonNegativeInt64Wire | None


class TranscriptSegmentBody(StrictServerBody):
    """snapshot 이 싣는 확정 발화 한 줄입니다."""

    segment_id: TsidWire
    sequence: PositiveInt64Wire
    text: Annotated[str, Field(min_length=1)]
    started_at_ms: NonNegativeInt64Wire
    ended_at_ms: NonNegativeInt64Wire


class TranscriptBatchBody(StrictServerBody):
    from_sequence: PositiveInt64Wire
    to_sequence: PositiveInt64Wire
    segments: Annotated[tuple[TranscriptSegmentBody, ...], Field(min_length=1)]


class ProposalHeadBody(StrictServerBody):
    """명제의 현재 판입니다."""

    proposal_id: TsidWire
    revision: PositiveInt64Wire
    kind: Literal[
        "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
    ]
    status: Literal["OPEN", "CLOSED"]
    close_reason: Literal["RETRACTED", "RESOLVED"] | None
    content: Annotated[str, Field(min_length=1, max_length=500)]
    created_sequence: PositiveInt64Wire
    last_evidence_sequence: PositiveInt64Wire
    ai_semantic_revision_count: NonNegativeInt64Wire

    @model_validator(mode="after")
    def validate_close_reason(self) -> "ProposalHeadBody":
        reason = CloseReason(self.close_reason) if self.close_reason else None
        if not ProposalStatus(self.status).accepts_close_reason(reason, ProposalKind(self.kind)):
            raise ValueError("명제 상태·종류와 closeReason 이 맞지 않습니다")
        return self


class SnapshotBody(StrictServerBody):
    note_id: TsidWire
    meeting_ended: bool
    max_sequence: NonNegativeInt64Wire
    boundary_sequence: NonNegativeInt64Wire | None
    batch: TranscriptBatchBody
    before_sequence: tuple[TranscriptSegmentBody, ...]
    proposals: tuple[ProposalHeadBody, ...]
    language: Language = Language.KO


class RunBody(StrictServerBody):
    """apply 와 회수가 함께 돌려주는 run 본문입니다."""

    run_id: TsidWire
    status: Literal[
        "IN_PROGRESS",
        "APPLIED",
        "PARTIAL_RECORDED",
        "REJECTED_OUTPUT",
        "REJECTED_INVALID",
    ]
    applied_operation_count: Annotated[NonNegativeInt64Wire, Field(le=7)]
    applied_semantic_unit_count: Annotated[NonNegativeInt64Wire, Field(le=7)]
    applied_at: AwareDatetime | None
    rejection_reason: str | None
