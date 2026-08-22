from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

__all__ = [
    "ApplyResponse",
    "CandidateBody",
    "CommittedSegmentBody",
    "DiscoveryResponse",
    "SegmentsResponse",
    "SnapshotBody",
    "SnapshotResponse",
    "TranscriptSegmentBody",
]

type TsidWire = Annotated[str, Field(pattern=r"^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$")]
type Sha256Wire = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StrictServerBody(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        strict=True,
    )


class DiscoveryItem(StrictServerBody):
    note_id: TsidWire
    max_sequence: Annotated[int, Field(ge=0)]
    meeting_ended: bool
    boundary_sequence: Annotated[int, Field(ge=0)] | None


class DiscoveryData(StrictServerBody):
    notes: tuple[DiscoveryItem, ...]


class DiscoveryResponse(StrictServerBody):
    success: Literal[True]
    data: DiscoveryData
    error: None


class CommittedSegmentBody(StrictServerBody):
    segment_id: TsidWire
    sequence: Annotated[int, Field(ge=1)]
    text: Annotated[str, Field(min_length=1)]
    started_at_ms: Annotated[int, Field(ge=0)]
    ended_at_ms: Annotated[int, Field(ge=0)]
    finalized_at: AwareDatetime
    speaker_label: str | None


class SegmentsData(StrictServerBody):
    segments: tuple[CommittedSegmentBody, ...]
    meeting_ended: bool
    boundary_sequence: Annotated[int, Field(ge=0)] | None


class SegmentsResponse(StrictServerBody):
    success: Literal[True]
    data: SegmentsData
    error: None


class TranscriptSegmentBody(StrictServerBody):
    segment_id: TsidWire
    sequence: Annotated[int, Field(ge=1)]
    text: Annotated[str, Field(min_length=1)]


class TranscriptBatchBody(StrictServerBody):
    from_sequence: Annotated[int, Field(ge=1)]
    to_sequence: Annotated[int, Field(ge=1)]
    segments: Annotated[tuple[TranscriptSegmentBody, ...], Field(min_length=1)]


class CandidateBody(StrictServerBody):
    candidate_id: TsidWire
    ordinal: Annotated[int, Field(ge=1)]
    revision: Annotated[int, Field(ge=1)]
    kind: Literal[
        "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
    ]
    status: Literal["OPEN", "CLOSED"]
    close_reason: Literal["RETRACTED", "RESOLVED"] | None
    content: Annotated[str, Field(min_length=1, max_length=500)]
    created_sequence: Annotated[int, Field(ge=1)]
    last_evidence_sequence: Annotated[int, Field(ge=1)]
    ai_semantic_revision_count: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def validate_close_reason(self) -> "CandidateBody":
        if self.status == "OPEN" and self.close_reason is not None:
            raise ValueError("열린 candidate에는 closeReason이 없어야 합니다")
        if self.status == "CLOSED" and self.close_reason is None:
            raise ValueError("닫힌 candidate에는 closeReason이 있어야 합니다")
        if self.close_reason == "RESOLVED" and self.kind != "QUESTION":
            raise ValueError("QUESTION만 RESOLVED로 닫을 수 있습니다")
        return self


class SnapshotBody(StrictServerBody):
    snapshot_key: Sha256Wire
    note_id: TsidWire
    meeting_ended: bool
    max_sequence: Annotated[int, Field(ge=0)]
    boundary_sequence: Annotated[int, Field(ge=0)] | None
    batch: TranscriptBatchBody
    before_sequence: tuple[TranscriptSegmentBody, ...]
    candidates: tuple[CandidateBody, ...]


class SnapshotResponse(StrictServerBody):
    success: Literal[True]
    data: SnapshotBody
    error: None


class ApplyBody(StrictServerBody):
    run_key: TsidWire
    payload_hash: Sha256Wire
    conflicting_payload_hash: Sha256Wire | None
    status: Literal[
        "APPLIED",
        "PARTIAL_RECORDED",
        "REJECTED_OUTPUT",
        "REJECTED_STALE",
        "REJECTED_INVALID",
    ]
    applied_operation_count: Annotated[int, Field(ge=0, le=7)]
    applied_semantic_unit_count: Annotated[int, Field(ge=0, le=7)]
    applied_at: AwareDatetime | None


class ApplyResponse(StrictServerBody):
    success: Literal[True]
    data: ApplyBody
    error: None
