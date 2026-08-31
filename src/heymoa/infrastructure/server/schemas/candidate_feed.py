"""후보 operation 증분 피드의 wire 모양입니다.

`contracts/specs/openapi3-server.yml` 의 `ContextCandidateOperationsResponse` 입니다.
피드 행에 실리는 evidence 는 snapshot 의 것보다 좁습니다 — `segmentId`·`sequence`·`role`
뿐이고 본문과 시각이 없습니다.
"""

from typing import Annotated, Literal

from pydantic import Field

from heymoa.infrastructure.server.schemas.live_context import (
    PositiveInt64Wire,
    StrictServerBody,
    TsidWire,
)

__all__ = [
    "CandidateOperationsResponse",
    "FeedEvidenceBody",
    "FeedOperationBody",
    "FeedRevisionBody",
]

type CursorWire = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class FeedEvidenceBody(StrictServerBody):
    segment_id: TsidWire
    sequence: PositiveInt64Wire
    role: Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"]


class FeedRevisionBody(StrictServerBody):
    candidate_id: TsidWire
    revision: PositiveInt64Wire
    kind: Literal[
        "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
    ]
    status: Literal["OPEN", "CLOSED"]
    close_reason: Literal["RETRACTED", "RESOLVED"] | None
    content: Annotated[str, Field(min_length=1, max_length=500)]
    created_sequence: PositiveInt64Wire
    evidence: tuple[FeedEvidenceBody, ...]


class FeedOperationBody(StrictServerBody):
    cursor: CursorWire
    operation: Literal["CREATE", "AMEND", "CORRECT", "RETRACT", "RESOLVE", "REAFFIRM"]
    candidate_id: TsidWire
    revisions: tuple[FeedRevisionBody, ...]
    added_evidence_revision: PositiveInt64Wire | None
    added_evidence: tuple[FeedEvidenceBody, ...]


class CandidateOperationsBody(StrictServerBody):
    operations: tuple[FeedOperationBody, ...]


class CandidateOperationsResponse(StrictServerBody):
    success: Literal[True]
    data: CandidateOperationsBody
    error: None
