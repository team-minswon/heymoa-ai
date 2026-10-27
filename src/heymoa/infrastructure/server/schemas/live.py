from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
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


class ProposalHeadBody(StrictServerBody):
    """명제의 현재 판입니다. 모델에게 보여줄 번호는 여기 없고 우리가 매깁니다."""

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
    """apply 와 회수가 같은 모양을 돌려줍니다.

    apply(PUT) 의 거절은 422 로 옵니다. 회수(GET) 의 거절은 APP-549 부터 200 에
    `REJECTED_INVALID` 와 `rejectionReason` 을 실어 옵니다. 사유 값 집합은 서버가 늘릴 수 있어
    enum 으로 못 박지 않습니다.
    """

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
