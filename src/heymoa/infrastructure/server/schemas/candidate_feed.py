"""명제 변경 증분 피드의 wire 모양입니다.

`contracts/specs/openapi3-server.yml` 의 `ProposalChangesResponse` 입니다.
피드 행에 실리는 인용은 snapshot 의 것보다 좁습니다 — `segmentId`·`sequence`·`role`·`metadata`
뿐이고 본문과 시각이 없습니다. `metadata` 는 우리가 apply 에 실어 보낸 JSON 객체가
그대로 돌아오는 자리라 서버는 해석하지 않습니다.
"""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from heymoa.infrastructure.server.schemas.live_context import (
    PositiveInt64Wire,
    StrictServerBody,
    TsidWire,
)

__all__ = [
    "FeedChangeBody",
    "FeedCitationBody",
    "FeedRevisionBody",
    "ProposalChangesResponse",
]

type CursorWire = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
type MetadataWire = dict[str, Any]


class FeedCitationBody(StrictServerBody):
    segment_id: TsidWire
    sequence: PositiveInt64Wire
    role: Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"]
    metadata: MetadataWire


class FeedRevisionBody(StrictServerBody):
    proposal_id: TsidWire
    revision: PositiveInt64Wire
    kind: Literal[
        "AGENDA", "DECISION", "ACTION_ITEM", "ISSUE", "QUESTION", "STATUS_REPORT", "INSIGHT"
    ]
    status: Literal["OPEN", "CLOSED"]
    close_reason: Literal["RETRACTED", "RESOLVED"] | None
    content: Annotated[str, Field(min_length=1, max_length=500)]
    created_sequence: PositiveInt64Wire
    citations: tuple[FeedCitationBody, ...]
    metadata: MetadataWire

    @model_validator(mode="after")
    def validate_close_reason(self) -> "FeedRevisionBody":
        """snapshot 의 `ProposalHeadBody` 와 같은 규칙입니다 — 같은 명제를 두 경로로 받습니다."""
        if self.status == "OPEN" and self.close_reason is not None:
            raise ValueError("열린 명제에는 closeReason이 없어야 합니다")
        if self.status == "CLOSED" and self.close_reason is None:
            raise ValueError("닫힌 명제에는 closeReason이 있어야 합니다")
        if self.close_reason == "RESOLVED" and self.kind != "QUESTION":
            raise ValueError("QUESTION만 RESOLVED로 닫을 수 있습니다")
        return self


class FeedChangeBody(StrictServerBody):
    cursor: CursorWire
    operation: Literal["CREATE", "AMEND", "CORRECT", "RETRACT", "RESOLVE", "REAFFIRM"]
    proposal_id: TsidWire
    revisions: tuple[FeedRevisionBody, ...]
    added_citations_revision: PositiveInt64Wire | None
    added_citations: tuple[FeedCitationBody, ...]
    metadata: MetadataWire


class ProposalChangesBody(StrictServerBody):
    changes: tuple[FeedChangeBody, ...]


class ProposalChangesResponse(StrictServerBody):
    success: Literal[True]
    data: ProposalChangesBody
    error: None
