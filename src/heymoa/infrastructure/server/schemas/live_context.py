from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

__all__ = [
    "INT64_MAX",
    "AppErrorResponse",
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
type RunKeyWire = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
type Sha256Wire = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1
type Int64Wire = Annotated[int, Field(ge=INT64_MIN, le=INT64_MAX)]
type NonNegativeInt64Wire = Annotated[Int64Wire, Field(ge=0)]
type PositiveInt64Wire = Annotated[Int64Wire, Field(ge=1)]


class StrictServerBody(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        extra="forbid",
        strict=True,
    )


class AppErrorDetail(StrictServerBody):
    field: str
    message: str


class AppError(StrictServerBody):
    code: str
    message: str
    details: tuple[AppErrorDetail, ...] | None


class AppErrorResponse(StrictServerBody):
    success: Literal[False]
    data: None
    error: AppError


class DiscoveryItem(StrictServerBody):
    note_id: TsidWire
    max_sequence: NonNegativeInt64Wire
    meeting_ended: bool
    boundary_sequence: NonNegativeInt64Wire | None


class DiscoveryData(StrictServerBody):
    notes: tuple[DiscoveryItem, ...]


class DiscoveryResponse(StrictServerBody):
    success: Literal[True]
    data: DiscoveryData
    error: None


class CommittedSegmentBody(StrictServerBody):
    segment_id: TsidWire
    sequence: PositiveInt64Wire
    text: Annotated[str, Field(min_length=1)]
    started_at_ms: NonNegativeInt64Wire
    ended_at_ms: NonNegativeInt64Wire
    finalized_at: AwareDatetime
    speaker_label: str | None


class SegmentsData(StrictServerBody):
    segments: tuple[CommittedSegmentBody, ...]
    meeting_ended: bool
    boundary_sequence: NonNegativeInt64Wire | None


class SegmentsResponse(StrictServerBody):
    success: Literal[True]
    data: SegmentsData
    error: None


class TranscriptSegmentBody(StrictServerBody):
    """snapshot 이 싣는 확정 발화 한 줄입니다.

    `startedAtMs` 는 판단에 안 쓰지만 **배치 단위 행에 실어 둡니다** — 그 배치가 검색에
    걸렸을 때 시각을 붙일 자리가 여기뿐입니다. `endedAtMs` 는 받아서 버리는데,
    `extra="forbid"` 라 선언 자체를 빼면 server 응답이 통째로 거절됩니다 — 그러면 lane 이
    `BLOCKED_CONTRACT` 로 멈춥니다.
    """

    segment_id: TsidWire
    sequence: PositiveInt64Wire
    text: Annotated[str, Field(min_length=1)]
    started_at_ms: NonNegativeInt64Wire
    ended_at_ms: NonNegativeInt64Wire


class TranscriptBatchBody(StrictServerBody):
    from_sequence: PositiveInt64Wire
    to_sequence: PositiveInt64Wire
    segments: Annotated[tuple[TranscriptSegmentBody, ...], Field(min_length=1)]


class CandidateBody(StrictServerBody):
    candidate_id: TsidWire
    ordinal: PositiveInt64Wire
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
    def validate_close_reason(self) -> "CandidateBody":
        if self.status == "OPEN" and self.close_reason is not None:
            raise ValueError("열린 candidate에는 closeReason이 없어야 합니다")
        if self.status == "CLOSED" and self.close_reason is None:
            raise ValueError("닫힌 candidate에는 closeReason이 있어야 합니다")
        if self.close_reason == "RESOLVED" and self.kind != "QUESTION":
            raise ValueError("QUESTION만 RESOLVED로 닫을 수 있습니다")
        return self


class SnapshotBody(StrictServerBody):
    schema_version: Literal[1]
    snapshot_key: Sha256Wire
    note_id: TsidWire
    meeting_ended: bool
    max_sequence: NonNegativeInt64Wire
    boundary_sequence: NonNegativeInt64Wire | None
    batch: TranscriptBatchBody
    before_sequence: tuple[TranscriptSegmentBody, ...]
    candidates: tuple[CandidateBody, ...]


class SnapshotResponse(StrictServerBody):
    success: Literal[True]
    data: SnapshotBody
    error: None


class ApplyBody(StrictServerBody):
    run_key: RunKeyWire
    payload_hash: Sha256Wire
    conflicting_payload_hash: Sha256Wire | None
    status: Literal[
        "IN_PROGRESS",
        "APPLIED",
        "PARTIAL_RECORDED",
        "REJECTED_OUTPUT",
        "REJECTED_STALE",
        "REJECTED_INVALID",
    ]
    applied_operation_count: Annotated[NonNegativeInt64Wire, Field(le=7)]
    applied_semantic_unit_count: Annotated[NonNegativeInt64Wire, Field(le=7)]
    applied_at: AwareDatetime | None


class ApplyResponse(StrictServerBody):
    success: Literal[True]
    data: ApplyBody
    error: None
